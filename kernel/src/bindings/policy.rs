use super::plan::PlanHandle;
use super::{invalid, orders::project_order, parse_decide, parse_gov_decl, record};
use crate::runtime::{
    BusinessView, Decision, DecisionResult, DecisionScope, Edit, EnterpriseView, Plan, Policy,
    Proposal, Submission,
};
use crate::Declarations;
use pyo3::{
    prelude::*,
    types::{PyDict, PyLong},
};
use std::collections::BTreeMap as Map;

use super::channels::{Binding, Channels};
use std::sync::Arc;

pub(super) struct PythonPolicy<'py>(&'py PyAny, Option<Arc<Channels>>);

impl<'py> PythonPolicy<'py> {
    pub(super) fn new(policy: &'py PyAny) -> Self {
        Self(policy, None)
    }

    pub(super) fn for_tick(policy: &'py PyAny, state: &crate::runtime::State) -> PyResult<Self> {
        Ok(Self(
            policy,
            Some(Arc::new(Channels::new(policy.py(), state)?)),
        ))
    }

    fn call(
        &self,
        entry: &'static str,
        args: impl IntoPy<Py<pyo3::types::PyTuple>>,
    ) -> PyResult<&'py PyAny> {
        let channels = self.1.as_ref().expect("回调只在整轮执行时调用");
        let _binding = Binding::enter(entry, Arc::clone(channels));
        self.0.call_method1(entry, args)
    }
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

fn subject(py: Python<'_>, input: Decision<'_>) -> PyResult<PyObject> {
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

impl Policy for PythonPolicy<'_> {
    type Error = CallbackError;

    fn custom(&self) -> Result<bool, Self::Error> {
        Ok(self.0.getattr("custom")?.extract()?)
    }
    fn decision_scopes(
        &self,
        count: u32,
        labels: &Map<u32, Vec<u32>>,
    ) -> Result<Vec<DecisionScope>, Self::Error> {
        let scopes: Vec<(usize, Vec<u32>)> = self
            .0
            .call_method1("decision_scopes", (count, labels.to_object(self.0.py())))?
            .extract()?;
        Ok(scopes
            .into_iter()
            .map(|(slot, members)| DecisionScope { slot, members })
            .collect())
    }
    fn decide(
        &self,
        slot: usize,
        inputs: Vec<Decision<'_>>,
        plan: Plan,
    ) -> Result<DecisionResult, Self::Error> {
        let first = inputs.first().ok_or_else(|| invalid("决策作用域为空"))?;
        let tick = first.tick;
        let subjects = inputs
            .into_iter()
            .map(|input| subject(self.0.py(), input))
            .collect::<PyResult<Vec<_>>>()?;
        let py = self.0.py();
        let handle = Py::new(py, PlanHandle::new(plan, self.1.as_ref().unwrap()))?;
        let response = self.call("decide", (slot, subjects, handle.as_ref(py)));
        // 即使回调抛错，也要让策略保存的引用失效并释放排程底表。
        let edits = handle.borrow_mut(py).finish();
        let ret = response?;
        if !ret.is_instance_of::<PyDict>() {
            return Ok(DecisionResult::Plan(submission(ret, edits)?));
        }
        if !edits.is_empty() {
            return Err(invalid("修改计划后必须返回本次 plan").into());
        }
        let declarations = ret
            .downcast::<PyDict>()
            .map_err(|_| invalid("once 决策须返回 {entity_id: DecideDecl}"))?;
        let mut result = Vec::with_capacity(declarations.len());
        for (key, value) in declarations.iter() {
            if !key.is_exact_instance_of::<pyo3::types::PyLong>() {
                return Err(invalid("决策主体 ID 必须是整数").into());
            }
            let entity = key
                .extract::<u32>()
                .map_err(|_| invalid("决策主体 ID 超出范围"))?;
            result.push((entity, parse_decide(value, tick)?));
        }
        Ok(DecisionResult::Declarations(result))
    }
    fn regulate(&self, tick: u32, bank: u32, government: u32) -> Result<Declarations, Self::Error> {
        let ret = self.call("regulate", ())?;
        Ok(parse_gov_decl(ret, tick, bank, government)?)
    }
    fn order_due(&self, ids: &[u64]) -> Result<Vec<u64>, Self::Error> {
        Ok(self.call("order_due", (ids.to_vec(),))?.extract()?)
    }
    fn order_debts(
        &self,
        debts: Map<u64, (i64, i64)>,
    ) -> Result<Option<Vec<(u64, i64)>>, Self::Error> {
        Ok(self.call("order_debts", (debts,))?.extract()?)
    }
    fn declare_bankruptcy(
        &self,
        states: Map<u32, EnterpriseView<'_>>,
    ) -> Result<Vec<u32>, Self::Error> {
        let py = self.0.py();
        let dict = PyDict::new(py);
        for (e, state) in states {
            let d = own(py, state.business)?;
            d.set_item("cash", state.cash)?;
            d.set_item("inventory", state.inventory)?;
            dict.set_item(e, d)?;
        }
        Ok(self.call("declare_bankruptcy", (dict,))?.extract()?)
    }
    fn rank_orders(&self, goods: Map<u64, u32>) -> Result<Option<[Vec<u64>; 3]>, Self::Error> {
        let ranked: Option<(Vec<u64>, Vec<u64>, Vec<u64>)> =
            self.call("rank_orders", (goods,))?.extract()?;
        Ok(ranked.map(|(cash, labour, goods)| [cash, labour, goods]))
    }
    fn lending(&self, buyer: &crate::Order, seller: &crate::Order) -> Result<(i64, i64), String> {
        let view = |o| project_order(self.0.py(), o, true).map_err(|e| e.to_string());
        self.call("lending", (view(buyer)?, view(seller)?))
            .and_then(|r| r.extract())
            .map_err(|e| e.to_string())
    }
    fn pricing(&self, buyer: Decision<'_>, seller: Decision<'_>) -> Result<(i64, i64), String> {
        let py = self.0.py();
        let args = (
            subject(py, buyer).map_err(|e| e.to_string())?,
            subject(py, seller).map_err(|e| e.to_string())?,
        );
        self.call("pricing", args)
            .and_then(|r| r.extract())
            .map_err(|e| e.to_string())
    }
    fn allocate(&self, plan: Plan) -> Result<Submission, Self::Error> {
        let py = self.0.py();
        let handle = Py::new(py, PlanHandle::new(plan, self.1.as_ref().unwrap()))?;
        let response = self.call("allocate", (handle.as_ref(py),));
        let edits = handle.borrow_mut(py).finish();
        Ok(submission(response?, edits)?)
    }
    fn admit(&self, proposal: &Proposal) -> Result<bool, Self::Error> {
        Ok(self
            .call("admit", (record(self.0.py(), proposal)?,))?
            .extract()?)
    }
}
