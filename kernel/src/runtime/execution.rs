use super::summary::{Accepted, MarketStats};
use super::{invalid, Policy, State, TickQueues};

impl State {
    pub(super) fn commit<P: Policy>(
        &mut self,
        policy: &P,
        queues: &mut TickQueues,
    ) -> Result<(MarketStats, Vec<Accepted>), P::Error> {
        let mut stats = MarketStats::new();
        let mut accepted = Vec::new();
        // 分配完成后才释放人员。借贷先于雇佣与采购。
        self.execute_layoffs(queues)?;
        for fills in [
            std::mem::take(&mut queues.loans),
            std::mem::take(&mut queues.employment),
            std::mem::take(&mut queues.goods),
        ] {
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
                    let gross = self.gross(f.qty, f.price)?;
                    if self.hold(f.seller_id, f.good_id) < f.qty || self.hold(f.buyer_id, 0) < gross
                    {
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
                *sum = sum
                    .checked_add(f.price as i128)
                    .ok_or_else(|| invalid("行情累计溢出"))?;
                *n = n.checked_add(1).ok_or_else(|| invalid("成交计数溢出"))?;
            }
        }
        Ok((stats, accepted))
    }
}
