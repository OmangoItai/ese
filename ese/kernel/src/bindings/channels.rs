//! 每轮生成一次只读公开信息。仅在调用策略期间绑定，嵌套调用结束时恢复外层。
use crate::runtime::{Plan, State};
use pyo3::{
    exceptions::{PyPermissionError, PyRuntimeError},
    prelude::*,
    types::{PyDict, PyTuple, PyType},
};
use std::{
    cell::RefCell,
    collections::HashMap,
    rc::Rc,
    sync::{Arc, Mutex},
};

// 不通过可替换的 Python 模块属性创建挂单代理，否则它可以返回上一轮保存的对象。
fn proxy_type(py: Python<'_>) -> PyResult<&PyType> {
    Ok(py.get_type::<PyDict>().getattr("__dict__")?.get_type())
}

// 只保留本阶段读过的行。首次试算时再按对象身份建反向索引，此后按行追加。
// 正向表持有强引用，索引有效期内对象地址不会复用。
#[derive(Default)]
struct Rows {
    by_id: HashMap<u64, PyObject>,
    origins: Option<HashMap<usize, u64>>,
}

impl Rows {
    fn remember(&mut self, py: Python<'_>, id: u64, row: PyObject) -> PyObject {
        let row = self.by_id.entry(id).or_insert(row);
        if let Some(origins) = &mut self.origins {
            origins.insert(row.as_ptr() as usize, id);
        }
        row.clone_ref(py)
    }

    fn original(&mut self, view: &PyAny) -> Option<u64> {
        let origins = self.origins.get_or_insert_with(|| {
            self.by_id
                .iter()
                .map(|(&id, row)| (row.as_ptr() as usize, id))
                .collect()
        });
        origins.get(&(view.as_ptr() as usize)).copied()
    }
}

// 一个阶段共享冻结的树根，按访问顺序只投影已读订单。
struct Projection {
    view: crate::orders::OpenOrders,
    units: Option<PyObject>,
    proxy: PyObject,
    rows: Mutex<Rows>,
}

#[pyclass(frozen)]
struct OrderGroup {
    stage: Arc<Projection>,
    group: usize,
}

impl OrderGroup {
    fn row(&self, py: Python<'_>, index: usize) -> PyResult<PyObject> {
        let order = self
            .stage
            .view
            .at(self.group, index)
            .ok_or_else(|| pyo3::exceptions::PyIndexError::new_err("挂单下标越界"))?;
        if let Some(obj) = self.stage.rows.lock().unwrap().by_id.get(&order.order_id) {
            return Ok(obj.clone_ref(py));
        }
        let fields = super::orders::project_order(py, order, true)?;
        let row = if let Some(units) = &self.stage.units {
            let actual = units.call_method1(py, "_view", ("Order", fields))?;
            self.stage.proxy.call1(py, (actual,))?
        } else {
            self.stage.proxy.call1(py, (fields,))?
        };
        let mut rows = self.stage.rows.lock().unwrap();
        Ok(rows.remember(py, order.order_id, row))
    }
}

#[pymethods]
impl OrderGroup {
    fn __len__(&self) -> usize {
        self.stage.view.len(self.group)
    }

    fn __reversed__(&self, py: Python<'_>) -> PyResult<PyObject> {
        let rows = (0..self.__len__())
            .rev()
            .map(|i| self.row(py, i))
            .collect::<PyResult<Vec<_>>>()?;
        Ok(PyTuple::new(py, rows).call_method0("__iter__")?.into())
    }

    fn __add__(&self, py: Python<'_>, other: &PyAny) -> PyResult<PyObject> {
        let rows = (0..self.__len__())
            .map(|i| self.row(py, i))
            .collect::<PyResult<Vec<_>>>()?;
        let other = py.get_type::<PyTuple>().call1((other,))?;
        Ok(PyTuple::new(py, rows)
            .call_method1("__add__", (other,))?
            .into())
    }

    fn __radd__(&self, py: Python<'_>, other: &PyTuple) -> PyResult<PyObject> {
        let rows = (0..self.__len__())
            .map(|i| self.row(py, i))
            .collect::<PyResult<Vec<_>>>()?;
        Ok(other
            .call_method1("__add__", (PyTuple::new(py, rows),))?
            .into())
    }

    fn __getitem__(&self, py: Python<'_>, key: &PyAny) -> PyResult<PyObject> {
        if let Ok(slice) = key.downcast::<pyo3::types::PySlice>() {
            let span = slice.indices(
                self.__len__()
                    .try_into()
                    .map_err(|_| super::invalid("切片长度越界"))?,
            )?;
            let rows = (0..span.slicelength)
                .map(|i| self.row(py, (span.start + span.step * i) as usize))
                .collect::<PyResult<Vec<_>>>()?;
            return Ok(PyTuple::new(py, rows).into());
        }
        let index: isize = key.extract()?;
        let pos = if index < 0 {
            self.__len__() as isize + index
        } else {
            index
        };
        self.row(py, pos as usize)
    }
}

