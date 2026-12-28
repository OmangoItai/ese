use super::checks::totals;
use super::{invalid, Business, KernelResult, Map, Policy, State};
use crate::{ClearingTable, OrderBook, World, WORLD_VERSION};
impl State {
    #[cfg(test)]
    pub(crate) fn new<P: Policy>(
        world: &World,
        seed: u64,
        version: String,
        policy: &P,
    ) -> Result<Self, P::Error> {
        Self::new_with_information(world, seed, version, policy, (1, "0", "0"))
    }

    pub(crate) fn new_with_information<P: Policy>(
        world: &World,
        seed: u64,
        version: String,
        policy: &P,
        information: (u32, &str, &str),
    ) -> Result<Self, P::Error> {
        let def = world.definition()?;
        let mut state = State {
            version: WORLD_VERSION,
            tick: 1,
            ledger: world.ledger.clone(),
            book: OrderBook::new(world.catalogue.clone()),
            clearing: ClearingTable::new(),
            schedule: Default::default(),
            scopes: Default::default(),
            next_decision: Default::default(),
            decision_due: Default::default(),
            window: Default::default(),
            output: None,
            next_allocation: None,
            business: Business::new(def.clone()),
            pending: Map::new(),
            tax: def.tax_ratio,
            gov: Map::new(),
            seed,
            seq: 0,
            market: super::information::Market::initial(&def.initial_mi).into(),
            mi_period: 1,
            mi_noise: 0,
            gi_noise: 0,
            gi: Default::default(),
            basis: Default::default(),
            history: Default::default(),
            working: Default::default(),
            mi: def.initial_mi.clone(),
            strategy_version: version,
            custom: false,
            pending_switch: None,
            initial_hold: world.ledger.slots().map(|(e, g, b)| (e, g, b[0])).collect(),
            initial: totals(&world.ledger),
            moves: vec![],
        };

        state.configure_information(information.0, information.1, information.2)?;
        state.initialize_global()?;
        state.validate(false)?;
        state.custom = policy.custom()?;
        state.install_scopes(state.configured_scopes(policy, state.custom)?);
        Ok(state)
    }
    fn validate(&self, control: bool) -> KernelResult<()> {
        if self.tick == 0
            // 首轮 P0 可直接改写已发布的行情，价格和商品仍须通过下方检查。
            || (!control && self.tick == 1 && self.mi != self.business.definition.initial_mi)
            || self
                .mi
                .iter()
                .any(|(&g, &p)| !self.book.catalogue().is_registered(g) || p < 0)
        {
            return Err(invalid("轮次或行情无效"));
        }
        if self.tax.1 <= 0 || self.tax.0 < 0 || self.tax.0 > self.tax.1 {
            return Err(invalid("税率无效"));
        }
        self.validate_market(control)?;
        self.validate_global()?;
        self.ledger.validate_layout()?;
        self.book.validate_snapshot(self.tick)?;
        self.business
            .definition
            .validate(self.ledger.n_entities(), self.book.catalogue())?;
        let mut initial = Map::<u32, i128>::new();
        let mut last = None;
        for &(e, g, q) in &self.initial_hold {
            if e == 0
                || e >= self.ledger.n_entities()
                || q <= 0
                || (g != 0 && !self.book.catalogue().is_registered(g))
                || last.is_some_and(|prev| prev >= (e, g))
            {
                return Err(invalid("初始持有量无效"));
            }
            *initial.entry(g).or_default() += q as i128;
            last = Some((e, g));
        }
        for (&h, &(_, money)) in &self.business.definition.households {
            let cash = self
                .initial_hold
                .binary_search_by_key(&(h, 0), |&(e, g, _)| (e, g))
                .map(|i| self.initial_hold[i].2)
                .unwrap_or(0);
            if cash != money {
                return Err(invalid("家庭初始存款与初始持有量不符"));
            }
        }
        if initial != self.initial {
            return Err(invalid("初始持有量与初始总量不符"));
        }
        self.verify()
    }
    // 手动干预重建业务索引并核对人数。存档的完整一致性校验仍由 restore 执行。
    pub(crate) fn edited<P: Policy>(data: &str, policy: &P) -> Result<Self, P::Error> {
        let mut state: Self = serde_json::from_str(data).map_err(invalid)?;
        state.business.rebuild_indexes(state.tick);
        if state.business.definition.pay_period == 0 {
            return Err(invalid("发薪周期必须为正").into());
        }
        state.validate_business()?;
        state.mark_edited_records();
        let scopes = state.configured_scopes(policy, state.custom)?;
        if state.custom != policy.custom()?
            || state
                .scopes
                .iter()
                .map(|s| &s.members)
                .ne(scopes.iter().map(|s| &s.members))
            || state.next_decision.len() != scopes.len()
        {
            return Err(invalid("编辑后的作用域与当前策略无法绑定").into());
        }
        state.scopes = scopes;
        state.index_decisions();
        state.restore_window()?;
        Ok(state)
    }

