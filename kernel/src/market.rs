//! §4.1 用户决定配对与报价。内核只分组、校验，不改订单簿。
use crate::Order;
use std::collections::BTreeMap;

pub(crate) type Groups<T> = [Vec<T>; 3];

#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub struct Fill {
    /// 卖方实体 id（来自那张卖方挂出单）。
    pub seller_id: u32,
    /// 买方实体 id（来自那张买方挂出单）。
    pub buyer_id: u32,
    /// 两侧各自的**挂出单 id**。成交记账要按它去表里消耗那两张单。
    pub ask_order: u64,
    pub bid_order: u64,
    /// 成交的物。
    pub good_id: u32,
    pub qty: i64,
    pub price: i64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duration: Option<u32>,
}

fn category(good_id: u32) -> usize {
    match good_id {
        0 => 1, // 借贷
        1 => 2, // 雇佣
        _ => 0, // 一般商品
    }
}

pub(crate) fn listings(open: Vec<&Order>) -> Groups<&Order> {
    let mut groups: Groups<_> = Default::default();
    for order in open {
        groups[category(order.good_id)].push(order);
    }
    groups
}

pub(crate) fn validate(input: &Groups<&Order>, output: &Groups<Fill>) -> Result<(), String> {
    for (index, (orders, fills)) in input.iter().zip(output).enumerate() {
        if fills.is_empty() {
            continue;
        }
        let mut live: BTreeMap<_, _> = orders.iter().map(|&o| (o.order_id, (o, o.qty))).collect();
        for f in fills {
            let source = |id| {
                live.get(&id)
                    .copied()
                    .ok_or_else(|| format!("market 未知或跨类来源 {id}"))
            };
            let (ask, supply) = source(f.ask_order)?;
            let (bid, demand) = source(f.bid_order)?;
            if category(f.good_id) != index
                || ask.good_id != f.good_id
                || bid.good_id != f.good_id
                || ask.buyer_id != 0
                || bid.seller_id != 0
                || f.seller_id == 0
                || f.buyer_id == 0
                || ask.seller_id != f.seller_id
                || bid.buyer_id != f.buyer_id
            {
                return Err("market 来源方向、标的或主体不符".into());
            }
            if f.qty <= 0 || f.qty > supply.min(demand) {
                return Err("market 数量非正或超出挂单余量".into());
            }
            let (lo, hi) = Order::intersection(ask, bid);
            if !(lo..=hi).contains(&f.price) || (f.good_id == 1 && f.price != bid.price_min) {
                return Err("market 价格不符合双方报价".into());
            }
            if f.good_id == 0 {
                if f.qty != bid.qty
                    || f.duration != Some(bid.duration)
                    || bid.duration > ask.duration
                {
                    return Err("market 现金买单须整笔满足且期限符合双方条款".into());
                }
            } else if f.duration.is_some() {
                return Err("market 仅借贷拟成交填写期限".into());
            }
            live.insert(f.ask_order, (ask, supply - f.qty));
            live.insert(f.bid_order, (bid, demand - f.qty));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn order(order_id: u64, good_id: u32, seller_id: u32, buyer_id: u32) -> Order {
        Order {
            order_id,
            good_id,
            seller_id,
            buyer_id,
            qty: 5,
            price_min: 2,
            price_max: 4,
            duration: 3,
            created_at: 1,
            deleted_at: 8,
            status: crate::OrderStatus::Open,
        }
    }

    fn fill(ask: &Order, bid: &Order) -> Fill {
        Fill {
            seller_id: ask.seller_id,
            buyer_id: bid.buyer_id,
            ask_order: ask.order_id,
            bid_order: bid.order_id,
            good_id: ask.good_id,
            qty: bid.qty,
            price: 2,
            duration: (bid.good_id == 0).then_some(bid.duration),
        }
    }

    #[test]
    fn interleaved_goods_keep_user_order_and_temporary_balances() {
        let a = order(0, 5, 3, 0);
        let b = order(1, 2, 4, 0);
        let c = order(2, 5, 0, 5);
        let d = order(3, 2, 0, 6);
        let input = listings(vec![&a, &b, &c, &d]);
        let first = Fill {
            qty: 2,
            ..fill(&a, &c)
        };
        let last = Fill {
            qty: 3,
            price: 4,
            ..first
        };
        let mut output = [vec![first, fill(&b, &d), last], vec![], vec![]];
        validate(&input, &output).unwrap();
        assert_eq!(output[0], [first, fill(&b, &d), last]);
        output[0].push(first);
        assert!(validate(&input, &output).is_err());
        assert_eq!((a.qty, c.qty), (5, 5));
        validate(&input, &[vec![fill(&a, &c)], vec![], vec![]]).unwrap();
    }

    #[test]
    fn cash_requires_one_seller_and_buyer_term() {
        let a = order(0, 0, 3, 0);
        let b = order(1, 0, 4, 0);
        let c = order(2, 0, 0, 5);
        let input = listings(vec![&a, &b, &c]);
        let loan = fill(&a, &c);
        let check = |loans| validate(&input, &[vec![], loans, vec![]]);
        check(vec![loan]).unwrap();
        assert!(check(vec![
            Fill { qty: 2, ..loan },
            Fill {
                qty: 3,
                ..fill(&b, &c)
            }
        ])
        .is_err());
        assert!(check(vec![Fill {
            duration: Some(2),
            ..loan
        }])
        .is_err());
        assert!(check(vec![loan, fill(&b, &c)]).is_err());
    }
}
