//! A macro borrows the frame's sparse edits. Views have weak references so that
//! even a hand-written Program cannot retain access after this invocation.
use crate::{
    edits::Edits,
    json_value,
    runtime::State,
    values::{self, Information, Reader, Value, V},
    Json, Res,
};
use serde_json::json;
use std::{
    cell::RefCell,
    rc::{Rc, Weak},
};

pub(crate) struct Workspace {
    pub state: State,
    pub edits: Edits,
}

pub(crate) struct View {
    frame: Weak<RefCell<Workspace>>,
    path: Vec<Json>,
    pub(crate) array: bool,
}

impl View {
    pub fn root(frame: &Rc<RefCell<Workspace>>) -> Value {
        Self {
            frame: Rc::downgrade(frame),
            path: vec![],
            array: false,
        }
        .wrap()
    }

    fn wrap(self) -> Value {
        Value::Published(Reader(Rc::new(self)))
    }

    fn frame(&self) -> Res<Rc<RefCell<Workspace>>> {
        self.frame
            .upgrade()
            .ok_or_else(|| "P0 编辑句柄已过期".into())
    }

    pub fn raw(&self) -> Res<Json> {
        let frame = self.frame()?;
        let work = frame.borrow();
        work.edits.raw(&work.state, &self.path)
    }

    fn child(&self, key: &Value) -> Res<Vec<Json>> {
        let mut path = self.path.clone();
        path.push(match key {
            Value::Str(key) if !self.array => Json::String(key.clone()),
            Value::Int(index) if self.array => {
                let i = if *index < 0 {
                    self.length()? as i128 + index
                } else {
                    *index
                };
                json!(usize::try_from(i).map_err(|_| "数组下标越界")?)
            }
            _ => return Err("P0 状态路径需要字符串键或整数下标".into()),
        });
        Ok(path)
    }

    fn set(&self, path: Vec<Json>, value: Json) -> Res<()> {
        let frame = self.frame()?;
        let mut work = frame.borrow_mut();
        let Workspace { state, edits } = &mut *work;
        let request = json!({"path":path,"value":value});
        edits
            .command(state, false, "set", &request)
            .map_err(|e| e.to_string())?;
        Ok(())
    }
}

impl Information for View {
    fn as_any(&self) -> &dyn std::any::Any {
        self
    }
    fn same(&self, other: &dyn std::any::Any) -> bool {
        other
            .downcast_ref::<Self>()
            .is_some_and(|v| self.frame.ptr_eq(&v.frame) && self.path == v.path)
    }
    fn total(&self, _: &str, _: Option<u32>) -> Res<i128> {
        Err("只有 kernel.gi 支持 total".into())
    }
    fn length(&self) -> Res<usize> {
        match self.raw()? {
            Json::Array(a) => Ok(a.len()),
            Json::Object(m) => Ok(m.len()),
            _ => Err("状态容器已被替换".into()),
        }
    }
    fn read(&self, key: &Value) -> V {
        if let Value::Slice(a, b, d) = key {
            if !self.array {
                return Err("只有数组支持切片".into());
            }
            let items = values::slice_indices(self.length()?, *a, *b, *d)?
                .into_iter()
                .map(|i| self.read(&Value::Int(i as i128)))
                .collect::<Res<_>>()?;
            return Ok(Value::list(items));
        }
        let path = self.child(key)?;
        let frame = self.frame()?;
        let work = frame.borrow();
        if let Some(array) = work.edits.shape(&work.state, &path)? {
            return Ok(Self {
                frame: self.frame.clone(),
                path,
                array,
            }
            .wrap());
        }
        match work.edits.raw(&work.state, &path)? {
            Json::Null => Ok(Value::None),
            Json::Bool(b) => Ok(Value::Bool(b)),
            Json::String(s) => Ok(Value::Str(s)),
            Json::Number(n) => Ok(Value::Int(n.as_i128().ok_or("状态整数越界")?)),
            _ => Err("无效的状态值".into()),
        }
    }
    fn keys(&self) -> Res<Vec<Value>> {
        match self.raw()? {
            Json::Object(obj) => Ok(obj.into_iter().map(|(k, _)| Value::Str(k)).collect()),
            Json::Array(rows) => (0..rows.len())
                .map(|i| self.read(&Value::Int(i as i128)))
                .collect(),
            _ => Err("状态容器已被替换".into()),
        }
    }
    fn entries(&self) -> Res<Vec<(Value, Value)>> {
        if self.array {
            return Err("需要映射".into());
        }
        self.keys()?
            .into_iter()
            .map(|k| Ok((k.clone(), self.read(&k)?)))
            .collect()
    }
    fn contains(&self, key: &Value) -> Res<bool> {
        if self.array {
            return Ok(self.keys()?.iter().any(|v| values::item_equal(v, key)));
        }
        let path = self.child(key)?;
        let frame = self.frame()?;
        let work = frame.borrow();
        Ok(work.edits.shape(&work.state, &path).is_ok())
    }
    fn assign(&self, key: Value, value: Value) -> Res<()> {
        self.set(self.child(&key)?, json_value(&value)?)
    }
    fn append(&self, value: Value) -> V {
        let mut rows = self.raw()?;
        rows.as_array_mut()
            .ok_or("需要数组")?
            .push(json_value(&value)?);
        self.set(self.path.clone(), rows)?;
        Ok(Value::None)
    }
}
