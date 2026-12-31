//! Included by a generated Cargo project. No Python or dynamic library probing.
use crate::{
    numeric, program,
    runtime::{Host, Keywords, Value, V},
};
use ese_native::{self as host, json_value, Context, Json, Program, Res};

fn value(x: Json) -> V {
    convert(x, true)
}

fn market(prices: Json, fields: Json) -> V {
    Ok(Value::Market {
        prices: value(prices)?.freeze().into(),
        fields: value(fields)?.freeze().into(),
    })
}

fn convert(x: Json, numeric_ids: bool) -> V {
    Ok(match x {
        Json::Null => Value::None,
        Json::Bool(b) => Value::Bool(b),
        Json::String(s) => Value::Str(s),
        Json::Number(n) => {
            if let Some(i) = n.as_i128() {
                Value::Int(i)
            } else {
                Value::Float(n.as_f64().ok_or("浮点数越界")?)
            }
        }
        Json::Array(a) => Value::list(
            a.into_iter()
                .map(|v| convert(v, numeric_ids))
                .collect::<Res<_>>()?,
        ),
        Json::Object(m) => {
            let mut items = Vec::with_capacity(m.len());
            let mut numeric = true;
            for (k, v) in m {
                let key = match k.parse::<u64>() {
                    Ok(n) if numeric_ids && n.to_string() == k => Value::Int(n.into()),
                    _ => {
                        numeric = false;
                        Value::Str(k)
                    }
                };
                items.push((key, convert(v, numeric_ids)?));
            }
            // JSON's string ordering differs for IDs like 2 and 10.
            if numeric {
                items.sort_unstable_by_key(|(k, _)| k.integer().unwrap());
            }
            // JSON object keys are already unique. Re-inserting them into the
            // strategy's ordered map would repeatedly scan all earlier IDs.
            Value::unique_map(items)
        }
    })
}

struct Invocation<'a, 'b> {
    ctx: &'a mut Context<'b>,
    state: Option<Value>,
    orders: Option<Value>,
}
impl Host for Invocation<'_, '_> {
    fn constant(&self, slot: usize, rate: bool, explicit: bool) -> Option<Value> {
        self.ctx.constant(slot, rate, explicit)
    }

    fn add(&mut self, batch: Value, instruction: host::values::DirectInstruction) -> V {
        self.ctx.add(batch, instruction)
    }

