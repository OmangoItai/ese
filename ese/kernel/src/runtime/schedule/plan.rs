//! 每次 decide 或 allocate 共享阶段开始时的排程，私有日志记录增删改和申报清空请求。
//! 位置是操作当时域内可见的相对位置，其他作用域的增删不会使它失效。
use super::{Schedule, TickQueues};
use crate::runtime::{invalid, KernelResult, Proposal};
use crate::Listing;
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug)]
pub(crate) enum Queue {
    Loans,
    Goods,
    Employment,
    Layoffs,
    Production,
    LoanOrders,
    GoodsOrders,
    LaborOrders,
    Cancels,
}

impl Queue {
    fn request(self) -> bool {
        matches!(
            self,
            Self::LoanOrders | Self::LaborOrders | Self::GoodsOrders | Self::Cancels
        )
    }

    pub(crate) fn accepts(self, good: u32) -> bool {
        match self {
            Self::Loans | Self::LoanOrders => good == 0,
            Self::Employment | Self::LaborOrders => good == 1,
            Self::Goods | Self::GoodsOrders => good >= 2,
            _ => false,
        }
    }
}

#[derive(Clone, Copy, Serialize)]
#[serde(untagged)]
pub(crate) enum Instruction {
    Fill(Proposal),
    Order(Listing),
    Layoff {
        entity_id: u32,
        count: i64,
    },
    Production {
        entity_id: u32,
        recipe: u32,
        batches: i64,
    },
    Cancel {
        entity_id: u32,
        order_id: u64,
    },
}

/// allocate 按主体 ID 范围校验，不构造全社会名单或私有视图。
#[derive(Clone)]
pub(in crate::runtime) enum Authority {
    MarketSubjects(std::sync::Arc<[u32]>),
    AllocateSubjects(std::sync::Arc<[u32]>),
    Allocate(u32),
    ReadOnly(u32),
}

impl Authority {
    fn subjects(&self) -> Option<&std::sync::Arc<[u32]>> {
        match self {
            Self::MarketSubjects(ids) | Self::AllocateSubjects(ids) => Some(ids),
            _ => None,
        }
    }

    pub(in crate::runtime) fn check_write(&self, kind: Queue) -> KernelResult<()> {
        match self {
            Self::AllocateSubjects(_) if !kind.request() => {
                Err(invalid("allocate 模式下主体只能挂撤单，五队列只读"))
            }
            Self::Allocate(_) if kind.request() => Err(invalid("allocate 不能挂撤单")),
            Self::ReadOnly(_) => Err(invalid("全局计划只读，仅 allocate 可提交修改")),
            _ => Ok(()),
        }
    }

    pub(in crate::runtime) fn includes(&self, entity: u32) -> bool {
        match self {
            Self::MarketSubjects(ids) | Self::AllocateSubjects(ids) => {
                ids.binary_search(&entity).is_ok()
            }
            Self::Allocate(count) | Self::ReadOnly(count) => (1..*count).contains(&entity),
        }
    }
}

impl Instruction {
    fn visible(self, kind: Queue, members: &Authority) -> bool {
        match self {
            Self::Fill(f) => {
                !kind.request()
                    && kind.accepts(f.good_id)
                    && (f.source.is_none() || matches!(members, Authority::ReadOnly(_)))
                    && (members.includes(f.seller_id) || members.includes(f.buyer_id))
            }
            _ => self.writable(kind, members),
        }
    }

    fn writable(self, kind: Queue, members: &Authority) -> bool {
        let owns = |e| members.includes(e);
        match self {
            Self::Fill(f) => {
                !kind.request()
                    && kind.accepts(f.good_id)
                    && f.source.is_none()
                    && !f.liquidation
                    && owns(f.seller_id)
                    && owns(f.buyer_id)
            }
            Self::Order(l) => {
                kind.request() && kind.accepts(l.good_id) && owns(l.seller_id.max(l.buyer_id))
            }
            Self::Layoff { entity_id, .. } => kind == Queue::Layoffs && owns(entity_id),
            Self::Production { entity_id, .. } => kind == Queue::Production && owns(entity_id),
            Self::Cancel { entity_id, .. } => kind == Queue::Cancels && owns(entity_id),
        }
    }
}

