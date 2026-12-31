//! Actual values in a compiled strategy. Projections retain the selected
//! version of the record. They never write back through a read-only handle.
use crate::{
    units::{decimal, factor, field, Field, POW10},
    values::{self, Information, Reader, Value, V},
    Res,
};
use num_rational::BigRational;
use num_traits::{ToPrimitive, Zero};
use std::{cmp::Ordering, rc::Rc};

/// Keep a read in its original representation until arithmetic requires a
/// fraction. In particular, an exact read/write never allocates a BigInt.
#[derive(Clone, Debug)]
pub enum Amount {
    Stored(i128, u32),
    Fraction(Rc<BigRational>),
}

impl Amount {
    fn exact(&self) -> BigRational {
        match self {
            Self::Stored(n, d) => BigRational::new((*n).into(), factor(*d)),
            Self::Fraction(q) => q.as_ref().clone(),
        }
    }

    pub(crate) fn is_zero(&self) -> bool {
        match self {
            Self::Stored(n, _) => *n == 0,
            Self::Fraction(q) => q.is_zero(),
        }
    }

    pub(crate) fn negated(self) -> Self {
        if let Self::Stored(n, d) = self {
            if let Some(m) = n.checked_neg() {
                return Self::Stored(m, d);
            }
        }
        Self::Fraction(Rc::new(-self.exact()))
    }
}

impl PartialEq for Amount {
    fn eq(&self, other: &Self) -> bool {
        if let (Self::Stored(a, d), Self::Stored(b, e)) = (self, other) {
            if d == e {
                return a == b;
            }
        }
        self.exact() == other.exact()
    }
}

fn exact(x: &Value) -> Res<BigRational> {
    match x {
        Value::Rational(q) => Ok(q.exact()),
        Value::Int(n) => Ok(BigRational::from_integer((*n).into())),
        Value::Fixed(n, _) => Ok(BigRational::from_integer((*n).into())),
        Value::Float(f) => BigRational::from_float(*f).ok_or_else(|| "需要有限数值".into()),
        _ => Err("需要有限数值".into()),
    }
}

pub(crate) fn number(x: &Value) -> Res<f64> {
    exact(x)?
        .to_f64()
        .filter(|x| x.is_finite())
        .ok_or_else(|| "非有限浮点数".into())
}

// Return an integer only when multiplication by 10^d is exact. In
// particular, 0.1f64 is strictly greater than 10/100.
fn scaled(x: &Value, d: u32) -> Option<i128> {
    let pow = |e| POW10.get(e as usize).copied();
    match x {
        Value::Rational(Amount::Stored(n, e)) => n.checked_mul(pow(d.checked_sub(*e)?)?),
        Value::Int(n) => n.checked_mul(pow(d)?),
        Value::Fixed(n, _) => i128::from(*n).checked_mul(pow(d)?),
        Value::Float(f) if *f == 0.0 => Some(0),
        Value::Float(f) if f.is_normal() => {
            let bits = f.to_bits();
            let mantissa = (bits & ((1 << 52) - 1)) | (1 << 52);
            let shift = ((bits >> 52) & 2047) as i32 - 1075;
            let cancel = mantissa.trailing_zeros().min((-shift).max(0) as u32);
            let shift = shift + cancel as i32;
            let divisor = 1_i128.checked_shl((-shift).max(0) as u32)?;
            if divisor <= 0 || pow(d)? % divisor != 0 || shift > 126 {
                return None;
            }
            let m = i128::from(mantissa >> cancel);
            (if f.is_sign_negative() { -m } else { m })
                .checked_mul(pow(d)? / divisor)?
                .checked_mul(1_i128 << shift.max(0))
        }
        _ => None,
    }
}

pub(crate) fn ordering(a: &Value, b: &Value) -> Option<Ordering> {
    if let Value::Rational(Amount::Stored(n, d)) = a {
        if let Some(m) = scaled(b, *d) {
            return Some(n.cmp(&m));
        }
    }
    if let Value::Rational(Amount::Stored(n, d)) = b {
        if let Some(m) = scaled(a, *d) {
            return Some(m.cmp(n));
        }
    }
    if matches!(a, Value::Rational(_) | Value::Fixed(..))
        || matches!(b, Value::Rational(_) | Value::Fixed(..))
    {
        Some(exact(a).ok()?.cmp(&exact(b).ok()?))
    } else {
        None
    }
}

