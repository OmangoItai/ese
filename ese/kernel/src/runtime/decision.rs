use super::schedule::plan::Removals;
use super::{
    invalid, Authority, Decision, DecisionScope, Instruction, KernelResult, OrderView, Plan,
    Policy, Schedule, State, SubjectFields, Submission,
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
    pub(crate) fn selected_subject(&self, entity: u32, fields: SubjectFields) -> Decision<'_> {
        Decision {
            fields,
            entity,
            labels: if fields.labels {
                self.business
                    .definition
                    .labels
                    .get(&entity)
                    .map(Vec::as_slice)
                    .unwrap_or_default()
            } else {
                &[]
            },
            rows: if fields.ledger {
                self.ledger.entries(entity).into_iter().collect()
            } else {
                Default::default()
            },
            orders: if fields.orders {
                self.book
                    .of_entity(entity)
                    .into_iter()
                    .map(|order| OrderView {
                        order,
                        pending: self.pending.get(&order.order_id),
                    })
                    .collect()
            } else {
                Vec::new()
            },
            business: self.business.selected(entity, fields),
        }
    }

    pub(crate) fn quote_order(&self, id: u64) -> Option<&crate::Order> {
        self.book.get(id)
    }

    pub(crate) fn quote_subject(&self, entity: u32) -> Decision<'_> {
        self.selected_subject(entity, SubjectFields::new(None))
    }

    pub(super) fn configured_scopes<P: Policy>(
        &self,
        policy: &P,
    ) -> Result<Arc<[DecisionScope]>, P::Error> {
        let count = self.ledger.n_entities();
        let mut scopes = policy.decision_scopes(count, &self.business.definition.labels)?;
        if scopes.is_empty() {
            return Ok(Arc::default());
        }
        validate_scopes(count, &mut scopes)?;
        scopes.sort_unstable_by_key(|s| s.members[0]);
        Ok(scopes.into())
    }

    pub(super) fn install_scopes(&mut self, scopes: Arc<[DecisionScope]>) {
        self.next_decision = vec![self.tick; scopes.len()].into();
        self.next_allocation = self.is_allocate().then_some(self.tick);
        self.scopes = scopes;
        self.index_decisions();
    }

    pub(super) fn index_decisions(&mut self) {
        self.decision_due.clear();
        for (i, &due) in self.next_decision.iter().enumerate() {
            if due >= self.tick {
                self.decision_due.entry(due).or_default().push(i);
            }
        }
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
        if submission.clear_orders && !matches!(authority, Authority::Allocate(_)) {
            return Err(invalid("仅 allocate 可清空申报"));
        }
        for edit in &mut submission.edits {
            authority.check_write(edit.kind)?;
            if edit.tick < self.tick {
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

    pub(super) fn run_allocate<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        let due = self
            .next_allocation
            .ok_or_else(|| invalid("缺少 allocate 调用轮次"))?;
        if self.tick < due {
            return Ok(());
        }
        let authority = Authority::Allocate(self.ledger.n_entities());
        let plan = Plan::new(&self.schedule, authority.clone(), self.tick);
        let submission = policy.allocate(plan)?;
        let clear_orders = submission.clear_orders;
        let mut schedule = self.schedule.clone();
        let mut removals = Removals::default();
        let next = self
            .submit(&mut schedule, &authority, submission, &mut removals)
            .map_err(|e| invalid(format!("allocate: {e}")))?;
        self.next_allocation = Some(next);
        removals.finish(&mut schedule);
        self.schedule = schedule;
        if clear_orders {
            self.book.discard_open();
            self.schedule.discard_cancels();
        }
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
        let due_batch = self.decision_due.remove(&tick).unwrap_or_default();
        let regulate = || policy.regulate(tick, bank, government);
        // 清算可能使原来 ID 最小的成员破产。只按本轮实际名单决定合并顺序。
        let mut active: Vec<_> = due_batch
            .into_iter()
            .filter_map(|i| {
                let scope = &self.scopes[i];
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
            policy.phase("P2.2");
            return regulate();
        }
        active.sort_unstable_by_key(|job| job.0);
        let (submissions, rules) = thread::scope(|s| {
            let rules = s.spawn(regulate);
            let submissions = parallel_map(active, |(_, i, slot, members)| {
                let fields = policy.decision_fields(slot);
                let subjects = if fields.count == 0 {
                    Vec::new()
                } else {
                    members
                        .iter()
                        .map(|&e| self.selected_subject(e, fields))
                        .collect()
                };
                let authority = if self.is_allocate() {
                    Authority::AllocateSubjects(members.into())
                } else {
                    Authority::MarketSubjects(members.into())
                };
                let plan = Plan::new(&self.schedule, authority.clone(), tick);
                (i, authority, policy.decide(slot, subjects, plan))
            });
            (submissions, rules.join().unwrap())
        });

        // 汇齐后按排序时的槽位合并；双边撤销仍以同一底表为准。
        let mut schedule = self.schedule.clone();
        let mut removals = Removals::default();
        for (i, authority, result) in submissions {
            let submission = result?;
            let next = self.submit(&mut schedule, &authority, submission, &mut removals)?;
            Arc::make_mut(&mut self.next_decision)[i] = next;
            self.decision_due.entry(next).or_default().push(i);
        }
        policy.phase("P2.2");
        let rules = rules?;
        removals.finish(&mut schedule);
        self.schedule = schedule;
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
