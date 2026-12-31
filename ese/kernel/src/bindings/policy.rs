use super::plan::PlanHandle;
pub(super) use super::subject::subject;
use super::{integer, invalid, parse_gov_decl};
use crate::runtime::{
    Decision, DecisionScope, DueDebt, Edit, EnterpriseView, Liquidation, Plan, Policy, Proposal,
    State, Submission,
};
use crate::{market::Groups, Declarations, Fill};
use pyo3::{
    prelude::*,
    types::{PyDict, PyLong, PyTuple},
};
use std::collections::BTreeMap as Map;

use super::channels::{Binding, Channels};
use std::sync::Arc;

pub(super) struct PythonPolicy(
    PyObject,
    Option<Arc<Channels>>,
    std::sync::Mutex<&'static str>,
    [bool; 3],
);

impl PythonPolicy {
    pub(super) fn new(policy: &PyAny) -> Self {
        Self(policy.into(), None, std::sync::Mutex::new("P0"), [false; 3])
    }

    pub(super) fn for_tick(policy: &PyAny, state: &crate::runtime::State) -> PyResult<Self> {
        let functions = policy.getattr("functions")?;
        let enabled =
            |key: &str| -> PyResult<bool> { Ok(!functions.call_method1("get", (key,))?.is_none()) };
        Ok(Self(
            policy.into(),
            Some(Arc::new(Channels::new(policy, state)?)),
            std::sync::Mutex::new("P0"),
            [
                enabled("order_due")?,
                enabled("order_debts")?,
                enabled("declare_bankruptcy")?,
            ],
        ))
    }
    pub(super) fn current_phase(&self) -> &'static str {
        *self.2.lock().unwrap()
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
    ) -> PyResult<(&'py PyAny, (Vec<Edit>, bool))> {
        let channels = self.channels();
        let orders = channels.stage(py);
        let owner = Arc::new(());
        let policy = self.0.as_ref(py);
        let plan = std::rc::Rc::new(super::channels::MacroPlan::new(policy, writable));
        let response = {
            let _binding = Binding::enter(entry, channels, Some(owner)).with_global(
                policy,
                orders,
                plan.clone(),
                market,
            )?;
            policy.call_method1(entry, args)
        };
        let edits = plan.finish(py);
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

    fn submission(
        interval: &PyAny,
        (edits, clear_orders): (Vec<Edit>, bool),
    ) -> PyResult<Submission> {
        let bad = || invalid("next_tick 必须是正 u32 整数");
        if !interval.is_exact_instance_of::<PyLong>() {
            return Err(bad());
        }
        Ok(Submission {
            edits,
            clear_orders,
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

    fn phase(&self, name: &'static str) {
        *self.2.lock().unwrap() = name;
    }
    fn has_order_due(&self) -> bool {
        self.3[0]
    }
    fn has_order_debts(&self) -> bool {
        self.3[1]
    }
    fn has_declare_bankruptcy(&self) -> bool {
        self.3[2]
    }
    fn observe(&self, state: &State) -> Result<(), Self::Error> {
        Python::with_gil(|py| Ok(self.channels().observe(py, state)?))
    }

    fn pending_switch(&self) -> Result<Option<(bool, bool)>, Self::Error> {
        Ok(self.channels().pending_switch()?)
    }

    fn is_allocate(&self) -> Result<bool, Self::Error> {
        Python::with_gil(|py| {
            let allocate_mode: bool = self.0.as_ref(py).getattr("allocate_mode")?.extract()?;
            let entry = if allocate_mode { "allocate" } else { "market" };
            match self.0.as_ref(py).getattr(entry) {
                Ok(f) if f.is_callable() => (),
                Err(e) if !e.is_instance_of::<pyo3::exceptions::PyAttributeError>(py) => {
                    return Err(e.into())
                }
                _ => return Err(invalid(format!("当前模式必须挂载可调用的 {entry}")).into()),
            }
            Ok(allocate_mode)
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
    fn order_due(&self, orders: &[&crate::Order]) -> Result<Vec<u64>, Self::Error> {
        Python::with_gil(|py| {
            let rows = orders
                .iter()
                .map(|o| super::orders::order_to_dict(py, o))
                .collect::<PyResult<Vec<_>>>()?;
            Ok(self.call(py, "order_due", (rows,))?.extract()?)
        })
    }
    fn order_debts(&self, debts: &[DueDebt]) -> Result<Option<Vec<(u64, i64)>>, Self::Error> {
        Python::with_gil(|py| {
            let rows = PyTuple::new(
                py,
                debts.iter().map(|d| {
                    (
                        d.id,
                        d.debtor_id,
                        d.creditor_id,
                        d.due_tick,
                        d.is_wage,
                        d.outstanding,
                        d.cash,
                    )
                }),
            );
            Ok(self.call(py, "order_debts", (rows,))?.extract()?)
        })
    }
    fn declare_bankruptcy(
        &self,
        cases: Map<u32, EnterpriseView<'_>>,
    ) -> Result<(Vec<u32>, Vec<Liquidation>), Self::Error> {
        Python::with_gil(|py| {
            let data = super::subject::cases(py, cases)?;
            let (ids, actions): (Vec<u32>, Vec<&PyDict>) =
                self.call(py, "declare_bankruptcy", (data,))?.extract()?;
            Ok((
                ids,
                actions
                    .into_iter()
                    .map(super::subject::liquidation)
                    .collect::<PyResult<Vec<_>>>()
                    .map_err(|e| invalid(format!("declare_bankruptcy 返回值无效: {e}")))?,
            ))
        })
    }
    fn market(&self, state: &Arc<crate::runtime::State>) -> Result<Groups<Fill>, Self::Error> {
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
                .call(py, "admit", (super::subject::proposal(py, proposal)?,))?
                .extract()?)
        })
    }
}
