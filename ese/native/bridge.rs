//! Included by a generated Cargo project. No Python or dynamic library probing.
use crate::{
    numeric, program,
    runtime::{Host, Information, Keywords, Reader, Value, V},
};
use ese_native::{
    self as host,
    serde_json::{self, json},
    Context, Json, Program, Res,
};

fn json_value(x: &Value) -> Res<Json> {
    Ok(match x {
        Value::None => Json::Null,
        Value::Bool(b) => Json::Bool(*b),
        Value::Int(i) => json!(i),
        Value::Float(f) if f.is_finite() => json!(f),
        Value::Str(s) => Json::String(s.clone()),
        Value::Tuple(_) | Value::List(_) => {
            Json::Array(x.items()?.iter().map(json_value).collect::<Res<_>>()?)
        }
        Value::Map(_) | Value::View(_) | Value::Market { .. } => {
            let mut map = serde_json::Map::new();
            for (k, v) in x.entries()? {
                let key = match k {
                    Value::Str(s) => s,
                    Value::Int(i) => i.to_string(),
                    _ => return Err("内核映射键须为字符串或整数".into()),
                };
                if map.insert(key, json_value(&v)?).is_some() {
                    return Err("内核映射键重复".into());
                }
            }
            Json::Object(map)
        }
        _ => return Err("内核接口不支持此类型".into()),
    })
}

fn value(x: Json) -> V {
    convert(x, true)
}

fn market(prices: Json, fields: Json) -> V {
    Ok(Value::Market {
        prices: value(prices)?.freeze().into(),
        fields: value(fields)?.freeze().into(),
    })
}

fn published(data: host::Published) -> Value {
    Value::Published(Reader(std::rc::Rc::new(data)))
}

impl Information for host::Published {
    fn as_any(&self) -> &dyn std::any::Any {
        self
    }
    fn same(&self, other: &dyn std::any::Any) -> bool {
        other.downcast_ref::<Self>() == Some(self)
    }
    fn length(&self) -> Res<usize> {
        self.length()
    }
    fn read(&self, key: &Value) -> V {
        let field = match key {
            Value::Str(name) => self.field(name)?,
            _ => self.row(u64::try_from(key.integer()?).map_err(|_| "ID 超出范围")?)?,
        };
        match field {
            host::Field::Data(row) => Ok(value(row)?.freeze()),
            host::Field::Map(index) => Ok(published(index)),
            host::Field::Record(fields, name, index) => {
                let row = value(fields)?;
                row.assign(Value::str(name), published(index))?;
                Ok(row.freeze())
            }
        }
    }
    fn keys(&self) -> Res<Vec<Value>> {
        Ok(self
            .ids()?
            .into_iter()
            .map(|id| Value::Int(id.into()))
            .collect())
    }
    fn total(&self, field: &str, good_id: Option<u32>) -> Res<i128> {
        self.total(field, good_id)
    }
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
            Value::Map(std::rc::Rc::new(std::cell::RefCell::new(items)))
        }
    })
}

struct Invocation<'a, 'b> {
    ctx: &'a mut Context<'b>,
    state: Option<Value>,
}
impl Host for Invocation<'_, '_> {
    fn call(&mut self, name: &str, args: Vec<Value>, kw: Keywords) -> V {
        if name == "kernel.gi" {
            let edited = self
                .state
                .as_ref()
                .map(|s| json_value(&s.attr("gi")?))
                .transpose()?;
            return Ok(published(self.ctx.global(edited)?));
        }
        if name == "kernel.state" {
            if let Some(v) = &self.state {
                return Ok(v.clone());
            }
            // The editable state has the same string keys as the snapshot,
            // e.g. state["schedule"]["queues"]["11"]. Other views use numeric IDs.
            let v = convert(self.ctx.call(name, &[], &Default::default())?, false)?;
            self.state = Some(v.clone());
            return Ok(v);
        }
        if let Some(state) = &self.state {
            match name {
                "kernel.tick" => return state.attr("tick"),
                "kernel.mi" => {
                    return market(
                        json_value(&state.attr("mi")?)?,
                        json_value(&state.attr("market")?)?,
                    )
                }
                "kernel.gov" => {
                    let mut rules = state.attr("gov")?.entries()?;
                    rules.push((Value::str("tax_ratio"), state.attr("tax")?));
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
            return Ok(Value::Int(numeric::fixed(x, precision)?.into()));
        }
        // Serialization erases the distinction between an order view and a user-built copy.
        if matches!(name, "kernel.pricing" | "kernel.lending")
            && args
                .iter()
                .chain(kw.iter().map(|(_, v)| v))
                .any(|v| !matches!(v, Value::View(_)))
        {
            return Err("只能使用本次 market 的原始挂单".into());
        }
        let mut params = args.iter().map(json_value).collect::<Res<Vec<_>>>()?;
        let mut named = serde_json::Map::new();
        for (key, x) in kw {
            named.insert(key, json_value(&x)?);
        }
        if name == "kernel.switch" && self.state.is_some() {
            let current = self.ctx.call("kernel.mode", &[], &Default::default())?;
            if params.first().or_else(|| named.get("mode")) != Some(&current) {
                self.ctx
                    .edit_state(json_value(&self.state.take().unwrap())?)?;
            }
        }
        let fields: &[&str] = match name {
            "kernel.save_as" => &["path"],
            "kernel.pricing" | "kernel.lending" => &["buy", "sell"],
            "kernel.good.getLabelById" => &["good_id"],
            "kernel.good.getIdByLabel" => &["label_id"],
            _ => &[],
        };
        for &key in fields.iter().skip(params.len()) {
            params.push(named.remove(key).ok_or_else(|| format!("缺少参数 {key}"))?);
        }
        let result = self.ctx.call(name, &params, &named)?;
        if name == "kernel.plan" {
            Ok(Value::Plan)
        } else if name == "kernel.mi" {
            let [prices, fields] = serde_json::from_value(result).map_err(|_| "行情格式无效")?;
            market(prices, fields)
        } else if name == "kernel.gov" {
            convert(result, false)
        } else {
            value(result)
        }
    }
}

struct Strategies;
impl Program for Strategies {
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
    fn invoke(&self, ctx: &mut Context<'_>, name: &str, inputs: Vec<Json>) -> Res<Json> {
        let mut args = inputs.into_iter().map(value).collect::<Res<Vec<_>>>()?;
        let decide = ctx.entry == "decide";
        if decide {
            args.push(Value::Plan);
        }
        let mut call = Invocation { ctx, state: None };
        let result = program::invoke(&mut call, name, args).map_err(|e| format!("{name}: {e}"))?;
        if let Some(state) = call.state {
            call.ctx.edit_state(json_value(&state)?)?;
        }
        if decide {
            if let Value::Tuple(pair) = result {
                if let [Value::Plan, interval] = &pair[..] {
                    return json_value(interval);
                }
            }
            return Err("decide 必须返回 (plan, next_tick)".into());
        }
        if matches!(ctx.entry, "interrupt" | "terminate") {
            return Ok(Json::Null);
        }
        json_value(&result)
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
        Ok(report) => println!("{report}"),
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(1);
        }
    }
}
