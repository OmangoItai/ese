//! 以 U1 的原始字段表定位所选子树，切换单位只处理子树包含的定点标量。
use super::Edits;
use crate::{
    runtime::State,
    units::{decimal, field, nullable, Field},
    Json, Res,
};
use num_bigint::BigInt;
use num_rational::BigRational;
use serde_json::json;

fn integer(value: &Json) -> Res<BigInt> {
    let n = value.as_number().ok_or("分数需要整数")?;
    BigInt::parse_bytes(n.as_str().as_bytes(), 10).ok_or_else(|| "分数需要整数".into())
}

fn rational(value: &Json) -> Res<BigRational> {
    match value {
        Json::Number(n) if n.as_str().contains(['.', 'e', 'E']) => {
            let binary = n.as_f64().ok_or("需要有限 binary64")?;
            BigRational::from_float(binary).ok_or_else(|| "需要有限 binary64".into())
        }
        Json::Number(_) => Ok(BigRational::from_integer(integer(value)?)),
        Json::String(s) => Ok(decimal(s)?),
        Json::Object(o) if o.len() == 2 && o.contains_key("num") && o.contains_key("den") => {
            let den = integer(&o["den"])?;
            if den <= BigInt::from(0) {
                return Err("分母须为正整数".into());
            }
            Ok(BigRational::new(integer(&o["num"])?, den))
        }
        _ => Err("需要整数、有限浮点数、十进制字符串或精确分数".into()),
    }
}

fn display(n: i128, digits: u32) -> String {
    if digits == 0 {
        return n.to_string();
    }
    // 加权值最多 76 位小数，不能先在 i128 中构造十的幂。
    let mut s = format!("{:0width$}", n.unsigned_abs(), width = digits as usize + 1);
    s.insert(s.len() - digits as usize, '.');
    if n < 0 {
        s.insert(0, '-');
    }
    s
}

struct Conversion {
    actual: bool,
    write: bool,
    p: u32,
    r: u32,
}

impl Conversion {
    fn apply(&self, kind: Field, good: Option<u32>, value: &mut Json) -> Res<()> {
        if let Field::Child(record) = kind {
            let row = value
                .get("good_id")
                .and_then(Json::as_u64)
                .and_then(|id| id.try_into().ok());
            let member = |name: &str, child: &mut Json| -> Res<()> {
                let Some(field) = field(record, name) else {
                    return Ok(());
                };
                if child.is_null() && nullable(record, name) {
                    return Ok(());
                }
                let id = if field == Field::Child("Flow") {
                    Some(name.parse().map_err(|_| "历史行情缺少商品 ID")?)
                } else {
                    good.or(row)
                };
                self.apply(field, id, child)
                    .map_err(|e| format!("{record}[{name}]: {e}"))
            };
            return match value {
                Json::Object(map) => map.iter_mut().try_for_each(|(name, v)| member(name, v)),
                Json::Array(seq) => seq
                    .iter_mut()
                    .enumerate()
                    .try_for_each(|(i, v)| member(&i.to_string(), v)),
                Json::Null => Ok(()),
                _ => Err(format!("{record} 须为记录或序列")),
            };
        }
        if kind == Field::Plain {
            return Ok(());
        }
        let scale = kind.scale(Some(self.p), Some(self.r), good)?;
        #[cfg(test)]
        if self.actual && scale.digits.is_some() {
            super::tests::converted_scalar();
        }
        if self.actual && self.write && scale.digits.is_some() {
            *value = Json::from(scale.encode(&rational(value)?)?);
        } else {
            let n = value
                .as_number()
                .and_then(|n| n.as_i128())
                .ok_or("需要整数")?;
            let n = scale.check(n)?;
            if self.actual {
                if let Some(d) = scale.digits {
                    *value = Json::String(display(n, d));
                }
            }
        }
        Ok(())
    }
}

pub(super) fn convert(
    edits: &Edits,
    state: &State,
    actual: bool,
    write: bool,
    path: &[Json],
    value: &mut Json,
) -> Res<()> {
    let mut kind = Field::Child("Snapshot");
    let mut good = None;
    for k in path {
        let Field::Child(record) = kind else {
            return Ok(());
        };
        let index;
        let name = if let Some(s) = k.as_str() {
            s
        } else {
            index = k.to_string();
            &index
        };
        let Some(f) = field(record, name) else {
            return Ok(());
        };
        if value.is_null() && nullable(record, name) {
            return Ok(());
        }
        if f == Field::Child("Flow") {
            good = Some(name.parse().map_err(|_| "历史行情缺少商品 ID")?);
        }
        kind = f;
    }
    if kind.needs_good() && good.is_none() {
        let mut sibling = path[..path.len() - 1].to_vec();
        sibling.push(json!("good_id"));
        good = edits
            .raw(state, &sibling)?
            .as_u64()
            .and_then(|id| id.try_into().ok());
    }
    let (p, r) = state.precisions();
    let precision = |key: &str, default| -> Res<u32> {
        let digits = [json!("business"), json!("definition"), json!(key)];
        if !actual || !edits.changed(&digits) {
            return Ok(default);
        }
        edits
            .raw(state, &digits)?
            .as_u64()
            .and_then(|n| n.try_into().ok())
            .ok_or_else(|| "世界精度无效".into())
    };
    let conversion = Conversion {
        actual,
        write,
        p: precision("precision", p)?,
        r: precision("rate_precision", r)?,
    };
    conversion.apply(kind, good, value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_wire_values_and_binary64_are_distinct() {
        let convert = Conversion {
            actual: true,
            write: true,
            p: 2,
            r: 6,
        };
        for (mut value, expected) in [
            (json!(2.675), 267),
            (json!("2.675"), 268),
            (json!({"num":107,"den":40}), 268),
        ] {
            convert.apply(Field::Amount, None, &mut value).unwrap();
            assert_eq!(value, expected);
        }
        assert_eq!(display(-1, 2), "-0.01");
        assert_eq!(display(i128::MIN, 0), i128::MIN.to_string());
        assert_eq!(display(1, 76), format!("0.{}1", "0".repeat(75)));
        assert!(rational(&json!({"num":1,"den":0})).is_err());
        assert!(rational(&json!(true)).is_err());
    }
}
