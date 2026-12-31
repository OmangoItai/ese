//! A4 在每一次试写时检查。整行以 good_id 为准，不能靠改行序或删格减少 gone。
use super::Edits;
use crate::{runtime::State, Json, Res};
use serde_json::json;
use std::collections::HashMap;

const GONE: &str = "A4 不得减少 gone";
const SLOT: &str = "账格须包含三态余额";

fn amount(value: &Json) -> Res<i64> {
    value
        .as_i64()
        .filter(|n| *n >= 0)
        .ok_or_else(|| "A4 账格须为非负 i64".into())
}

fn balances(value: &Json, gone: i64) -> Res<()> {
    let [hold, transit, removed] = value.as_array().ok_or(SLOT)?.as_slice() else {
        return Err(SLOT.into());
    };
    amount(hold)?;
    amount(transit)?;
    if amount(removed)? < gone {
        return Err(GONE.into());
    }
    Ok(())
}

fn id(slot: &Json) -> Res<u32> {
    slot["good_id"]
        .as_u64()
        .and_then(|n| n.try_into().ok())
        .ok_or_else(|| "账格商品 ID 无效".into())
}

fn row(value: &[Json], old: &[Json]) -> Res<()> {
    let mut removed = HashMap::new();
    for slot in old {
        let gone = amount(&slot["bal"][2])?;
        if gone > 0 {
            removed.insert(id(slot)?, gone);
        }
    }
    for slot in value {
        balances(&slot["bal"], removed.remove(&id(slot)?).unwrap_or(0))?;
    }
    if !removed.is_empty() {
        return Err(GONE.into());
    }
    Ok(())
}

fn slots(v: Option<&Json>) -> Res<&[Json]> {
    match v {
        Some(v) => v
            .as_array()
            .map(Vec::as_slice)
            .ok_or_else(|| "账本行须为数组".into()),
        None => Ok(&[]),
    }
}

pub(super) fn check(edits: &Edits, state: &State, path: &[Json], value: &Json) -> Res<()> {
    if path.first().is_some_and(|k| k != "ledger") || path.get(1).is_some_and(|k| k != "rows") {
        return Ok(());
    }
    if path.len() <= 2 {
        let rows = [json!("ledger"), json!("rows")];
        let old = edits.raw(state, &rows)?;
        let old = old.as_array().ok_or("缺少账本行")?;
        let value = match path.len() {
            0 => &value["ledger"]["rows"],
            1 => &value["rows"],
            _ => value,
        };
        let new = value.as_array().ok_or("缺少账本行")?;
        for i in 0..old.len().max(new.len()) {
            row(slots(new.get(i))?, slots(old.get(i))?)?;
        }
        return Ok(());
    }
    let old = || edits.raw(state, path);
    match path.len() {
        3 => row(
            value.as_array().ok_or("账本行须为数组")?,
            old()?.as_array().ok_or("账本行须为数组")?,
        ),
        4 => row(std::slice::from_ref(value), std::slice::from_ref(&old()?)),
        5 if path[4] == "good_id" => {
            if !value.as_u64().is_some_and(|n| u32::try_from(n).is_ok()) {
                return Err("账格商品 ID 无效".into());
            }
            if &old()? != value && amount(&edits.raw(state, &path[..4])?["bal"][2])? > 0 {
                return Err(GONE.into());
            }
            Ok(())
        }
        5 if path[4] == "bal" => balances(value, amount(&old()?[2])?),
        6 if path[4] == "bal" => {
            let next = amount(value)?;
            if path[5] == 2 && next < amount(&old()?)? {
                return Err(GONE.into());
            }
            Ok(())
        }
        _ => Ok(()),
    }
}
