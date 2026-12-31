//! Materialise a Python Fill mapping only if the strategy accesses or edits
//! it. Decode at market return, so an unused declaration is never checked.
use crate::{
    actual::{Constants, Units},
    input::read,
    market::Groups,
    units::Field,
    values::{Mapping, Value},
    Fill, Res,
};
use std::{
    cell::{OnceCell, RefCell},
    rc::Rc,
};

#[derive(Debug)]
pub struct BoundFill {
    // Declaration order, including the three optional arguments.
    slots: [Value; 8],
    constants: [Option<usize>; 2],
    mapping: OnceCell<RefCell<Vec<(Value, Value)>>>,
}

impl Value {
    pub fn fill(slots: [Value; 8], constants: [Option<usize>; 2]) -> Self {
        Self::Map(Mapping::Fill(Rc::new(BoundFill {
            slots,
            constants,
            mapping: OnceCell::new(),
        })))
    }
}

fn integer<T: TryFrom<i128>>(key: &str, value: &Value) -> Res<T> {
    let Value::Int(n) = value else {
        return Err(format!("Fill[{key}]: 需要整数"));
    };
    T::try_from(*n).map_err(|_| format!("Fill[{key}]: 超出 {} 范围", std::any::type_name::<T>()))
}

impl BoundFill {
    pub(crate) fn entries(&self) -> &RefCell<Vec<(Value, Value)>> {
        self.mapping.get_or_init(|| {
            let [seller, buyer, good, qty, price, duration, ask, bid] = &self.slots;
            let mut items = Vec::with_capacity(8);
            for (key, value) in [
                ("seller_id", seller),
                ("buyer_id", buyer),
                ("good_id", good),
                ("qty", qty),
                ("price", price),
            ] {
                items.push((Value::str(key), value.clone()));
            }
            // Python's insertion order differs from the signature.
            for (key, value) in [
                ("ask_order", ask),
                ("bid_order", bid),
                ("duration", duration),
            ] {
                if *value != Value::None {
                    items.push((Value::str(key), value.clone()));
                }
            }
            RefCell::new(items)
        })
    }

    fn decode(&self, units: Option<Units>, constants: Option<&Constants>) -> Res<Fill> {
        let [seller, buyer, good, qty, price, duration, ask, bid] = &self.slots;
        let seller_id = integer("seller_id", seller)?;
        let buyer_id = integer("buyer_id", buyer)?;
        let good_id = integer("good_id", good)?;
        let number = |key: &str, field, slot, value: &Value| -> Res<i64> {
            let Some(u) = units else {
                return integer(key, value);
            };
            let value = match constants {
                Some(cache) => cache.resolve(slot, field, good_id, value),
                None => value.clone(),
            };
            let stored = u
                .scalar(field, Some(good_id), value, true)
                .map_err(|e| format!("Fill[{key}]: {e}"))?;
            integer(key, &stored)
        };
        let source = |key, value: &Value| {
            if *value == Value::None {
                return Err(format!("missing field `{key}`"));
            }
            integer(key, value)
        };
        Ok(Fill {
            seller_id,
            buyer_id,
            good_id,
            qty: number("qty", Field::Quantity, self.constants[0], qty)?,
            price: number("price", Field::Quote, self.constants[1], price)?,
            ask_order: source("ask_order", ask)?,
            bid_order: source("bid_order", bid)?,
            duration: if *duration == Value::None {
                None
            } else {
                Some(integer("duration", duration)?)
            },
        })
    }
}

// Dynamic mappings must still distinguish omitted duration from explicit null.
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct CheckedFill {
    seller_id: u32,
    buyer_id: u32,
    good_id: u32,
    ask_order: u64,
    bid_order: u64,
    qty: i64,
    price: i64,
    #[serde(default, deserialize_with = "required_duration")]
    duration: Option<u32>,
}

fn required_duration<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<u32>, D::Error> {
    <u32 as serde::Deserialize>::deserialize(d).map(Some)
}

fn row(value: &Value, units: Option<Units>, constants: Option<&Constants>) -> Res<Fill> {
    if let Value::Map(Mapping::Fill(bound)) = value {
        if bound.mapping.get().is_none() {
            return bound.decode(units, constants);
        }
    }
    let f: CheckedFill = match units {
        Some(u) => read(&u.store("Fill", value)?)?,
        None => read(value)?,
    };
    Ok(Fill {
        seller_id: f.seller_id,
        buyer_id: f.buyer_id,
        good_id: f.good_id,
        qty: f.qty,
        price: f.price,
        ask_order: f.ask_order,
        bid_order: f.bid_order,
        duration: f.duration,
    })
}

