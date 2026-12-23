use super::{invalid, Decision, Declarations, Map, OrderView, Policy, State, TickQueues};
use crate::OrderStatus;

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
            custom: self.custom,
            tick: self.tick,
            rows: self.ledger.entries(entity).into_iter().collect(),
            orders,
            mi: &self.mi,
            gov: &self.gov,
            tax: self.tax,
            business: self.business.own(entity),
        }
    }

    pub(super) fn decide<P: Policy>(
        &self,
        policy: &P,
        queues: &mut TickQueues,
    ) -> Result<Declarations, P::Error> {
        let mut all = Declarations::default();
        let mut views = self.order_views();
        for e in 1..self.ledger.n_entities() {
            if self.business.bankrupt.contains(&e)
                || (self.custom && !self.business.definition.enterprises.contains_key(&e))
            {
                continue;
            }
            let mut ds = policy.decide(self.subject(e, views.remove(&e).unwrap_or_default()))?;
            if self.custom {
                ds.listings.clear();
                ds.cancels.clear();
            }
            if ds.listings.iter().any(|l| l.seller_id.max(l.buyer_id) != e) {
                return Err(invalid("只能为自己挂单").into());
            }
            for &id in &ds.cancels {
                let o = self.book.get(id).ok_or_else(|| invalid("撤单不存在"))?;
                if o.status != OrderStatus::Open || o.seller_id.max(o.buyer_id) != e {
                    return Err(invalid("只能撤自己的挂单").into());
                }
            }
            if ds.layoffs != 0 {
                queues.layoffs.push((e, ds.layoffs));
            }
            for (recipe, batches) in ds.production {
                queues.production.push((e, recipe, batches));
            }
            all.listings.extend(ds.listings);
            all.cancels.extend(ds.cancels);
        }
        Ok(all)
    }
}