#[pyclass(frozen)]
pub(super) struct OpenOrders {
    stage: Arc<Projection>,
    #[pyo3(get)]
    goods: PyObject,
    #[pyo3(get)]
    loans: PyObject,
    #[pyo3(get)]
    labor: PyObject,
}

impl OpenOrders {
    fn new(
        py: Python<'_>,
        view: crate::orders::OpenOrders,
        units: Option<PyObject>,
    ) -> PyResult<Self> {
        let stage = Arc::new(Projection {
            view,
            units,
            proxy: proxy_type(py)?.into(),
            rows: Mutex::default(),
        });
        let make = |group: usize| -> PyResult<PyObject> {
            if stage.view.len(group) == 0 {
                return Ok(PyTuple::empty(py).into());
            }
            Ok(Py::new(
                py,
                OrderGroup {
                    group,
                    stage: stage.clone(),
                },
            )?
            .into_py(py))
        };
        Ok(Self {
            goods: make(0)?,
            loans: make(1)?,
            labor: make(2)?,
            stage,
        })
    }
}

#[pymethods]
impl OpenOrders {
    fn clear(slf: PyRef<'_, Self>) -> PyResult<()> {
        // 只读阶段版本可长期保留。写权限只属于本次分配交给策略的对象。
        let plan = read(|frame| match &frame.global {
            Some((orders, plan))
                if frame.channels.allocate_mode
                    && frame.entry == "allocate"
                    && orders.as_ptr() == slf.as_ptr() =>
            {
                Ok(plan.clone())
            }
            _ => Err(PyPermissionError::new_err(
                "仅本次 allocate 回调可调用 kernel.orders.clear()",
            )),
        })?;
        plan.clear_orders(slf.py())
    }
}

struct Stage {
    orders: Py<OpenOrders>,
    plan: Plan,
}

// 未读取 kernel.plan 时不创建 Python 句柄。访问过的句柄在回调退出时一律失效。
pub(super) struct MacroPlan {
    writable: RefCell<Option<Plan>>,
    policy: PyObject,
    view: pyo3::sync::GILOnceCell<(Py<super::plan::PlanHandle>, PyObject)>,
}

impl MacroPlan {
    pub(super) fn new(policy: &PyAny, writable: Option<Plan>) -> Self {
        Self {
            writable: RefCell::new(writable),
            policy: policy.into(),
            view: pyo3::sync::GILOnceCell::new(),
        }
    }

    fn get(&self, py: Python<'_>, channels: &Channels, owner: &Arc<()>) -> PyResult<PyObject> {
        let (_, view) = self.view.get_or_try_init(py, || -> PyResult<_> {
            let plan = self.writable.borrow_mut().take().unwrap_or_else(|| {
                channels
                    .stage
                    .lock()
                    .unwrap()
                    .as_ref()
                    .unwrap()
                    .plan
                    .clone()
            });
            let handle = Py::new(py, super::plan::PlanHandle::new(plan, owner))?;
            let view = self
                .policy
                .getattr(py, "_plan_type")?
                .call1(py, (&handle,))?;
            Ok((handle, view))
        })?;
        Ok(view.clone_ref(py))
    }

    fn clear_orders(&self, py: Python<'_>) -> PyResult<()> {
        // 只清空而不读取 kernel.plan 时，不必创建 Python 计划视图。
        if let Some((handle, _)) = self.view.get(py) {
            return handle.try_borrow_mut(py)?.clear_orders();
        }
        self.writable
            .borrow_mut()
            .as_mut()
            .ok_or_else(|| PyPermissionError::new_err("本次分配没有计划写权限"))?
            .clear_orders()
            .map_err(PyPermissionError::new_err)
    }

    pub(super) fn finish(&self, py: Python<'_>) -> (Vec<crate::runtime::Edit>, bool) {
        self.view
            .get(py)
            .map(|(h, _)| h.borrow_mut(py).finish())
            .or_else(|| self.writable.borrow_mut().take().map(Plan::finish))
            .unwrap_or_default()
    }
}

// 同一轮内所有宏观入口提出的请求都指向下一轮 P0。冲突必须保留到提交检查，
// 即使 Python 策略捕获了第二次调用的异常，也不能提交先到达的请求。
#[derive(Default)]
struct Switches {
    request: Option<(bool, bool)>,
    conflict: bool,
}

