use super::checks::totals;
use super::{invalid, Business, KernelResult, LogMove, Map, Policy, State};
use crate::{ClearingTable, OrderBook, World, WORLD_VERSION};
impl State {
    pub(crate) fn new<P: Policy>(
        world: &World,
        seed: u64,
        version: String,
        policy: &P,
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
            next_allocation: 1,
            business: Business::new(def.clone()),
            pending: Map::new(),
            tax: def.tax_ratio,
            gov: Map::new(),
            seed,
            seq: 0,
            // TODO(design §3.2): gi 的发布、加噪及存档规则待定。
            mi: def.initial_mi.clone(),
            strategy_version: version,
            custom: false,
            initial_hold: world.ledger.slots().map(|(e, g, b)| (e, g, b[0])).collect(),
            initial: totals(&world.ledger),
            moves: vec![],
        };

        state.validate()?;
        state.custom = policy.custom()?;
        state.install_scopes(state.configured_scopes(policy, state.custom)?);
        Ok(state)
    }
    fn validate(&self) -> KernelResult<()> {
        if self.tick == 0
            || (self.tick == 1 && self.mi != self.business.definition.initial_mi)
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
        self.validate_business()?;
        self.verify()
    }
    pub(crate) fn snapshot(&self) -> KernelResult<String> {
        serde_json::to_string(self).map_err(invalid)
    }
    pub(crate) fn restore<P: Policy>(
        data: &str,
        version: &str,
        policy: &P,
    ) -> Result<Self, P::Error> {
        let mut state: State = serde_json::from_str(data).map_err(invalid)?;
        if state.version != WORLD_VERSION || version != state.strategy_version {
            return Err(invalid("世界或策略版本不一致").into());
        }

        state.validate()?;
        if state.custom != policy.custom()?
            || (state.custom && !state.book.open_orders().is_empty())
        {
            return Err(invalid("存档与策略分配模式不一致").into());
        }
        state.install_scopes(state.configured_scopes(policy, state.custom)?);
        Ok(state)
    }

    pub(crate) fn mount<P: Policy>(
        &mut self,
        policy: &P,
        version: String,
    ) -> Result<Vec<LogMove>, P::Error> {
        let custom = policy.custom()?;
        let scopes = self.configured_scopes(policy, custom)?;
        if custom && !self.custom {
            let mut next = self.clone();
            next.book.discard_open();
            next.schedule.discard_requests();
            next.check_tick()?;
            *self = next;
        }
        self.custom = custom;
        self.install_scopes(scopes);
        self.strategy_version = version;
        Ok(std::mem::take(&mut self.moves))
    }
}