fn production((entity_id, recipe, batches): (u32, u32, i64)) -> Instruction {
    Instruction::Production {
        entity_id,
        recipe,
        batches,
    }
}
fn layoff((entity_id, count): (u32, i64)) -> Instruction {
    Instruction::Layoff { entity_id, count }
}
fn cancel((entity_id, order_id): (u32, u64)) -> Instruction {
    Instruction::Cancel {
        entity_id,
        order_id,
    }
}

#[derive(Clone)]
pub(crate) struct Edit {
    pub tick: u32,
    pub kind: Queue,
    // None 表示追加，有位置但无新值表示删除。
    pub position: Option<usize>,
    pub value: Option<Instruction>,
}

impl Edit {
    fn apply<T: Copy>(
        &self,
        rows: &mut Vec<T>,
        members: &Authority,
        view: fn(T) -> Instruction,
        convert: fn(Instruction) -> T,
    ) -> KernelResult<()> {
        if let Some(n) = self.position {
            let (index, _) = rows
                .iter()
                .enumerate()
                .filter(|(_, row)| view(**row).visible(self.kind, members))
                .nth(n)
                .ok_or("计划中没有对应的域内指令")?;
            if let Some(item) = self.value {
                rows[index] = convert(item);
            } else {
                rows.remove(index);
            }
        } else {
            rows.push(convert(self.value.ok_or("追加指令为空")?));
        }
        Ok(())
    }
}

#[derive(Clone)]
pub(crate) struct Plan {
    base: Schedule,
    members: Authority,
    tick: u32,
    edits: Vec<Edit>,
    clear_orders: bool,
}

// 只存原队列的位置。多主体可同时命中同一笔，读取时按原位置去重。
pub(super) type Owners = BTreeMap<(u32, Queue, u32), Vec<usize>>;

impl Schedule {
    fn by_owner(&self, kind: Queue) -> &Owners {
        if kind == Queue::Cancels {
            return self.requests.cancels.owners.get_or_init(|| {
                let mut out = Owners::new();
                for (&t, rows) in self.requests.cancels.batches.iter() {
                    for (i, &(e, _)) in rows.iter().enumerate() {
                        out.entry((e, Queue::Cancels, t)).or_default().push(i);
                    }
                }
                out
            });
        }
        if kind.request() {
            return self.requests.listings.owners.get_or_init(|| {
                let mut out = Owners::new();
                for (&t, rows) in self.requests.listings.batches.iter() {
                    for (i, l) in rows.iter().enumerate() {
                        let k = match l.good_id {
                            0 => Queue::LoanOrders,
                            1 => Queue::LaborOrders,
                            _ => Queue::GoodsOrders,
                        };
                        out.entry((l.seller_id.max(l.buyer_id), k, t))
                            .or_default()
                            .push(i);
                    }
                }
                out
            });
        }
        self.queues.owners.get_or_init(|| {
            let mut out = Owners::new();
            let mut add = |e, k, t, i| out.entry((e, k, t)).or_default().push(i);
            for (&t, q) in self.queues.batches.iter() {
                for (kind, rows) in [
                    (Queue::Loans, &q.loans),
                    (Queue::Goods, &q.goods),
                    (Queue::Employment, &q.employment),
                ] {
                    for (i, f) in rows.iter().enumerate() {
                        if f.source.is_some() {
                            continue;
                        }
                        add(f.seller_id, kind, t, i);
                        if f.seller_id != f.buyer_id {
                            add(f.buyer_id, kind, t, i);
                        }
                    }
                }
                for (i, &(e, _, _)) in q.production.iter().enumerate() {
                    add(e, Queue::Production, t, i);
                }
                for (i, &(e, _)) in q.layoffs.iter().enumerate() {
                    add(e, Queue::Layoffs, t, i);
                }
            }
            out
        })
    }
}

impl Plan {
    /// 与决策权限共用清算后名单。全局计划没有主体域。
    pub(crate) fn subjects(&self) -> Option<std::sync::Arc<[u32]>> {
        self.members.subjects().cloned()
    }

    pub(in crate::runtime) fn new(base: &Schedule, members: Authority, tick: u32) -> Self {
        Self {
            base: base.clone(),
            members,
            tick,
            edits: vec![],
            clear_orders: false,
        }
    }

