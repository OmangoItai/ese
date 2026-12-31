use super::{invalid, KernelResult, Map, State};
use crate::{Ledger, OrderStatus, GONE, HOLD, IN_TRANSIT};
pub(super) fn totals(ledger: &Ledger) -> Map<u32, i128> {
    let mut sums = Map::new();
    for (_, good, balances) in ledger.slots() {
        *sums.entry(good).or_default() += balances.iter().map(|&x| x as i128).sum::<i128>();
    }
    sums.retain(|_, v| *v != 0);
    sums
}
impl State {
    pub(super) fn check_tick(&self) -> KernelResult<()> {
        #[cfg(debug_assertions)]
        {
            self.check_transit()?;
            self.check_totals()?;
        }
        Ok(())
    }

    // 启动、恢复和显式核账不受自动断言开关影响。
    pub(crate) fn verify(&self) -> KernelResult<()> {
        self.check_transit()?;
        self.check_totals()?;
        for (e, good, balances) in self.ledger.slots() {
            if balances.iter().any(|&x| x < 0)
                || (good != 0 && !self.book.catalogue().is_registered(good))
                || (e == 0 && balances[HOLD as usize] != 0)
                || (e != 0 && (balances[IN_TRANSIT as usize] != 0 || balances[GONE as usize] != 0))
            {
                return Err(invalid(format!("A4 非法账格 entity={e} good_id={good}")));
            }
        }
        self.validate_business()
    }

    fn check_totals(&self) -> KernelResult<()> {
        let actual = totals(&self.ledger);
        let mut expected = self.initial.clone();
        for (&g, &v) in &self.business.inputs {
            let total = expected.entry(g).or_default();
            *total = total.checked_sub(v).ok_or("A2 累计溢出")?;
        }
        for (&g, &v) in &self.business.outputs {
            let total = expected.entry(g).or_default();
            *total = total.checked_add(v).ok_or("A2 累计溢出")?;
        }
        expected.retain(|_, v| *v != 0);
        if actual != expected {
            return Err(invalid(format!("A2 总量不符 {actual:?} != {expected:?}")));
        }
        Ok(())
    }

    fn check_transit(&self) -> KernelResult<()> {
        let mut expected = Map::<u32, i128>::new();
        if self.pending.len() != self.clearing.len()
            || self.pending.len() + self.book.expiry_len() != self.book.len()
        {
            return Err(invalid("A3 订单与清算数量不符"));
        }
        for (t, id) in self.clearing.iter() {
            let o = self
                .book
                .get(id)
                .ok_or_else(|| invalid(format!("A3 缺少订单 {id}")))?;
            let p = self
                .pending
                .get(&id)
                .ok_or_else(|| invalid(format!("A3 缺少在途记录 {id}")))?;
            if o.deleted_at != t
                || !(1..self.ledger.n_entities()).contains(&o.seller_id)
                || !(1..self.ledger.n_entities()).contains(&o.buyer_id)
                || o.good_id < 2
                || o.price_min != o.price_max
                || o.qty <= 0
                || o.created_at
                    .checked_add(self.book.catalogue().delivery_duration(o.good_id)?)
                    != Some(t)
                || o.status != OrderStatus::Filled
                || p.goods != o.qty
                || p.net as i128 + p.tax as i128 != self.gross(o.qty, o.price_min)? as i128
                || p.goods < 0
                || p.net < 0
                || p.tax < 0
            {
                return Err(invalid(format!("A3 订单 {id} 税后金额或商品不符")));
            }
            *expected.entry(o.good_id).or_default() += p.goods as i128;
            *expected.entry(0).or_default() += p.net as i128;
        }
        for (g, b) in self.ledger.entries(0) {
            *expected.entry(g).or_default() -= b[IN_TRANSIT as usize] as i128;
        }
        for (g, diff) in expected {
            if diff != 0 {
                return Err(invalid(format!("A3 good_id={g} 在途差额 {diff}")));
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{ClearingTable, GoodsCatalogue, OrderBook, WORLD_VERSION};

    #[test]
    fn current_ticket_and_production_are_checked_before_publication() {
        use crate::runtime::{tests::Bank, Proposal};
        let mut world = crate::World::new(5);
        world.catalogue_mut().register_good(2, &[], 2).unwrap();
        let mut def = crate::tests::trading_definition(&world);
        def.tax_ratio = (1, 10);
        world.configure(def).unwrap();
        world.seed_money(4, 20).unwrap();
        world.seed_holding(3, 2, 2).unwrap();
        let bank = Bank::default();
        let mut state = State::new(&world, 42, "1".into(), &bank).unwrap();
        state
            .schedule
            .queues_mut(1)
            .goods
            .push(Proposal::direct(3, 4, 2, 2, 10));
        let (mut committed, report) = state.advance(&bank).unwrap();
        assert_eq!(report.accepted.len(), 1);
        assert_eq!(committed.pending[&0].net, 18);
        assert_eq!(committed.hold(2, 0), 2);
        committed.business.inputs.insert(2, 1);
        committed.pending.get_mut(&0).unwrap().net += 1;
        for expected in ["A3", "A2"] {
            let err = committed.verify().unwrap_err();
            assert!(err.starts_with(expected), "{err}");
            if cfg!(debug_assertions) {
                assert!(committed.check_tick().unwrap_err().starts_with(expected));
            } else {
                committed.check_tick().unwrap();
            }
            let snapshot = committed.snapshot().unwrap();
            assert!(State::restore(&snapshot, "1", &bank).is_err());
            committed.pending.get_mut(&0).unwrap().net = 18;
        }
        committed.business.inputs.clear();
        committed.verify().unwrap();
    }

    #[test]
    fn automatic_checks_follow_profile_and_explicit_checks_always_run() {
        let mut state = State {
            version: WORLD_VERSION,
            tick: 0,
            ledger: Ledger::new(3, 0),
            book: OrderBook::new(GoodsCatalogue::new()),
            clearing: ClearingTable::new(),
            schedule: Default::default(),
            scopes: Default::default(),
            next_decision: Default::default(),
            decision_due: Default::default(),
            window: Default::default(),
            output: None,
            next_allocation: None,
            business: super::super::Business::new(crate::tests::definition()),
            pending: Map::new(),
            tax: (0, 1),
            gov: Map::new(),
            seed: 0,
            seq: 0,
            mi: Map::new(),
            market: Default::default(),
            mi_period: 1,
            mi_noise: 0,
            gi_noise: 0,
            gi: Default::default(),
            basis: Default::default(),
            history: Default::default(),
            working: Default::default(),
            strategy_version: String::new(),
            mode: super::super::Mode::Market,
            pending_switch: None,
            initial_hold: vec![],
            initial: Map::from([(0, 1)]),
            moves: vec![],
        };
        // 先制造总量差异，再叠加无法追溯的清算记录。
        for expected in ["A2", "A3"] {
            if expected == "A3" {
                state.clearing.insert(1, 0);
            }
            assert!(state.verify().unwrap_err().starts_with(expected));
            if cfg!(debug_assertions) {
                assert!(state.check_tick().unwrap_err().starts_with(expected));
            } else {
                state.check_tick().unwrap();
            }
        }
    }
}
