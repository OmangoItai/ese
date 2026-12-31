//! 原生 P0 工作状态。节点只保留覆盖值和后续局部修改。
//! 当前命令失败时逆序放回换下的分支，不复制既有编辑和内核状态。
use crate::{runtime::State, selection::Key, Json, Res};
use serde_json::json;
use std::collections::HashMap;

mod balance;
#[cfg(test)]
mod tests;
mod units;
mod wire;

#[derive(Default)]
pub(crate) struct Edits {
    value: Option<Json>,
    children: HashMap<Json, Edits>,
}

const MISSING: &str = "状态路径不存在";

impl Edits {
    pub(crate) fn is_dirty(&self) -> bool {
        self.value.is_some() || !self.children.is_empty()
    }

    pub(crate) fn error_path(&self) -> Option<Vec<Json>> {
        let mut path = Vec::new();
        let mut node = self;
        while node.value.is_none() && node.children.len() == 1 {
            let (key, child) = node.children.iter().next()?;
            path.push(key.clone());
            node = child;
        }
        (!path.is_empty()).then_some(path)
    }

    pub(crate) fn replace(&mut self, state: Json) {
        self.value = Some(state);
        self.children.clear();
    }

    fn put(&mut self, path: &[Json], entry: Self) -> Self {
        let Some((first, rest)) = path.split_first() else {
            return std::mem::replace(self, entry);
        };
        let child = self.children.entry(first.clone()).or_default();
        let old = child.put(rest, entry);
        if !child.is_dirty() {
            self.children.remove(first);
        }
        old
    }

    fn changed(&self, path: &[Json]) -> bool {
        let mut node = self;
        for k in path {
            if node.value.is_some() {
                return true;
            }
            let Some(next) = node.children.get(k) else {
                return false;
            };
            node = next;
        }
        node.is_dirty()
    }

    // 返回覆盖值内的借用及待叠加节点。未覆盖的路径交由共享定位器访问。
    fn locate(&self, path: &[Json]) -> Res<(Option<&Json>, Option<&Self>)> {
        let mut node = Some(self);
        let mut value = self.value.as_ref();
        for k in path {
            node = node.and_then(|n| n.children.get(k));
            if let Some(v) = node.and_then(|n| n.value.as_ref()) {
                value = Some(v);
            } else if let Some(v) = value {
                value = Some(
                    match wire::key(k)? {
                        Key::Index(i) => v.get(i),
                        Key::Name(name) => v.get(name),
                    }
                    .ok_or(MISSING)?,
                );
            }
        }
        Ok((value, node))
    }

    fn overlay(&self, value: &mut Json) -> Res<()> {
        for (k, node) in &self.children {
            let target = match wire::key(k)? {
                Key::Name(name) => value
                    .as_object_mut()
                    .ok_or(MISSING)?
                    .entry(name)
                    .or_insert(Json::Null),
                Key::Index(i) => value.get_mut(i).ok_or(MISSING)?,
            };
            if let Some(v) = &node.value {
                *target = v.clone();
            }
            node.overlay(target)?;
        }
        Ok(())
    }

    pub(crate) fn materialize(&self, state: &State) -> Res<Json> {
        self.raw(state, &[])
    }

    pub(crate) fn raw(&self, state: &State, path: &[Json]) -> Res<Json> {
        #[cfg(test)]
        tests::read(path);
        let (source, node) = self.locate(path)?;
        let mut value = match source {
            Some(value) => value.clone(),
            None if path.is_empty() => serde_json::to_value(state).map_err(crate::error)?,
            None => wire::select(state, path, false)?.ok_or(MISSING)?.value,
        };
        if let Some(n) = node {
            n.overlay(&mut value)?;
        }
        Ok(value)
    }

    pub(crate) fn shape(&self, state: &State, path: &[Json]) -> Res<Option<bool>> {
        fn container(v: &Json) -> Option<bool> {
            (v.is_array() || v.is_object()).then(|| v.is_array())
        }
        if let (Some(v), _) = self.locate(path)? {
            return Ok(container(v));
        }
        Ok(container(
            &wire::select(state, path, true)?.ok_or(MISSING)?.value,
        ))
    }

    // 挂单从订单表中移除后，在途单下标可能改变。先按旧底合成有修改的订单。
    pub(crate) fn before_switch(&mut self, state: &State) -> Res<()> {
        let orders = [json!("book"), json!("orders")];
        if self.changed(&orders) {
            let mut values = self.raw(state, &orders)?;
            values
                .as_array_mut()
                .ok_or("订单表须为数组")?
                .retain(|row| row["status"] != "Open");
            self.put(&orders, Self::from(values));
        }
        Ok(())
    }

