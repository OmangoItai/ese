//! 每轮生成一次只读公开信息。仅在调用策略期间绑定，嵌套调用结束时恢复外层。
use crate::runtime::State;
use pyo3::{
    exceptions::{PyNotImplementedError, PyPermissionError, PyRuntimeError},
    prelude::*,
    types::PyDict,
};
use std::{cell::RefCell, sync::Arc};

pub(super) struct Channels {
    tick: u32,
    mi: PyObject,
    gov: PyObject,
}

impl Channels {
    pub(super) fn new(py: Python<'_>, state: &State) -> PyResult<Self> {
        let proxy = py.import("types")?.getattr("MappingProxyType")?;
        let (mi, gov, tax) = state.public_rules();
        let rules = PyDict::new(py);
        for (name, value) in gov {
            rules.set_item(name, value)?;
        }
        rules.set_item("tax_ratio", tax)?;
        Ok(Self {
            tick: state.tick(),
            mi: proxy.call1((mi.to_object(py),))?.into(),
            gov: proxy.call1((rules,))?.into(),
        })
    }
}

struct Frame {
    entry: &'static str,
    channels: Arc<Channels>,
}

thread_local! {
    static CURRENT: RefCell<Option<Frame>> = const { RefCell::new(None) };
}

pub(super) struct Binding(Option<Frame>);

impl Binding {
    pub(super) fn check_plan(owner: &std::sync::Weak<Channels>) -> PyResult<()> {
        read(|frame| {
            if matches!(frame.entry, "decide" | "allocate")
                && owner.ptr_eq(&Arc::downgrade(&frame.channels))
            {
                Ok(())
            } else {
                Err(PyPermissionError::new_err("不能访问其他调用的主体计划"))
            }
        })
    }

    pub(super) fn enter(entry: &'static str, channels: Arc<Channels>) -> Self {
        Self(CURRENT.replace(Some(Frame { entry, channels })))
    }
}

impl Drop for Binding {
    fn drop(&mut self) {
        CURRENT.replace(self.0.take());
    }
}

fn read<T>(get: impl FnOnce(&Frame) -> PyResult<T>) -> PyResult<T> {
    CURRENT.with(|slot| {
        let current = slot.borrow();
        let frame = current
            .as_ref()
            .ok_or_else(|| PyRuntimeError::new_err("kernel 仅在策略调用期间可读"))?;
        get(frame)
    })
}

#[pyclass(frozen)]
pub(super) struct Kernel;

#[pymethods]
impl Kernel {
    #[getter]
    fn tick(&self) -> PyResult<u32> {
        read(|f| Ok(f.channels.tick))
    }

    #[getter]
    fn mi(&self, py: Python<'_>) -> PyResult<PyObject> {
        read(|f| Ok(f.channels.mi.clone_ref(py)))
    }

    #[getter]
    fn gov(&self, py: Python<'_>) -> PyResult<PyObject> {
        read(|f| match f.entry {
            "market" | "rank_orders" | "pricing" | "lending" => {
                Err(PyPermissionError::new_err("市场入口不可读 kernel.gov"))
            }
            _ => Ok(f.channels.gov.clone_ref(py)),
        })
    }

    #[getter]
    fn gi(&self) -> PyResult<PyObject> {
        read(|f| match f.entry {
            "allocate" => Err(PyNotImplementedError::new_err("kernel.gi 查询规则待定")),
            _ => Err(PyPermissionError::new_err("仅 allocate 可查询 kernel.gi")),
        })
    }
}
