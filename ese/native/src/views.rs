use crate::{
    runtime::{Accepted, BusinessView, Decision, TickReport},
    Json, Order, STATE_NAMES,
};
use serde_json::json;

pub fn order(o: &Order) -> Json {
    let mut v = json!({"order_id":o.order_id, "seller_id":o.seller_id, "buyer_id":o.buyer_id,
                       "good_id":o.good_id, "created_at":o.created_at, "deleted_at":o.deleted_at,
                       "status":o.status.name()});
    let (amount, min, max) = match o.good_id {
        0 => {
            v["duration"] = json!(o.duration);
            ("principal", "min_rate", "max_rate")
        }
        1 => ("headcount", "min_wage", "max_wage"),
        _ => ("quantity", "min_price", "max_price"),
    };
    v[amount] = json!(o.qty);
    v[min] = json!(o.price_min);
    v[max] = json!(o.price_max);
    v
}

fn business(b: BusinessView<'_>) -> Json {
    let mut v = json!({"debts":b.debts,"employment":b.employment,"production":b.production,"payroll":b.payroll});
    if let Some((goods, wage)) = b.enterprise {
        v["production_goods"] = json!(goods);
        v["wage_per_tick"] = json!(wage);
    }
    if let Some(n) = b.income {
        v["income"] = json!(n);
    }
    v
}

pub fn subject(input: Decision<'_>) -> Json {
    let mut v = business(input.business);
    let mut ledger = json!({});
    for (g, values) in input.rows {
        let mut cell = json!({});
        for (name, n) in STATE_NAMES.iter().zip(values) {
            cell[*name] = json!(n);
        }
        ledger[g.to_string()] = cell;
    }
    let orders = input.orders.into_iter().map(|view| {
        let mut v = order(view.order);
        if let Some(pending) = view.pending {
            v["pending"] = json!(pending);
        }
        v
    });
    v["entity_id"] = json!(input.entity);
    v["ledger"] = ledger;
    v["labels"] = json!(input.labels);
    v["orders"] = Json::Array(orders.collect());
    v
}

pub fn report(r: TickReport) -> Json {
    let accepted = r.accepted.into_iter().map(|row| match row {
        Accepted::Special(f) => json!(f),
        Accepted::Goods(g) => json!({"order_id":g.order_id, "due_at":g.due_at, "tax":g.tax, "price":g.price, "qty":g.qty}),
    }).collect::<Vec<_>>();
    let moves = r
        .moves
        .iter()
        .map(|m| {
            let endpoint = |c: crate::Cell| (c.entity_id, STATE_NAMES[c.state as usize]);
            (
                m.template,
                m.good_id,
                m.from.map(endpoint),
                m.to.map(endpoint),
                m.qty,
            )
        })
        .collect::<Vec<_>>();
    json!({"tick":r.tick,"expired":r.expired,"defaults":r.defaults,"cleared_past":r.cleared_past,
        "skipped":r.skipped,"proposed":r.proposed,"accepted":accepted,"layoffs":r.layoffs,
        "cleared_now":r.cleared_now,"moves":moves})
}