fn sequence<T>(value: &Value, f: impl FnOnce(&[Value]) -> Res<T>) -> Res<T> {
    match value {
        Value::Tuple(items) => f(items),
        Value::List(items) => f(&items.borrow()),
        _ => Err("需要序列".into()),
    }
}

pub(crate) fn decode(
    result: &Value,
    units: Option<Units>,
    constants: Option<&Constants>,
) -> Res<Groups<Fill>> {
    sequence(result, |groups| {
        if groups.len() != 3 {
            return Err("需要商品、借贷、雇佣三组拟成交".into());
        }
        let mut out = Groups::<Fill>::default();
        for (i, group) in groups.iter().enumerate() {
            out[i] = sequence(group, |items| {
                items
                    .iter()
                    .enumerate()
                    .map(|(j, item)| {
                        row(item, units, constants).map_err(|e| format!("Fills[{j}]: {e}"))
                    })
                    .collect()
            })
            .map_err(|e| format!("Matches[{i}]: {e}"))?;
        }
        Ok(out)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::allocations;
    use Value::{Float, Int};

    fn fill(good: i128, qty: Value, price: Value) -> Value {
        Value::fill(
            [
                Int(6),
                Int(4),
                Int(good),
                qty,
                price,
                Value::None,
                Int(0),
                Int(u64::MAX.into()),
            ],
            [None, None],
        )
    }

    #[test]
    fn static_fill_decodes_without_fields_or_a_map() {
        let (item, creates, _) = allocations::measure(|| fill(2, Int(100), Int(250)));
        assert_eq!(creates, 1); // only the shared declaration
        let (decoded, reads, _) = allocations::measure(|| row(&item, None, None).unwrap());
        assert_eq!(reads, 0);
        assert_eq!(decoded.bid_order, u64::MAX);
        assert_eq!(decoded.ask_order, 0);
        assert_eq!(
            (decoded.qty, decoded.price, decoded.duration),
            (100, 250, None)
        );
        let Value::Map(Mapping::Fill(bound)) = &item else {
            panic!()
        };
        assert!(bound.mapping.get().is_none());
        let units = Some(Units(2, 6));
        let converted = |good| row(&fill(good, Int(1), Float(2.5)), units, None).unwrap();
        assert_eq!(converted(2), decoded);
        assert_eq!((converted(1).qty, converted(1).price), (1, 250));
        assert_eq!((converted(0).qty, converted(0).price), (100, 2_500_000));
        assert!(row(&fill(2, Int(1), Float(2.5)), None, None).is_err());
        assert!(row(&fill(1, Float(1.5), Int(0)), units, None).is_err());
        assert!(row(&fill(-1, Int(1), Int(0)), units, None).is_err());
    }

    #[test]
    fn a_modified_fill_is_a_shared_dict_and_mixed_batches_are_checked_in_order() {
        let original = fill(2, Int(1), Int(9));
        let alias = original.clone();
        assert!(!alias.items().unwrap().contains(&Value::str("duration")));
        alias.assign(Value::str("price"), Int(10)).unwrap();
        let group = |v| {
            Value::Tuple(vec![
                Value::list(vec![fill(2, Int(1), Int(8)), v]),
                Value::Tuple(vec![]),
                Value::list(vec![]),
            ])
        };
        let rows = decode(&group(original.clone()), None, None).unwrap();
        assert_eq!((rows[0][0].price, rows[0][1].price), (8, 10));
        let entries = original.entries().unwrap();
        for units in [None, Some(Units(2, 6))] {
            for (key, value) in [
                ("unknown", Int(1)),
                ("duration", Value::None),
                ("qty", Value::Bool(true)),
            ] {
                let bad = Value::map(entries.clone());
                bad.assign(Value::str(key), value).unwrap();
                let error = decode(&group(bad), units, None).unwrap_err();
                assert!(error.contains("Matches[0]: Fills[1]"), "{error}");
            }
            let mut duplicate = entries.clone();
            duplicate.push(duplicate[0].clone());
            assert!(row(&Value::View(duplicate.into()), units, None).is_err());
            assert!(row(&Value::map(entries[1..].to_vec()), units, None).is_err());
            assert!(decode(&Value::Tuple(vec![]), units, None).is_err());
            assert!(decode(&group(Value::Tuple(vec![])), units, None).is_err());
        }
    }
}
