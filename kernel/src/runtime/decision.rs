use super::schedule::plan::Removals;
use super::{
    invalid, Authority, Decision, DecisionScope, Instruction, KernelResult, Map, OrderView, Plan,
    Policy, Schedule, State, Submission,
};
use crate::OrderStatus;
use std::sync::{Arc, Mutex};
use std::thread;

// 并发数随可用执行单元限制。锁只用于领取下一个任务，回调各写独占的结果槽。
fn parallel_map<T: Send, R: Send>(jobs: Vec<T>, run: impl Fn(T) -> R + Sync) -> Vec<R> {
    if jobs.len() <= 1 {
        return jobs.into_iter().map(run).collect();
    }
    let workers = thread::available_parallelism()
        .map_or(2, usize::from)
        .max(2)
        .min(jobs.len());
    let mut results: Vec<_> = (0..jobs.len()).map(|_| None).collect();
    let pending = Mutex::new(jobs.into_iter().zip(&mut results));
    let work = || loop {
        let Some((job, slot)) = pending.lock().unwrap().next() else {
            break;
        };
        *slot = Some(run(job));
    };
    thread::scope(|s| {
        for _ in 1..workers {
            s.spawn(work);
        }
        work();
    });
    results.into_iter().map(Option::unwrap).collect()
}

fn validate_scopes(count: u32, scopes: &mut [DecisionScope]) -> Result<(), String> {
    let mut assigned = vec![false; count as usize];
    for scope in scopes {
        if scope.members.is_empty() {
            return Err(invalid("决策作用域为空"));
        }
        scope.members.sort_unstable();
        for &e in &scope.members {
            if !(1..count).contains(&e) || assigned[e as usize] {
                return Err(invalid(format!("决策作用域主体 {e} 无效或重复")));
            }
            assigned[e as usize] = true;
        }
    }
    Ok(())
}

fn next_call(tick: u32, interval: u32) -> KernelResult<u32> {
    if interval == 0 {
        return Err(invalid("next_tick 必须是正整数"));
    }
    tick.checked_add(interval)
        .ok_or_else(|| invalid("next_tick 导致下次调用轮次溢出"))
}

