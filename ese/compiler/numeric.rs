// 仅用 Rust 标准库和行优先数组。Cargo 项目由 numeric.py 按调用生成。
use super::runtime::{slice_indices, Array, Buffer, Value, V};

type Res<T> = Result<T, String>;
const OVERFLOW: &str = "int64 overflow";
const DIM: &str = "array dimension mismatch";
const NUMBER: &str = "expected an int64 or float64 value";

fn finite(x: f64) -> Res<f64> {
    if x.is_finite() {
        Ok(x)
    } else {
        Err("non-finite number".into())
    }
}

fn integer(x: i128) -> Res<i64> {
    x.try_into().map_err(|_| OVERFLOW.to_owned())
}

// 直接拆解 binary64。5^38 * 有效位最多 142 位，用高 128 位和低 64 位保存。
// 最后移位时只舍入一次，避免先乘 10^d 得到另一个浮点数。
pub fn fixed(x: &Value, precision: u32) -> Res<i64> {
    if precision > 38 {
        return Err("precision exceeds 38".into());
    }
    let x = match x {
        Value::Int(n) => return integer(n.checked_mul(10_i128.pow(precision)).ok_or(OVERFLOW)?),
        Value::Float(f) => finite(*f)?,
        _ => return Err(NUMBER.into()),
    };
    let bits = x.to_bits();
    let exp = ((bits >> 52) & 2047) as i32;
    let mantissa = (bits & ((1u64 << 52) - 1)) | (u64::from(exp != 0) << 52);
    let pow = 5u128.pow(precision);
    let product = u128::from(pow as u64) * u128::from(mantissa);
    let hi = (pow >> 64) * u128::from(mantissa) + (product >> 64);
    let lo = u128::from(product as u64);
    let shift = 1075 - exp.max(1) - precision as i32;
    let limit = i64::MAX as u128 + u128::from(x.is_sign_negative());
    let magnitude = if shift <= 0 {
        if hi != 0 || -shift >= 64 || lo > limit >> -shift {
            return Err(OVERFLOW.into());
        }
        lo << -shift
    } else if shift >= 192 {
        0
    } else {
        // q 为截断整数，half 记录首个小数位，sticky 记录更低位是否非零。
        let (whole, n, tail) = if shift > 64 {
            (hi, shift - 64, lo != 0)
        } else {
            if hi >> 64 != 0 {
                return Err(OVERFLOW.into());
            }
            ((hi << 64) | lo, shift, false)
        };
        let q = whole >> n;
        let half = 1u128 << (n - 1);
        let sticky = tail || whole & (half - 1) != 0;
        q + u128::from(whole & half != 0 && (sticky || q & 1 != 0))
    };
    if magnitude > limit {
        return Err(OVERFLOW.into());
    }
    Ok(if x.is_sign_negative() {
        -(magnitude as i128)
    } else {
        magnitude as i128
    } as i64)
}

#[derive(Clone, Copy)]
enum Scalar {
    I(i64),
    F(f64),
}

impl Scalar {
    fn parse(x: &Value) -> Res<Self> {
        match x {
            Value::Int(i) => Ok(Self::I(integer(*i)?)),
            Value::Float(f) => Ok(Self::F(finite(*f)?)),
            _ => Err(NUMBER.into()),
        }
    }
    fn float(self) -> f64 {
        match self {
            Self::I(x) => x as f64,
            Self::F(x) => x,
        }
    }
    fn int(self) -> Res<i64> {
        match self {
            Self::I(x) => Ok(x),
            Self::F(x) if x >= i64::MIN as f64 && x < -(i64::MIN as f64) => Ok(x as i64),
            _ => Err(OVERFLOW.into()),
        }
    }
    fn value(self) -> Value {
        match self {
            Self::I(i) => Value::Int(i.into()),
            Self::F(f) => Value::Float(f),
        }
    }
    fn binary(self, op: &str, other: Self) -> Res<Self> {
        if let (Self::I(a), Self::I(b)) = (self, other) {
            if op != "/" {
                return Ok(Self::I(
                    match op {
                        "+" => a.checked_add(b),
                        "-" => a.checked_sub(b),
                        "*" => a.checked_mul(b),
                        "min" => Some(a.min(b)),
                        "max" => Some(a.max(b)),
                        _ => return Err(format!("unknown integer operator {op}")),
                    }
                    .ok_or(OVERFLOW)?,
                ));
            }
        }
        let (a, b) = (self.float(), other.float());
        let value = match op {
            "+" => a + b,
            "-" => a - b,
            "*" => a * b,
            "/" if b == 0.0 => return Err("division by zero".into()),
            "/" => a / b,
            "min" => a.min(b),
            "max" => a.max(b),
            _ => return Err(format!("unknown float operator {op}")),
        };
        Ok(Self::F(finite(value)?))
    }
}

