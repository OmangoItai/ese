use crate::{
    input::view,
    orders::OpenOrders,
    runtime::{Accepted, Decision, TickReport},
    values::{Information, Reader, Value, V},
    Json, Order, Res, STATE_NAMES,
};
use serde_json::json;
use std::{rc::Rc, sync::Arc};

fn field(k: &str, v: Value) -> (Value, Value) {
    (Value::str(k), v)
}

fn order(o: &Order, business: bool) -> Vec<(Value, Value)> {
    let mut fields = vec![
        field("order_id", Value::Int(o.order_id.into())),
        field("seller_id", Value::Int(o.seller_id.into())),
        field("buyer_id", Value::Int(o.buyer_id.into())),
        field("good_id", Value::Int(o.good_id.into())),
    ];
    let (amount, min, max) = match o.good_id {
        _ if !business => {
            fields.push(field("duration", Value::Int(o.duration.into())));
            ("qty", "price_min", "price_max")
        }
        0 => {
            fields.push(field("duration", Value::Int(o.duration.into())));
            ("principal", "min_rate", "max_rate")
        }
        1 => ("headcount", "min_wage", "max_wage"),
        _ => ("quantity", "min_price", "max_price"),
    };
    fields.extend([
        field(amount, Value::Int(o.qty.into())),
        field(min, Value::Int(o.price_min.into())),
        field(max, Value::Int(o.price_max.into())),
    ]);
    fields.extend([
        field("created_at", Value::Int(o.created_at.into())),
        field("deleted_at", Value::Int(o.deleted_at.into())),
        field("status", Value::str(o.status.name())),
    ]);
    fields
}

pub fn due_orders(batch: &[&Order]) -> Value {
    Value::Tuple(
        batch
            .iter()
            .map(|o| Value::View(order(o, false).into()))
            .collect(),
    )
}

pub fn subject(input: Decision<'_>) -> V {
    let b = input.business;
    let mut fields = Vec::with_capacity(input.fields.count);
    macro_rules! push {
        ($name:ident, $value:expr) => {
            if input.fields.$name {
                fields.push(field(stringify!($name), $value));
            }
        };
    }
    push!(entity_id, Value::Int(input.entity.into()));
    if input.fields.ledger {
        let ledger = input
            .rows
            .into_iter()
            .map(|(id, values)| {
                let cell = STATE_NAMES
                    .iter()
                    .zip(values)
                    .map(|(name, n)| field(name, Value::Int(n.into())))
                    .collect();
                (Value::Int(id.into()), Value::View(cell))
            })
            .collect();
        fields.push(field("ledger", Value::Indexed(ledger)));
    }
    if input.fields.orders {
        let mut orders = Vec::with_capacity(input.orders.len());
        for row in input.orders {
            let mut fields = order(row.order, true);
            if let Some(p) = row.pending {
                fields.push(field("pending", view(p)?));
            }
            orders.push(Value::View(fields.into()));
        }
        fields.push(field("orders", Value::Tuple(orders)));
    }
    push!(labels, view(input.labels)?);
    push!(debts, view(&b.debts)?);
    push!(employment, view(&b.employment)?);
    push!(production, view(&b.production)?);
    push!(payroll, view(&b.payroll)?);
    if let Some((goods, wage)) = b.enterprise {
        push!(production_goods, view(goods)?);
        push!(wage_per_tick, Value::Int((*wage).into()));
    }
    if let Some(n) = b.income {
        push!(income, Value::Int(n));
    }
    Ok(Value::View(fields.into()))
}

