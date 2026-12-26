use super::plan::PlanHandle;
use super::{integer, invalid, orders::project_order, parse_gov_decl, record};
use crate::runtime::{
    BusinessView, Decision, DecisionScope, Edit, EnterpriseView, Liquidation, Plan, Policy,
    Proposal, State, Submission,
};
use crate::{market::Groups, Declarations, Fill, Order};
use pyo3::{
    prelude::*,
    types::{PyDict, PyLong, PyTuple},
};
use std::collections::BTreeMap as Map;

use super::channels::{Binding, Channels};
use std::sync::Arc;

pub(super) struct PythonPolicy(PyObject, Option<Arc<Channels>>);

impl PythonPolicy {
    pub(super) fn new(policy: &PyAny) -> Self {
        Self(policy.into(), None)
    }

    pub(super) fn for_tick(policy: &PyAny, state: &crate::runtime::State) -> PyResult<Self> {
        Ok(Self(
            policy.into(),
            Some(Arc::new(Channels::new(policy, state)?)),
        ))
    }

    fn channels(&self) -> Arc<Channels> {
        Arc::clone(self.1.as_ref().expect("回调只在整轮执行时调用"))
    }

    fn call<'py>(
        &'py self,
        py: Python<'py>,
        entry: &'static str,
        args: impl IntoPy<Py<PyTuple>>,
    ) -> PyResult<&'py PyAny> {
        Ok(self.global(py, entry, args, None, None)?.0)
    }

    fn global<'py>(
        &'py self,
        py: Python<'py>,
        entry: &'static str,
        args: impl IntoPy<Py<PyTuple>>,
        writable: Option<Plan>,
        market: Option<&Arc<State>>,
    ) -> PyResult<(&'py PyAny, Vec<Edit>)> {
        let channels = self.channels();
        let (orders, snapshot) = channels.stage(py);
        let owner = Arc::new(());
        let handle = PyCell::new(py, PlanHandle::new(writable.unwrap_or(snapshot), &owner))?;
        let policy = self.0.as_ref(py);
        let plan = policy.getattr("_plan_type")?.call1((handle,))?;
        let response = {
            let _binding = Binding::enter(entry, channels, Some(owner)).with_global(
                policy,
                orders,
                plan.into(),
                market,
            )?;
            policy.call_method1(entry, args)
        };
        let edits = handle.borrow_mut().finish();
        Ok((response?, edits))
    }

    fn call_plan<'py>(
        &'py self,
        py: Python<'py>,
        entry: &'static str,
        plan: Plan,
        call: impl FnOnce(&'py PyAny, &'py PyCell<PlanHandle>) -> PyResult<&'py PyAny>,
    ) -> PyResult<Submission> {
        let owner = Arc::new(());
        let subjects = plan.subjects();
        let handle = PyCell::new(py, PlanHandle::new(plan, &owner))?;
        let response = {
            let _binding =
                Binding::enter(entry, self.channels(), Some(owner)).with_subjects(subjects);
            call(self.0.as_ref(py), handle)
        };
        // 即使回调抛错，也要让策略保存的引用失效并释放排程底表。
        let edits = handle.borrow_mut().finish();
        Self::submission(response?, edits)
    }

    fn submission(interval: &PyAny, edits: Vec<Edit>) -> PyResult<Submission> {
        let bad = || invalid("next_tick 必须是正 u32 整数");
        if !interval.is_exact_instance_of::<PyLong>() {
            return Err(bad());
        }
        Ok(Submission {
            edits,
            interval: interval.extract().map_err(|_| bad())?,
        })
    }
}

pub(super) struct CallbackError(pub PyErr);
impl From<String> for CallbackError {
    fn from(message: String) -> Self {
        Self(invalid(message))
    }
}
impl From<PyErr> for CallbackError {
    fn from(error: PyErr) -> Self {
        Self(error)
    }
}

fn own<'py>(py: Python<'py>, view: BusinessView<'_>) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    if let Some((goods, wage)) = view.enterprise {
        d.set_item("production_goods", goods)?;
        d.set_item("wage_per_tick", wage)?;
    }
    if let Some(income) = view.income {
        d.set_item("income", income)?;
    }
    d.set_item("debts", record(py, &view.debts)?)?;
    d.set_item("employment", view.employment)?;
    d.set_item("production", record(py, &view.production)?)?;
    d.set_item("payroll", record(py, &view.payroll)?)?;
    Ok(d)
}

pub(super) fn subject(py: Python<'_>, input: Decision<'_>) -> PyResult<PyObject> {
    let mut orders = Vec::new();
    for view in input.orders {
        let item = project_order(py, view.order, true)?;
        if let Some(p) = view.pending {
            item.set_item("pending", record(py, p)?)?;
        }
        orders.push(item);
    }
    let business = own(py, input.business)?;
    business.set_item("labels", input.labels)?;
    Ok((input.entity, input.rows, orders, business).into_py(py))
}

fn market_fill(d: &PyDict) -> PyResult<Fill> {
    let good_id = integer(d, "good_id")?;
    let fill = Fill {
        ask_order: integer(d, "ask_order")?,
        bid_order: integer(d, "bid_order")?,
        seller_id: integer(d, "seller_id")?,
        buyer_id: integer(d, "buyer_id")?,
        good_id,
        qty: integer(d, "qty")?,
        price: integer(d, "price")?,
        duration: if good_id == 0 {
            Some(integer(d, "duration")?)
        } else {
            None
        },
    };
    if d.len() != 7 + usize::from(fill.duration.is_some()) {
        return Err(invalid("market 拟成交含额外字段"));
    }
    Ok(fill)
}