    pub(crate) fn check(&self, kind: Queue, tick: u32) -> KernelResult<()> {
        if tick < self.tick {
            return Err(invalid("执行轮次早于当前轮次"));
        }
        if self.members.subjects().is_none() && kind.request() {
            return Err(invalid("market 和 allocate 的全局计划均不能访问挂撤单请求"));
        }
        Ok(())
    }

    pub(crate) fn includes(&self, entity: u32) -> bool {
        self.members.includes(entity)
    }

    pub(crate) fn check_write(&self, kind: Queue) -> KernelResult<()> {
        self.members.check_write(kind)
    }

    pub(crate) fn clear_orders(&mut self) -> KernelResult<()> {
        if !matches!(self.members, Authority::Allocate(_)) {
            return Err(invalid("仅 allocate 可清空申报"));
        }
        self.clear_orders = true;
        Ok(())
    }

    pub(crate) fn record(&mut self, edit: Edit) -> KernelResult<()> {
        self.check_write(edit.kind)?;
        self.check(edit.kind, edit.tick)?;
        if let Some(item) = edit.value {
            if !item.writable(edit.kind, &self.members) {
                return Err(invalid("指令类别错误或主体不在决策作用域内"));
            }
        }
        if let Some(n) = edit.position.filter(|_| {
            edit.kind == Queue::Goods || matches!(edit.value, Some(Instruction::Fill(_)))
        }) {
            let rows = self.rows(edit.kind, edit.tick)?;
            let old = rows.get(n);
            if matches!(old, Some(Instruction::Fill(f)) if f.liquidation) {
                // 适配层捕获错误后即使继续返回，整批提交仍由 Schedule::apply 拒绝。
                self.edits.push(edit);
                return Err(invalid("银行清算拍卖不可修改或删除"));
            }
            if edit.value.is_some()
                && !old.is_some_and(|row| row.writable(edit.kind, &self.members))
            {
                return Err(invalid("跨域拟成交仅可整笔取消"));
            }
        }
        self.edits.push(edit);
        Ok(())
    }

    fn visible_rows(&self, kind: Queue, tick: u32) -> impl Iterator<Item = Instruction> + '_ {
        // 只查一次目标批次。索引中的每个位置都指向这个版本的同一批次。
        let (queues, listings, cancels) = match kind {
            Queue::Cancels => (None, None, self.base.requests.cancels.batches.get(&tick)),
            k if k.request() => (None, self.base.requests.listings.batches.get(&tick), None),
            _ => (self.base.queues.batches.get(&tick), None, None),
        };
        let items: Box<dyn Iterator<Item = Instruction> + '_> = if let Some(ids) =
            self.members.subjects()
        {
            let index = self.base.by_owner(kind);
            let mut positions: Vec<_> = ids
                .iter()
                .flat_map(|&e| index.get(&(e, kind, tick)).into_iter().flatten().copied())
                .collect();
            if ids.len() > 1 {
                positions.sort_unstable();
                positions.dedup();
            }
            Box::new(positions.into_iter().map(move |i| match kind {
                Queue::Loans => Instruction::Fill(queues.unwrap().loans[i]),
                Queue::Goods => Instruction::Fill(queues.unwrap().goods[i]),
                Queue::Employment => Instruction::Fill(queues.unwrap().employment[i]),
                Queue::Production => production(queues.unwrap().production[i]),
                Queue::Layoffs => layoff(queues.unwrap().layoffs[i]),
                Queue::Cancels => cancel(cancels.unwrap()[i]),
                _ => Instruction::Order(listings.unwrap()[i]),
            }))
        } else {
            match (kind, queues) {
                (Queue::Loans, Some(q)) => Box::new(q.loans.iter().copied().map(Instruction::Fill)),
                (Queue::Employment, Some(q)) => {
                    Box::new(q.employment.iter().copied().map(Instruction::Fill))
                }
                (Queue::Goods, Some(q)) => Box::new(q.goods.iter().copied().map(Instruction::Fill)),
                (Queue::Production, Some(q)) => {
                    Box::new(q.production.iter().copied().map(production))
                }
                (Queue::Layoffs, Some(q)) => Box::new(q.layoffs.iter().copied().map(layoff)),
                _ => Box::new(std::iter::empty()),
            }
        };
        items.filter(move |row| row.visible(kind, &self.members))
    }

    pub(crate) fn rows(&self, kind: Queue, tick: u32) -> KernelResult<Vec<Instruction>> {
        self.check(kind, tick)?;
        let mut rows: Vec<_> = self.visible_rows(kind, tick).collect();
        for edit in self
            .edits
            .iter()
            .filter(|e| e.tick == tick && e.kind == kind)
        {
            // 已按权限投影，可直接使用域内位置。
            match (edit.position, edit.value) {
                (None, Some(item)) => rows.push(item),
                (Some(n), Some(item)) if n < rows.len() => rows[n] = item,
                (Some(n), None) if n < rows.len() => {
                    rows.remove(n);
                }
                _ => return Err(invalid("计划中没有对应的域内指令")),
            }
        }
        Ok(rows)
    }

    pub(crate) fn ticks(&self, kind: Queue) -> KernelResult<Vec<u32>> {
        self.check(kind, self.tick)?;
        // 只累计可见数量，不物化各轮的完整指令，也不逐轮重放整个日志。
        let mut counts = std::collections::BTreeMap::<u32, usize>::new();
        let mut count = |&tick: &u32| {
            let n = self.visible_rows(kind, tick).count();
            if n > 0 {
                counts.insert(tick, n);
            }
        };
        if let Some(ids) = self.members.subjects() {
            let index = self.base.by_owner(kind);
            let mut ticks = BTreeSet::new();
            for &id in ids.iter() {
                for (&(_, _, t), _) in index.range((id, kind, self.tick)..=(id, kind, u32::MAX)) {
                    ticks.insert(t);
                }
            }
            ticks.iter().for_each(&mut count);
        } else {
            self.base.queues.batches.keys().for_each(&mut count);
        }
        for edit in self.edits.iter().filter(|e| e.kind == kind) {
            let n = counts.entry(edit.tick).or_default();
            match (edit.position, edit.value) {
                (None, Some(_)) => *n += 1,
                (Some(i), None) if i < *n => *n -= 1,
                (Some(i), Some(_)) if i < *n => (),
                _ => return Err(invalid("计划中没有对应的域内指令")),
            }
        }
        Ok(counts
            .into_iter()
            .filter_map(|(t, n)| (n > 0).then_some(t))
            .collect())
    }

    pub(crate) fn finish(self) -> (Vec<Edit>, bool) {
        (self.edits, self.clear_orders)
    }
}