// A group is a cheap handle. Reading one row must not convert the other
// groups, and checking a quote must not search or re-encode the entire book.
struct Group(Arc<OpenOrders>, usize, Option<crate::actual::Units>);
struct Original(Arc<OpenOrders>, usize, Arc<Order>);
pub fn orders(frame: Arc<OpenOrders>, units: Option<crate::actual::Units>) -> Value {
    Value::View(
        ["goods", "loans", "labor"]
            .into_iter()
            .enumerate()
            .map(|(g, k)| {
                field(
                    k,
                    Value::Published(Reader(Rc::new(Group(frame.clone(), g, units)))),
                )
            })
            .collect(),
    )
}
pub fn original<'a>(frame: &'a Arc<OpenOrders>, group: usize, value: &Value) -> Res<&'a Order> {
    let message = "只能使用本次 market 的原始挂单";
    let Value::Published(reader) = value else {
        return Err(message.into());
    };
    let row = reader
        .0
        .as_any()
        .downcast_ref::<Original>()
        .ok_or(message)?;
    if !Arc::ptr_eq(frame, &row.0) || row.1 != group {
        return Err(message.into());
    }
    frame.get(row.2.order_id).ok_or_else(|| message.into())
}
impl Group {
    fn row(&self, o: &Arc<Order>) -> Value {
        let row = Value::Published(Reader(Rc::new(Original(self.0.clone(), self.1, o.clone()))));
        match self.2 {
            Some(units) => units.view("Order", row),
            None => row,
        }
    }
    fn at(&self, i: usize) -> V {
        Ok(self.row(self.0.at(self.1, i).ok_or("下标越界")?))
    }
}
macro_rules! common {
    () => {
        fn as_any(&self) -> &dyn std::any::Any {
            self
        }
        fn total(&self, _: &str, _: Option<u32>) -> Res<i128> {
            Err("只能通过 kernel.gi.total 汇总".into())
        }
    };
}
impl Information for Group {
    common!();
    fn same(&self, other: &dyn std::any::Any) -> bool {
        other
            .downcast_ref::<Self>()
            .is_some_and(|o| self.1 == o.1 && Arc::ptr_eq(&self.0, &o.0))
    }
    fn keys(&self) -> Res<Vec<Value>> {
        Ok(self.0.group_shared(self.1).map(|o| self.row(o)).collect())
    }
    fn length(&self) -> Res<usize> {
        Ok(self.0.len(self.1))
    }
    fn read(&self, key: &Value) -> V {
        let n = self.length()?;
        if let Value::Slice(a, b, d) = key {
            return Ok(Value::Tuple(
                crate::values::slice_indices(n, *a, *b, *d)?
                    .into_iter()
                    .map(|i| self.at(i))
                    .collect::<Res<_>>()?,
            ));
        }
        let i = key.integer()?;
        self.at(usize::try_from(if i < 0 { i + n as i128 } else { i }).map_err(|_| "下标越界")?)
    }
}
impl Information for Original {
    common!();
    fn same(&self, other: &dyn std::any::Any) -> bool {
        other
            .downcast_ref::<Self>()
            .is_some_and(|o| Arc::ptr_eq(&self.2, &o.2) && Arc::ptr_eq(&self.0, &o.0))
    }
    fn keys(&self) -> Res<Vec<Value>> {
        Ok(order(&self.2, true)
            .into_iter()
            .map(|(key, _)| key)
            .collect())
    }
    fn length(&self) -> Res<usize> {
        Ok(10 + usize::from(self.2.good_id == 0))
    }
    fn read(&self, key: &Value) -> V {
        let Value::Str(k) = key else {
            return Err("挂单字段须为字符串".into());
        };
        let o = &self.2;
        Ok(Value::Int(match k.as_str() {
            "order_id" => o.order_id.into(),
            "seller_id" => o.seller_id.into(),
            "buyer_id" => o.buyer_id.into(),
            "good_id" => o.good_id.into(),
            "created_at" => o.created_at.into(),
            "deleted_at" => o.deleted_at.into(),
            "status" => return Ok(Value::str(o.status.name())),
            "duration" if o.good_id == 0 => o.duration.into(),
            "principal" if o.good_id == 0 => o.qty.into(),
            "min_rate" if o.good_id == 0 => o.price_min.into(),
            "max_rate" if o.good_id == 0 => o.price_max.into(),
            "headcount" if o.good_id == 1 => o.qty.into(),
            "min_wage" if o.good_id == 1 => o.price_min.into(),
            "max_wage" if o.good_id == 1 => o.price_max.into(),
            "quantity" if o.good_id >= 2 => o.qty.into(),
            "min_price" if o.good_id >= 2 => o.price_min.into(),
            "max_price" if o.good_id >= 2 => o.price_max.into(),
            _ => return Err(format!("挂单没有字段 {k}")),
        }))
    }
}

// Proposal is Copy. Keep the bounded scalar record rather than constructing
// a string-keyed map for every approval (even a constant True policy).
struct Approval(crate::runtime::Proposal);
pub fn approval(f: &crate::runtime::Proposal) -> Value {
    Value::Published(Reader(Rc::new(Approval(*f))))
}
impl Information for Approval {
    common!();
    fn same(&self, other: &dyn std::any::Any) -> bool {
        other.downcast_ref::<Self>().is_some_and(|o| {
            let (a, b) = (&self.0, &o.0);
            (
                a.seller_id,
                a.buyer_id,
                a.good_id,
                a.qty,
                a.price,
                a.duration,
                a.source.map(|s| (s.ask_order, s.bid_order)),
            ) == (
                b.seller_id,
                b.buyer_id,
                b.good_id,
                b.qty,
                b.price,
                b.duration,
                b.source.map(|s| (s.ask_order, s.bid_order)),
            )
        })
    }
    fn length(&self) -> Res<usize> {
        Ok(5 + 2 * usize::from(self.0.source.is_some()) + usize::from(self.0.duration.is_some()))
    }
    fn keys(&self) -> Res<Vec<Value>> {
        let mut fields = Vec::with_capacity(self.length()?);
        fields.extend(["seller_id", "buyer_id", "good_id", "qty", "price"].map(Value::str));
        if self.0.source.is_some() {
            fields.extend(["ask_order", "bid_order"].map(Value::str));
        }
        if self.0.duration.is_some() {
            fields.push(Value::str("duration"));
        }
        Ok(fields)
    }
    fn read(&self, key: &Value) -> V {
        let Value::Str(key) = key else {
            return Err("拟成交字段须为字符串".into());
        };
        let f = &self.0;
        let bad = || format!("拟成交缺少字段 {key}");
        Ok(Value::Int(match key.as_str() {
            "seller_id" => f.seller_id.into(),
            "buyer_id" => f.buyer_id.into(),
            "good_id" => f.good_id.into(),
            "qty" => f.qty.into(),
            "price" => f.price.into(),
            "duration" => f.duration.ok_or_else(bad)?.into(),
            "ask_order" => f.source.ok_or_else(bad)?.ask_order.into(),
            "bid_order" => f.source.ok_or_else(bad)?.bid_order.into(),
            _ => return Err(bad()),
        }))
    }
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
