use super::summary::{Accepted, MarketStats};
use super::{invalid, Policy, Proposal, State};

impl State {
    pub(super) fn commit<P: Policy>(
        &mut self,
        policy: &P,
        fills: Vec<Proposal>,
    ) -> Result<(MarketStats, Vec<Accepted>), P::Error> {
        let mut stats = MarketStats::new();
        let mut accepted = Vec::new();
        for f in fills {
            if !policy.admit(&f)? {
                continue;
            }
            if let Some(src) = &f.source {
                if [src.ask_order, src.bid_order]
                    .iter()
                    .any(|&id| !matches!(self.book.get(id), Some(o) if o.qty >= f.qty))
                {
                    continue;
                }
            }
            if f.good_id < 2 {
                if !self.special(&f)? {
                    continue;
                }
                accepted.push(Accepted::Special(f));
            } else {
                let gross = f
                    .qty
                    .checked_mul(f.price)
                    .ok_or_else(|| invalid("成交金额溢出"))?;
                if self.hold(f.seller_id, f.good_id) < f.qty || self.hold(f.buyer_id, 0) < gross {
                    continue;
                }
                accepted.push(Accepted::Goods(self.trade(&f, gross)?));
            }
            if let Some(src) = f.source {
                for id in [src.ask_order, src.bid_order] {
                    let left = self.book.get(id).unwrap().qty - f.qty;
                    self.book.commit_reserve(id, left);
                }
            }
            if f.good_id < 2 {
                continue;
            }
            let (sum, n) = stats.entry(f.good_id).or_default();
            *sum += f.price as i128;
            *n += 1;
        }
        Ok((stats, accepted))
    }
}