    fn call(&mut self, name: &str, args: Vec<Value>, kw: Keywords) -> V {
        if name == "kernel.orders" {
            if let Some(orders) = &self.orders {
                return Ok(orders.clone());
            }
            let orders = self.ctx.call(name, &args, &kw)?;
            self.orders = Some(orders.clone());
            return Ok(orders);
        }
        if name == "kernel.orders.clear" {
            // A local alias must refer to this invocation's original handle.
            // Equal fields or a shared stage snapshot do not grant access.
            match (&self.orders, args.as_slice()) {
                (Some(Value::View(handle)), [Value::View(receiver)])
                    if std::rc::Rc::ptr_eq(handle, receiver) =>
                {
                    return self.ctx.call(name, &[], &kw);
                }
                _ => return Err("只能清空本次 allocate 的申报".into()),
            }
        }
        if self.state.is_none() && (name == "kernel.state" || self.ctx.has_edits()) {
            self.state = Some(self.ctx.editable()?);
        }
        if name == "kernel.gi" {
            let edited = self
                .state
                .as_ref()
                .map(|s| json_value(&s.attr("gi")?))
                .transpose()?;
            let data = self.ctx.global(edited)?;
            return self.ctx.project_edited("gi", data, self.state.as_ref());
        }
        if let Some(state) = &self.state {
            match name {
                "kernel.state" => return self.ctx.project("Snapshot", state.clone()),
                "kernel.mi" => {
                    return self.ctx.project_edited(
                        "mi",
                        market(
                            json_value(&state.attr("mi")?)?,
                            json_value(&state.attr("market")?)?,
                        )?,
                        Some(state),
                    )
                }
                "kernel.gov" => {
                    let mut rules = state.attr("gov")?.entries()?;
                    rules.push((
                        Value::str("tax_ratio"),
                        Value::Tuple(state.attr("tax")?.items()?),
                    ));
                    return Ok(Value::map(rules));
                }
                _ => {}
            }
        }
        if name == "kernel.fixed" {
            let get = |key: &str| kw.iter().find(|(s, _)| s == key).map(|(_, v)| v);
            let x = args.first().or_else(|| get("x")).ok_or("缺少数值")?;
            let Some(Value::Str(k)) = get("precision") else {
                return Err("缺少精度".into());
            };
            // An interrupt may have edited the world definition earlier in this very macro.
            let precision = if let Some(state) = &self.state {
                let field = match k.as_str() {
                    "p" => "precision",
                    "r" => "rate_precision",
                    _ => return Err("precision 须为 p 或 r".into()),
                };
                let digits = state
                    .attr("business")?
                    .attr("definition")?
                    .attr(field)?
                    .integer()?;
                u32::try_from(digits).map_err(|_| "世界精度无效")?
            } else {
                self.ctx.precision(k)?
            };
            return Ok(self.ctx.fixed(numeric::fixed(x, precision)?, precision));
        }
        let mut params = args;
        let mut named = kw;
        let fields: &[&str] = match name {
            "kernel.save_as" => &["path"],
            "kernel.pricing" | "kernel.lending" => &["buy", "sell"],
            "kernel.good.getLabelById" => &["good_id"],
            "kernel.good.getIdByLabel" => &["label_id"],
            _ => &[],
        };
        for &key in fields.iter().skip(params.len()) {
            let i = named
                .iter()
                .position(|(k, _)| k == key)
                .ok_or_else(|| format!("缺少参数 {key}"))?;
            params.push(named.remove(i).1);
        }
        if !fields.is_empty() && (!named.is_empty() || params.len() != fields.len()) {
            return Err(format!("{name} 参数无效"));
        }
        self.ctx.call(name, &params, &named)
    }
}

struct Strategies;
impl Program for Strategies {
    fn constants(&self, actual: bool) -> Vec<(Value, bool, bool)> {
        program::constants(actual)
    }
    fn entries(&self) -> &'static [&'static str] {
        program::FUNCTIONS
    }
    fn decisions(&self) -> &'static [host::Rule] {
        program::DECISIONS
    }
    fn priority(&self) -> &'static [(u32, u64)] {
        program::PRIORITY
    }
    fn macros(&self) -> &'static [host::Macro] {
        program::MACROS
    }
    fn fields(&self, name: &str, arg: usize) -> Option<&'static [&'static str]> {
        program::fields(name, arg)
    }
    fn invoke(&self, ctx: &mut Context<'_>, name: &str, mut args: Vec<Value>) -> V {
        let decide = ctx.entry == "decide";
        if decide {
            args.push(Value::Plan);
        }
        let mut call = Invocation {
            ctx,
            state: None,
            orders: None,
        };
        let result = program::invoke(&mut call, name, args).map_err(|e| format!("{name}: {e}"))?;
        if decide {
            if let Value::Tuple(pair) = result {
                if let [Value::Plan, interval] = &pair[..] {
                    return Ok(interval.clone());
                }
            }
            return Err("decide 必须返回 (plan, next_tick)".into());
        }
        if matches!(ctx.entry, "interrupt" | "terminate") {
            return Ok(Value::None);
        }
        Ok(result)
    }
}

pub fn main() {
    match host::Options::parse(std::env::args().skip(1)).and_then(|options| {
        if options.control_stdin {
            let request = options.interrupt_requested.clone();
            std::thread::spawn(move || {
                for line in std::io::stdin().lines().map_while(Result::ok) {
                    if line.trim() == "interrupt" {
                        request.store(true, std::sync::atomic::Ordering::Relaxed);
                    }
                }
            });
        }
        host::run(&Strategies, options)
    }) {
        Ok(report) if !report.is_null() => println!("{report}"),
        Ok(_) => {}
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(if message.starts_with("CONTROL_IO ") {
                3
            } else {
                1
            });
        }
    }
}