impl Switches {
    fn register(&mut self, signal: (bool, bool)) -> Result<(), &'static str> {
        self.conflict |= self.request.is_some_and(|first| first != signal);
        self.request = Some(signal);
        self.result().map(|_| ())
    }

    fn result(&self) -> Result<Option<(bool, bool)>, &'static str> {
        if self.conflict {
            return Err("同一生效轮次的模式切换冲突");
        }
        Ok(self.request)
    }
}

pub(super) struct Channels {
    catalogue: Arc<crate::GoodsCatalogue>,
    tick: u32,
    precisions: (u32, u32),
    units: Option<PyObject>,
    allocate_mode: bool,
    market_available: bool,
    allocate_available: bool,
    switches: Mutex<Switches>,
    mi: PyObject,
    gi: PyObject,
    gov: PyObject,
    stage: Mutex<Option<Stage>>,
}

impl Channels {
    pub(super) fn new(policy: &PyAny, state: &State) -> PyResult<Self> {
        let py = policy.py();
        let available = |name: &str| -> PyResult<bool> {
            Ok(policy.hasattr(name)? && policy.getattr(name)?.is_callable())
        };
        let proxy = proxy_type(py)?;
        let (mi, gov, tax) = state.public_rules();
        let rules = PyDict::new(py);
        for (name, value) in gov {
            rules.set_item(name, value)?;
        }
        rules.set_item("tax_ratio", tax)?;
        Ok(Self {
            catalogue: state.catalogue(),
            tick: state.tick(),
            precisions: state.precisions(),
            units: if policy.hasattr("_units")? {
                policy.getattr("_units")?.extract()?
            } else {
                None
            },
            allocate_mode: state.is_allocate(),
            market_available: available("market")?,
            allocate_available: available("allocate")?,
            switches: Mutex::default(),
            mi: policy
                .call_method1(
                    "_market",
                    (mi.to_object(py), super::record(py, state.market_info())?),
                )?
                .into(),
            gi: policy
                .call_method1(
                    "_global",
                    (Py::new(
                        py,
                        super::global::PublishedGlobal(state.global_info()),
                    )?,),
                )?
                .into(),
            gov: proxy.call1((rules,))?.into(),
            stage: Mutex::new(None),
        })
    }

    pub(super) fn pending_switch(&self) -> PyResult<Option<(bool, bool)>> {
        self.switches
            .lock()
            .unwrap()
            .result()
            .map_err(super::invalid)
    }

    pub(super) fn observe(&self, py: Python<'_>, state: &State) -> PyResult<()> {
        let units = self.units.as_ref().map(|u| u.clone_ref(py));
        let orders = Py::new(py, OpenOrders::new(py, state.macro_orders(), units)?)?;
        let stage = Stage {
            orders,
            plan: state.macro_plan(),
        };
        let previous = self.stage.lock().unwrap().replace(stage);
        drop(previous);
        Ok(())
    }

    pub(super) fn stage(&self, py: Python<'_>) -> Py<OpenOrders> {
        let stage = self.stage.lock().unwrap();
        stage
            .as_ref()
            .expect("宏观入口必须先发布阶段视图")
            .orders
            .clone_ref(py)
    }
}

struct Quotes {
    state: Arc<State>,
    policy: PyObject,
    stage: Arc<Projection>,
    hooks: [bool; 2],
}

struct Frame {
    subjects: Option<Arc<[u32]>>,
    global: Option<(Py<OpenOrders>, Rc<MacroPlan>)>,
    quotes: Option<Rc<Quotes>>,
    // 同一轮的并行决策共享公开信息，不能用通道身份判断计划归属。
    plan: Option<Arc<()>>,
    entry: &'static str,
    channels: Arc<Channels>,
}

thread_local! {
    static CURRENT: RefCell<Option<Frame>> = const { RefCell::new(None) };
}

pub(super) struct Binding(Option<Frame>);

impl Binding {
    pub(super) fn check_plan(owner: &std::sync::Weak<()>) -> PyResult<()> {
        read(|frame| {
            if frame
                .plan
                .as_ref()
                .is_some_and(|id| owner.ptr_eq(&Arc::downgrade(id)))
            {
                Ok(())
            } else {
                Err(PyPermissionError::new_err("不能访问其他调用的主体计划"))
            }
        })
    }

