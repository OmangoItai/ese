//! v9 的局部取值和写入类型检查。JSON Number 的 arbitrary_precision 保留 i128。
use crate::{
    runtime::State,
    selection::{self, Key, Output, Scalar},
    Json, Res,
};

#[derive(Debug)]
pub(super) struct Selected {
    pub value: Json,
    kind: &'static str,
    optional: bool,
}

impl Selected {
    fn new(value: Json, kind: &'static str) -> Self {
        Self {
            value,
            kind,
            optional: false,
        }
    }

    pub fn check(&self, value: &Json) -> Res<()> {
        if self.optional && value.is_null() {
            return Ok(());
        }
        let valid = match self.kind {
            "array" => value.is_array(),
            "object" => value.is_object(),
            "bool" => value.is_boolean(),
            "&str" => value.is_string(),
            "u8" => value.as_u64().is_some_and(|n| u8::try_from(n).is_ok()),
            "u16" => value.as_u64().is_some_and(|n| u16::try_from(n).is_ok()),
            "u32" => value.as_u64().is_some_and(|n| u32::try_from(n).is_ok()),
            "u64" => value.is_u64(),
            "i8" => value.as_i64().is_some_and(|n| i8::try_from(n).is_ok()),
            "i16" => value.as_i64().is_some_and(|n| i16::try_from(n).is_ok()),
            "i32" => value.as_i64().is_some_and(|n| i32::try_from(n).is_ok()),
            "i64" => value.is_i64(),
            "i128" => value.as_number().and_then(|n| n.as_i128()).is_some(),
            _ => true,
        };
        if !valid {
            return Err(format!("需要 {} 类型的值", self.kind));
        }
        Ok(())
    }
}

#[derive(Clone, Copy)]
struct NativeOutput;

impl Output for NativeOutput {
    type Item = Selected;
    fn scalar(self, value: Scalar, kind: &'static str) -> Selected {
        #[cfg(test)]
        super::tests::selected_scalar();
        Selected::new(
            match value {
                Scalar::Signed(n) => n.into(),
                Scalar::Unsigned(n) => n.into(),
                Scalar::Bool(b) => b.into(),
                Scalar::Text(s) => s.into(),
                Scalar::Float(f) => f.into(),
                Scalar::Null => Json::Null,
            },
            kind,
        )
    }
    fn container(self, map: bool) -> Selected {
        if map {
            Selected::new(Json::Object(Default::default()), "object")
        } else {
            Selected::new(Json::Array(Vec::new()), "array")
        }
    }
    fn optional(self, mut shape: Selected) -> Selected {
        shape.optional = true;
        shape
    }
    fn insert(self, parent: &mut Selected, key: Key, child: Selected) -> Res<()> {
        match (&mut parent.value, key) {
            (Json::Object(map), Key::Name(k)) => {
                map.insert(k.into(), child.value);
            }
            (Json::Array(seq), Key::Index(_)) => seq.push(child.value),
            _ => return Err("状态容器类型不一致".into()),
        }
        Ok(())
    }
}

pub(super) fn key(k: &Json) -> Res<Key<'_>> {
    if let Some(name) = k.as_str() {
        return Ok(Key::Name(name));
    }
    k.as_u64()
        .and_then(|n| usize::try_from(n).ok())
        .map(Key::Index)
        .ok_or_else(|| "路径需要字符串键或非负下标".into())
}

pub(super) fn select(state: &State, path: &[Json], shallow: bool) -> Res<Option<Selected>> {
    let keys = path.iter().map(key).collect::<Res<Vec<_>>>()?;
    selection::read(state, &keys, shallow, NativeOutput)
}

pub(super) fn validate(value: &Json) -> Res<()> {
    match value {
        Json::Object(map) => map.values().try_for_each(validate),
        Json::Array(seq) => seq.iter().try_for_each(validate),
        Json::Number(n) if n.as_i128().is_none() => Err("存储值须为可表示的整数".into()),
        _ => Ok(()),
    }
}
