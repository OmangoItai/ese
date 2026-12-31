//! Strict request envelope. Decode integer tokens using serde_json's arbitrary
//! precision mode. Check key uniqueness before an object can lose duplicates.
use super::{json, Json};
use serde::{
    de::{MapAccess, SeqAccess, Visitor},
    Deserialize, Deserializer,
};
use std::{collections::HashSet, fmt};

#[derive(Default)]
struct Keys {
    duplicate: bool,
    ambiguous_id: bool,
}

impl<'de> Visitor<'de> for Keys {
    type Value = Self;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("JSON value")
    }
    fn visit_map<A: MapAccess<'de>>(mut self, mut map: A) -> Result<Self, A::Error> {
        let mut seen = HashSet::new();
        while let Some(name) = map.next_key::<String>()? {
            let id = name == "id";
            if !seen.insert(name) {
                self.duplicate = true;
                self.ambiguous_id |= id;
            }
            self.duplicate |= map.next_value::<Self>()?.duplicate;
        }
        Ok(self)
    }
    fn visit_seq<A: SeqAccess<'de>>(mut self, mut seq: A) -> Result<Self, A::Error> {
        while let Some(v) = seq.next_element::<Self>()? {
            self.duplicate |= v.duplicate
        }
        Ok(self)
    }
    fn visit_unit<E>(self) -> Result<Self, E> {
        Ok(self)
    }
    fn visit_bool<E>(self, _: bool) -> Result<Self, E> {
        Ok(self)
    }
    fn visit_u64<E>(self, _: u64) -> Result<Self, E> {
        Ok(self)
    }
    fn visit_i64<E>(self, _: i64) -> Result<Self, E> {
        Ok(self)
    }
    fn visit_f64<E>(self, _: f64) -> Result<Self, E> {
        Ok(self)
    }
    fn visit_str<E>(self, _: &str) -> Result<Self, E> {
        Ok(self)
    }
}
impl<'de> Deserialize<'de> for Keys {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        d.deserialize_any(Self::default())
    }
}

pub(super) fn parse(line: &[u8]) -> Result<Json, (Json, &'static str)> {
    let invalid = (Json::Null, "需要完整的 JSON 命令对象");
    let keys: Keys = serde_json::from_slice(line).map_err(|_| invalid.clone())?;
    let value: Json = serde_json::from_slice(line).map_err(|_| invalid.clone())?;
    let object = value.as_object().ok_or(invalid)?;
    let id = &value["id"];
    if keys.ambiguous_id || id.as_u64().is_none() {
        return Err((Json::Null, "需要唯一的 u64 id"));
    }
    if keys.duplicate {
        return Err((id.clone(), "命令含重复字段"));
    }
    let valid = match value["cmd"].as_str() {
        Some("pause" | "resume" | "step" | "stop" | "status") => object.len() == 2,
        Some("get") => object.len() == 3 && object.contains_key("path"),
        Some("set") => {
            object.len() == 4 && object.contains_key("path") && object.contains_key("value")
        }
        Some("get_many") => object.len() == 3 && value["paths"].is_array(),
        Some("set_many") => object.len() == 3 && value["items"].is_array(),
        Some("save") => object.len() == 3 && value["path"].is_string(),
        Some("switch") => {
            object.len() == 4
                && matches!(value["mode"].as_str(), Some("market" | "allocate"))
                && matches!(value["pending"].as_str(), Some("keep" | "cancel"))
        }
        _ => false,
    };
    if !valid {
        return Err((id.clone(), "未知命令、缺少参数或参数无效"));
    }
    Ok(value)
}

pub(super) fn validation(tick: u32, message: String, path: Option<Vec<Json>>) -> Json {
    let mut result = json!({"code":"VALIDATION_FAILED","tick":tick,"message":message});
    if let Some(path) = path {
        result["path"] = Json::Array(path)
    }
    for (marker, path) in [
        ("book.next_id", "book.next_id"),
        ("pending_switch", "pending_switch"),
        ("allocate 调用轮次", "next_allocation"),
        ("state.tick", "tick"),
        ("state.mode", "mode"),
        ("税率无效", "tax"),
        ("发薪周期", "business.definition.pay_period"),
    ] {
        if message.contains(marker) {
            result["path"] = Json::Array(path.split('.').map(Json::from).collect());
            break;
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unique_id_and_exact_values() {
        for line in [
            r#"{"id":4,"id":3,"cmd":"pause"}"#,
            r#"{"id":true,"cmd":"pause"}"#,
            "[]",
            "{",
        ] {
            assert_eq!(parse(line.as_bytes()).unwrap_err().0, Json::Null);
        }
        for line in [
            r#"{"id":5,"cmd":"pause","cmd":"pause"}"#,
            r#"{"id":5,"cmd":"set","path":["gov"],"value":{"x":1,"x":2}}"#,
        ] {
            assert_eq!(parse(line.as_bytes()).unwrap_err().0, 5);
        }
        let line = format!(
            r#"{{"id":{},"cmd":"set","path":[],"value":[{},2.675,null]}}"#,
            u64::MAX,
            i128::MAX
        );
        let request = parse(line.as_bytes()).unwrap();
        assert_eq!(request["id"], u64::MAX);
        assert_eq!(
            request["value"][0].as_number().unwrap().as_i128(),
            Some(i128::MAX)
        );
    }
}