    pub(crate) fn snapshot(&self) -> KernelResult<String> {
        serde_json::to_string(self).map_err(invalid)
    }
    pub(crate) fn restore<P: Policy>(
        data: &str,
        version: &str,
        policy: &P,
    ) -> Result<Self, P::Error> {
        Self::restore_snapshot(data, version, policy, false)
    }

    pub(crate) fn restore_control<P: Policy>(
        data: &str,
        version: &str,
        policy: &P,
    ) -> Result<Self, P::Error> {
        Self::restore_snapshot(data, version, policy, true)
    }

    fn restore_snapshot<P: Policy>(
        data: &str,
        version: &str,
        policy: &P,
        control: bool,
    ) -> Result<Self, P::Error> {
        let mut state: State = serde_json::from_str(data).map_err(invalid)?;
        if state.version != WORLD_VERSION {
            return Err(invalid("存档世界版本不一致").into());
        }
        state.business.rebuild_indexes(state.tick);
        state.validate(control)?;
        if control {
            state.mark_edited_records();
        }
        state.schedule.validate_snapshot(&state)?;
        if state.custom != policy.custom()?
            || (state.custom && !state.book.open_orders().is_empty())
        {
            return Err(invalid("存档与策略分配模式不一致").into());
        }
        if state.next_allocation.is_some() != state.custom
            || state.next_allocation.is_some_and(|due| due < state.tick)
        {
            return Err(invalid("存档中央计划调用轮次无效").into());
        }

        // 先校验存档原域。即使换掉了某个函数，也不能忽略它曾负责的损坏记录。
        let calendar = state.saved_calendar()?;
        let scopes = state.configured_scopes(policy, state.custom)?;
        // 仅按完整成员名单续接。已提交指令沿用原来源，不随函数或作用域重挂。
        state.next_decision = scopes
            .iter()
            .map(|scope| {
                calendar
                    .get(scope.members.as_slice())
                    .copied()
                    .unwrap_or(state.tick)
            })
            .collect();
        state.scopes = scopes;
        state.index_decisions();
        state.restore_window()?;
        state.strategy_version = version.to_owned();
        Ok(state)
    }

    fn saved_calendar(&self) -> KernelResult<Map<&[u32], u32>> {
        if self.scopes.len() != self.next_decision.len() || (self.custom && !self.scopes.is_empty())
        {
            return Err(invalid("存档作用域与调用轮次不符"));
        }
        let mut calendar = Map::new();
        if self.scopes.is_empty() {
            return Ok(calendar);
        }
        let count = self.ledger.n_entities();
        let mut assigned = vec![false; count as usize];
        for (scope, &due) in self.scopes.iter().zip(self.next_decision.iter()) {
            let members = scope.members.as_slice();
            if members.is_empty() || members.windows(2).any(|pair| pair[0] >= pair[1]) {
                return Err(invalid("存档作用域为空或成员未严格递增"));
            }
            let mut active = false;
            for &e in members {
                if !(1..count).contains(&e) || assigned[e as usize] {
                    return Err(invalid("存档作用域主体无效或重复"));
                }
                assigned[e as usize] = true;
                active |= !self.business.bankrupt.contains(&e);
            }
            // 全员破产的旧域已停调，其最后一次到期轮次可能早于当前轮次。
            if due == 0 || (due < self.tick && active) {
                return Err(invalid("存档决策调用轮次无效"));
            }
            calendar.insert(members, due);
        }
        Ok(calendar)
    }