fn count(shape: &[usize]) -> Res<usize> {
    // An empty axis must not hide another axis too large for a slice of 64-bit values.
    if shape
        .iter()
        .any(|&k| k > isize::MAX as usize / std::mem::size_of::<i64>())
    {
        return Err(DIM.to_owned());
    }
    shape
        .iter()
        .try_fold(1usize, |n, &k| n.checked_mul(k).ok_or(DIM.to_owned()))
}
fn reserve<T>(n: usize) -> Res<Vec<T>> {
    let mut data = vec![];
    data.try_reserve_exact(n)
        .map_err(|_| "array allocation failed")?;
    Ok(data)
}
fn floating(a: &Array) -> bool {
    matches!(a.data, Buffer::F(_))
}
fn at(a: &Array, i: usize) -> Scalar {
    match &a.data {
        Buffer::I(data) => Scalar::I(data[i]),
        Buffer::F(data) => Scalar::F(data[i]),
    }
}
fn collect(shape: Vec<usize>, float: bool, mut get: impl FnMut(usize) -> Res<Scalar>) -> V {
    if shape.is_empty() {
        return Ok(get(0)?.value());
    }
    let len = count(&shape)?;
    let data = if float {
        let mut data = reserve(len)?;
        for i in 0..len {
            data.push(finite(get(i)?.float())?);
        }
        Buffer::F(data)
    } else {
        let mut data = reserve(len)?;
        for i in 0..len {
            data.push(get(i)?.int()?);
        }
        Buffer::I(data)
    };
    Ok(Value::Array(Array { shape, data }))
}
fn sequence(x: &Value) -> Res<Vec<Value>> {
    match x {
        Value::Tuple(xs) => Ok(xs.clone()),
        Value::List(xs) => Ok(xs.borrow().clone()),
        _ => Err("expected list or tuple".into()),
    }
}
fn array(x: &Value, dtype: Option<bool>) -> V {
    if let Value::Array(a) = x {
        return collect(a.shape.clone(), dtype.unwrap_or(floating(a)), |i| {
            Ok(at(a, i))
        });
    }
    let mut data = sequence(x)?;
    let mut shape = vec![data.len()];
    if matches!(data.first(), Some(Value::List(_) | Value::Tuple(_))) {
        let m = sequence(&data[0])?.len();
        shape.push(m);
        let mut values = reserve(count(&shape)?)?;
        for row in data {
            let row = sequence(&row)?;
            if row.len() != m {
                return Err(DIM.into());
            }
            values.extend(row);
        }
        data = values;
    }
    let float = dtype
        .unwrap_or_else(|| data.is_empty() || data.iter().any(|x| matches!(x, Value::Float(_))));
    collect(shape, float, |i| Scalar::parse(&data[i]))
}
fn operand(x: Value) -> Res<Array> {
    let a = match x {
        Value::Array(a) => a,
        Value::List(_) | Value::Tuple(_) => match array(&x, None)? {
            Value::Array(a) => a,
            _ => return Err(DIM.into()),
        },
        _ => {
            let data = match Scalar::parse(&x)? {
                Scalar::I(i) => Buffer::I(vec![i]),
                Scalar::F(f) => Buffer::F(vec![f]),
            };
            Array {
                shape: vec![],
                data,
            }
        }
    };
    let len = match &a.data {
        Buffer::I(data) => data.len(),
        Buffer::F(data) => {
            if data.iter().any(|x| !x.is_finite()) {
                return Err("non-finite number".into());
            }
            data.len()
        }
    };
    if a.shape.len() > 2 || count(&a.shape)? != len {
        return Err(DIM.into());
    }
    Ok(a)
}
fn dimension(x: &Value) -> Res<usize> {
    match x {
        Value::Int(n) => usize::try_from(*n).map_err(|_| DIM.into()),
        _ => Err(DIM.into()),
    }
}
fn fill(name: &str, dims: &Value, float: bool) -> V {
    let shape = match (name, dims) {
        ("eye", n) => vec![dimension(n)?; 2],
        (_, Value::Int(_)) => vec![dimension(dims)?],
        _ => sequence(dims)?
            .iter()
            .map(dimension)
            .collect::<Res<Vec<_>>>()?,
    };
    if !(1..=2).contains(&shape.len()) {
        return Err(DIM.into());
    }
    let cols = shape[0];
    collect(shape, float, |i| {
        Ok(Scalar::I(i64::from(
            name == "ones" || name == "eye" && i / cols == i % cols,
        )))
    })
}

