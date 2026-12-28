//! 编译策略调用的值、容器与算术。函数体和控制流由转译器直接生成 Rust。
use std::cell::RefCell;
use std::cmp::Ordering;
use std::rc::Rc;

pub type V = Result<Value, String>;
pub type Keywords = Vec<(String, Value)>;

pub trait Host {
    fn call(&mut self, name: &str, args: Vec<Value>, kw: Keywords) -> V;
}

/// Access one row of a published world without materialising every other row.
pub trait Information {
    fn read(&self, key: &Value) -> V;
    fn keys(&self) -> Result<Vec<Value>, String>;
    fn length(&self) -> Result<usize, String>;
    fn as_any(&self) -> &dyn std::any::Any;
    fn same(&self, other: &dyn std::any::Any) -> bool;
    fn total(&self, field: &str, good_id: Option<u32>) -> Result<i128, String>;
}

#[derive(Clone)]
pub struct Reader(pub Rc<dyn Information>);

impl std::fmt::Debug for Reader {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("kernel.gi")
    }
}
impl PartialEq for Reader {
    fn eq(&self, other: &Self) -> bool {
        Rc::ptr_eq(&self.0, &other.0) || self.0.same(other.0.as_any())
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum Buffer {
    I(Vec<i64>),
    F(Vec<f64>),
}

#[derive(Clone, Debug, PartialEq)]
pub struct Array {
    pub shape: Vec<usize>,
    pub data: Buffer,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    None,
    Bool(bool),
    Int(i128),
    Float(f64),
    Str(String),
    Tuple(Vec<Value>),
    List(Rc<RefCell<Vec<Value>>>),
    Map(Rc<RefCell<Vec<(Value, Value)>>>),
    View(Rc<[(Value, Value)]>),
    // Only the host creates this variant, from maps already sorted by ID.
    Indexed(Rc<[(Value, Value)]>),
    Published(Reader),
    // Indexing and iteration retain the price mapping. Attributes expose all three markets.
    Market {
        prices: Rc<Value>,
        fields: Rc<Value>,
    },
    Plan,
    Queue(String),
    Batch(String, u32),
    Slice(Option<i64>, Option<i64>, Option<i64>),
    Array(Array),
}

const OVERFLOW: &str = "整数溢出";

fn normalized(n: usize, k: i128) -> Result<usize, String> {
    let k = if k < 0 { n as i128 + k } else { k };
    if k < 0 || k >= n as i128 {
        return Err("下标越界".into());
    }
    Ok(k as usize)
}

pub fn slice_indices(
    n: usize,
    start: Option<i64>,
    stop: Option<i64>,
    step: Option<i64>,
) -> Result<Vec<usize>, String> {
    let d = i128::from(step.unwrap_or(1));
    if d == 0 {
        return Err("切片步长不能为零".into());
    }
    let len = n as i128;
    let (lo, hi) = if d > 0 { (0, len) } else { (-1, len - 1) };
    let index = |v: i64| {
        let i = i128::from(v);
        (if i < 0 { len + i } else { i }).clamp(lo, hi)
    };
    let mut i = start.map(index).unwrap_or(if d > 0 { lo } else { hi });
    let end = stop.map(index).unwrap_or(if d > 0 { hi } else { lo });
    let mut result = Vec::new();
    while if d > 0 { i < end } else { i > end } {
        result.push(i as usize);
        i += d;
    }
    Ok(result)
}

pub fn slice(a: Value, b: Value, d: Value) -> V {
    fn part(value: Value) -> Result<Option<i64>, String> {
        if value == Value::None {
            return Ok(None);
        }
        Ok(Some(i64::try_from(value.integer()?).map_err(|_| OVERFLOW)?))
    }
    Ok(Value::Slice(part(a)?, part(b)?, part(d)?))
}

fn json_string(s: &str) -> String {
    let mut result = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => result.push_str("\\\""),
            '\\' => result.push_str("\\\\"),
            '\0'..='\u{1f}' => result.push_str(&format!("\\u{:04x}", c as u32)),
            _ => result.push(c),
        }
    }
    result.push('"');
    result
}
impl Value {
    pub fn str(s: &str) -> Self {
        Self::Str(s.to_owned())
    }
    pub fn list(items: Vec<Value>) -> Self {
        Self::List(Rc::new(RefCell::new(items)))
    }
    pub fn map(items: Vec<(Value, Value)>) -> Self {
        let mut entries = Vec::with_capacity(items.len());
        for (k, v) in items {
            set_key(&mut entries, k, v);
        }
        Self::Map(Rc::new(RefCell::new(entries)))
    }
    pub fn freeze(self) -> Self {
        match self {
            Self::Map(m) => Self::View(
                m.borrow()
                    .iter()
                    .cloned()
                    .map(|(k, v)| (k, v.freeze()))
                    .collect(),
            ),
            Self::List(v) => Self::Tuple(v.borrow().iter().cloned().map(Value::freeze).collect()),
            Self::Tuple(v) => Self::Tuple(v.into_iter().map(Value::freeze).collect()),
            x => x,
        }
    }
    pub fn integer(&self) -> Result<i128, String> {
        if let Self::Int(n) = self {
            Ok(*n)
        } else {
            Err("需要整数".into())
        }
    }
    pub fn number(&self) -> Result<f64, String> {
        match self {
            Self::Int(n) => Ok(*n as f64),
            Self::Float(x) if x.is_finite() => Ok(*x),
            _ => Err("需要有限数值".into()),
        }
    }
    pub fn truth(&self) -> Result<bool, String> {
        Ok(match self {
            Self::None => false,
            Self::Bool(x) => *x,
            Self::Int(x) => *x != 0,
            Self::Float(x) => *x != 0.0,
            Self::Str(s) => !s.is_empty(),
            Self::Tuple(x) => !x.is_empty(),
            Self::List(x) => !x.borrow().is_empty(),
            Self::Map(x) => !x.borrow().is_empty(),
            Self::View(x) | Self::Indexed(x) => !x.is_empty(),
            Self::Published(r) => r.0.length()? != 0,
            Self::Market { prices, .. } => return prices.truth(),
            Self::Array(_) => return Err("数组条件必须为单一布尔值".into()),
            _ => true,
        })
    }
    pub fn entries(&self) -> Result<Vec<(Value, Value)>, String> {
        match self {
            Self::Map(m) => Ok(m.borrow().clone()),
            Self::View(m) | Self::Indexed(m) => Ok(m.to_vec()),
            Self::Market { prices, .. } => prices.entries(),
            _ => Err("需要映射".into()),
        }
    }
    pub fn items(&self) -> Result<Vec<Value>, String> {
        Ok(match self {
            Self::Str(s) => s.chars().map(|x| Self::Str(x.to_string())).collect(),
            Self::Tuple(v) => v.clone(),
            Self::List(v) => v.borrow().clone(),
            Self::Map(m) => m.borrow().iter().map(|(k, _)| k.clone()).collect(),
            Self::View(m) | Self::Indexed(m) => m.iter().map(|(k, _)| k.clone()).collect(),
            Self::Published(r) => r.0.keys()?,
            Self::Market { prices, .. } => prices.items()?,
            Self::Array(a) => (0..a.shape[0])
                .map(|i| self.get(&Self::Int(i as i128)))
                .collect::<Result<_, _>>()?,
            _ => return Err("值不可迭代".into()),
        })
    }
    pub fn unpack(&self, n: usize) -> Result<Vec<Value>, String> {
        let values = self.items()?;
        if values.len() != n {
            return Err("解包长度不符".into());
        }
        Ok(values)
    }
    pub fn attr(&self, name: &str) -> V {
        match self {
            Self::Plan => Ok(Self::Queue(name.to_owned())),
            Self::Market { fields, .. } => fields.attr(name),
            Self::Array(a) if name == "shape" => Ok(Self::Tuple(
                a.shape.iter().map(|n| Self::Int(*n as i128)).collect(),
            )),
            Self::Array(_) if name == "T" => crate::numeric::call("T", vec![self.clone()], vec![]),
            _ => self.get(&Self::str(name)),
        }
    }
    pub fn get(&self, key: &Value) -> V {
        match self {
            Self::Array(a) if matches!(key, Self::Int(_)) => {
                let index = normalized(a.shape[0], key.integer()?)
                    .map_err(|_| "array index out of bounds")?;
                if a.shape.len() == 1 {
                    return Ok(match &a.data {
                        Buffer::I(x) => Self::Int(x[index].into()),
                        Buffer::F(x) => Self::Float(x[index]),
                    });
                }
                let width = a.shape[1];
                let row = index * width..(index + 1) * width;
                let data = match &a.data {
                    Buffer::I(x) => Buffer::I(x[row].to_vec()),
                    Buffer::F(x) => Buffer::F(x[row].to_vec()),
                };
                Ok(Self::Array(Array {
                    shape: vec![width],
                    data,
                }))
            }
            Self::Array(_) => crate::numeric::call("[]", vec![self.clone(), key.clone()], vec![]),
            Self::Queue(q) => {
                let tick = u32::try_from(key.integer()?).map_err(|_| "计划轮次须为正 u32")?;
                if tick == 0 {
                    return Err("计划轮次须为正 u32".into());
                }
                Ok(Self::Batch(q.clone(), tick))
            }
            Self::Map(m) => lookup(&m.borrow(), key),
            Self::View(m) => lookup(m, key),
            Self::Indexed(m) => {
                let id = key.integer()?;
                m.binary_search_by_key(&id, |(k, _)| match k {
                    Self::Int(i) => *i,
                    _ => unreachable!(),
                })
                .map(|i| m[i].1.clone())
                .map_err(|_| format!("找不到键 {key:?}"))
            }
            Self::Published(r) => r.0.read(key),
            Self::Market { prices, .. } => prices.get(key),
            Self::Tuple(v) if matches!(key, Self::Int(_)) => {
                Ok(v[normalized(v.len(), key.integer()?)?].clone())
            }
            Self::List(v) if matches!(key, Self::Int(_)) => {
                let items = v.borrow();
                Ok(items[normalized(items.len(), key.integer()?)?].clone())
            }
            _ => {
                let values = self.items()?;
                if let Self::Slice(a, b, d) = key {
                    let out: Vec<_> = slice_indices(values.len(), *a, *b, *d)?
                        .into_iter()
                        .map(|i| values[i].clone())
                        .collect();
                    return Ok(match self {
                        Self::Tuple(_) => Self::Tuple(out),
                        Self::Str(_) => Self::Str(
                            out.into_iter()
                                .map(|s| match s {
                                    Self::Str(s) => s,
                                    _ => unreachable!(),
                                })
                                .collect(),
                        ),
                        _ => Self::list(out),
                    });
                }
                Ok(values[normalized(values.len(), key.integer()?)?].clone())
            }
        }
    }
    pub fn assign(&self, key: Value, value: Value) -> Result<(), String> {
        match self {
            Self::List(v) => {
                let mut v = v.try_borrow_mut().map_err(|_| "重复修改容器")?;
                let i = normalized(v.len(), key.integer()?)?;
                v[i] = value;
            }
            Self::Map(m) => set_key(&mut m.borrow_mut(), key, value),
            _ => return Err("无法修改只读值".into()),
        }
        Ok(())
    }
    pub fn json(&self) -> Result<String, String> {
        Ok(match self {
            Self::None => "null".into(),
            Self::Bool(x) => x.to_string(),
            Self::Int(x) => x.to_string(),
            Self::Float(x) if x.is_finite() => format!("{x:?}"),
            Self::Str(s) => json_string(s),
            Self::Market { prices, .. } => prices.json()?,
            Self::Tuple(_) | Self::List(_) | Self::Array(_) => {
                let items = self
                    .items()?
                    .iter()
                    .map(Value::json)
                    .collect::<Result<Vec<_>, _>>()?;
                format!("[{}]", items.join(","))
            }
            Self::Map(_) | Self::View(_) | Self::Indexed(_) => {
                let mut pairs = Vec::new();
                for (k, v) in self.entries()? {
                    let name = match k {
                        Self::Str(s) => s,
                        _ => k.json()?,
                    };
                    pairs.push(format!("{}:{}", json_string(&name), v.json()?));
                }
                format!("{{{}}}", pairs.join(","))
            }
            _ => return Err("结果无法导出为 JSON".into()),
        })
    }
}

