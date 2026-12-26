//! Correct rounding by refinement. Integer intervals enclose the exact
//! result. Publish a binary64 value only if both endpoints round to it.
use super::{finite, parts, ratio, signed_ratio, Number, HIDDEN, OVERFLOW, SIGN};
use num_bigint::{BigInt, BigUint};
use num_traits::{One, Zero};
use std::sync::OnceLock;

const INITIAL: usize = 128;

fn refine(mut bounds: impl FnMut(usize, &BigUint) -> (Number, Number)) -> Number {
    let mut precision = INITIAL;
    loop {
        let scale = BigUint::one() << precision;
        match bounds(precision, &scale) {
            (Ok(lo), Ok(hi)) if lo.to_bits() == hi.to_bits() => return Ok(lo),
            (Err(low), Err(high)) if low == high => return Err(low),
            _ => precision = precision.checked_mul(2).ok_or(OVERFLOW)?,
        }
    }
}

/// Bounds for 2 atanh(y), y = a/b in [0, 1/3]. Keep terms in units
/// of 1/scale and round down. If the previous power is short by <2 units,
/// multiplying by floor(scale*y^2) and truncating loses at most
/// 2/9 + 1/3 + 1 < 2. Each division by an odd number loses <1 further
/// unit. At the first zero power the remaining series is <2/(1-1/9).
fn log_series(a: u64, b: u64, p: usize, scale: &BigUint) -> (BigInt, BigInt) {
    if a == 0 {
        return (BigInt::zero(), BigInt::zero());
    }
    let mut power = scale * a / b;
    let square = scale * a * a / b / b;
    let mut sum = BigUint::zero();
    let mut terms = 0u64;
    while !power.is_zero() {
        sum += &power / (2 * terms + 1);
        power = (power * &square) >> p;
        terms += 1;
    }
    let lo = BigInt::from(sum << 1usize);
    let hi = &lo + 6 * (terms + 1);
    (lo, hi)
}

pub(crate) fn ln(x: f64) -> Number {
    let bits = finite(x)?.to_bits();
    if bits == 0 || bits & SIGN != 0 {
        return Err("NUMERIC: ln 参数必须为正".into());
    }
    if bits == 1.0f64.to_bits() {
        return Ok(0.0);
    }
    let (m, mut exponent) = parts(bits);
    // x = 2^exponent * m/base. Fold around one to avoid cancellation
    // near x = 1, with the reduced argument in [3/4, 3/2).
    let base = if m >= HIDDEN + HIDDEN / 2 {
        exponent += 1;
        2 * HIDDEN
    } else {
        HIDDEN
    };
    refine(|p, scale| {
        let (lo, hi) = log_series(m.abs_diff(base), m + base, p, scale);
        let (mut lo, mut hi) = if m < base { (-hi, -lo) } else { (lo, hi) };
        if exponent != 0 {
            static LOG_2: OnceLock<(BigInt, BigInt)> = OnceLock::new();
            let refined;
            let (a, b) = if p == INITIAL {
                LOG_2.get_or_init(|| log_series(1, 3, p, scale))
            } else {
                refined = log_series(1, 3, p, scale);
                &refined
            };
            let (a, b) = if exponent > 0 { (a, b) } else { (b, a) };
            lo += a * exponent;
            hi += b * exponent;
        }
        (signed_ratio(&lo, scale), signed_ratio(&hi, scale))
    })
}

/// Positive Taylor series for exp(y), 0 <= y < 1/2. For each term,
/// the previous truncation error is multiplied by y/k before another
/// truncation, so its error stays below two units in the last place.
/// At the first zero term the remaining tail is <2/(1-1/2) = 4.
fn exp_series(y: BigUint, p: usize, scale: &BigUint) -> (BigUint, BigUint) {
    let mut term = scale.clone();
    let mut sum = scale.clone();
    let mut k = 1u64;
    loop {
        term = ((term * &y) >> p) / k;
        if term.is_zero() {
            let upper = &sum + 2 * k + 2u64;
            return (sum, upper);
        }
        sum += &term;
        k += 1;
    }
}

pub(crate) fn exp(x: f64) -> Number {
    let bits = finite(x)?.to_bits();
    let negative = bits & SIGN != 0;
    let magnitude = bits & !SIGN;
    if magnitude == 0 {
        return Ok(1.0);
    }
    let (m, exponent) = parts(magnitude);
    // exp(1024) > 2^1075 and |exp(t)-1| < 2|t| for |t| < 2^-55.
    if exponent >= 10 {
        return if negative {
            Ok(0.0)
        } else {
            Err(OVERFLOW.into())
        };
    }
    if exponent < -55 {
        return Ok(1.0);
    }
    let squarings = (exponent + 2).max(0);
    refine(|p, scale| {
        // |x| / 2^squarings is an exact dyadic here (p >= 128).
        let y = BigUint::from(m) << (p - (52 + squarings - exponent) as usize);
        let (mut lo, mut hi) = exp_series(y, p, scale);
        for _ in 0..squarings {
            lo = (&lo * &lo) >> p;
            hi = (&hi * &hi + scale - 1u64) >> p;
        }
        if negative {
            // Invert only at the final rounding, including subnormals.
            (ratio(scale, &hi), ratio(scale, &lo))
        } else {
            (ratio(&lo, scale), ratio(&hi, scale))
        }
    })
}