fn elementwise(op: &str, a: &Array, b: &Array) -> V {
    let dims = |x: &Array| match x.shape.as_slice() {
        [r, c] => (*r, *c),
        [c] => (1, *c),
        _ => (1, 1),
    };
    let combine = |x, y| match (x, y) {
        (1, n) | (n, 1) => Ok(n),
        _ if x == y => Ok(x),
        _ => Err("broadcast dimension mismatch"),
    };
    let ((ar, ac), (br, bc)) = (dims(a), dims(b));
    let (r, c) = (combine(ar, br)?, combine(ac, bc)?);
    let shape = match a.shape.len().max(b.shape.len()) {
        0 => vec![],
        1 => vec![c],
        _ => vec![r, c],
    };
    collect(shape, op == "/" || floating(a) || floating(b), |i| {
        let pos = |rows, cols| ((i / c) % rows) * cols + (i % c) % cols;
        at(a, pos(ar, ac)).binary(op, at(b, pos(br, bc)))
    })
}

fn matmul(a: &Array, b: &Array) -> V {
    let (r, k) = match a.shape.as_slice() {
        [r, k] => (*r, *k),
        [k] => (1, *k),
        _ => return Err(DIM.into()),
    };
    let c = match b.shape.as_slice() {
        [n, c] if *n == k => *c,
        [n] if *n == k => 1,
        _ => return Err(DIM.into()),
    };
    let mut shape = vec![];
    if a.shape.len() == 2 {
        shape.push(r);
    }
    if b.shape.len() == 2 {
        shape.push(c);
    }
    let float = floating(a) || floating(b);
    collect(shape, float, |i| {
        let mut sum = if float { Scalar::F(0.) } else { Scalar::I(0) };
        for j in 0..k {
            let product = at(a, (i / c) * k + j).binary("*", at(b, j * c + i % c))?;
            sum = sum.binary("+", product)?;
        }
        Ok(sum)
    })
}

fn transpose(a: Array) -> V {
    match a.shape.as_slice() {
        [r, c] => collect(vec![*c, *r], floating(&a), |i| {
            Ok(at(&a, (i % r) * c + i / r))
        }),
        [_] => Ok(Value::Array(a)),
        _ => Err(DIM.into()),
    }
}

fn index(x: &Value, size: usize) -> Res<usize> {
    match x {
        Value::Int(i) => {
            let p = if *i < 0 { i + size as i128 } else { *i };
            if p < 0 || p >= size as i128 {
                Err("array index out of bounds".into())
            } else {
                Ok(p as usize)
            }
        }
        _ => Err("array index must be integer".into()),
    }
}
fn subscript(a: &Array, key: Value) -> V {
    let mut keys = match key {
        Value::Tuple(keys) => keys,
        _ => vec![key],
    };
    if keys.len() > a.shape.len() {
        return Err(DIM.into());
    }
    keys.resize(a.shape.len(), Value::Slice(None, None, None));
    let mut shape = vec![];
    let mut axes = vec![];
    for (key, &n) in keys.into_iter().zip(&a.shape) {
        match key {
            Value::Slice(start, stop, step) => {
                let indices = slice_indices(n, start, stop, step)?;
                shape.push(indices.len());
                axes.push(indices);
            }
            _ => axes.push(vec![index(&key, n)?]),
        }
    }
    collect(shape, floating(a), |i| {
        let src = match axes.as_slice() {
            [rows, cols] => rows[i / cols.len()] * a.shape[1] + cols[i % cols.len()],
            [rows] => rows[i],
            _ => return Err(DIM.into()),
        };
        Ok(at(a, src))
    })
}

fn reduce(op: &str, a: &Array, axis: &Value) -> V {
    if a.shape.is_empty() {
        return Err(DIM.into());
    }
    let (shape, width, stride) = if matches!(axis, Value::None) {
        (vec![], count(&a.shape)?, 1)
    } else {
        let axis = index(axis, a.shape.len()).map_err(|_| "invalid reduction axis")?;
        let mut shape = a.shape.clone();
        let width = shape.remove(axis);
        let stride = if axis == 0 {
            shape.first().copied().unwrap_or(1)
        } else {
            1
        };
        (shape, width, stride)
    };
    if width == 0 && op != "sum" {
        return Err("empty reduction".into());
    }
    let float = floating(a) || op == "mean";
    collect(shape, float, |i| {
        let start = if stride == 1 { i * width } else { i };
        let mut sum = if float { Scalar::F(0.) } else { Scalar::I(0) };
        for j in 0..width {
            let x = at(a, start + j * stride);
            sum = match op {
                "sum" | "mean" => sum.binary("+", x)?,
                _ if j == 0 => x,
                _ => sum.binary(op, x)?,
            };
        }
        if op == "mean" {
            sum.binary("/", Scalar::F(width as f64))
        } else {
            Ok(sum)
        }
    })
}

