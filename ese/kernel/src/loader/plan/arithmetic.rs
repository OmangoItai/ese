//! Rational path. Intermediates stay exact through the final round-to-even.
use super::Decimal;
use num_bigint::BigInt;
use num_integer::Integer;
use num_rational::BigRational as Q;
use num_traits::{One, Signed, ToPrimitive, Zero};

pub(super) fn checked(q: Q) -> Result<Q, String> {
    for v in [q.numer(), q.denom()] {
        // Only the last possible bit length needs a decimal conversion.
        if v.bits() > 13607 || (v.bits() == 13607 && v.magnitude().to_str_radix(10).len() > 4096) {
            return Err("NUMERIC: rational exceeds 4096 digits".into());
        }
    }
    Ok(q)
}

impl Decimal {
    pub(super) fn exact(&self) -> Result<Q, String> {
        self.validate()?;
        let mut n =
            BigInt::parse_bytes(self.digits.as_bytes(), 10).ok_or("NUMERIC: invalid decimal")?;
        if self.negative {
            n = -n;
        }
        let factor = BigInt::from(10).pow(self.exponent.unsigned_abs());
        if self.exponent < 0 {
            Ok(Q::new(n, factor))
        } else {
            Ok(Q::from_integer(n * factor))
        }
    }
}

pub(super) fn write(q: &Q, precision: u32, integer: bool) -> Result<i64, String> {
    if q.is_negative() || (integer && !q.is_integer()) {
        return Err("NUMERIC: expected a nonnegative amount or integral population".into());
    }
    let scaled = q.numer() * 10u128.pow(precision);
    let (whole, rem) = scaled.div_rem(q.denom());
    let doubled = rem << 1usize;
    let up = doubled > *q.denom() || (doubled == *q.denom() && whole.is_odd());
    (whole + u8::from(up))
        .to_i64()
        .ok_or_else(|| "NUMERIC: fixed-point i64 overflow".into())
}

pub(super) fn apply(op: &str, a: Q, b: Q) -> Result<Q, String> {
    checked(match op {
        "Add" => a + b,
        "Sub" => a - b,
        "Mul" => a * b,
        "Div" if b.is_zero() => return Err("NUMERIC: division by zero".into()),
        "Div" => a / b,
        "Min" => a.min(b),
        "Max" => a.max(b),
        _ => return Err("SCHEMA: invalid expression operator".into()),
    })
}

fn midpoint(z: u64) -> Q {
    Q::new_raw(
        BigInt::from(2 * u128::from(z) + 1),
        BigInt::one() << 65usize,
    )
}

pub(super) fn uniform(low: &Q, width: &Q, z: u64) -> Result<Q, String> {
    checked(low + checked(width * midpoint(z))?)
}

pub(super) struct Choices {
    values: Vec<Q>,
    cumulative: Vec<Q>,
}

impl Choices {
    pub(super) fn new(
        values: &[Decimal],
        weights: Option<&[Decimal]>,
        integer: bool,
    ) -> Result<Self, String> {
        if values.is_empty() || weights.is_some_and(|w| w.len() != values.len()) {
            return Err("SCHEMA: invalid choice length".into());
        }
        let values = values
            .iter()
            .map(Decimal::exact)
            .collect::<Result<Vec<_>, _>>()?;
        if integer && values.iter().any(|v| !v.is_integer()) {
            return Err("NUMERIC: population choices must be integral".into());
        }
        let mut total = Q::zero();
        let mut cumulative = Vec::with_capacity(values.len());
        for i in 0..values.len() {
            let weight = if let Some(w) = weights {
                w[i].exact()?
            } else {
                Q::one()
            };
            if weight.is_negative() {
                return Err("NUMERIC: negative choice weight".into());
            }
            total = checked(total + weight)?;
            cumulative.push(total.clone());
        }
        if total.is_zero() {
            return Err("NUMERIC: all weights zero".into());
        }
        Ok(Self { values, cumulative })
    }

    pub(super) fn sample(&self, z: u64) -> Result<Q, String> {
        let threshold = checked(self.cumulative.last().unwrap() * midpoint(z))?;
        let i = self.cumulative.partition_point(|q| *q <= threshold);
        Ok(self.values[i].clone())
    }
}
