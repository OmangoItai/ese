//! AS241, including the coefficient order and explicit rounding points
//! specified in loader-numerics §4.4. Decimal literals are rounded once
//! by rustc to the nearest binary64 number, ties to even.
#![allow(clippy::excessive_precision)]

use super::{binary, exp, finite, ln, sqrt, Number, SIGN};

const A: [f64; 8] = [
    3.387132872796366608,
    133.14166789178437745,
    1971.5909503065514427,
    13731.693765509461125,
    45921.953931549871457,
    67265.770927008700853,
    33430.575583588128105,
    2509.0809287301226727,
];
const B: [f64; 8] = [
    1.0,
    42.313330701600911252,
    687.1870074920579083,
    5394.1960214247511077,
    21213.794301586595867,
    39307.89580009271061,
    28729.085735721942674,
    5226.495278852854561,
];
const C: [f64; 8] = [
    1.42343711074968357734,
    4.6303378461565452959,
    5.7694972214606914055,
    3.64784832476320460504,
    1.27045825245236838258,
    0.24178072517745061177,
    0.0227238449892691845833,
    0.000774545001427834140764,
];
const D: [f64; 8] = [
    1.0,
    2.05319162663775882187,
    1.6763848301838038494,
    0.68976733498510000455,
    0.14810397642748007459,
    0.0151986065636164571966,
    0.0005475938084995344946,
    0.00000000105075007164441684324,
];
const E: [f64; 8] = [
    6.6579046435011037772,
    5.4637849111641143699,
    1.7848265399172913358,
    0.29656057182850489123,
    0.026532189526576123093,
    0.0012426609473880784386,
    0.0000271155556874348757815,
    0.000000201033439929228813265,
];
const F: [f64; 8] = [
    1.0,
    0.59983220655588793769,
    0.13692988092273580531,
    0.0148753612908506148525,
    0.0007868691311456132591,
    0.000018463183175100546818,
    0.00000014215117583164458887,
    0.00000000000204426310338993978564,
];

fn poly(x: f64, coefficients: &[f64; 8]) -> Number {
    let mut v = coefficients[7];
    for &c in coefficients[..7].iter().rev() {
        let product = binary("Mul", v, x)?;
        v = binary("Add", product, c)?;
    }
    Ok(v)
}

fn quotient(x: f64, a: &[f64; 8], b: &[f64; 8]) -> Number {
    binary("Div", poly(x, a)?, poly(x, b)?)
}

pub(crate) fn as241(u: f64) -> Number {
    let bits = finite(u)?.to_bits();
    if bits == 0 || bits >= 1.0f64.to_bits() {
        return Err("NUMERIC: AS241 需要 0 < u < 1".into());
    }
    let q = binary("Sub", u, 0.5)?;
    if q.to_bits() & !SIGN <= 0.425f64.to_bits() {
        let q2 = binary("Mul", q, q)?;
        let r = binary("Sub", 0.180625, q2)?;
        return binary("Mul", q, quotient(r, &A, &B)?);
    }
    let lower = q.to_bits() & SIGN != 0;
    let r = if lower { u } else { binary("Sub", 1.0, u)? };
    let s = sqrt(f64::from_bits(ln(r)?.to_bits() ^ SIGN))?;
    let v = if s.to_bits() <= 5.0f64.to_bits() {
        quotient(binary("Sub", s, 1.6)?, &C, &D)?
    } else {
        quotient(binary("Sub", s, 5.0)?, &E, &F)?
    };
    Ok(if lower {
        f64::from_bits(v.to_bits() ^ SIGN)
    } else {
        v
    })
}

/// Map the high 52 bits to an exactly representable odd multiple of 2^-53.
pub(super) fn unit(z: u64) -> f64 {
    let n = 2 * (z >> 12) + 1;
    let shift = n.leading_zeros() - 11;
    let exponent = 1022 - u64::from(shift);
    f64::from_bits(((exponent - 1) << 52) + (n << shift))
}

pub(crate) fn normal(z: u64, mu: f64, sigma: f64, log: bool) -> Number {
    finite(mu)?;
    if finite(sigma)?.to_bits() > SIGN {
        return Err("NUMERIC: sigma 必须非负".into());
    }
    let v = as241(unit(z))?;
    let product = binary("Mul", sigma, v)?;
    let value = binary("Add", mu, product)?;
    if log {
        exp(value)
    } else {
        Ok(value)
    }
}