fn set_key(data: &mut Vec<(Value, Value)>, k: Value, v: Value) {
    if let Some((_, old)) = data.iter_mut().find(|(x, _)| x == &k) {
        *old = v;
    } else {
        data.push((k, v));
    }
}
fn lookup(items: &[(Value, Value)], key: &Value) -> V {
    items
        .iter()
        .find(|(k, _)| k == key)
        .map(|(_, v)| v.clone())
        .ok_or_else(|| format!("找不到键 {key:?}"))
}

pub fn unary(op: &str, x: Value) -> V {
    use Value::*;
    match (op, x) {
        ("not", a) => Ok(Bool(!a.truth()?)),
        ("-", Int(a)) => Ok(Int(a.checked_neg().ok_or(OVERFLOW)?)),
        ("-", Float(a)) => Ok(Float(-a)),
        ("-", a @ Array(_)) => binary("*", Int(-1), a),
        ("+", a @ (Float(_) | Int(_) | Array(_))) => Ok(a),
        _ => Err("一元运算的类型不匹配".into()),
    }
}

pub fn binary(op: &str, left: Value, right: Value) -> V {
    use Value::*;
    if matches!(left, Array(_)) || matches!(right, Array(_)) {
        return crate::numeric::call(op, vec![left, right], vec![]);
    }
    if op == "+" {
        match (&left, &right) {
            (Str(a), Str(b)) => return Ok(Str(format!("{a}{b}"))),
            (Tuple(_), Tuple(_)) => return Ok(Tuple([left.items()?, right.items()?].concat())),
            (List(_), List(_)) => return Ok(Value::list([left.items()?, right.items()?].concat())),
            _ => {}
        }
    }
    if let (Int(a), Int(b)) = (&left, &right) {
        if op != "/" {
            let (a, b) = (*a, *b);
            let value = match op {
                "+" => a.checked_add(b),
                "-" => a.checked_sub(b),
                "*" => a.checked_mul(b),
                "//" | "%" => {
                    if b == 0 {
                        return Err("除零".into());
                    }
                    let r = a.checked_rem(b).ok_or(OVERFLOW)?;
                    let floor = r != 0 && (a < 0) != (b < 0);
                    if op == "//" {
                        a.checked_div(b)
                            .and_then(|q| q.checked_sub(i128::from(floor)))
                    } else if floor {
                        r.checked_add(b)
                    } else {
                        Some(r)
                    }
                }
                _ => return Err("不支持的整数运算".into()),
            };
            return Ok(Int(value.ok_or(OVERFLOW)?));
        }
    }
    let (a, b) = (left.number()?, right.number()?);
    if matches!(op, "/" | "//" | "%") && b == 0.0 {
        return Err("除零".into());
    }
    let z = match op {
        "+" => a + b,
        "-" => a - b,
        "*" => a * b,
        "/" => a / b,
        "//" => (a / b).floor(),
        "%" => {
            let r = a % b;
            if r != 0.0 && (r < 0.0) != (b < 0.0) {
                r + b
            } else {
                r
            }
        }
        _ => return Err("不支持的数值运算".into()),
    };
    if !z.is_finite() {
        return Err("非有限浮点数".into());
    }
    Ok(Float(z))
}

