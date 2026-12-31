//! Field projections and typed decoding mirror the Python declarations.
//! The kernel Plan owns scope checks, scheduling, write isolation and commit.
use crate::{
    input::{read, view},
    runtime::{Edit, Instruction, Plan, Proposal, Queue},
    units::Field,
    values::{Keywords, Value, V},
    Res,
};
use std::collections::BTreeMap;
use Queue::*;
type Fields = BTreeMap<String, Value>;

#[derive(Clone, Copy)]
pub enum TradeKind {
    Goods,
    Loans,
    Labor,
}

impl TradeKind {
    fn units(self) -> (Field, Field) {
        match self {
            Self::Goods => (Field::Amount, Field::Amount),
            Self::Loans => (Field::Amount, Field::Rate),
            Self::Labor => (Field::Count, Field::Amount),
        }
    }
}

/// The compiler binds all names and optional slots. Values are evaluated
/// before the call, but only decoded after the plan and tick checks.
pub enum DirectInstruction {
    Production {
        entity_id: Value,
        recipe: Value,
        batches: Value,
    },
    Layoff {
        entity_id: Value,
        count: Value,
    },
    Cancel {
        entity_id: Value,
        order_id: Value,
    },
    Trade {
        market: TradeKind,
        seller_id: Value,
        buyer_id: Value,
        good_id: Value,
        qty: Value,
        price: Value,
        duration: Option<Value>,
    },
    Order {
        market: TradeKind,
        seller_id: Value,
        buyer_id: Value,
        good_id: Value,
        qty: Value,
        price_min: Option<Value>,
        price_max: Option<Value>,
        deleted_at: Value,
        duration: Option<Value>,
    },
}

fn integer<T: TryFrom<i128>>(key: &str, value: Value) -> Res<T> {
    let Value::Int(n) = value else {
        return Err(format!("非法计划字段或整数 {key}"));
    };
    T::try_from(n).map_err(|_| format!("{key} 超出 {} 范围", std::any::type_name::<T>()))
}

impl DirectInstruction {
    fn queue(&self) -> (Queue, &'static str) {
        match self {
            Self::Production { .. } => (Production, "production"),
            Self::Layoff { .. } => (Layoffs, "layoffs"),
            Self::Cancel { .. } => (Cancels, "cancels"),
            Self::Trade {
                market: TradeKind::Goods,
                ..
            } => (Goods, "goods"),
            Self::Trade {
                market: TradeKind::Loans,
                ..
            } => (Loans, "loans"),
            Self::Trade {
                market: TradeKind::Labor,
                ..
            } => (Employment, "employment"),
            Self::Order {
                market: TradeKind::Goods,
                ..
            } => (GoodsOrders, "goods_orders"),
            Self::Order {
                market: TradeKind::Loans,
                ..
            } => (LoanOrders, "loan_orders"),
            Self::Order {
                market: TradeKind::Labor,
                ..
            } => (LaborOrders, "labor_orders"),
        }
    }