    pub(crate) fn switched(&mut self, state: &State, clear: bool) -> Res<()> {
        if !self.is_dirty() {
            return Ok(());
        }
        for fields in [
            &["mode"][..],
            &["scopes"],
            &["next_decision"],
            &["next_allocation"],
            &["book", "expiry"],
            &["schedule", "requests"],
            &["schedule", "queues"],
        ] {
            if !clear && fields == ["schedule", "queues"] {
                continue;
            }
            let path = fields.iter().map(|s| Json::from(*s)).collect::<Vec<_>>();
            if self.changed(&path) {
                let current = wire::select(state, &path, false)?.ok_or(MISSING)?.value;
                self.put(&path, Self::from(current));
            }
        }
        Ok(())
    }

    fn destination(&self, state: &State, path: &[Json]) -> Res<()> {
        let Some((last, parent)) = path.split_last() else {
            return Ok(());
        };
        match (self.shape(state, parent)?, wire::key(last)?) {
            (Some(false), Key::Name(_)) => Ok(()), // 对象可以增加键。
            (Some(true), Key::Index(_)) => self.shape(state, path).map(drop),
            _ => Err(MISSING.into()),
        }
    }

    fn encode(&self, state: &State, actual: bool, path: &[Json], mut value: Json) -> Res<Json> {
        units::convert(self, state, actual, true, path, &mut value)?;
        wire::validate(&value)?;
        // 按内核原类型检查，不能用前一条覆盖值改变位宽。
        if path.len() == 2 && path[0] == "gov" {
            value.as_i64().ok_or("gov 参数须为 i64")?;
        } else if let Some(original) = wire::select(state, path, true)? {
            original.check(&value)?;
        }
        if matches!(path, [k] if k == "next_allocation") && !value.is_null() {
            let due = value.as_u64().ok_or("next_allocation 须为 u32")?;
            u32::try_from(due).map_err(|_| "next_allocation 须为 u32")?;
        }
        let rules = match path {
            [] => value.get("gov"),
            [k] if k == "gov" => Some(&value),
            _ => None,
        };
        if let Some(rules) = rules {
            if !rules
                .as_object()
                .ok_or("gov 须为对象")?
                .values()
                .all(Json::is_i64)
            {
                return Err("gov 参数须为 i64".into());
            }
        }
        balance::check(self, state, path, &value)?;
        Ok(value)
    }

    pub(crate) fn command(
        &mut self,
        state: &State,
        actual: bool,
        cmd: &str,
        request: &Json,
    ) -> Result<Option<Json>, Json> {
        let write = matches!(cmd, "set" | "set_many");
        let batch = matches!(cmd, "get_many" | "set_many");
        let fail = |code: &str, message: &str, path: Option<&Json>, index: Option<usize>| {
            let mut error = json!({"tick":state.tick(), "code":code, "message":message});
            if let Some(p) = path.filter(|p| p.is_array()) {
                error["path"] = p.clone();
            }
            if let Some(i) = index {
                error["index"] = i.into();
            }
            error
        };
        let items = if batch {
            request[if write { "items" } else { "paths" }]
                .as_array()
                .ok_or_else(|| fail("INVALID_COMMAND", "批量参数须为数组", None, None))?
                .as_slice()
        } else {
            std::slice::from_ref(request)
        };
        let mut undo = Vec::new();
        let mut results = Vec::new();
        for (i, item) in items.iter().enumerate() {
            let index = batch.then_some(i);
            let result = (|| {
                if batch
                    && write
                    && !item.as_object().is_some_and(|m| {
                        m.len() == 2 && m.contains_key("path") && m.contains_key("value")
                    })
                {
                    return Err(fail(
                        "INVALID_COMMAND",
                        "每项须含且仅含 path 和 value",
                        item.get("path"),
                        index,
                    ));
                }
                let input = if batch && !write { item } else { &item["path"] };
                let bad = |code, message: String| fail(code, &message, Some(input), index);
                let invalid_path = |msg| bad("INVALID_PATH", msg);
                let invalid_value = |msg| bad("INVALID_VALUE", msg);
                let path = input
                    .as_array()
                    .ok_or_else(|| invalid_path("路径须为数组".into()))?
                    .as_slice();
                if write {
                    self.destination(state, path).map_err(invalid_path)?;
                    let value = self
                        .encode(state, actual, path, item["value"].clone())
                        .map_err(invalid_value)?;
                    let old = self.put(path, Self::from(value));
                    if batch {
                        undo.push((path, old));
                    }
                } else {
                    let mut value = self.raw(state, path).map_err(invalid_path)?;
                    if actual {
                        units::convert(self, state, true, false, path, &mut value)
                            .map_err(invalid_value)?;
                    }
                    results.push(value);
                }
                Ok(())
            })();
            if let Err(error) = result {
                for (path, old) in undo.into_iter().rev() {
                    self.put(path, old);
                }
                return Err(error);
            }
        }
        if write {
            Ok(None)
        } else if batch {
            Ok(Some(Json::Array(results)))
        } else {
            Ok(results.pop())
        }
    }
}

impl From<Json> for Edits {
    fn from(value: Json) -> Self {
        Self {
            value: Some(value),
            ..Self::default()
        }
    }
}
