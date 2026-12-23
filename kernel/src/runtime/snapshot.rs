use super::checks::totals;
use super::{invalid, Business, BusinessConfig, KernelResult, LogMove, Map, Policy, State};
use crate::{ClearingTable, Ledger, OrderBook, WORLD_VERSION};

pub(crate) struct InitialState<'a> {
    ledger: &'a Ledger,
    book: &'a OrderBook,
    bank_id: u32,
    government_id: u32,
    labels: Map<u32, Vec<u32>>,
}

impl<'a> InitialState<'a> {
    pub(crate) fn new(
        ledger: &'a Ledger,
        book: &'a OrderBook,
        bank_id: u32,
        government_id: u32,
        labels: Map<u32, Vec<u32>>,
    ) -> KernelResult<Self> {
        let n = ledger.n_entities();
        if bank_id == 0
            || government_id == 0
            || bank_id >= n
            || government_id >= n
            || !book.is_empty()
            || labels.keys().any(|&e| e == 0 || e >= n)
        {
            return Err(invalid("初始世界或机构 ID 无效"));
        }
        Ok(Self {
            ledger,
            book,
            bank_id,
            government_id,
            labels,
        })
    }
}

impl State {
    pub(crate) fn new<P: Policy>(
        view: InitialState<'_>,
        seed: u64,
        version: String,
        policy: &P,
        business: BusinessConfig,
    ) -> Result<Self, P::Error> {
        let n = view.ledger.n_entities();
        let state = State {
            version: WORLD_VERSION,
            tick: 0,
            bank: view.bank_id,
            government: view.government_id,
            ledger: view.ledger.clone(),
            book: view.book.clone(),
            clearing: ClearingTable::new(),
            business: Business::new(
                business,
                n,
                view.bank_id,
                view.government_id,
                view.book.catalogue(),
            )?,
            pending: Map::new(),
            tax: (0, 1),
            gov: Map::new(),
            seed,
            seq: 0,
            mi: Map::new(),
            strategy_version: version,
            custom: policy.custom()?,
            labels: view.labels,
            initial: totals(view.ledger),
            moves: vec![],
        };

        state.validate()?;
        Ok(state)
    }
    fn validate(&self) -> KernelResult<()> {
        if self.tax.1 <= 0
            || self.tax.0 < 0
            || self.tax.0 > self.tax.1
            || self.bank == 0
            || self.government == 0
            || self.bank == self.government
            || self.bank.max(self.government) >= self.ledger.n_entities()
        {
            return Err(invalid("机构或税率无效"));
        }
        self.validate_business()?;
        self.check(true)
    }
    pub(crate) fn snapshot(&self) -> KernelResult<String> {
        serde_json::to_string(self).map_err(invalid)
    }
    pub(crate) fn restore<P: Policy>(
        data: &str,
        version: &str,
        policy: &P,
    ) -> Result<Self, P::Error> {
        let state: State = serde_json::from_str(data).map_err(invalid)?;
        if state.custom != policy.custom()?
            || (state.custom && !state.book.open_orders().is_empty())
        {
            return Err(invalid("存档与策略分配模式不一致").into());
        }
        if state.version != WORLD_VERSION || version != state.strategy_version {
            return Err(invalid("世界或策略版本不一致").into());
        }

        state.validate()?;
        Ok(state)
    }

    pub(crate) fn mount(
        &mut self,
        custom: bool,
        version: String,
        full: bool,
    ) -> KernelResult<Vec<LogMove>> {
        if custom && !self.custom {
            let mut next = self.clone();
            next.book.discard_open();
            next.check(full)?;
            *self = next;
        }
        self.custom = custom;
        self.strategy_version = version;
        Ok(std::mem::take(&mut self.moves))
    }
}
