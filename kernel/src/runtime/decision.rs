use super::random::draw;
use super::{invalid, Decision, Declarations, Map, OrderView, Policy, State};
use crate::OrderStatus;

impl State {
    pub(super) fn decide<P: Policy>(&mut self, policy: &P) -> Result<Declarations, P::Error> {
        let mut all = Declarations::default();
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
        let noisy = policy.noisy_entities(self.ledger.n_entities())?;
        for e in 1..self.ledger.n_entities() {
            if self.business.bankrupt.contains(&e) {
                continue;
            }
            let draw = if noisy.binary_search(&e).is_ok() {
                Some(draw(self.seed, self.tick, &mut self.seq)?)
            } else {
                None
            };
            let rows: Map<_, _> = self.ledger.entries(e).into_iter().collect();
            let ds = policy.decide(Decision {
                entity: e,
                tick: self.tick,
                rows,
                orders: views.remove(&e).unwrap_or_default(),
                mi: &self.mi,
                gov: &self.gov,
                tax: self.tax,
                draw,
                business: self.business.own(e),
            })?;
            if ds.listings.iter().any(|l| l.seller_id.max(l.buyer_id) != e) {
                return Err(invalid("只能为自己挂单").into());
            }
            for &id in &ds.cancels {
                let o = self.book.get(id).ok_or_else(|| invalid("撤单不存在"))?;
                if o.status != OrderStatus::Open || o.seller_id.max(o.buyer_id) != e {
                    return Err(invalid("只能撤自己的挂单").into());
                }
            }
            for (h, n) in ds.layoffs {
                all.fires.push((e, h, n));
            }
            for (recipe, batches, workers) in ds.production {
                all.starts.push((e, recipe, batches, workers));
            }
            all.listings.extend(ds.listings);
            all.cancels.extend(ds.cancels);
        }
        Ok(all)
    }
}
