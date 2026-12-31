//! Thin Python boundary. Units, widths and the final rounding live in units.rs.
use super::invalid;
use crate::units::{field, Field};
use num_bigint::BigInt;
use num_rational::BigRational;
use pyo3::{
    prelude::*,
    types::{PyFloat, PyLong, PyString},
};

#[pyclass(frozen)]
pub(super) struct Units {
    precision: Option<u32>,
    rate_precision: Option<u32>,
}

fn number(value: &PyAny) -> PyResult<BigRational> {
    if value.is_exact_instance_of::<PyLong>() {
        return Ok(BigRational::from_integer(value.extract()?));
    }
    if value.is_exact_instance_of::<PyFloat>() {
        return BigRational::from_float(value.extract::<f64>()?)
            .ok_or_else(|| invalid("需要有限数值"));
    }
    if value.is_exact_instance_of::<PyString>() {
        return crate::units::decimal(value.extract()?).map_err(invalid);
    }
    let py = value.py();
    if value
        .get_type()
        .is(py.import("decimal")?.getattr("Decimal")?)
    {
        if !value.call_method0("is_finite")?.is_true()? {
            return Err(invalid("需要有限数值"));
        }
        if value.call_method0("is_zero")?.is_true()? {
            return Ok(BigRational::from_integer(0.into()));
        }
        // Avoid constructing an enormous denominator for Decimal("1e-999999999").
        let parts = value.call_method0("as_tuple")?;
        let exponent: i64 = parts.getattr("exponent")?.extract()?;
        let digits = parts.getattr("digits")?.len()? as i64;
        if digits > 4096 || exponent < -4095 || exponent > 4096 - digits {
            return Err(invalid("十进制数超过 4096 位"));
        }
    } else if !value
        .get_type()
        .is(py.import("fractions")?.getattr("Fraction")?)
    {
        return Err(invalid("需要有限的整数、浮点数、十进制数或分数"));
    }
    let (n, d): (BigInt, BigInt) = value.call_method0("as_integer_ratio")?.extract()?;
    Ok(BigRational::new_raw(n, d))
}

fn fraction(py: Python<'_>, value: BigRational) -> PyResult<PyObject> {
    let (n, d) = value.into_raw();
    Ok(py
        .import("fractions")?
        .getattr("Fraction")?
        .call1((n, d))?
        .into())
}

#[pymethods]
impl Units {
    #[new]
    fn new(precision: Option<u32>, rate_precision: Option<u32>) -> PyResult<Self> {
        Field::Plain
            .scale(precision, rate_precision, None)
            .map_err(invalid)?;
        Ok(Self {
            precision,
            rate_precision,
        })
    }

    // A child name denotes another lazy projection. Scalars may need a good ID.
    #[staticmethod]
    fn field(record: &str, key: &str) -> Option<(Option<&'static str>, bool)> {
        field(record, key).map(|f| match f {
            Field::Child(name) => (Some(name), false),
            _ => (None, f.needs_good()),
        })
    }

    fn convert(
        &self,
        record: &str,
        key: &str,
        value: &PyAny,
        write: bool,
        good_id: Option<u32>,
        encoded: Option<u32>,
    ) -> PyResult<PyObject> {
        let unit = field(record, key).ok_or_else(|| invalid("未知字段单位"))?;
        if value.is_none() && crate::units::nullable(record, key) {
            return Ok(value.into());
        }
        let scale = unit
            .scale(self.precision, self.rate_precision, good_id)
            .map_err(invalid)?;
        let py = value.py();
        if let Some(digits) = encoded {
            if !write || scale.digits != Some(digits) || !value.is_exact_instance_of::<PyLong>() {
                return Err(invalid("已编码值精度不符"));
            }
            return Ok(scale.check(value.extract()?).map_err(invalid)?.into_py(py));
        }
        if unit == Field::Plain || (!write && value.is_none()) {
            return Ok(value.into());
        }
        if unit == Field::Industry {
            let x = number(value)?;
            let factor = BigInt::from(10u8).pow(scale.digits.unwrap());
            let q = if write { x * factor } else { x / factor };
            return fraction(py, q);
        }
        if write && scale.digits.is_some() {
            return Ok(scale.encode(&number(value)?).map_err(invalid)?.into_py(py));
        }
        if !value.is_exact_instance_of::<PyLong>() {
            return Err(invalid("需要存储整数或不缩放的整数"));
        }
        let n = scale.check(value.extract()?).map_err(invalid)?;
        match scale.digits {
            None => Ok(value.into()),
            Some(d) => fraction(py, BigRational::new(n.into(), BigInt::from(10u8).pow(d))),
        }
    }
}
