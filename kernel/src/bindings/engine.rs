use super::{invalid, policy::PythonPolicy, record, OrderBookView};
use crate::{
    runtime::{Accepted, LogMove, Policy, State, TickReport},
    STATE_NAMES,
};
use pyo3::{
    prelude::*,
    types::{PyDict, PyList},
};
use std::collections::BTreeMap as Map;

#[pyclass]
pub(super) struct Engine {
    state: State,
    policy: PyObject,
    full: bool,
}
#[pymethods]
impl Engine {
    // 兼容已有 Engine 构造签名。
    #[allow(clippy::too_many_arguments)]
    #[new]
    fn new(
        py: Python,
        view: &OrderBookView,
        policy: PyObject,
        seed: u64,
        version: String,
        labels: Map<u32, Vec<u32>>,
        full: bool,
        business: &PyAny,
    ) -> PyResult<Self> {
        let initial = view.initial_state(labels)?;
        let state = State::new(
            initial,
            seed,
            version,
            &PythonPolicy(policy.as_ref(py)),
            business.extract()?,
        )
        .map_err(|e| e.0)?;
        Ok(Self {
            state,
            policy,
            full,
        })
    }
    fn mount(&mut self, py: Python, policy: PyObject, version: String) -> PyResult<PyObject> {
        let custom = PythonPolicy(policy.as_ref(py)).custom().map_err(|e| e.0)?;
        let moves = self
            .state
            .mount(custom, version, self.full)
            .map_err(invalid)?;
        self.policy = policy;
        Ok(encode_moves(py, moves))
    }
    fn snapshot(&self) -> PyResult<String> {
        self.state.snapshot().map_err(invalid)
    }
    #[staticmethod]
    fn restore(
        py: Python,
        data: &str,
        policy: PyObject,
        version: String,
        full: bool,
    ) -> PyResult<Self> {
        let state =
            State::restore(data, &version, &PythonPolicy(policy.as_ref(py))).map_err(|e| e.0)?;
        Ok(Self {
            state,
            policy,
            full,
        })
    }
    #[getter]
    fn tick(&self) -> u32 {
        self.state.tick()
    }
    fn verify(&self) -> PyResult<()> {
        self.state.check(true).map_err(invalid)
    }
    fn balances(&self, e: u32) -> Vec<(u32, [i64; 3])> {
        self.state.balances(e)
    }
    fn settled_count(&self, e: u32) -> u64 {
        self.state.settled_count(e)
    }
    fn due_at(&self, t: u32) -> Vec<u64> {
        self.state.due_at(t)
    }
    fn run_tick(&mut self, py: Python) -> PyResult<PyObject> {
        let mut next = self.state.clone();
        let policy = PythonPolicy(self.policy.as_ref(py));
        let report = next.advance(&policy, self.full).map_err(|e| e.0)?;
        let result = encode_report(py, report)?;
        self.state = next;
        Ok(result.into())
    }
}

fn encode_report(py: Python, report: TickReport) -> PyResult<&PyDict> {
    let out = PyDict::new(py);
    out.set_item("tick", report.tick)?;
    out.set_item("expired", report.expired)?;
    out.set_item("cleared_past", report.cleared_past)?;
    out.set_item("skipped", report.skipped)?;
    out.set_item("proposed", report.proposed)?;
    let accepted = PyList::empty(py);
    for entry in report.accepted {
        match entry {
            Accepted::Special(f) => accepted.append(record(py, &f)?)?,
            Accepted::Goods(r) => {
                let item = PyDict::new(py);
                item.set_item("order_id", r.order_id)?;
                item.set_item("due_at", r.due_at)?;
                item.set_item("tax", r.tax)?;
                item.set_item("price", r.price)?;
                item.set_item("qty", r.qty)?;
                accepted.append(item)?;
            }
        }
    }
    out.set_item("accepted", accepted)?;
    out.set_item("cleared_now", report.cleared_now)?;
    out.set_item("moves", encode_moves(py, report.moves))?;
    Ok(out)
}

fn encode_moves(py: Python, moves: Vec<LogMove>) -> PyObject {
    let rows: Vec<_> = moves
        .into_iter()
        .map(|m| {
            (
                m.template,
                m.good_id,
                m.from.map(|c| (c.entity_id, STATE_NAMES[c.state as usize])),
                m.to.map(|c| (c.entity_id, STATE_NAMES[c.state as usize])),
                m.qty,
            )
        })
        .collect();
    rows.into_py(py)
}
