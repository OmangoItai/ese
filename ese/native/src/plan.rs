//! Field projections and typed decoding mirror the Python declarations.
//! The kernel Plan owns scope checks, scheduling, write isolation and commit.
use crate::{
    input::{read, view},
    runtime::{Edit, Instruction, Plan, Proposal, Queue},
    values::{Keywords, Value, V},
    Res,
};
use std::collections::BTreeMap;
use Queue::*;
type Fields = BTreeMap<String, Value>;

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

fn check(plan: &Plan, kind: Queue, fields_in: &Fields, visible: &[Fields]) -> Res<()> {
    for (key, v) in fields_in {
        if !fields(kind).contains(&key.as_str()) || !matches!(v, Value::Int(_)) {
            return Err(format!("非法计划字段或整数 {key}"));
        }
        if matches!(key.as_str(), "entity_id" | "buyer_id" | "seller_id") {
            let e: u32 = read(v)?;
            if e == 0 && matches!(kind, GoodsOrders | LoanOrders | LaborOrders) {
                continue;
            }
            let inherited = matches!(kind, Goods | Loans | Employment)
                && visible.iter().any(|r| r.get(key) == Some(v));
            if !plan.includes(e) && !inherited {
                return Err("主体不在决策作用域内".into());
            }
        }
    }
    Ok(())
}

fn decode_row(kind: Queue, row: Fields) -> Res<Instruction> {
    let get = |key: &str| row.get(key).ok_or_else(|| format!("缺少计划字段 {key}"));
    let get_id = |key: &str| -> Res<u32> { read(get(key)?) };
    let get_num = |key: &str| -> Res<i64> { read(get(key)?) };
    Ok(match kind {
        Production => Instruction::Production {
            entity_id: get_id("entity_id")?,
            recipe: get_id("recipe")?,
            batches: get_num("batches")?,
        },
        Layoffs => Instruction::Layoff {
            entity_id: get_id("entity_id")?,
            count: get_num("count")?,
        },
        Cancels => Instruction::Cancel {
            entity_id: get_id("entity_id")?,
            order_id: read(get("order_id")?)?,
        },
        Goods | Loans | Employment => {
            let mut f = Proposal::custom(
                get_id("seller_id")?,
                get_id("buyer_id")?,
                get_id("good_id")?,
                get_num("qty")?,
                get_num("price")?,
            );
            if kind == Loans {
                f.duration = Some(get_id("duration")?);
            }
            Instruction::Fill(f)
        }
        GoodsOrders | LoanOrders | LaborOrders => {
            let buyer_id = row.get("buyer_id").map(read).transpose()?.unwrap_or(0u32);
            let seller_id = row.get("seller_id").map(read).transpose()?.unwrap_or(0u32);
            if (buyer_id == 0) == (seller_id == 0) {
                return Err("挂单只能填一方".into());
            }
            let price = |key| {
                if kind == LaborOrders && buyer_id != 0 && !row.contains_key(key) {
                    Ok(0)
                } else {
                    get_num(key)
                }
            };
            Instruction::Order(crate::Listing {
                buyer_id,
                seller_id,
                duration: if kind == LaborOrders {
                    None
                } else {
                    row.get("duration").map(read).transpose()?
                },
                good_id: get_id("good_id")?,
                qty: get_num("qty")?,
                price_min: price("price_min")?,
                price_max: price("price_max")?,
                deleted_at: get_id("deleted_at")?,
            })
        }
    })
}

fn mapping(value: &Value) -> Res<Fields> {
    value
        .entries()?
        .into_iter()
        .map(|(k, v)| Ok((read(&k)?, v)))
        .collect()
}

fn project(i: Instruction) -> Res<Fields> {
    let mut row = mapping(&view(&i)?)?;
    if matches!(i, Instruction::Order(_)) {
        for key in ["buyer_id", "seller_id", "duration"] {
            if matches!(row.get(key), Some(Value::None | Value::Int(0))) {
                row.remove(key);
            }
        }
    }
    Ok(row)
}

pub fn call(plan: &mut Plan, method: &str, args: &[Value], kw: &Keywords, writable: bool) -> V {
    let Some(Value::Str(name)) = args.first() else {
        return Err("缺少队列名称".into());
    };
    let kind = queue(name)?;
    if method == "plan.ticks" && args.len() == 1 && kw.is_empty() {
        return view(&plan.ticks(kind)?);
    }
    if !writable && method != "plan.find" {
        return Err("全局计划只允许 allocate 修改".into());
    }
    let tick = read(args.get(1).ok_or("缺少计划轮次")?)?;
    plan.check(kind, tick)?;
    let pos = &args[2..];
    let named: Fields = kw.iter().cloned().collect();
    if named.len() != kw.len() {
        return Err("重复计划字段".into());
    }
    if method == "plan.add" {
        let row = match pos {
            [] => named,
            [item] if kw.is_empty() => mapping(item)?,
            _ => return Err("add 只接受一条指令或具名字段".into()),
        };
        check(plan, kind, &row, &[])?;
        let value = decode_row(kind, row)?;
        plan.record(Edit {
            kind,
            tick,
            position: None,
            value: Some(value),
        })?;
        return Ok(Value::None);
    }
    let rows = plan
        .rows(kind, tick)?
        .into_iter()
        .map(project)
        .collect::<Res<Vec<_>>>()?;
    check(plan, kind, &named, &rows)?;
    let selected = rows
        .into_iter()
        .enumerate()
        .filter(|(_, r)| {
            kw.iter().all(|(k, v)| {
                r.get(k) == Some(v)
                    || (matches!(k.as_str(), "buyer_id" | "seller_id")
                        && !r.contains_key(k)
                        && *v == Value::Int(0))
            })
        })
        .collect::<Vec<_>>();
    let count = selected.len();
    match (method, pos) {
        ("plan.find", []) => {
            return Ok(Value::Tuple(
                selected
                    .into_iter()
                    .map(|(_, r)| {
                        Value::View(r.into_iter().map(|(k, v)| (Value::Str(k), v)).collect())
                    })
                    .collect(),
            ))
        }
        ("plan.update", [changes]) => {
            let changes = mapping(changes)?;
            check(plan, kind, &changes, &[])?;
            for (n, mut r) in selected {
                r.extend(changes.clone());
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
    Ok(Value::Int(count as i128))
}