    pub(crate) fn mount<P: Policy>(
        &mut self,
        previous: &P,
        policy: &P,
        version: String,
        switch: bool,
        clear: Option<bool>,
    ) -> Result<(), P::Error> {
        let custom = policy.custom()?;
        if !switch && self.custom != custom {
            return Err(invalid("热替换不能切换模式").into());
        }
        let scopes = self.configured_scopes(policy, custom)?;
        let choice = || clear.ok_or_else(|| invalid("切换或替换决策须指定清空或继承排程"));
        if custom != self.custom {
            let clear = choice()?;
            if clear {
                self.schedule = Default::default();
            }
            if custom {
                self.book.discard_open();
                self.schedule.discard_requests();
            }
            self.custom = custom;
            self.install_scopes(scopes);
            self.check_tick()?;
        } else if custom {
            if !policy.same_decision(previous, None, None)? {
                if choice()? {
                    self.schedule = Default::default();
                }
                self.next_allocation = Some(self.tick);
            }
        } else {
            // 挂载项可以重排。按最终成员名单及实际函数识别未改变的域。
            let old: Map<_, _> = self
                .scopes
                .iter()
                .enumerate()
                .map(|(i, s)| (s.members.as_slice(), i))
                .collect();
            let mut affected: std::collections::BTreeSet<_> = self
                .scopes
                .iter()
                .flat_map(|s| s.members.iter().copied())
                .collect();
            let mut due = Vec::with_capacity(scopes.len());
            for scope in scopes.iter() {
                if let Some(&i) = old.get(scope.members.as_slice()) {
                    if policy.same_decision(
                        previous,
                        Some(scope.slot),
                        Some(self.scopes[i].slot),
                    )? {
                        for e in &scope.members {
                            affected.remove(e);
                        }
                        due.push(self.next_decision[i]);
                        continue;
                    }
                }
                affected.extend(scope.members.iter().copied());
                due.push(self.tick);
            }
            if !affected.is_empty() && choice()? {
                self.schedule.discard_entities(|e| affected.contains(&e));
            }
            self.next_decision = due.into();
            self.scopes = scopes;
            self.index_decisions();
        }
        self.strategy_version = version;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::tests::Bank;

    #[test]
    fn pending_switch_round_trip_and_consumption() {
        let mut world = World::new(5);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        let bank = Bank::default();
        let mut state = State::new(&world, 1, "1".into(), &bank).unwrap();
        let original = state.snapshot().unwrap();
        assert!(!original.contains("pending_switch"));
        for request in [(false, true), (true, false)] {
            state.set_pending_switch(Some(request));
            let saved = state.snapshot().unwrap();
            let mut restored = State::restore(&saved, "1", &bank).unwrap();
            assert_eq!(restored.pending_switch(), Some(request));
            assert!(!restored.is_central());
            assert_eq!(restored.snapshot().unwrap(), saved);
            restored.set_pending_switch(None);
            assert_eq!(restored.snapshot().unwrap(), original);
            let mut corrupt: serde_json::Value = serde_json::from_str(&saved).unwrap();
            corrupt["pending_switch"] = serde_json::json!([true, 0]);
            assert!(State::restore(&corrupt.to_string(), "1", &bank).is_err());
        }
    }
}

#[cfg(test)]
mod restore_tests {
    use super::*;
    use crate::runtime::tests::Bank;
    use serde_json::json;

    fn initial() -> State {
        let mut world = World::new(6);
        world.catalogue_mut().register_good(2, &[], 0).unwrap();
        world
            .configure(crate::tests::trading_definition(&world))
            .unwrap();
        world.seed_holding(3, 2, 8).unwrap();
        State::new(&world, 1, "old".into(), &Bank::default()).unwrap()
    }

    #[test]
    fn changed_strategy_may_drop_domains_but_cannot_hide_corrupt_schedules() {
        let bank = Bank::default();
        let mut state = serde_json::to_value(initial()).unwrap();
        state["scopes"] = json!([[3, 4], [5]]);
        state["next_decision"] = json!([31, 17]);
        let rebuilt = State::restore(&state.to_string(), "new", &bank).unwrap();
        assert_eq!(rebuilt.strategy_version, "new");
        assert!(rebuilt.scopes.is_empty() && rebuilt.next_decision.is_empty());
        let old: State = serde_json::from_value(state.clone()).unwrap();
        let calendar = old.saved_calendar().unwrap();
        assert_eq!(calendar.get(&[3, 4][..]), Some(&31));
        assert_eq!(calendar.get(&[5][..]), Some(&17));
        assert!(!calendar.contains_key(&[3][..]));
        for bad in [
            json!([[3, 4]]),
            json!([[], [5]]),
            json!([[3, 4], [4]]),
            json!([[4, 3], [5]]),
            json!([[0], [5]]),
            json!([[3], [6]]),
        ] {
            let mut broken = state.clone();
            broken["scopes"] = bad;
            assert!(State::restore(&broken.to_string(), "new", &bank).is_err());
        }
        state["next_decision"][1] = json!(0);
        assert!(State::restore(&state.to_string(), "new", &bank).is_err());
    }

    #[test]
    fn first_control_allows_edited_publication_but_checks_ledger_and_tax() {
        let bank = Bank::default();
        let mut state = initial();
        state.gov.insert("quota".into(), 9);
        state.mi.insert(2, 7);
        let data = state.snapshot().unwrap();
        assert!(State::restore(&data, "new", &bank).is_err());
        let resumed = State::restore_control(&data, "new", &bank).unwrap();
        assert_eq!((resumed.gov["quota"], resumed.mi[&2]), (9, 7));
        let mut broken: serde_json::Value = serde_json::from_str(&data).unwrap();
        broken["ledger"]["rows"][3][0]["bal"][0] = json!(7);
        assert!(State::restore_control(&broken.to_string(), "new", &bank).is_err());
        state.tax = (1, 0);
        assert!(State::restore_control(&state.snapshot().unwrap(), "new", &bank).is_err());
    }
}
