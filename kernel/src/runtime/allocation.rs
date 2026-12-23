use super::{Declarations, KernelResult, Policy, Proposal, State};
use crate::market::{candidate_ids, good_sequence, match_priced, PriceHook};

impl State {
    pub(super) fn list(&mut self, ds: Declarations) -> KernelResult<usize> {
        for id in ds.cancels {
            self.book.remove_open(id)?;
        }
        for l in ds.listings {
            self.business.validate_listing(self.bank, &l)?;
            self.book.insert_open(l, self.tick)?;
        }
        Ok(0)
    }
    pub(super) fn custom_fills<P: Policy>(&self, policy: &P) -> Result<Vec<Proposal>, P::Error> {
        let n = self.ledger.n_entities();
        policy.allocate(&self.mi, |i, proposal| {
            let Proposal {
                seller_id,
                buyer_id,
                good_id,
                qty,
                price,
                ..
            } = *proposal;
            let bad = || format!("allocate[{i}] 拟成交字段或取值非法");
            if !(1..n).contains(&seller_id)
                || !(1..n).contains(&buyer_id)
                || good_id < 2
                || self.business.bankrupt.contains(&seller_id)
                || self.business.bankrupt.contains(&buyer_id)
                || qty <= 0
                || price < 0
                || qty.checked_mul(price).is_none()
            {
                return Err(bad());
            }
            let duration = self.book.catalogue().delivery_duration(good_id)?;
            self.tick.checked_add(duration).ok_or_else(bad)?;
            Ok(())
        })
    }
    pub(super) fn allocate<P: Policy>(&self, policy: &P) -> Result<Vec<Proposal>, P::Error> {
        let ids = good_sequence(&self.book, None)?;
        let ranked: Vec<u32> = policy.rank_goods(ids)?;
        let mut fills = Vec::new();
        for g in good_sequence(&self.book, Some(&ranked))? {
            let ids = candidate_ids(&self.book, g, None)?;
            let seq: Vec<u64> = policy.rank_orders(ids)?;
            let result = match_priced(
                &self.book,
                g,
                Some(&seq),
                self.tick,
                &mut vec![],
                self.business.wage,
                |a, b| {
                    let (n, d) = policy.price(a.qty, b.qty)?;
                    Ok(PriceHook::new((n, d))?.price(a, b))
                },
            )?;
            fills.extend(result.fills.into_iter().map(Proposal::from));
        }
        fills.sort_by_key(|f| f.good_id >= 2);
        Ok(fills)
    }
}