pub(crate) fn binary(op: &str, a: Value, b: Value) -> V {
    if matches!(a, Value::Float(_)) || matches!(b, Value::Float(_)) {
        // Python Fraction arithmetic with a float promotes both sides to float.
        return values::binary(op, Value::Float(a.number()?), Value::Float(b.number()?));
    }
    if !matches!(a, Value::Rational(_)) && !matches!(b, Value::Rational(_)) {
        return values::binary(op, Value::Int(a.integer()?), Value::Int(b.integer()?));
    }
    let (a, b) = (exact(&a)?, exact(&b)?);
    if b.is_zero() && matches!(op, "/" | "//" | "%") {
        return Err("除零".into());
    }
    let result = match op {
        "+" => a + b,
        "-" => a - b,
        "*" => a * b,
        "/" => a / b,
        "//" => {
            return Ok(Value::Int(
                (a / b).floor().to_integer().to_i128().ok_or("整数溢出")?,
            ))
        }
        "%" => {
            let q = (&a / &b).floor();
            a - q * b
        }
        _ => return Err("不支持的数值运算".into()),
    };
    Ok(Value::Rational(Amount::Fraction(Rc::new(result))))
}

#[derive(Clone, Copy, PartialEq)]
pub(crate) struct Units(pub u32, pub u32);

/// Store only successful conversions. A failed literal takes the ordinary
/// submission path, after argument evaluation and the original access checks.
pub(crate) struct Constants {
    pub precision: (u32, u32),
    slots: Vec<[Option<i64>; 2]>,
}

impl Constants {
    pub fn new(program: &dyn crate::Program, actual: bool, precision: (u32, u32)) -> Self {
        let u = Units(precision.0, precision.1);
        let slots = program
            .constants(actual)
            .into_iter()
            .map(|(value, amount, rate)| {
                let encode = |field| {
                    let Value::Int(n) = u.scalar(field, None, value.clone(), true).ok()? else {
                        return None;
                    };
                    i64::try_from(n).ok()
                };
                let p = if amount { encode(Field::Amount) } else { None };
                let r = if !rate {
                    None
                } else if amount && u.0 == u.1 {
                    p
                } else {
                    encode(Field::Rate)
                };
                [p, r]
            })
            .collect();
        Self { precision, slots }
    }

    pub fn get(&self, slot: usize, rate: bool) -> Option<(i64, u32)> {
        let n = self.slots.get(slot)?[usize::from(rate)]?;
        Some((
            n,
            if rate {
                self.precision.1
            } else {
                self.precision.0
            },
        ))
    }

    pub fn resolve(&self, slot: Option<usize>, field: Field, good: u32, original: &Value) -> Value {
        let rate = match (field, good) {
            (Field::Quantity, 1) => return original.clone(),
            (Field::Quote, 0) => true,
            _ => false,
        };
        match slot.and_then(|i| self.get(i, rate)) {
            Some((n, d)) => Value::Fixed(n, d),
            None => original.clone(),
        }
    }
}

impl Units {
    pub fn for_edit(state: &Value) -> Res<Self> {
        let definition = state.attr("business")?.attr("definition")?;
        let digits = |name| -> Res<u32> {
            u32::try_from(definition.attr(name)?.integer()?)
                .ok()
                .filter(|&d| d <= 38)
                .ok_or_else(|| format!("state.business.definition.{name}: 精度须为 0..38"))
        };
        Ok(Self(digits("precision")?, digits("rate_precision")?))
    }

    pub fn scalar(self, f: Field, good: Option<u32>, value: Value, write: bool) -> V {
        let scale = f.scale(Some(self.0), Some(self.1), good)?;
        if f == Field::Plain || (!write && value == Value::None) {
            return Ok(value);
        }
        let Some(d) = scale.digits else {
            let Value::Int(n) = value else {
                return Err("需要整数".into());
            };
            return Ok(Value::Int(scale.check(n)?));
        };
        if write {
            let x = match value {
                Value::Rational(Amount::Stored(n, e)) if d == e => {
                    return Ok(Value::Int(scale.check(n)?));
                }
                Value::Fixed(n, digits) => {
                    if digits != d {
                        return Err("已编码值精度不符".into());
                    }
                    return Ok(Value::Int(scale.check(n.into())?));
                }
                Value::Str(s) => decimal(&s)?,
                _ => exact(&value)?,
            };
            return Ok(Value::Int(scale.encode(&x)?));
        }
        let n = scale.check(value.integer()?)?;
        Ok(Value::Rational(Amount::Stored(n, d)))
    }