fn ordering(a: &Value, b: &Value) -> Result<Ordering, String> {
    match (a, b) {
        (Value::Str(x), Value::Str(y)) => Ok(x.cmp(y)),
        (Value::Int(x), Value::Int(y)) => Ok(x.cmp(y)),
        _ => a
            .number()?
            .partial_cmp(&b.number()?)
            .ok_or_else(|| "不可比较".into()),
    }
}

pub fn compare(op: &str, a: &Value, b: &Value) -> Result<bool, String> {
    let eq = || -> Result<bool, String> {
        match (a, b) {
            (Value::Market { prices, .. }, other) | (other, Value::Market { prices, .. }) => {
                let Ok(rows) = other.entries() else {
                    return Ok(false);
                };
                Ok(prices.entries()?.len() == rows.len()
                    && rows.iter().all(|(k, v)| prices.get(k).as_ref() == Ok(v)))
            }
            (Value::Int(_), Value::Float(_)) | (Value::Float(_), Value::Int(_)) => {
                Ok(ordering(a, b)?.is_eq())
            }
            _ => Ok(a == b),
        }
    };
    Ok(match op {
        "==" | "is" => eq()?,
        "!=" | "is not" => !eq()?,
        "<" => ordering(a, b)?.is_lt(),
        ">" => ordering(a, b)?.is_gt(),
        "<=" => ordering(a, b)?.is_le(),
        ">=" => ordering(a, b)?.is_ge(),
        "in" | "not in" => {
            let has = if matches!(b, Value::Indexed(_)) {
                b.get(a).is_ok()
            } else if let (Value::Str(x), Value::Str(y)) = (a, b) {
                y.contains(x)
            } else {
                b.items()?.contains(a)
            };
            has == (op == "in")
        }
        _ => return Err("比较运算符无效".into()),
    })
}