    pub(super) fn with_global(
        self,
        policy: &PyAny,
        groups: Py<OpenOrders>,
        plan: Rc<MacroPlan>,
        market: Option<&Arc<State>>,
    ) -> PyResult<Self> {
        let quotes = if let Some(state) = market {
            let configured = policy.getattr("functions")?;
            Some(Rc::new(Quotes {
                state: state.clone(),
                policy: policy.into(),
                stage: groups.borrow(policy.py()).stage.clone(),
                hooks: [
                    configured.contains("pricing")?,
                    configured.contains("lending")?,
                ],
            }))
        } else {
            None
        };
        CURRENT.with(|slot| {
            let mut active = slot.borrow_mut();
            let frame = active.as_mut().unwrap();
            frame.global = Some((groups, plan));
            frame.quotes = quotes;
        });
        Ok(self)
    }

    pub(super) fn enter(
        entry: &'static str,
        channels: Arc<Channels>,
        plan: Option<Arc<()>>,
    ) -> Self {
        Self(CURRENT.replace(Some(Frame {
            entry,
            subjects: None,
            global: None,
            plan,
            channels,
            quotes: None,
        })))
    }

    pub(super) fn with_subjects(self, subjects: Option<Arc<[u32]>>) -> Self {
        CURRENT.with(|slot| slot.borrow_mut().as_mut().unwrap().subjects = subjects);
        self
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

fn quote(py: Python<'_>, name: &'static str, buy: &PyAny, sell: &PyAny) -> PyResult<PyObject> {
    let (quotes, channels) = read(|frame| {
        let quotes = frame
            .quotes
            .clone()
            .ok_or_else(|| PyPermissionError::new_err("仅 market 可试算"))?;
        Ok((quotes, frame.channels.clone()))
    })?;
    // 释放线程局部借用后再进入 Python，嵌套世界、异常退出均恢复外层入口。
    let _binding = Binding::enter(name, channels, None);
    let order = |view: &PyAny| {
        let invalid = || PyPermissionError::new_err("只能使用本次 market 的原始挂单");
        // 身份校验前不得触发陌生对象的 __getitem__、__hash__ 或 __eq__。
        let id = quotes
            .stage
            .rows
            .lock()
            .unwrap()
            .original(view)
            .ok_or_else(invalid)?;
        quotes.state.quote_order(id).ok_or_else(invalid)
    };
    let (bid, ask) = (order(buy)?, order(sell)?);
    if bid.buyer_id == 0
        || ask.seller_id == 0
        || bid.good_id != ask.good_id
        || (bid.good_id == 0) != (name == "lending")
    {
        return Err(super::invalid("试算挂单方向、标的或类别错误"));
    }
    let (lo, hi) = crate::Order::intersection(bid, ask);
    if lo > hi {
        return Err(super::invalid("试算报价无交集"));
    }
    if bid.good_id == 1 {
        return Err(super::invalid("试算挂单方向、标的或类别错误"));
    }
    let result = |price: PyObject| match &quotes.stage.units {
        Some(units) => {
            let field = if name == "lending" {
                "mi.loans.rate_avg"
            } else {
                "mi.price"
            };
            units.call_method1(py, "read", (field, price))
        }
        None => Ok(price),
    };
    if !quotes.hooks[usize::from(name == "lending")] {
        let p = crate::fixed::round_even(i128::from(lo) + i128::from(hi), 2);
        return result((p as i64).into_py(py));
    }
    let view = |e| super::policy::subject(py, quotes.state.quote_subject(e));
    let args = (
        name,
        view(bid.buyer_id)?,
        view(ask.seller_id)?,
        buy,
        sell,
        lo,
        hi,
    );
    result(quotes.policy.call_method1(py, "_quote", args)?)
}

fn current_catalogue() -> PyResult<Arc<crate::GoodsCatalogue>> {
    read(|f| match f.entry {
        "pricing" | "lending" => Err(PyPermissionError::new_err("市场入口不可读 kernel.good")),
        _ => Ok(f.channels.catalogue.clone()),
    })
}

// 保存查询方法也不能绕过当前入口权限或沿用上一次调用的世界。
#[pyclass(frozen)]
struct CurrentGoods;

#[pymethods]
#[allow(non_snake_case)]
impl CurrentGoods {
    fn getLabelById(&self, good_id: u32) -> PyResult<Vec<u32>> {
        Ok(current_catalogue()?.labels_of(good_id).to_vec())
    }

    fn getIdByLabel(&self, label_id: u32) -> PyResult<Vec<u32>> {
        Ok(current_catalogue()?.goods_with_label(label_id).to_vec())
    }
}

#[pyclass(frozen)]
pub(super) struct Kernel;

#[pymethods]
impl Kernel {
    fn _in_callback(&self) -> bool {
        CURRENT.with(|slot| slot.borrow().is_some())
    }

    // P0 宏和流水分类由驱动直接调用。嵌套运行时也必须暂时撤销外层回调的权限。
    #[pyo3(signature = (callback, *args))]
    fn _isolated(&self, callback: &PyAny, args: &PyTuple) -> PyResult<PyObject> {
        let _binding = Binding(CURRENT.replace(None));
        Ok(callback.call1(args)?.into())
    }

    fn _precisions(&self) -> PyResult<(u32, u32)> {
        read(|f| Ok(f.channels.precisions))
    }

    #[getter]
    fn units(&self, py: Python<'_>) -> PyResult<Option<PyObject>> {
        read(|f| Ok(f.channels.units.as_ref().map(|u| u.clone_ref(py))))
    }

    #[getter]
    fn mode(&self) -> PyResult<&'static str> {
        read(|f| {
            Ok(if f.channels.allocate_mode {
                "allocate"
            } else {
                "market"
            })
        })
    }

    #[pyo3(signature = (mode, *, pending))]
    fn switch(&self, mode: &str, pending: &str) -> PyResult<()> {
        read(|f| {
            if f.global.is_none() {
                return Err(PyPermissionError::new_err("仅宏观入口可请求下一轮切换"));
            }
            let allocate_mode = match mode {
                "market" => false,
                "allocate" => true,
                _ => return Err(super::invalid("mode 须为 market 或 allocate")),
            };
            let clear = match pending {
                "keep" => false,
                "cancel" => true,
                _ => return Err(super::invalid("pending 须为 keep 或 cancel")),
            };
            if allocate_mode && !f.channels.allocate_available {
                return Err(super::invalid("allocate 模式必须挂载可调用的 allocate"));
            }
            if !allocate_mode && !f.channels.market_available {
                return Err(super::invalid("market 模式必须挂载可调用的 market"));
            }
            f.channels
                .switches
                .lock()
                .unwrap()
                .register((allocate_mode, clear))
                .map_err(super::invalid)
        })
    }

    #[getter]
    fn orders(&self, py: Python<'_>) -> PyResult<Py<OpenOrders>> {
        read(|f| {
            f.global
                .as_ref()
                .map(|(orders, _)| orders.clone_ref(py))
                .ok_or_else(|| PyPermissionError::new_err("仅宏观入口可读 kernel.orders"))
        })
    }

    #[getter]
    fn plan(&self, py: Python<'_>) -> PyResult<PyObject> {
        let (plan, channels, owner) = read(|f| {
            let (_, plan) = f
                .global
                .as_ref()
                .ok_or_else(|| PyPermissionError::new_err("仅宏观入口可读 kernel.plan"))?;
            Ok((
                plan.clone(),
                f.channels.clone(),
                f.plan.as_ref().unwrap().clone(),
            ))
        })?;
        plan.get(py, &channels, &owner)
    }

    #[getter]
    fn subjects(&self, py: Python<'_>) -> PyResult<PyObject> {
        read(|f| Ok(PyTuple::new(py, f.subjects.as_deref().unwrap_or_default()).into()))
    }

    fn pricing(&self, py: Python<'_>, buy_order: &PyAny, sell_order: &PyAny) -> PyResult<PyObject> {
        quote(py, "pricing", buy_order, sell_order)
    }

    fn lending(&self, py: Python<'_>, buy_order: &PyAny, sell_order: &PyAny) -> PyResult<PyObject> {
        quote(py, "lending", buy_order, sell_order)
    }

    #[getter]
    fn good(&self) -> PyResult<CurrentGoods> {
        current_catalogue()?;
        Ok(CurrentGoods)
    }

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
            "pricing" | "lending" => Err(PyPermissionError::new_err("市场入口不可读 kernel.gov")),
            _ => Ok(f.channels.gov.clone_ref(py)),
        })
    }

    #[getter]
    fn gi(&self, py: Python<'_>) -> PyResult<PyObject> {
        read(|f| match f.global {
            Some(_) => Ok(f.channels.gi.clone_ref(py)),
            None => Err(PyPermissionError::new_err("仅宏观入口可查询 kernel.gi")),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::Switches;

    #[test]
    fn pending_switch_conflict_is_order_independent_and_sticky() {
        for (a, b) in [((true, true), (true, false)), ((true, true), (false, true))] {
            for (first, second) in [(a, b), (b, a)] {
                let mut group = Switches::default();
                assert_eq!(group.result(), Ok(None));
                group.register(first).unwrap();
                group.register(first).unwrap();
                assert_eq!(group.result(), Ok(Some(first)));
                assert!(group.register(second).is_err());
                assert!(group.register(first).is_err());
                assert!(group.result().is_err());
            }
        }
    }
}