    pub fn view(self, record: &'static str, source: Value) -> Value {
        if let Value::Market { prices, fields } = source {
            return Value::Market {
                prices: Rc::new(self.view("Amounts", Rc::unwrap_or_clone(prices))),
                fields: Rc::new(self.view("mi", Rc::unwrap_or_clone(fields))),
            };
        }
        let editable = (record == "Snapshot").then(|| Rc::new(source.clone()));
        Projection {
            units: self,
            record,
            source,
            good: None,
            editable,
        }
        .wrap()
    }

    pub fn store(self, record: &str, value: &Value) -> V {
        self.store_record(record, value, None)
    }

    fn store_record(self, record: &str, source: &Value, good: Option<u32>) -> V {
        let put = |k: &Value, v| self.item(record, source, k, v, good, true, None);
        // A macro may replace a whole list with the list it read through the
        // projection. Keep its container type, but encode the projected items.
        let shape = match source {
            Value::Published(reader) => reader
                .0
                .as_any()
                .downcast_ref::<Projection>()
                .map_or(source, |p| &p.source),
            _ => source,
        };
        if is_sequence(shape) {
            let items = source
                .items()?
                .into_iter()
                .enumerate()
                .map(|(i, v)| put(&Value::Int(i as i128), v))
                .collect::<Res<_>>()?;
            return Ok(if matches!(shape, Value::List(_)) {
                Value::list(items)
            } else {
                Value::Tuple(items)
            });
        }
        let rows = source
            .entries()?
            .into_iter()
            .map(|(k, v)| put(&k, v).map(|x| (k, x)))
            .collect::<Res<_>>()?;
        // Existing mappings already have unique keys. Re-inserting them one at
        // a time would scan the earlier rows for every element of a large edit.
        Ok(Value::unique_map(rows))
    }

    fn item(
        self,
        record: &str,
        source: &Value,
        key: &Value,
        value: Value,
        mut good: Option<u32>,
        write: bool,
        editable: Option<&Rc<Value>>,
    ) -> V {
        let index;
        let name = match key {
            Value::Str(k) => k.as_str(),
            Value::Int(n) => {
                let i = if *n < 0 && is_sequence(source) {
                    *n + length(source)? as i128
                } else {
                    *n
                };
                index = i.to_string();
                &index
            }
            _ => return Err("字段名或下标无效".into()),
        };
        let Some(f) = field(record, name) else {
            return Ok(value);
        };
        if value == Value::None && crate::units::nullable(record, name) {
            return Ok(value);
        }
        if let Field::Child(child) = f {
            if value == Value::None {
                return Ok(value);
            }
            if child == "Flow" {
                good = Some(name.parse().map_err(|_| "历史行情缺少商品 ID")?);
            }
            if write {
                return self
                    .store_record(child, &value, good)
                    .map_err(|e| format!("{record}[{name}]: {e}"));
            }
            return Ok(Projection {
                units: self,
                record: child,
                source: value,
                good,
                editable: editable.cloned(),
            }
            .wrap());
        }
        if f.needs_good() && good.is_none() {
            good = source
                .attr("good_id")
                .and_then(|v| v.integer())
                .ok()
                .and_then(|i| i.try_into().ok());
        }
        self.scalar(f, good, value, write)
            .map_err(|e| format!("{record}[{name}]: {e}"))
    }
}

fn length(v: &Value) -> Res<usize> {
    Ok(match v {
        Value::Tuple(a) => a.len(),
        Value::List(a) => a.borrow().len(),
        Value::Map(a) => a.borrow().len(),
        Value::View(a) | Value::Indexed(a) => a.len(),
        Value::Published(r) => r.0.length()?,
        _ => return Err("此值没有长度".into()),
    })
}