// 每步乘、减分别检查，按行号升序找主元，只在严格更大时替换。
fn solve(a: &Array, b: Option<&Array>) -> V {
    let n = match a.shape.as_slice() {
        [n, k] if n == k && *n > 0 => *n,
        _ => return Err(DIM.into()),
    };
    let shape = b.map_or_else(|| a.shape.clone(), |x| x.shape.clone());
    let m = match shape.as_slice() {
        [r, c] if *r == n => *c,
        [r] if *r == n => 1,
        _ => return Err(DIM.into()),
    };
    let mut left = reserve(n * n)?;
    let mut rhs = reserve(count(&shape)?)?;
    for i in 0..n * n {
        left.push(at(a, i).float());
    }
    for i in 0..n * m {
        rhs.push(match b {
            Some(x) => at(x, i).float(),
            None if i / n == i % n => 1.,
            None => 0.,
        });
    }
    for k in 0..n {
        let mut pivot = k;
        for r in k + 1..n {
            if left[r * n + k].abs() > left[pivot * n + k].abs() {
                pivot = r;
            }
        }
        if left[pivot * n + k] == 0. {
            return Err("singular matrix".into());
        }
        if pivot != k {
            for j in k..n {
                left.swap(k * n + j, pivot * n + j);
            }
            for j in 0..m {
                rhs.swap(k * m + j, pivot * m + j);
            }
        }
        for r in k + 1..n {
            let factor = finite(left[r * n + k] / left[k * n + k])?;
            for j in k + 1..n {
                let term = finite(factor * left[k * n + j])?;
                left[r * n + j] = finite(left[r * n + j] - term)?;
            }
            for j in 0..m {
                let term = finite(factor * rhs[k * m + j])?;
                rhs[r * m + j] = finite(rhs[r * m + j] - term)?;
            }
        }
    }
    for r in (0..n).rev() {
        for col in 0..m {
            let mut value = rhs[r * m + col];
            for k in r + 1..n {
                let term = finite(left[r * n + k] * rhs[k * m + col])?;
                value = finite(value - term)?;
            }
            rhs[r * m + col] = finite(value / left[r * n + r])?;
        }
    }
    Ok(Value::Array(Array {
        shape,
        data: Buffer::F(rhs),
    }))
}

fn arguments(names: &[&str], args: Vec<Value>, kw: Vec<(String, Value)>) -> Res<(Value, Value)> {
    if args.len() > names.len() {
        return Err("too many numeric arguments".into());
    }
    let mut slots = [None, None];
    for (i, v) in args.into_iter().enumerate() {
        slots[i] = Some(v);
    }
    for (key, v) in kw {
        let i = names
            .iter()
            .position(|x| *x == key)
            .ok_or_else(|| format!("unsupported argument {key}"))?;
        if slots[i].replace(v).is_some() {
            return Err(format!("duplicate argument {key}"));
        }
    }
    let [x, y] = slots;
    Ok((
        x.ok_or("missing numeric argument")?,
        y.unwrap_or(Value::None),
    ))
}

pub fn call(name: &str, args: Vec<Value>, kw: Vec<(String, Value)>) -> V {
    let op = match name {
        "+" | "-" | "*" | "/" | "@" | "T" | "[]" => name,
        // NUMERIC_NAMES_BEGIN
        "numpy.array" | "numpy.zeros" | "numpy.ones" | "numpy.eye" | "numpy.sum" | "numpy.min"
        | "numpy.max" | "numpy.mean" | "numpy.linalg.solve" | "numpy.linalg.inv" => {
            name.rsplit('.').next().unwrap()
        }
        // NUMERIC_NAMES_END
        _ => return Err(format!("unmapped numeric operation {name}")),
    };
    let names: &[&str] = match op {
        "array" => &["data", "dtype"],
        "zeros" | "ones" => &["shape", "dtype"],
        "eye" => &["n", "dtype"],
        "sum" | "mean" | "min" | "max" => &["a", "axis"],
        "solve" => &["a", "b"],
        "inv" | "T" => &["a"],
        _ => &["a", "b"],
    };
    let (x, y) = arguments(names, args, kw)?;
    match op {
        "array" | "zeros" | "ones" | "eye" => {
            let dtype = match &y {
                Value::None => None,
                Value::Str(s) if s == "int64" => Some(false),
                Value::Str(s) if s == "float64" => Some(true),
                _ => return Err("dtype must be int64 or float64".into()),
            };
            if op == "array" {
                array(&x, dtype)
            } else {
                fill(op, &x, dtype.unwrap_or(true))
            }
        }
        "+" | "-" | "*" | "/" => elementwise(op, &operand(x)?, &operand(y)?),
        "@" => matmul(&operand(x)?, &operand(y)?),
        "T" => transpose(operand(x)?),
        "[]" => subscript(&operand(x)?, y),
        "sum" | "mean" | "min" | "max" => reduce(op, &operand(x)?, &y),
        "solve" => solve(&operand(x)?, Some(&operand(y)?)),
        "inv" => solve(&operand(x)?, None),
        _ => Err(format!("unmapped numeric operation {name}")),
    }
}