/// for range(...) 直接推进游标，提前退出时不用生成剩余整数。
pub fn range_values(args: Vec<Value>) -> Result<impl Iterator<Item = Value>, String> {
    let mut i = if args.len() > 1 {
        args[0].integer()?
    } else {
        0
    };
    let end = args[usize::from(args.len() > 1)].integer()?;
    let step = if args.len() == 3 {
        args[2].integer()?
    } else {
        1
    };
    if step == 0 {
        return Err("range 步长不能为零".into());
    }
    Ok(std::iter::from_fn(move || {
        if (step > 0 && i >= end) || (step < 0 && i <= end) {
            return None;
        }
        let x = Value::Int(i);
        // 若下一项越出 i128，必然也已经越过 end。
        i = i.checked_add(step).unwrap_or(end);
        Some(x)
    }))
}

pub fn builtin(name: &str, mut args: Vec<Value>) -> V {
    use Value::*;
    Ok(match name {
        "len" => Int(match &args[0] {
            Str(s) => s.chars().count(),
            List(v) => v.borrow().len(),
            Tuple(v) => v.len(),
            Map(m) => m.borrow().len(),
            View(m) | Indexed(m) => m.len(),
            Published(r) => r.0.length()?,
            Market { prices, .. } => return builtin("len", vec![prices.as_ref().clone()]),
            Array(a) => a.shape[0],
            _ => return Err("此值没有长度".into()),
        } as i128),
        "min" | "max" => {
            let items = if args.len() == 1 {
                args[0].items()?
            } else {
                args
            };
            let mut iter = items.into_iter();
            let mut best = iter.next().ok_or("空序列不能取最值")?;
            for x in iter {
                if ordering(&x, &best)?
                    == if name == "min" {
                        Ordering::Less
                    } else {
                        Ordering::Greater
                    }
                {
                    best = x;
                }
            }
            best
        }
        "sum" => {
            let init = if args.len() == 2 {
                args.pop().unwrap()
            } else {
                Int(0)
            };
            args[0]
                .items()?
                .into_iter()
                .try_fold(init, |a, b| binary("+", a, b))?
        }
        "range" => Tuple(range_values(args)?.collect()),
        "enumerate" => {
            let base = if args.len() == 2 {
                args[1].integer()?
            } else {
                0
            };
            let mut pairs = vec![];
            for (i, x) in args[0].items()?.into_iter().enumerate() {
                pairs.push(Tuple(vec![
                    Int(base.checked_add(i as i128).ok_or(OVERFLOW)?),
                    x,
                ]));
            }
            Tuple(pairs)
        }
        _ => return Err(format!("未知内置函数 {name}")),
    })
}