    pub(crate) fn add(
        self,
        plan: &mut Plan,
        batch: Value,
        units: Option<crate::actual::Units>,
    ) -> V {
        let (kind, name) = self.queue();
        let Value::Batch(q, tick) = batch else {
            return Err("此值不支持方法 add".into());
        };
        if q != name {
            return Err("计划队列不匹配".into());
        }
        plan.check_write(kind)?;
        plan.check(kind, tick)?;
        // As on the dynamic path, convert actual amounts first, check scope,
        // then narrow storage integers to their destination widths.
        let number = |key: &str, field, value| -> V {
            match units {
                Some(u) => u
                    .scalar(field, None, value, true)
                    .map_err(|e| format!("plan.{name}[{tick}][{key}]: {e}")),
                None => Ok(value),
            }
        };
        let entity = |key, value| -> Res<u32> {
            let id = integer(key, value)?;
            if !(id == 0 && matches!(kind, GoodsOrders | LoanOrders | LaborOrders))
                && !plan.includes(id)
            {
                return Err("主体不在决策作用域内".into());
            }
            Ok(id)
        };
        let value = match self {
            Self::Production {
                entity_id,
                recipe,
                batches,
            } => Instruction::Production {
                entity_id: entity("entity_id", entity_id)?,
                recipe: integer("recipe", recipe)?,
                batches: integer("batches", batches)?,
            },
            Self::Layoff { entity_id, count } => Instruction::Layoff {
                entity_id: entity("entity_id", entity_id)?,
                count: integer("count", count)?,
            },
            Self::Cancel {
                entity_id,
                order_id,
            } => Instruction::Cancel {
                entity_id: entity("entity_id", entity_id)?,
                order_id: integer("order_id", order_id)?,
            },
            Self::Trade {
                market,
                seller_id,
                buyer_id,
                good_id,
                qty,
                price,
                duration,
            } => {
                let (quantity, quote) = market.units();
                let price = number("price", quote, price)?;
                let qty = number("qty", quantity, qty)?;
                let buyer_id = entity("buyer_id", buyer_id)?;
                let seller_id = entity("seller_id", seller_id)?;
                let mut f = Proposal::direct(
                    seller_id,
                    buyer_id,
                    integer("good_id", good_id)?,
                    integer("qty", qty)?,
                    integer("price", price)?,
                );
                f.duration = duration.map(|v| integer("duration", v)).transpose()?;
                Instruction::Fill(f)
            }
            Self::Order {
                market,
                seller_id,
                buyer_id,
                good_id,
                qty,
                price_min,
                price_max,
                deleted_at,
                duration,
            } => {
                let (quantity, quote) = market.units();
                let price_max = price_max
                    .map(|v| number("price_max", quote, v))
                    .transpose()?;
                let price_min = price_min
                    .map(|v| number("price_min", quote, v))
                    .transpose()?;
                let qty = number("qty", quantity, qty)?;
                let buyer_id = entity("buyer_id", buyer_id)?;
                let seller_id = entity("seller_id", seller_id)?;
                if (buyer_id == 0) == (seller_id == 0) {
                    return Err("挂单只能填一方".into());
                }
                let price = |key, v| match v {
                    Some(n) => integer(key, n),
                    None if kind == LaborOrders && buyer_id != 0 => Ok(0),
                    None => Err(format!("缺少计划字段 {key}")),
                };
                let duration = if kind == LaborOrders {
                    if let Some(v) = duration {
                        integer::<i128>("duration", v)?;
                    }
                    None
                } else {
                    duration.map(|v| integer("duration", v)).transpose()?
                };
                Instruction::Order(crate::Listing {
                    seller_id,
                    buyer_id,
                    duration,
                    good_id: integer("good_id", good_id)?,
                    qty: integer("qty", qty)?,
                    price_min: price("price_min", price_min)?,
                    price_max: price("price_max", price_max)?,
                    deleted_at: integer("deleted_at", deleted_at)?,
                })
            }
        };
        plan.record(Edit {
            kind,
            tick,
            position: None,
            value: Some(value),
        })?;
        Ok(Value::None)
    }
}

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
            let mut f = Proposal::direct(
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
    let mut fields = Fields::new();
    for (key, value) in value.entries()? {
        if fields.insert(read(&key)?, value).is_some() {
            return Err("重复计划字段".into());
        }
    }
    Ok(fields)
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

pub fn call(
    plan: &mut Plan,
    method: &str,
    args: &[Value],
    kw: &Keywords,
    units: Option<crate::actual::Units>,
) -> V {
    let Some(Value::Str(name)) = args.first() else {
        return Err("缺少队列名称".into());
    };
    let kind = queue(name)?;
    if method == "plan.ticks" && args.len() == 1 && kw.is_empty() {
        return view(&plan.ticks(kind)?);
    }
    if method != "plan.find" {
        plan.check_write(kind)?;
    }
    let tick = read(args.get(1).ok_or("缺少计划轮次")?)?;
    plan.check(kind, tick)?;
    let pos = &args[2..];
    let encode = |mut fields: Fields| -> Res<Fields> {
        if let Some(u) = units {
            for (key, value) in &mut fields {
                if let Some(f) = crate::units::plan_field(name, key) {
                    *value = u
                        .scalar(f, None, value.clone(), true)
                        .map_err(|e| format!("plan.{name}[{tick}][{key}]: {e}"))?;
                }
            }
        }
        Ok(fields)
    };
    let named: Fields = kw.iter().cloned().collect();
    if named.len() != kw.len() {
        return Err("重复计划字段".into());
    }
    let named = encode(named)?;
    if method == "plan.add" {
        let row = match pos {
            [] => named,
            [item] if kw.is_empty() => encode(mapping(item)?)?,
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
            named.iter().all(|(k, v)| {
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
                        let row =
                            Value::View(r.into_iter().map(|(k, v)| (Value::Str(k), v)).collect());
                        match (units, kind) {
                            (Some(u), Goods | Loans | Employment) => u.view("Fill", row),
                            (Some(u), GoodsOrders | LoanOrders | LaborOrders) => {
                                u.view("Listing", row)
                            }
                            _ => row,
                        }
                    })
                    .collect(),
            ))
        }
        ("plan.update", [changes]) => {
            let changes = encode(mapping(changes)?)?;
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{runtime::allocations, units::plan_field};

    #[test]
    fn bound_queues_borrow_names_and_match_dynamic_units() {
        let (batch, allocs, _) = allocations::measure(|| {
            Value::Plan
                .plan_queue("goods_orders")
                .unwrap()
                .get(&Value::Int(9))
                .unwrap()
        });
        assert_eq!(allocs, 0);
        assert_eq!(batch, Value::Batch("goods_orders".into(), 9));
        for (market, trade, orders) in [
            (TradeKind::Goods, "goods", "goods_orders"),
            (TradeKind::Loans, "loans", "loan_orders"),
            (TradeKind::Labor, "employment", "labor_orders"),
        ] {
            let (qty, price) = market.units();
            for queue in [trade, orders] {
                assert_eq!(plan_field(queue, "qty"), Some(qty));
            }
            assert_eq!(plan_field(trade, "price"), Some(price));
            for key in ["price_min", "price_max"] {
                assert_eq!(plan_field(orders, key), Some(price));
            }
        }
    }

    #[test]
    fn ids_require_in_range_integers_and_dynamic_fields_must_be_unique() {
        assert!(integer::<u32>("good_id", Value::Int(1i128 << 32)).is_err());
        assert!(integer::<u64>("order_id", Value::Int(-1)).is_err());
        assert!(integer::<u32>("entity_id", Value::Bool(true)).is_err());
        assert_eq!(
            integer::<u64>("order_id", Value::Int(u64::MAX.into())),
            Ok(u64::MAX)
        );
        let field = (Value::str("price"), Value::Int(1));
        let duplicate = Value::View(vec![field.clone(), field].into());
        assert_eq!(mapping(&duplicate), Err("重复计划字段".into()));
    }
}
