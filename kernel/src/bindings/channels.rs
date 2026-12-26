//! 每轮生成一次只读公开信息。仅在调用策略期间绑定，嵌套调用结束时恢复外层。
use crate::runtime::{Plan, State};
use pyo3::{
    exceptions::{PyPermissionError, PyRuntimeError},
    prelude::*,
    types::{PyDict, PyTuple},
};
use std::{
    cell::RefCell,
    rc::Rc,
    sync::{Arc, Mutex},
};

#[pyclass(frozen)]
pub(super) struct OpenOrders {
    #[pyo3(get)]
    goods: Py<PyTuple>,
    #[pyo3(get)]
    loans: Py<PyTuple>,
    #[pyo3(get)]
    labor: Py<PyTuple>,
}

// 订单投影每个阶段只生成一次；只读排程使用写时复制底表，不克隆全部未来指令。
struct Stage {
    orders: Py<OpenOrders>,
    plan: Plan,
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
    central: bool,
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
        let proxy = py.import("types")?.getattr("MappingProxyType")?;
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
            central: state.is_central(),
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
        let proxy = py.import("types")?.getattr("MappingProxyType")?;
        let freeze = |orders: Vec<&crate::Order>| -> PyResult<Py<PyTuple>> {
            let rows = orders
                .into_iter()
                .map(|o| proxy.call1((super::orders::project_order(py, o, true)?,)))
                .collect::<PyResult<Vec<_>>>()?;
            Ok(PyTuple::new(py, rows).into())
        };
        let [goods, loans, labor] = state.macro_orders();
        let orders = Py::new(
            py,
            OpenOrders {
                goods: freeze(goods)?,
                loans: freeze(loans)?,
                labor: freeze(labor)?,
            },
        )?;
        let stage = Stage {
            orders,
            plan: state.macro_plan(),
        };
        let previous = self.stage.lock().unwrap().replace(stage);
        drop(previous);
        Ok(())
    }

    pub(super) fn stage(&self, py: Python<'_>) -> (Py<OpenOrders>, Plan) {
        let stage = self.stage.lock().unwrap();
        let active = stage.as_ref().expect("宏观入口必须先发布阶段视图");
        (active.orders.clone_ref(py), active.plan.clone())
    }
}

// 只有当前 market 收到的挂单对象可以试算。订单 ID 不能充当查询私有状态的凭证。
struct Quotes {
    state: Arc<State>,
    policy: PyObject,
    orders: std::collections::BTreeMap<usize, u64>,
}

struct Frame {
    subjects: Option<Arc<[u32]>>,
    global: Option<(Py<OpenOrders>, PyObject)>,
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
        plan: PyObject,
        market: Option<&Arc<State>>,
    ) -> PyResult<Self> {
        let quotes = if let Some(state) = market {
            let py = policy.py();
            let mut orders = std::collections::BTreeMap::new();
            let views = groups.borrow(py);
            for view in views
                .goods
                .as_ref(py)
                .iter()
                .chain(views.loans.as_ref(py).iter())
            {
                orders.insert(
                    view.as_ptr() as usize,
                    view.get_item("order_id")?.extract()?,
                );
            }
            Some(Rc::new(Quotes {
                state: state.clone(),
                policy: policy.into(),
                orders,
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
        quotes
            .orders
            .get(&(view.as_ptr() as usize))
            .and_then(|&id| quotes.state.quote_order(id))
            .ok_or_else(|| PyPermissionError::new_err("只能使用本次 market 的原始挂单"))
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
    Ok(quotes.policy.call_method1(py, "_quote", args)?)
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
    fn _precisions(&self) -> PyResult<(u32, u32)> {
        read(|f| Ok(f.channels.precisions))
    }

    #[getter]
    fn mode(&self) -> PyResult<&'static str> {
        read(|f| {
            Ok(if f.channels.central {
                "central"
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
            let central = match mode {
                "market" => false,
                "central" => true,
                _ => return Err(super::invalid("mode 须为 market 或 central")),
            };
            let clear = match pending {
                "keep" => false,
                "cancel" => true,
                _ => return Err(super::invalid("pending 须为 keep 或 cancel")),
            };
            if central && !f.channels.allocate_available {
                return Err(super::invalid("中央计划必须挂载可调用的 allocate"));
            }
            if !central && !f.channels.market_available {
                return Err(super::invalid("默认市场必须挂载可调用的 market"));
            }
            f.channels
                .switches
                .lock()
                .unwrap()
                .register((central, clear))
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
        read(|f| {
            f.global
                .as_ref()
                .map(|(_, plan)| plan.clone_ref(py))
                .ok_or_else(|| PyPermissionError::new_err("仅宏观入口可读 kernel.plan"))
        })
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