// 各作用域只见自己的删除。合并时按原始位置去重，避免双方同轮清零时误删相邻项。
#[derive(Default)]
pub(in crate::runtime) struct Removals(BTreeMap<(u32, Queue), BTreeSet<usize>>);

impl TickQueues {
    fn trades(&mut self, kind: Queue) -> &mut Vec<Proposal> {
        match kind {
            Queue::Loans => &mut self.loans,
            Queue::Employment => &mut self.employment,
            Queue::Goods => &mut self.goods,
            _ => unreachable!(),
        }
    }
}

impl Removals {
    pub(in crate::runtime) fn merge(&mut self, other: Self) {
        for (key, positions) in other.0 {
            self.0.entry(key).or_default().extend(positions);
        }
    }

    pub(in crate::runtime) fn finish(self, schedule: &mut Schedule) {
        for ((tick, kind), positions) in self.0 {
            let queues = schedule.queues_mut(tick);
            let mut i = 0;
            queues.trades(kind).retain(|_| {
                let keep = !positions.contains(&i);
                i += 1;
                keep
            });
            if queues.is_empty() {
                schedule.queues.take(tick);
            }
        }
    }
}

impl Schedule {
    pub(in crate::runtime) fn apply(
        &mut self,
        edit: Edit,
        members: &Authority,
        removed: &mut Removals,
    ) -> KernelResult<()> {
        use Instruction::*;
        members.check_write(edit.kind)?;
        let t = edit.tick;
        if let Some(item) = edit.value {
            if !item.writable(edit.kind, members) {
                return Err(invalid("计划指令超出决策作用域"));
            }
        }
        match edit.kind {
            Queue::Loans | Queue::Employment | Queue::Goods => {
                let rows = self.queues_mut(t).trades(edit.kind);
                if let Some(n) = edit.position {
                    let deleted = removed.0.entry((t, edit.kind)).or_default();
                    let (index, row) = rows
                        .iter_mut()
                        .enumerate()
                        .filter(|(i, f)| {
                            !deleted.contains(i) && Fill(**f).visible(edit.kind, members)
                        })
                        .nth(n)
                        .ok_or("计划中没有对应的域内拟成交")?;
                    if row.liquidation {
                        return Err(invalid("银行清算拍卖不可修改或删除"));
                    }
                    if let Some(Fill(next)) = edit.value {
                        if !Fill(*row).writable(edit.kind, members) {
                            return Err(invalid("跨域拟成交仅可整笔取消"));
                        }
                        *row = next;
                    } else {
                        deleted.insert(index);
                    }
                } else if let Some(Fill(f)) = edit.value {
                    rows.push(f);
                } else {
                    return Err(invalid("追加指令为空"));
                }
                return Ok(());
            }
            Queue::Production => edit.apply(
                &mut self.queues_mut(t).production,
                members,
                production,
                |v| match v {
                    Production {
                        entity_id,
                        recipe,
                        batches,
                    } => (entity_id, recipe, batches),
                    _ => unreachable!(),
                },
            )?,
            Queue::Layoffs => edit.apply(
                &mut self.queues_mut(t).layoffs,
                members,
                layoff,
                |v| match v {
                    Layoff { entity_id, count } => (entity_id, count),
                    _ => unreachable!(),
                },
            )?,
            Queue::Cancels => edit.apply(
                self.requests.cancels.at_mut(t),
                members,
                cancel,
                |v| match v {
                    Cancel {
                        entity_id,
                        order_id,
                    } => (entity_id, order_id),
                    _ => unreachable!(),
                },
            )?,
            _ => edit.apply(
                self.requests.listings.at_mut(t),
                members,
                Order,
                |v| match v {
                    Order(l) => l,
                    _ => unreachable!(),
                },
            )?,
        }
        if edit.value.is_none() {
            if edit.kind == Queue::Cancels {
                if self.requests.cancels.batches[&t].is_empty() {
                    self.requests.cancels.take(t);
                }
            } else if edit.kind.request() {
                if self.requests.listings.batches[&t].is_empty() {
                    self.requests.listings.take(t);
                }
            } else if self.queues_mut(t).is_empty() {
                self.queues.take(t);
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn allocate_subject_can_read_inherited_rows_but_only_edit_requests() {
        let mut base = Schedule::default();
        base.queues_mut(8).production = vec![(6, 1, 2), (7, 3, 4)];
        let mut plan = Plan::new(&base, Authority::AllocateSubjects(vec![6].into()), 2);
        assert_eq!(plan.ticks(Queue::Production).unwrap(), [8]);
        assert_eq!(plan.rows(Queue::Production, 8).unwrap().len(), 1);
        for kind in [
            Queue::Loans,
            Queue::Goods,
            Queue::Employment,
            Queue::Production,
            Queue::Layoffs,
        ] {
            assert!(plan.check_write(kind).is_err());
        }
        for (position, value) in [
            (None, Some(production((6, 1, 3)))),
            (Some(0), Some(production((6, 1, 3)))),
            (Some(0), None),
        ] {
            assert!(plan
                .record(Edit {
                    kind: Queue::Production,
                    tick: 8,
                    position,
                    value,
                })
                .is_err());
        }
        let mut allocate_plan = Plan::new(&base, Authority::Allocate(8), 2);
        for kind in [
            Queue::LoanOrders,
            Queue::LaborOrders,
            Queue::GoodsOrders,
            Queue::Cancels,
        ] {
            plan.check_write(kind).unwrap();
            assert!(allocate_plan.check_write(kind).is_err());
            assert!(allocate_plan.ticks(kind).is_err());
        }
        assert!(plan.clear_orders().is_err());
        let (edits, clear) = plan.finish();
        assert!(edits.is_empty() && !clear);
        allocate_plan.clear_orders().unwrap();
        assert!(allocate_plan.finish().1);
    }

    #[test]
    fn macro_snapshot_includes_market_sources_and_is_read_only() {
        let mut base = Schedule::default();
        let direct = Proposal::direct(3, 4, 2, 1, 7);
        let market = Proposal {
            source: Some(crate::runtime::policy::SourceOrders {
                ask_order: 10,
                bid_order: 11,
            }),
            ..direct
        };
        base.queues_mut(2).goods = vec![direct, market];
        base.queues_mut(5).production.push((3, 8, 2));
        let mut snapshot = Plan::new(&base, Authority::ReadOnly(5), 2);
        base.take(2);
        let rows = snapshot.rows(Queue::Goods, 2).unwrap();
        assert!(
            matches!(rows.as_slice(), [Instruction::Fill(first), Instruction::Fill(next)]
            if first.source.is_none() && next.source.unwrap().ask_order == 10)
        );
        assert_eq!(snapshot.ticks(Queue::Production).unwrap(), [5]);
        assert!(snapshot.ticks(Queue::Cancels).is_err());
        assert!(snapshot
            .record(Edit {
                kind: Queue::Goods,
                tick: 2,
                position: Some(0),
                value: None,
            })
            .is_err());
        assert!(snapshot.finish().0.is_empty());
    }

    #[test]
    fn overlay_is_private_and_commit_preserves_interleaved_rows() {
        let mut base = Schedule::default();
        base.queues_mut(8).production = vec![(6, 1, 2), (7, 3, 4), (6, 1, 5)];
        base.queues_mut(u32::MAX - 1).production.push((7, 3, 8));
        let members = Authority::MarketSubjects(vec![6].into());
        let mut plan = Plan::new(&base, members.clone(), 2);
        let edit = |position, value| Edit {
            tick: 8,
            kind: Queue::Production,
            position,
            value,
        };
        plan.record(edit(Some(0), None)).unwrap();
        plan.record(edit(Some(0), Some(production((6, 1, 9)))))
            .unwrap();
        plan.record(edit(None, Some(production((6, 1, 10)))))
            .unwrap();
        assert_eq!(plan.ticks(Queue::Production).unwrap(), [8]);
        let rows = plan.rows(Queue::Production, 8).unwrap();
        assert!(matches!(
            rows.as_slice(),
            [
                Instruction::Production { batches: 9, .. },
                Instruction::Production { batches: 10, .. }
            ]
        ));
        assert!(Arc::ptr_eq(&base.queues.batches, &plan.base.queues.batches));
        let mut draft = base.clone();
        for change in plan.finish().0 {
            draft
                .apply(change, &members, &mut Removals::default())
                .unwrap();
        }
        assert_eq!(base.queues.batches[&8].production[0], (6, 1, 2));
        assert!(Arc::ptr_eq(
            &draft.queues.batches[&(u32::MAX - 1)],
            &base.queues.batches[&(u32::MAX - 1)]
        ));
        assert_eq!(
            draft.take(8).0.production,
            [(7, 3, 4), (6, 1, 9), (6, 1, 10)]
        );
    }

    #[test]
    fn shared_trade_removal_does_not_delete_an_identical_neighbor() {
        let mut schedule = Schedule::default();
        schedule.queues_mut(3).goods = vec![Proposal::direct(3, 4, 2, 1, 7); 2];
        let mut removed = Removals::default();
        for entity in [3, 4] {
            let authority = Authority::MarketSubjects(vec![entity].into());
            let mut local = Removals::default();
            let edit = |value| Edit {
                kind: Queue::Goods,
                tick: 3,
                position: Some(0),
                value,
            };
            let forged = Instruction::Fill(Proposal::direct(entity, entity, 2, 1, 9));
            assert!(schedule
                .apply(edit(Some(forged)), &authority, &mut local)
                .is_err());
            schedule.apply(edit(None), &authority, &mut local).unwrap();
            removed.merge(local);
        }
        removed.finish(&mut schedule);
        let kept = schedule.take(3).0.goods;
        assert_eq!(kept.len(), 1);
        assert_eq!(kept[0].price, 7);
    }

    #[test]
    fn edit_cannot_target_hidden_rows_or_submit_external_trade() {
        let mut base = Schedule::default();
        base.queues_mut(2).production.push((7, 3, 1));
        let members = Authority::MarketSubjects(vec![6].into());
        let mut plan = Plan::new(&base, members.clone(), 2);
        assert!(plan.rows(Queue::Production, 2).unwrap().is_empty());
        assert!(plan
            .record(Edit {
                tick: 2,
                kind: Queue::Goods,
                position: None,
                value: Some(Instruction::Fill(Proposal::direct(6, 7, 2, 1, 5)))
            })
            .is_err());
        assert!(base
            .apply(
                Edit {
                    tick: 2,
                    kind: Queue::Production,
                    position: Some(0),
                    value: None
                },
                &members,
                &mut Removals::default(),
            )
            .is_err());
        assert_eq!(base.take(2).0.production, [(7, 3, 1)]);
    }
}
