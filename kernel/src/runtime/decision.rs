use super::{
    invalid, Authority, Decision, DecisionResult, DecisionScope, Instruction, KernelResult, Map,
    OrderView, Plan, Policy, Schedule, State, Submission,
};
use crate::OrderStatus;
use std::sync::Arc;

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
            tick: self.tick,
            rows: self.ledger.entries(entity).into_iter().collect(),
            orders,
            business: self.business.own(entity),
        }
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
        Ok(scopes.into())
    }

    pub(super) fn install_scopes(&mut self, scopes: Arc<[DecisionScope]>) {
        self.next_decision = vec![self.tick; scopes.len()].into();
        self.next_allocation = self.tick;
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
    fn validate_instruction(&self, tick: u32, item: &mut Instruction) -> KernelResult<()> {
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
        for edit in submission.edits {
            schedule.apply(edit, authority)?;
        }
        Ok(next)
    }

    pub(super) fn central_plan<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        if self.tick < self.next_allocation {
            return Ok(());
        }
        let authority = Authority::Central(self.ledger.n_entities());
        let plan = Plan::new(&self.schedule, authority.clone(), self.tick);
        let submission = policy.allocate(plan)?;
        let mut schedule = self.schedule.clone();
        self.next_allocation = self
            .submit(&mut schedule, &authority, submission)
            .map_err(|e| invalid(format!("allocate: {e}")))?;
        self.schedule = schedule;
        Ok(())
    }

    pub(super) fn decide<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        if self.scopes.is_empty() {
            return Ok(());
        }
        // 清算可能使原来 ID 最小的成员破产。只按本轮实际名单决定合并顺序。
        let mut active: Vec<_> = self
            .scopes
            .iter()
            .enumerate()
            .filter(|(i, _)| self.next_decision[*i] <= self.tick)
            .filter_map(|(i, scope)| {
                let first = scope
                    .members
                    .iter()
                    .copied()
                    .find(|&e| self.active_subject(e))?;
                Some((first, i, scope))
            })
            .collect();
        if active.is_empty() {
            return Ok(());
        }
        active.sort_unstable_by_key(|&(first, _, _)| first);
        let mut due = self.next_decision.clone();
        let mut schedule = self.schedule.clone();
        let mut views = self.order_views();
        for (_, i, scope) in active {
            let members: Vec<_> = scope
                .members
                .iter()
                .copied()
                .filter(|&e| self.active_subject(e))
                .collect();
            let subjects = members
                .iter()
                .map(|&e| self.subject(e, views.remove(&e).unwrap_or_default()))
                .collect();
            // 所有域都只读清算后的已提交排程。通过校验的增量合并到局部副本。
            let authority = Authority::Subjects(members.into());
            let plan = Plan::new(&self.schedule, authority.clone(), self.tick);
            let declarations = match policy.decide(scope.slot, subjects, plan)? {
                DecisionResult::Plan(submission) => {
                    let next = self.submit(&mut schedule, &authority, submission)?;
                    Arc::make_mut(&mut due)[i] = next;
                    continue;
                }
                DecisionResult::Declarations(rows) => rows,
            };
            // 旧式单轮声明也先检查业务资格，以免在准入之后才发现非法计划。
            for (e, ds) in declarations {
                if !authority.includes(e) {
                    return Err(invalid(format!("主体 {e} 不在本次决策作用域内")).into());
                }
                if ds.listings.iter().any(|l| l.seller_id.max(l.buyer_id) != e) {
                    return Err(invalid("只能为自己挂单").into());
                }
                for &l in &ds.listings {
                    self.validate_instruction(self.tick, &mut Instruction::Order(l))?;
                }
                for &order_id in &ds.cancels {
                    self.validate_instruction(
                        self.tick,
                        &mut Instruction::Cancel {
                            entity_id: e,
                            order_id,
                        },
                    )?;
                }
                if ds.layoffs != 0 {
                    self.validate_instruction(
                        self.tick,
                        &mut Instruction::Layoff {
                            entity_id: e,
                            count: ds.layoffs,
                        },
                    )?;
                }
                for &(recipe, batches) in &ds.production {
                    self.validate_instruction(
                        self.tick,
                        &mut Instruction::Production {
                            entity_id: e,
                            recipe,
                            batches,
                        },
                    )?;
                }
                schedule.append(self.tick, e, ds);
            }
        }
        self.schedule = schedule;
        self.next_decision = due;
        Ok(())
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