impl Policy for PythonPolicy {
    type Error = CallbackError;

    fn observe(&self, state: &State) -> Result<(), Self::Error> {
        Python::with_gil(|py| Ok(self.channels().observe(py, state)?))
    }

    fn pending_switch(&self) -> Result<Option<(bool, bool)>, Self::Error> {
        Ok(self.channels().pending_switch()?)
    }

    fn custom(&self) -> Result<bool, Self::Error> {
        Python::with_gil(|py| {
            let custom: bool = self.0.as_ref(py).getattr("custom")?.extract()?;
            let entry = if custom { "allocate" } else { "market" };
            match self.0.as_ref(py).getattr(entry) {
                Ok(f) if f.is_callable() => (),
                Err(e) if !e.is_instance_of::<pyo3::exceptions::PyAttributeError>(py) => {
                    return Err(e.into())
                }
                _ => return Err(invalid(format!("当前模式必须挂载可调用的 {entry}")).into()),
            }
            Ok(custom)
        })
    }
    fn same_decision(
        &self,
        previous: &Self,
        slot: Option<usize>,
        previous_slot: Option<usize>,
    ) -> Result<bool, Self::Error> {
        Python::with_gil(|py| {
            Ok(self
                .0
                .as_ref(py)
                .call_method1("same_decision", (&previous.0, slot, previous_slot))?
                .extract()?)
        })
    }
    fn decision_scopes(
        &self,
        count: u32,
        labels: &Map<u32, Vec<u32>>,
    ) -> Result<Vec<DecisionScope>, Self::Error> {
        Python::with_gil(|py| {
            let scopes: Vec<(usize, Vec<u32>)> = self
                .0
                .as_ref(py)
                .call_method1("decision_scopes", (count, labels.to_object(py)))?
                .extract()?;
            Ok(scopes
                .into_iter()
                .map(|(slot, members)| DecisionScope { slot, members })
                .collect())
        })
    }
    fn decide(
        &self,
        slot: usize,
        inputs: Vec<Decision<'_>>,
        plan: Plan,
    ) -> Result<Submission, Self::Error> {
        Python::with_gil(|py| {
            let subjects = inputs
                .into_iter()
                .map(|input| subject(py, input))
                .collect::<PyResult<Vec<_>>>()?;
            Ok(self.call_plan(py, "decide", plan, |policy, handle| {
                policy.call_method1("decide", (slot, subjects, handle))
            })?)
        })
    }
    fn regulate(&self, tick: u32, bank: u32, government: u32) -> Result<Declarations, Self::Error> {
        Python::with_gil(|py| {
            let ret = self.call(py, "regulate", ())?;
            Ok(parse_gov_decl(ret, tick, bank, government)?)
        })
    }
    fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, Self::Error> {
        Python::with_gil(|py| Ok(self.call(py, "order_due", (ids.to_vec(),))?.extract()?))
    }
    fn order_debts(
        &self,
        debts: Map<u64, (i64, i64)>,
    ) -> Result<Option<Vec<(u64, i64)>>, Self::Error> {
        Python::with_gil(|py| Ok(self.call(py, "order_debts", (debts,))?.extract()?))
    }
    fn declare_bankruptcy(
        &self,
        cases: Map<u32, EnterpriseView<'_>>,
    ) -> Result<(Vec<u32>, Vec<Liquidation>), Self::Error> {
        Python::with_gil(|py| {
            let result = self.call(py, "declare_bankruptcy", (record(py, &cases)?,))?;
            let encoded: String = py
                .import("json")?
                .call_method1("dumps", (result,))?
                .extract()?;
            serde_json::from_str(&encoded)
                .map_err(|e| invalid(format!("declare_bankruptcy 返回值无效: {e}")).into())
        })
    }
    fn market(
        &self,
        _input: &Groups<&Order>,
        state: &Arc<crate::runtime::State>,
    ) -> Result<Groups<Fill>, Self::Error> {
        Python::with_gil(|py| {
            let groups: Groups<&PyDict> = self
                .global(py, "market", (), None, Some(state))?
                .0
                .extract()
                .map_err(|_| invalid("market 必须返回商品、借贷、雇佣三组拟成交"))?;
            let mut result: Groups<Fill> = Default::default();
            for (output, rows) in result.iter_mut().zip(groups) {
                *output = rows.into_iter().map(market_fill).collect::<PyResult<_>>()?;
            }
            Ok(result)
        })
    }
    fn allocate(&self, plan: Plan) -> Result<Submission, Self::Error> {
        Python::with_gil(|py| {
            let (interval, edits) = self.global(py, "allocate", (), Some(plan), None)?;
            Ok(Self::submission(interval, edits)?)
        })
    }
    fn admit(&self, proposal: &Proposal) -> Result<bool, Self::Error> {
        Python::with_gil(|py| {
            Ok(self
                .call(py, "admit", (record(py, proposal)?,))?
                .extract()?)
        })
    }
}
