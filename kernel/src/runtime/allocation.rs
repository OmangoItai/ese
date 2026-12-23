use super::{Declarations, KernelResult, Policy, Proposal, State};
use crate::market::{match_ranked, PriceHook};
use crate::Order;

impl State {
    pub(super) fn list(&mut self, ds: Declarations) -> KernelResult<usize> {
        for id in ds.cancels {
            self.book.remove_open(id)?;
        }
        for l in ds.listings {
            self.business
                .validate_listing(self.business.definition.bank_id, &l)?;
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
                self.loan_amount(proposal)
                    .map_err(|e| format!("allocate[{i}] {e}"))?;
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
            self.gross(qty, price)
                .map_err(|e| format!("allocate[{i}] {e}"))?;
            let duration = self.book.catalogue().delivery_duration(good_id)?;
            self.tick.checked_add(duration).ok_or_else(bad)?;
            Ok(())
        })
    }
    pub(super) fn allocate<P: Policy>(&self, policy: &P) -> Result<Vec<Proposal>, P::Error> {
        let open = self.book.open_orders();
        let goods = open.iter().map(|o| (o.order_id, o.good_id)).collect();
        let ranked = policy.rank_orders(goods)?;
        let orders = ranked_candidates(open, ranked)?;
        let views = self.order_views();
        let subject = |e| self.subject(e, views.get(&e).cloned().unwrap_or_default());
        let result = match_ranked(
            orders,
            |e| self.business.definition.enterprises.get(&e).map(|t| t.1),
            |a, b| {
                let buyer = a.buyer_id.max(b.buyer_id);
                let seller = a.seller_id.max(b.seller_id);
                let (n, d) = if a.good_id == 0 {
                    policy.lending(a, b)?
                } else {
                    policy.pricing(subject(buyer), subject(seller))?
                };
                Ok(PriceHook::new((n, d))?.price(a, b))
            },
        )?;
        Ok(result.fills.into_iter().map(Proposal::from).collect())
    }
}

// 三类按现金、劳动力、一般商品执行。挂单在簿内已按 ID 升序。
fn ranked_candidates(
    open: Vec<&Order>,
    ranked: Option<[Vec<u64>; 3]>,
) -> KernelResult<Vec<&Order>> {
    let category = |o: &Order| o.good_id.min(2) as usize;
    let Some(groups) = ranked else {
        let mut groups: [Vec<&Order>; 3] = Default::default();
        for o in open {
            groups[category(o)].push(o);
        }
        return Ok(groups.into_iter().flatten().collect());
    };
    let mut live: super::Map<_, _> = open.into_iter().map(|o| (o.order_id, o)).collect();
    let mut sequence = Vec::with_capacity(live.len());
    for (i, group) in groups.into_iter().enumerate() {
        for id in group {
            let order = live
                .remove(&id)
                .ok_or_else(|| format!("rank_orders 未知或重复订单 {id}"))?;
            if category(order) != i {
                return Err(format!("rank_orders 订单 {id} 类别错误"));
            }
            sequence.push(order);
        }
    }
    if !live.is_empty() {
        return Err("rank_orders 遗漏挂单".into());
    }
    Ok(sequence)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::OrderStatus;

    #[test]
    fn interleaved_orders_follow_design_5_4() {
        let order = |order_id, good_id, seller_id, buyer_id| Order {
            order_id,
            good_id,
            seller_id,
            buyer_id,
            qty: 1,
            price_min: 1,
            price_max: 1,
            duration: 0,
            created_at: 0,
            deleted_at: 8,
            status: OrderStatus::Open,
        };
        let orders = [
            order(101, 0, 3, 0),
            order(301, 5, 3, 0),
            order(302, 2, 4, 0),
            order(303, 5, 0, 5),
            order(304, 2, 0, 6),
        ];
        let groups = [vec![101], vec![], vec![301, 302, 303, 304]];
        for ranking in [None, Some(groups)] {
            let seq = ranked_candidates(orders.iter().collect(), ranking).unwrap();
            let result = match_ranked(seq, |_| None, |_, _| Ok(1)).unwrap();
            let pairs: Vec<_> = result
                .fills
                .iter()
                .map(|f| (f.ask_order, f.bid_order))
                .collect();
            assert_eq!(pairs, [(301, 303), (302, 304)]);
            assert_eq!(result.remaining, [101]);
        }
    }
}