pub fn method(
    host: &mut dyn Host,
    receiver: Value,
    name: &str,
    mut args: Vec<Value>,
    kw: Keywords,
) -> V {
    match receiver {
        Value::Published(r) if name == "total" => {
            let [Value::Str(field)] = &args[..] else {
                return Err("total 需要统计字段名".into());
            };
            let good = match &kw[..] {
                [] => None,
                [(name, id)] if name == "good_id" => {
                    Some(u32::try_from(id.integer()?).map_err(|_| "商品 ID 超出范围")?)
                }
                _ => return Err("total 只接受 good_id 关键字".into()),
            };
            Ok(Value::Int(r.0.total(field, good)?))
        }
        Value::List(v) if name == "append" && args.len() == 1 && kw.is_empty() => {
            v.borrow_mut().push(args.pop().unwrap());
            Ok(Value::None)
        }
        Value::Queue(q) if name == "ticks" => host
            .call("plan.ticks", vec![Value::Str(q)], kw)
            .map(Value::freeze),
        Value::Batch(q, t) if matches!(name, "find" | "add" | "update" | "delete") => {
            let mut full = vec![Value::Str(q), Value::Int(t.into())];
            full.extend(args);
            host.call(&format!("plan.{name}"), full, kw)
                .map(Value::freeze)
        }
        _ => Err(format!("此值不支持方法 {name}")),
    }
}

pub fn kernel(host: &mut dyn Host, name: &str, args: Vec<Value>, kw: Keywords) -> V {
    let x = host.call(name, args, kw)?;
    Ok(match name {
        // Catalogue queries return detached lists, not handles to the index.
        "kernel.state" | "kernel.good.getLabelById" | "kernel.good.getIdByLabel" => x,
        _ => x.freeze(),
    })
}
