//! P0 直接构建 Python 值，浅读标量还保留原位宽，供写入前检查。
use super::invalid;
use crate::{
    runtime::State,
    selection::{self, Key, Output, Scalar},
};
use pyo3::{
    exceptions::PyKeyError,
    prelude::*,
    types::{PyDict, PyList, PyLong, PyString},
};

#[derive(Clone, Copy)]
struct PythonOutput<'a> {
    py: Python<'a>,
    shallow: bool,
}

impl Output for PythonOutput<'_> {
    type Item = PyObject;
    fn scalar(self, value: Scalar, kind: &'static str) -> PyObject {
        let py = self.py;
        let value = match value {
            Scalar::Signed(v) => v.into_py(py),
            Scalar::Unsigned(v) => v.into_py(py),
            Scalar::Bool(v) => v.into_py(py),
            Scalar::Text(v) => v.into_py(py),
            Scalar::Float(v) => v.into_py(py),
            Scalar::Null => py.None(),
        };
        if self.shallow {
            (kind, value).into_py(py)
        } else {
            value
        }
    }
    fn container(self, map: bool) -> PyObject {
        match (self.shallow, map) {
            (true, true) => self.py.get_type::<PyDict>().into(),
            (true, false) => self.py.get_type::<PyList>().into(),
            (false, true) => PyDict::new(self.py).into(),
            (false, false) => PyList::empty(self.py).into(),
        }
    }
    fn optional(self, shape: PyObject) -> PyObject {
        ("optional", shape).into_py(self.py)
    }
    fn insert(self, parent: &mut PyObject, key: Key, item: PyObject) -> Result<(), String> {
        match key {
            Key::Name(k) => parent.as_ref(self.py).set_item(k, item),
            Key::Index(_) => parent.call_method1(self.py, "append", (item,)).map(|_| ()),
        }
        .map_err(|e| e.to_string())
    }
}

pub(super) fn read(
    py: Python,
    state: &State,
    path: Vec<&PyAny>,
    shallow: bool,
) -> PyResult<PyObject> {
    let keys = path
        .iter()
        .map(|v| {
            if v.is_exact_instance_of::<PyString>() {
                Ok(Key::Name(v.extract()?))
            } else if v.is_exact_instance_of::<PyLong>() {
                Ok(Key::Index(v.extract()?))
            } else {
                Err(invalid("路径需要字符串键或非负下标"))
            }
        })
        .collect::<PyResult<Vec<_>>>()?;
    selection::read(state, &keys, shallow, PythonOutput { py, shallow })
        .map_err(invalid)?
        .ok_or_else(|| PyKeyError::new_err("状态路径不存在"))
}