impl State {
    pub(super) fn order_views(&self) -> Map<u32, Vec<OrderView<'_>>> {
        let mut views: Map<u32, Vec<OrderView>> = Map::new();
        for o in self.book.all() {
            for (i, e) in [o.seller_id, o.buyer_id].into_iter().enumerate() {
                if i == 1 && o.seller_id == e {
                    continue;
                }
                if e != 0 {
                    views.entry(e).or_default().push(OrderView {
                        order: o,
                        pending: self.pending.get(&o.order_id),
                    });
                }
            }
        }
        views
    }

    pub(super) fn subject<'a>(&'a self, entity: u32, orders: Vec<OrderView<'a>>) -> Decision<'a> {
        Decision {
            entity,
            labels: self
                .business
                .definition
                .labels
                .get(&entity)
                .map(Vec::as_slice)
                .unwrap_or_default(),
            rows: self.ledger.entries(entity).into_iter().collect(),
            orders,
            business: self.business.own(entity),
        }
    }

    pub(crate) fn quote_order(&self, id: u64) -> Option<&crate::Order> {
        self.book.get(id)
    }

    pub(crate) fn quote_subject(&self, entity: u32) -> Decision<'_> {
        let orders = self
            .book
            .of_entity(entity)
            .into_iter()
            .map(|order| OrderView {
                order,
                pending: self.pending.get(&order.order_id),
            })
            .collect();
        self.subject(entity, orders)
    }

    pub(super) fn configured_scopes<P: Policy>(
        &self,
        policy: &P,
        custom: bool,
    ) -> Result<Arc<[DecisionScope]>, P::Error> {
        if custom {
            return Ok(Arc::default());
        }
        let count = self.ledger.n_entities();
        let mut scopes = policy.decision_scopes(count, &self.business.definition.labels)?;
        validate_scopes(count, &mut scopes)?;
        scopes.sort_unstable_by_key(|s| s.members[0]);
        Ok(scopes.into())
    }

    pub(super) fn install_scopes(&mut self, scopes: Arc<[DecisionScope]>) {
        self.next_decision = vec![self.tick; scopes.len()].into();
        self.next_allocation = self.custom.then_some(self.tick);
        self.scopes = scopes;
    }

    fn active_subject(&self, e: u32) -> bool {
        !self.business.bankrupt.contains(&e)
    }

    pub(super) fn owns_listing(&self, entity: u32, id: u64) -> bool {
        self.book
            .get(id)
            .is_some_and(|o| o.status == OrderStatus::Open && o.seller_id.max(o.buyer_id) == entity)
    }

    // 这里只核对静态资格及按执行轮次计算的期限，不读取库存、余额或可用人数。
    pub(super) fn validate_instruction(
        &self,
        tick: u32,
        item: &mut Instruction,
    ) -> KernelResult<()> {
        let def = &self.business.definition;
        match item {
            Instruction::Fill(fill) => self.validate_direct(fill, tick)?,
            Instruction::Production {
                entity_id,
                recipe,
                batches,
            } => {
                if !self.active_subject(*entity_id) {
                    return Err(invalid("破产企业不能提交生产计划"));
                }
                let (_, _, _, duration) = self
                    .business
                    .planned_recipe(*entity_id, *recipe, *batches)?;
                tick.checked_add(*duration).ok_or("完工时间溢出")?;
            }
            Instruction::Layoff { entity_id, count } => {
                if *count < 0
                    || !self.active_subject(*entity_id)
                    || !def.enterprises.contains_key(entity_id)
                {
                    return Err(invalid("裁员计划无效"));
                }
            }
            Instruction::Order(l) => {
                self.business.validate_listing(def.bank_id, l)?;
                self.book.listing_duration(l, tick)?;
            }
            Instruction::Cancel {
                entity_id,
                order_id,
            } => {
                if !self.owns_listing(*entity_id, *order_id) {
                    return Err(invalid("只能撤自己的挂单"));
                }
            }
        }
        Ok(())
    }

    fn submit(
        &self,
        schedule: &mut Schedule,
        authority: &Authority,
        mut submission: Submission,
        removals: &mut Removals,
    ) -> KernelResult<u32> {
        let next = next_call(self.tick, submission.interval)?;
        for edit in &mut submission.edits {
            if edit.tick < self.tick || (self.custom && edit.kind.market()) {
                return Err(invalid("计划执行轮次或队列无效"));
            }
            if let Some(item) = &mut edit.value {
                self.validate_instruction(edit.tick, item)?;
            }
        }
        let mut local = Removals::default();
        for edit in submission.edits {
            schedule.apply(edit, authority, &mut local)?;
        }
        removals.merge(local);
        Ok(next)
    }

    pub(super) fn central_plan<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        let due = self
            .next_allocation
            .ok_or_else(|| invalid("缺少中央计划调用轮次"))?;
        if self.tick < due {
            return Ok(());
        }
        let authority = Authority::Central(self.ledger.n_entities());
        let plan = Plan::new(&self.schedule, authority.clone(), self.tick);
        let submission = policy.allocate(plan)?;
        let mut schedule = self.schedule.clone();
        let mut removals = Removals::default();
        let next = self
            .submit(&mut schedule, &authority, submission, &mut removals)
            .map_err(|e| invalid(format!("allocate: {e}")))?;
        self.next_allocation = Some(next);
        removals.finish(&mut schedule);
        self.schedule = schedule;
        Ok(())
    }

    pub(super) fn decisions<P: Policy>(
        &mut self,
        policy: &P,
    ) -> Result<super::Declarations, P::Error> {
        let (tick, bank, government) = (
            self.tick,
            self.business.definition.bank_id,
            self.business.definition.government_id,
        );
        let regulate = || policy.regulate(tick, bank, government);
        if self.custom || self.scopes.is_empty() {
            return regulate();
        }
        // 清算可能使原来 ID 最小的成员破产。只按本轮实际名单决定合并顺序。
        let mut active: Vec<_> = self
            .scopes
            .iter()
            .enumerate()
            .filter(|(i, _)| self.next_decision[*i] <= self.tick)
            .filter_map(|(i, scope)| {
                let members: Vec<_> = scope
                    .members
                    .iter()
                    .copied()
                    .filter(|&e| self.active_subject(e))
                    .collect();
                Some((*members.first()?, i, scope.slot, members))
            })
            .collect();
        if active.is_empty() {
            return regulate();
        }
        active.sort_unstable_by_key(|job| job.0);
        let (submissions, rules) = thread::scope(|s| {
            let rules = s.spawn(regulate);
            let mut views = self.order_views();
            let jobs = active
                .into_iter()
                .map(|(_, i, slot, members)| {
                    let orders: Vec<_> = members
                        .iter()
                        .map(|e| views.remove(e).unwrap_or_default())
                        .collect();
                    (i, slot, members, orders)
                })
                .collect();
            let submissions = parallel_map(jobs, |(i, slot, members, orders)| {
                let subjects = members
                    .iter()
                    .zip(orders)
                    .map(|(&e, rows)| self.subject(e, rows))
                    .collect();
                let authority = Authority::Subjects(members.into());
                let plan = Plan::new(&self.schedule, authority.clone(), tick);
                (i, authority, policy.decide(slot, subjects, plan))
            });
            (submissions, rules.join().unwrap())
        });

        // 汇齐后按排序时的槽位合并；双边撤销仍以同一底表为准。
        let mut due = self.next_decision.clone();
        let mut schedule = self.schedule.clone();
        let mut removals = Removals::default();
        for (i, authority, result) in submissions {
            let submission = result?;
            let next = self.submit(&mut schedule, &authority, submission, &mut removals)?;
            Arc::make_mut(&mut due)[i] = next;
        }
        let rules = rules?;
        removals.finish(&mut schedule);
        self.schedule = schedule;
        self.next_decision = due;
        Ok(rules)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn next_call_checks_positive_interval_and_absolute_tick() {
        assert_eq!(next_call(1, 30), Ok(31));
        assert_eq!(next_call(31, 30), Ok(61));
        assert_eq!(next_call(1, u32::MAX - 1), Ok(u32::MAX));
        assert!(next_call(1, 0).is_err());
        assert!(next_call(2, u32::MAX - 1).is_err());
    }

    #[test]
    fn validate_members_before_reading_private_state() {
        let scope = |members| DecisionScope { slot: 0, members };
        let mut valid = [scope(vec![3, 1]), scope(vec![2])];
        validate_scopes(4, &mut valid).unwrap();
        assert_eq!(valid[0].members, [1, 3]);
        for invalid in [vec![], vec![0], vec![4], vec![1, 1], vec![2, 3]] {
            assert!(validate_scopes(4, &mut [scope(invalid), scope(vec![2])]).is_err());
        }
    }
}
