use super::{KernelResult, Policy, Proposal, Requests, State};
use crate::market;

impl State {
    pub(crate) fn macro_orders(&self) -> market::Groups<&crate::Order> {
        if self.custom {
            return Default::default();
        }
        market::listings(self.book.open_orders())
    }

    pub(crate) fn macro_plan(&self) -> super::Plan {
        super::Plan::new(
            &self.schedule,
            super::Authority::ReadOnly(self.ledger.n_entities()),
            self.tick,
        )
    }

    pub(super) fn list(&mut self, ds: Requests) -> KernelResult<usize> {
        for (entity, id) in ds.cancels {
            // 预定撤单前可能已全部成交或过期，届时没有余量可撤。
            if self.owns_listing(entity, id) {
                self.book.remove_open(id)?;
            }
        }
        for mut l in ds.listings {
            self.business
                .validate_listing(self.business.definition.bank_id, &l)?;
            if l.good_id == 1 && l.seller_id == 0 {
                let (_, wage) = self
                    .business
                    .definition
                    .enterprises
                    .get(&l.buyer_id)
                    .ok_or("雇佣主体或固定工资无效")?;
                l.price_min = *wage;
                l.price_max = *wage;
            }
            self.book.insert_open(l, self.tick)?;
        }
        Ok(0)
    }
    pub(super) fn validate_direct(&self, proposal: &mut Proposal, tick: u32) -> KernelResult<()> {
        let n = self.ledger.n_entities();
        let Proposal {
            seller_id,
            buyer_id,
            good_id,
            qty,
            price,
            ..
        } = *proposal;
        let bad = || "拟成交字段或取值非法".to_string();
        if !(1..n).contains(&seller_id)
            || !(1..n).contains(&buyer_id)
            || self.business.bankrupt.contains(&seller_id)
            || self.business.bankrupt.contains(&buyer_id)
            || qty <= 0
            || price < 0
        {
            return Err(bad());
        }
        if good_id == 0 {
            let bank = self.business.definition.bank_id;
            if buyer_id == bank || seller_id == bank {
                return Err(bad());
            }
            self.loan_amount(proposal, tick)?;
            return Ok(());
        }
        if good_id == 1 {
            if !self.business.household(seller_id) {
                return Err(bad());
            }
            let (_, wage) = self
                .business
                .definition
                .enterprises
                .get(&buyer_id)
                .ok_or_else(bad)?;
            proposal.price = *wage;
            return Ok(());
        }
        self.gross(qty, price)?;
        let duration = self.book.catalogue().delivery_duration(good_id)?;
        tick.checked_add(duration).ok_or_else(bad)?;
        Ok(())
    }
    pub(super) fn allocate<P: Policy>(
        self: &std::sync::Arc<Self>,
        policy: &P,
    ) -> Result<Vec<Proposal>, P::Error> {
        let input = self.macro_orders();
        let output = policy.market(&input, self)?;
        market::validate(&input, &output)?;
        Ok(output.into_iter().flatten().map(Proposal::from).collect())
    }
}
