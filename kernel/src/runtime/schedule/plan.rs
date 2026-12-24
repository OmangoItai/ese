//! 每次 decide 或 allocate 共享轮初排程，私有日志只记录新增、改写和删除。
//! 位置是操作当时域内可见的相对位置，其他作用域的增删不会使它失效。
use super::Schedule;
use crate::runtime::{invalid, KernelResult, Proposal};
use crate::Listing;
use serde::Serialize;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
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
    pub(crate) fn market(self) -> bool {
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

/// 中央计划按主体 ID 范围校验，不构造全社会名单或私有视图。
#[derive(Clone)]
pub(in crate::runtime) enum Authority {
    Subjects(std::sync::Arc<[u32]>),
    Central(u32),
}

impl Authority {
    pub(in crate::runtime) fn includes(&self, entity: u32) -> bool {
        match self {
            Self::Subjects(ids) => ids.binary_search(&entity).is_ok(),
            Self::Central(count) => (1..*count).contains(&entity),
        }
    }
}

impl Instruction {
    fn visible(self, kind: Queue, members: &Authority) -> bool {
        let owns = |e| members.includes(e);
        match self {
            Self::Fill(f) => {
                !kind.market()
                    && kind.accepts(f.good_id)
                    && f.source.is_none()
                    && owns(f.seller_id)
                    && owns(f.buyer_id)
            }
            Self::Order(l) => {
                kind.market() && kind.accepts(l.good_id) && owns(l.seller_id.max(l.buyer_id))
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

pub(crate) struct Plan {
    base: Schedule,
    members: Authority,
    tick: u32,
    edits: Vec<Edit>,
}

impl Plan {
    pub(in crate::runtime) fn new(base: &Schedule, members: Authority, tick: u32) -> Self {
        Self {
            base: base.clone(),
            members,
            tick,
            edits: vec![],
        }
    }

    pub(crate) fn check(&self, kind: Queue, tick: u32) -> KernelResult<()> {
        if tick < self.tick {
            return Err(invalid("执行轮次早于当前轮次"));
        }
        if matches!(self.members, Authority::Central(_)) && kind.market() {
            return Err(invalid("中央计划不能挂撤单"));
        }
        Ok(())
    }

    pub(crate) fn includes(&self, entity: u32) -> bool {
        self.members.includes(entity)
    }

    pub(crate) fn record(&mut self, edit: Edit) -> KernelResult<()> {
        self.check(edit.kind, edit.tick)?;
        if let Some(item) = edit.value {
            if !item.visible(edit.kind, &self.members) {
                return Err(invalid("指令类别错误或主体不在决策作用域内"));
            }
        }
        self.edits.push(edit);
        Ok(())
    }

    fn visible_rows(&self, kind: Queue, tick: u32) -> impl Iterator<Item = Instruction> + '_ {
        let queues = self.base.queues.0.get(&tick);
        let requests = self.base.requests.0.get(&tick);
        let items: Box<dyn Iterator<Item = Instruction> + '_> = match (kind, queues, requests) {
            (Queue::Loans, Some(q), _) => Box::new(q.loans.iter().copied().map(Instruction::Fill)),
            (Queue::Employment, Some(q), _) => {
                Box::new(q.employment.iter().copied().map(Instruction::Fill))
            }
            (Queue::Goods, Some(q), _) => Box::new(q.goods.iter().copied().map(Instruction::Fill)),
            (Queue::Production, Some(q), _) => {
                Box::new(q.production.iter().copied().map(production))
            }
            (Queue::Layoffs, Some(q), _) => Box::new(q.layoffs.iter().copied().map(layoff)),
            (Queue::Cancels, _, Some(r)) => Box::new(r.cancels.iter().copied().map(cancel)),
            (_, _, Some(r)) if kind.market() => {
                Box::new(r.listings.iter().copied().map(Instruction::Order))
            }
            _ => Box::new(std::iter::empty()),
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
        if kind.market() {
            self.base.requests.0.keys().for_each(&mut count);
        } else {
            self.base.queues.0.keys().for_each(&mut count);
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

    pub(crate) fn finish(self) -> Vec<Edit> {
        self.edits
    }
}

impl Schedule {
    pub(in crate::runtime) fn apply(
        &mut self,
        edit: Edit,
        members: &Authority,
    ) -> KernelResult<()> {
        use Instruction::*;
        let t = edit.tick;
        if let Some(item) = edit.value {
            if !item.visible(edit.kind, members) {
                return Err(invalid("计划指令超出决策作用域"));
            }
        }
        match edit.kind {
            Queue::Loans | Queue::Employment | Queue::Goods => {
                let q = self.queues_mut(t);
                let rows = match edit.kind {
                    Queue::Loans => &mut q.loans,
                    Queue::Employment => &mut q.employment,
                    _ => &mut q.goods,
                };
                edit.apply(rows, members, Fill, |v| match v {
                    Fill(f) => f,
                    _ => unreachable!(),
                })?;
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
                &mut self.requests.at_mut(t).cancels,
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
                &mut self.requests.at_mut(t).listings,
                members,
                Order,
                |v| match v {
                    Order(l) => l,
                    _ => unreachable!(),
                },
            )?,
        }
        if edit.value.is_none() {
            if edit.kind.market() {
                let r = self.requests.at_mut(t);
                if r.cancels.is_empty() && r.listings.is_empty() {
                    self.requests.take(t);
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
    fn overlay_is_private_and_commit_preserves_interleaved_rows() {
        let mut base = Schedule::default();
        base.queues_mut(8).production = vec![(6, 1, 2), (7, 3, 4), (6, 1, 5)];
        base.queues_mut(u32::MAX - 1).production.push((7, 3, 8));
        let members = Authority::Subjects(vec![6].into());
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
        assert!(Arc::ptr_eq(&base.queues.0, &plan.base.queues.0));
        let mut draft = base.clone();
        for change in plan.finish() {
            draft.apply(change, &members).unwrap();
        }
        assert_eq!(base.queues.0[&8].production[0], (6, 1, 2));
        assert!(Arc::ptr_eq(
            &draft.queues.0[&(u32::MAX - 1)],
            &base.queues.0[&(u32::MAX - 1)]
        ));
        assert_eq!(
            draft.take(8).0.production,
            [(7, 3, 4), (6, 1, 9), (6, 1, 10)]
        );
    }

    #[test]
    fn edit_cannot_target_hidden_rows_or_submit_external_trade() {
        let mut base = Schedule::default();
        base.queues_mut(2).production.push((7, 3, 1));
        let members = Authority::Subjects(vec![6].into());
        let mut plan = Plan::new(&base, members.clone(), 2);
        assert!(plan.rows(Queue::Production, 2).unwrap().is_empty());
        assert!(plan
            .record(Edit {
                tick: 2,
                kind: Queue::Goods,
                position: None,
                value: Some(Instruction::Fill(Proposal::custom(6, 7, 2, 1, 5)))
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
                &members
            )
            .is_err());
        assert_eq!(base.take(2).0.production, [(7, 3, 1)]);
    }
}
