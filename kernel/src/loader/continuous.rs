//! Loader §4.4. f64 is the interchange format only. Arithmetic operates on
//! software IEEE values, integer significands or directed integer bounds.
use num_bigint::{BigInt, BigUint, Sign};
use num_integer::Integer;
use num_rational::BigRational;
use num_traits::{One, ToPrimitive, Zero};
use rustc_apfloat::{ieee::Double, Float};

mod as241;
mod transcendental;
#[cfg(test)]
pub(crate) use as241::as241;
pub(crate) use as241::normal;
pub(crate) use transcendental::{exp, ln};

#[cfg(test)]
mod tests;

const SIGN: u64 = 1 << 63;
const HIDDEN: u64 = 1 << 52;
const INFINITY: u64 = 0x7ff0_0000_0000_0000;
const OVERFLOW: &str = "NUMERIC: binary64 溢出或非有限值";

type Number = Result<f64, String>;

fn finite(x: f64) -> Number {
    if x.to_bits() & !SIGN >= INFINITY {
        return Err(OVERFLOW.into());
    }
    Ok(x)
}

/// Positive, nonzero finite x = significand * 2^(exponent - 52).
/// Left-normalize subnormals before any operation on the significand.
fn parts(magnitude: u64) -> (u64, i32) {
    let exponent = (magnitude >> 52) as i32;
    let fraction = magnitude & (HIDDEN - 1);
    if exponent == 0 {
        let shift = fraction.leading_zeros() - 11;
        (fraction << shift, -1022 - shift as i32)
    } else {
        (HIDDEN | fraction, exponent - 1023)
    }
}

/// Round one exact unsigned ratio. The subnormal grid has fixed spacing
/// 2^-1074. Adding the hidden bit to the exponent also carries a rounded
/// significand of 2^53 into the next binade.
fn ratio(n: &BigUint, d: &BigUint) -> Number {
    if d.is_zero() {
        return Err("NUMERIC: 除零".into());
    }
    let mut exponent = n.bits() as i64 - d.bits() as i64;
    if n.is_zero() || exponent < -1075 {
        return Ok(0.0);
    }
    if exponent > 1024 {
        return Err(OVERFLOW.into());
    }
    let below = if exponent >= 0 {
        n < &(d << exponent as usize)
    } else {
        &(n << (-exponent) as usize) < d
    };
    if below {
        exponent -= 1;
    }
    if exponent > 1023 {
        return Err(OVERFLOW.into());
    }
    let grid = exponent.max(-1022);
    let scaled_d;
    let scaled_n;
    let (n, d) = if grid <= 52 {
        scaled_n = n << (52 - grid) as usize;
        (&scaled_n, d)
    } else {
        scaled_d = d << (grid - 52) as usize;
        (n, &scaled_d)
    };
    let (q, rem) = n.div_rem(d);
    let twice = rem << 1usize;
    let up = &twice > d || (&twice == d && q.is_odd());
    let bits = (((grid + 1022) as u64) << 52) + q.to_u64().ok_or(OVERFLOW)? + u64::from(up);
    finite(f64::from_bits(bits))
}

fn signed_ratio(n: &BigInt, d: &BigUint) -> Number {
    let value = ratio(n.magnitude(), d)?;
    Ok(if n.sign() == Sign::Minus {
        f64::from_bits(value.to_bits() | SIGN)
    } else {
        value
    })
}

pub(crate) fn from_rational(x: &BigRational) -> Number {
    signed_ratio(x.numer(), x.denom().magnitude())
}

pub(crate) fn to_rational(x: f64) -> Result<BigRational, String> {
    let bits = finite(x)?.to_bits();
    let magnitude = bits & !SIGN;
    if magnitude == 0 {
        return Ok(BigRational::zero());
    }
    let (m, e) = parts(magnitude);
    let zeros = m.trailing_zeros();
    let mut n = BigInt::from(m >> zeros);
    if bits & SIGN != 0 {
        n = -n;
    }
    let shift = e - 52 + zeros as i32;
    Ok(if shift >= 0 {
        BigRational::from_integer(n << shift as usize)
    } else {
        // The numerator is now odd, so the power-of-two denominator is coprime.
        BigRational::new_raw(n, BigInt::one() << (-shift) as usize)
    })
}

pub(crate) fn binary(op: &str, a: f64, b: f64) -> Number {
    let lhs = Double::from_bits(u128::from(finite(a)?.to_bits()));
    let rhs = Double::from_bits(u128::from(finite(b)?.to_bits()));
    // APFloat's ordinary operators explicitly round to nearest, ties to even.
    let result = match op {
        "Add" => lhs + rhs,
        "Sub" => lhs - rhs,
        "Mul" => lhs * rhs,
        "Div" if b.to_bits() & !SIGN == 0 => return Err("NUMERIC: 除零".into()),
        "Div" => lhs / rhs,
        "Min" => return Ok(if a.total_cmp(&b).is_le() { a } else { b }),
        "Max" => return Ok(if a.total_cmp(&b).is_ge() { a } else { b }),
        _ => return Err(format!("SCHEMA: 未知算术运算 {op}")),
    };
    finite(f64::from_bits(result.value.to_bits() as u64))
}

pub(crate) fn sqrt(x: f64) -> Number {
    let bits = finite(x)?.to_bits();
    if bits & !SIGN == 0 {
        return Ok(x);
    }
    if bits & SIGN != 0 {
        return Err("NUMERIC: sqrt 参数为负".into());
    }
    let (m, exponent) = parts(bits);
    let radicand = u128::from(m) << (52 + (exponent & 1));
    let floor = radicand.isqrt();
    // The midpoint squared is floor^2 + floor + 1/4. An integer
    // radicand cannot tie, even for the smallest subnormal input.
    let rounded = floor + u128::from(radicand - floor * floor > floor);
    let bias = (exponent.div_euclid(2) + 1022) as u64;
    Ok(f64::from_bits((bias << 52) + rounded as u64))
}
