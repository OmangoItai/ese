//! Field projections and typed decoding mirror the Python declarations.
//! The kernel Plan owns scope checks, scheduling, write isolation and commit.
use crate::{
    decode,
    runtime::{Edit, Instruction, Plan, Proposal, Queue},
    Json, Res,
};
use serde_json::{json, Map};
use Queue::*;
type Fields = Map<String, Json>;

fn queue(name: &str) -> Res<Queue> {
    Ok(match name {
        "production" => Production,
        "layoffs" => Layoffs,
        "goods" => Goods,
        "loans" => Loans,
        "employment" => Employment,
        "cancels" => Cancels,
        "goods_orders" => GoodsOrders,
        "loan_orders" => LoanOrders,
        "labor_orders" => LaborOrders,
        _ => return Err(format!("未知计划队列 {name}")),
    })
}

fn fields(kind: Queue) -> &'static [&'static str] {
    match kind {
        Production => &["entity_id", "recipe", "batches"],
        Layoffs => &["entity_id", "count"],
        Cancels => &["entity_id", "order_id"],
        Loans => &[
            "buyer_id",
            "seller_id",
            "good_id",
            "qty",
            "price",
            "duration",
        ],
        Employment | Goods => &["buyer_id", "seller_id", "good_id", "qty", "price"],
        GoodsOrders => &[
            "buyer_id",
            "seller_id",
            "good_id",
            "qty",
            "price_min",
            "price_max",
            "deleted_at",
        ],
        LaborOrders | LoanOrders => &[
            "buyer_id",
            "seller_id",
            "good_id",
            "qty",
            "price_min",
            "price_max",
            "deleted_at",
            "duration",
        ],
    }
}

fn check(plan: &Plan, kind: Queue, fields_in: &Fields, visible: &[Json]) -> Res<()> {
    for (key, v) in fields_in {
        if !fields(kind).contains(&key.as_str()) || !(v.is_u64() || v.is_i64()) {
            return Err(format!("非法计划字段或整数 {key}"));
        }
        if matches!(key.as_str(), "entity_id" | "buyer_id" | "seller_id") {
            let e: u32 = decode(v.clone())?;
            if e == 0 && matches!(kind, GoodsOrders | LoanOrders | LaborOrders) {
                continue;
            }
            let inherited =
                matches!(kind, Goods | Loans | Employment) && visible.iter().any(|r| r[key] == *v);
            if !plan.includes(e) && !inherited {
                return Err("主体不在决策作用域内".into());
            }
        }
    }
    Ok(())
}

fn decode_row(kind: Queue, mut row: Json) -> Res<Instruction> {
    Ok(match kind {
        Production => Instruction::Production {
            entity_id: decode(row["entity_id"].take())?,
            recipe: decode(row["recipe"].take())?,
            batches: decode(row["batches"].take())?,
        },
        Layoffs => Instruction::Layoff {
            entity_id: decode(row["entity_id"].take())?,
            count: decode(row["count"].take())?,
        },
        Cancels => Instruction::Cancel {
            entity_id: decode(row["entity_id"].take())?,
            order_id: decode(row["order_id"].take())?,
        },
        Goods | Loans | Employment => {
            let mut f = Proposal::custom(
                decode(row["seller_id"].take())?,
                decode(row["buyer_id"].take())?,
                decode(row["good_id"].take())?,
                decode(row["qty"].take())?,
                decode(row["price"].take())?,
            );
            if kind == Loans {
                f.duration = Some(decode(row["duration"].take())?);
            }
            Instruction::Fill(f)
        }
        GoodsOrders | LoanOrders | LaborOrders => {
            let m = row.as_object_mut().ok_or("挂单须提供字段")?;
            m.entry("buyer_id").or_insert(json!(0));
            m.entry("seller_id").or_insert(json!(0));
            if (m["buyer_id"] == 0) == (m["seller_id"] == 0) {
                return Err("挂单只能填一方".into());
            }
            if kind == LaborOrders {
                m.remove("duration");
                if m["buyer_id"] != 0 {
                    m.entry("price_min").or_insert(json!(0));
                    m.entry("price_max").or_insert(json!(0));
                }
            }
            Instruction::Order(decode(row)?)
        }
    })
}

fn project(i: Instruction) -> Json {
    let mut row = json!(i);
    if matches!(i, Instruction::Order(_)) {
        let m = row.as_object_mut().unwrap();
        for key in ["buyer_id", "seller_id", "duration"] {
            if m[key].is_null() || m[key] == 0 {
                m.remove(key);
            }
        }
    }
    row
}

pub fn call(
    plan: &mut Plan,
    method: &str,
    args: &[Json],
    kw: &Fields,
    writable: bool,
) -> Res<Json> {
    let kind = queue(args.first().and_then(Json::as_str).ok_or("缺少队列名称")?)?;
    if method == "plan.ticks" && args.len() == 1 && kw.is_empty() {
        return Ok(json!(plan.ticks(kind)?));
    }
    if !writable && method != "plan.find" {
        return Err("全局计划只允许 allocate 修改".into());
    }
    let tick = decode(args.get(1).ok_or("缺少计划轮次")?.clone())?;
    plan.check(kind, tick)?;
    let pos = &args[2..];
    let mapping = |arg: &Json| arg.as_object().cloned().ok_or("须提供计划字段");
    if method == "plan.add" {
        let row = match pos {
            [] => kw.clone(),
            [item] if kw.is_empty() => mapping(item)?,
            _ => return Err("add 只接受一条指令或具名字段".into()),
        };
        check(plan, kind, &row, &[])?;
        let value = decode_row(kind, Json::Object(row))?;
        plan.record(Edit {
            kind,
            tick,
            position: None,
            value: Some(value),
        })?;
        return Ok(Json::Null);
    }
    let rows = plan
        .rows(kind, tick)?
        .into_iter()
        .map(project)
        .collect::<Vec<_>>();
    check(plan, kind, kw, &rows)?;
    let selected = rows
        .into_iter()
        .enumerate()
        .filter(|(_, r)| {
            kw.iter().all(|(k, v)| {
                r[k] == *v
                    || (matches!(k.as_str(), "buyer_id" | "seller_id")
                        && r.get(k).is_none()
                        && *v == 0)
            })
        })
        .collect::<Vec<_>>();
    let count = selected.len();
    match (method, pos) {
        ("plan.find", []) => {
            return Ok(Json::Array(selected.into_iter().map(|(_, r)| r).collect()))
        }
        ("plan.update", [changes]) => {
            let changes = mapping(changes)?;
            check(plan, kind, &changes, &[])?;
            for (n, mut r) in selected {
                r.as_object_mut().unwrap().extend(changes.clone());
                let value = decode_row(kind, r)?;
                plan.record(Edit {
                    kind,
                    tick,
                    position: Some(n),
                    value: Some(value),
                })?;
            }
        }
        ("plan.delete", []) => {
            for (n, _) in selected.into_iter().rev() {
                plan.record(Edit {
                    kind,
                    tick,
                    position: Some(n),
                    value: None,
                })?;
            }
        }
        _ => return Err(format!("计划操作或参数无效 {method}")),
    }
    Ok(json!(count))
}