fn is_sequence(v: &Value) -> bool {
    matches!(v, Value::Tuple(_) | Value::List(_))
        || matches!(v, Value::Published(r) if r.0.as_any()
            .downcast_ref::<crate::workspace::View>().is_some_and(|v| v.array))
}

struct Projection {
    units: Units,
    record: &'static str,
    source: Value,
    good: Option<u32>,
    // Only the P0 projection retains a handle to the editable root. No snapshot copy.
    editable: Option<Rc<Value>>,
}
impl Projection {
    fn wrap(self) -> Value {
        if self.source == Value::None {
            Value::None
        } else {
            Value::Published(Reader(Rc::new(self)))
        }
    }
    fn item(&self, key: &Value, value: Value, write: bool) -> V {
        if write && self.editable.is_none() {
            return Err("无法修改只读值".into());
        }
        let units = match &self.editable {
            Some(state) => Units::for_edit(state)?,
            None => self.units,
        };
        units.item(
            self.record,
            &self.source,
            key,
            value,
            self.good,
            write,
            self.editable.as_ref(),
        )
    }
}

impl Information for Projection {
    fn as_any(&self) -> &dyn std::any::Any {
        // A quote is valid only for the original host-created row.
        if let ("Order", Value::Published(row)) = (self.record, &self.source) {
            return row.0.as_any();
        }
        self
    }
    fn same(&self, other: &dyn std::any::Any) -> bool {
        if let ("Order", Value::Published(row)) = (self.record, &self.source) {
            return row.0.same(other);
        }
        other.downcast_ref::<Self>().is_some_and(|o| {
            self.record == o.record
                && self.units == o.units
                && self.good == o.good
                && self.source == o.source
        })
    }
    fn length(&self) -> Res<usize> {
        length(&self.source)
    }
    fn read(&self, key: &Value) -> V {
        if let Value::Slice(a, b, d) = key {
            if is_sequence(&self.source) {
                let items = values::slice_indices(self.length()?, *a, *b, *d)?
                    .into_iter()
                    .map(|i| self.read(&Value::Int(i as i128)))
                    .collect::<Res<_>>()?;
                return Ok(Value::Tuple(items));
            }
        }
        self.item(key, self.source.get(key)?, false)
    }
    fn keys(&self) -> Res<Vec<Value>> {
        let items = self.source.items()?;
        if is_sequence(&self.source) {
            items
                .into_iter()
                .enumerate()
                .map(|(i, v)| self.item(&Value::Int(i as i128), v, false))
                .collect()
        } else {
            Ok(items)
        }
    }
    fn entries(&self) -> Res<Vec<(Value, Value)>> {
        if is_sequence(&self.source) {
            return Err("需要映射".into());
        }
        if !matches!(self.source, Value::Published(_)) {
            return self
                .source
                .entries()?
                .into_iter()
                .map(|(k, v)| self.item(&k, v, false).map(|x| (k, x)))
                .collect();
        }
        self.keys()?
            .into_iter()
            .map(|k| Ok((k.clone(), self.read(&k)?)))
            .collect()
    }
    fn contains(&self, key: &Value) -> Res<bool> {
        if !is_sequence(&self.source) {
            // Membership of a map is a question about keys. Retain any
            // underlying indexed lookup and never convert the associated value.
            return values::compare("in", key, &self.source);
        }
        for i in 0..self.length()? {
            let item = self.read(&Value::Int(i as i128))?;
            if values::item_equal(&item, key) {
                return Ok(true);
            }
        }
        Ok(false)
    }
    fn total(&self, field: &str, good_id: Option<u32>) -> Res<i128> {
        if let ("gi", Value::Published(r)) = (self.record, &self.source) {
            r.0.total(field, good_id)
        } else {
            Err("只能通过 kernel.gi.total 汇总".into())
        }
    }
    fn aggregate(&self, name: &str, good_id: Option<u32>) -> V {
        let n = self.total(name, good_id)?;
        self.units.scalar(
            field("gi.total", name).ok_or("未知汇总字段")?,
            good_id,
            Value::Int(n),
            false,
        )
    }
    fn assign(&self, key: Value, value: Value) -> Res<()> {
        let value = self.item(&key, value, true)?;
        self.source.assign(key, value)
    }
    fn append(&self, value: Value) -> V {
        if let Value::Published(reader) = &self.source {
            if is_sequence(&self.source) {
                let value = self.item(&Value::Int(self.length()? as i128), value, true)?;
                return reader.0.append(value);
            }
        }
        let Value::List(list) = &self.source else {
            return Err("需要可编辑序列".into());
        };
        let value = self.item(&Value::Int(self.length()? as i128), value, true)?;
        list.borrow_mut().push(value);
        Ok(Value::None)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::values::{
        binary, compare,
        Value::{Fixed, Float, Int},
    };

    #[test]
    fn stored_amount_round_trips_and_compares_without_allocations() {
        let units = Units(2, 6);
        let ((price, qty), allocs, _) = crate::runtime::allocations::measure(|| {
            let x = units.scalar(Field::Amount, None, Int(250), false).unwrap();
            let y = units
                .scalar(Field::Total, None, Int(i128::MAX), false)
                .unwrap();
            assert!(compare("==", &x, &Float(2.5)).unwrap());
            assert!(compare("<", &x, &y).unwrap());
            assert!(compare(">", &x, &Int(2)).unwrap());
            (
                units.scalar(Field::Amount, None, x, true).unwrap(),
                units.scalar(Field::Total, None, y, true).unwrap(),
            )
        });
        assert_eq!((price, qty, allocs), (Int(250), Int(i128::MAX), 0));
        for d in [0, 1, 2, 6, 38, 76] {
            for f in [
                0.,
                -2.5,
                0.1,
                2.675,
                -1.25,
                f64::MIN_POSITIVE,
                f64::MAX,
                1e-30,
            ] {
                for n in [i128::MIN, -250, 0, 10, 250, i128::MAX] {
                    let a = Value::Rational(Amount::Stored(n, d));
                    let b = Float(f);
                    assert_eq!(
                        ordering(&a, &b),
                        Some(exact(&a).unwrap().cmp(&exact(&b).unwrap()))
                    );
                }
            }
        }
    }

    #[test]
    fn only_submission_rounds_and_fixed_checks_the_destination() {
        let u = Units(2, 6);
        let amount = |n| u.scalar(Field::Amount, None, Int(n), false).unwrap();
        let encode = |v| u.scalar(Field::Amount, None, v, true);
        let third = binary("/", amount(100), Int(3)).unwrap();
        assert_eq!(encode(third.clone()), Ok(Int(33)));
        assert_eq!(encode(binary("*", third, Int(3)).unwrap()), Ok(Int(100)));
        assert_eq!(binary("//", amount(-125), Int(1)), Ok(Int(-2)));
        assert_eq!(binary("%", amount(-125), Int(1)), Ok(amount(75)));
        assert_eq!(binary("+", amount(25), Float(1.5)), Ok(Float(1.75)));
        assert!(binary("/", amount(1), Int(0)).is_err());
        assert!(compare("<", &amount(10), &Float(0.1)).unwrap());
        assert_eq!(encode(Fixed(267, 2)), Ok(Int(267)));
        assert!(encode(Fixed(267, 6)).is_err());
        assert!(encode(Float(f64::INFINITY)).is_err());
        assert_eq!(
            Units(0, 38).scalar(Field::Quote, Some(0), Value::str("1e-38"), true),
            Ok(Int(1))
        );
    }

    #[test]
    fn reading_a_key_never_visits_unselected_fields_or_grants_writes() {
        let u = Units(2, 6);
        let row = Value::map(vec![
            (Value::str("price"), Int(250)),
            (Value::str("qty"), Float(0.5)), // deliberately invalid storage
            (Value::str("good_id"), Int(2)),
        ]);
        let fill = u.view("Fill", row.clone());
        assert!(compare("in", &Value::str("qty"), &fill).unwrap());
        assert!(compare("==", &fill.attr("price").unwrap(), &Float(2.5)).unwrap());
        assert!(fill.attr("qty").is_err());
        assert!(fill.assign(Value::str("price"), Int(3)).is_err());
        assert_eq!(row.attr("price"), Ok(Int(250)));
    }
}
