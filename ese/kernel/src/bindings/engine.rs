use super::{invalid, policy::PythonPolicy, record, WorldBuilder};
use crate::{
    runtime::{Accepted, LogMove, State, TickReport},
    STATE_NAMES,
};
use pyo3::{
    prelude::*,
    types::{PyDict, PyList},
};

#[pyclass]
pub(super) struct Engine {
    state: Option<State>,
    policy: PyObject,
}
impl Engine {
    fn live(&self) -> PyResult<&State> {
        self.state
            .as_ref()
            .ok_or_else(|| invalid("运行已失败，请从有效存档恢复"))
    }
    fn live_mut(&mut self) -> PyResult<&mut State> {
        self.state
            .as_mut()
            .ok_or_else(|| invalid("运行已失败，请从有效存档恢复"))
    }
    fn install(
        &mut self,
        py: Python,
        policy: PyObject,
        version: String,
        clear: Option<bool>,
        switch: bool,
    ) -> PyResult<()> {
        let old = PythonPolicy::new(self.policy.as_ref(py));
        self.live_mut()?
            .mount(
                &old,
                &PythonPolicy::new(policy.as_ref(py)),
                version,
                switch,
                clear,
            )
            .map_err(|e| e.0)?;
        self.policy = policy;
        Ok(())
    }
}
#[pymethods]
impl Engine {
    #[new]
    #[pyo3(signature=(builder, policy, seed, version, *, confirm_large=false, mi_period=1, mi_noise="0", gi_noise="0"))]
    fn new(
        py: Python,
        builder: &PyAny,
        policy: PyObject,
        seed: u64,
        version: String,
        confirm_large: bool,
        mi_period: u32,
        mi_noise: &str,
        gi_noise: &str,
    ) -> PyResult<Self> {
        let direct;
        let initial;
        let (world, threshold) =
            if let Ok(value) = builder.extract::<PyRef<crate::loader::InitialWorld>>() {
                initial = value;
                (initial.world.as_ref(), initial.warning_bytes)
            } else {
                direct = builder.extract::<PyRef<WorldBuilder>>()?;
                (&direct.world, 1_000_000_000)
            };
        crate::loader::startup(world, threshold, confirm_large)?;
        let state = State::new_with_information(
            world,
            seed,
            version,
            &PythonPolicy::new(policy.as_ref(py)),
            (mi_period, mi_noise, gi_noise),
        )
        .map_err(|e| e.0)?;
        Ok(Self {
            state: Some(state),
            policy,
        })
    }
    #[pyo3(signature = (policy, version, *, clear=None))]
    fn mount(
        &mut self,
        py: Python,
        policy: PyObject,
        version: String,
        clear: Option<bool>,
    ) -> PyResult<()> {
        self.install(py, policy, version, clear, false)
    }

    fn _pending_switch(&self) -> PyResult<Option<(bool, bool)>> {
        Ok(self.live()?.pending_switch())
    }

    fn _consume_switch(&mut self) -> PyResult<()> {
        self.live_mut()?.set_pending_switch(None);
        Ok(())
    }
    fn _abort(&mut self) {
        self.state = None;
    }

    // Python 已在 P0 归并同一生效轮次的请求。
    fn _switch(
        &mut self,
        py: Python,
        policy: PyObject,
        version: String,
        clear: bool,
    ) -> PyResult<()> {
        self.install(py, policy, version, Some(clear), true)
    }

    fn _edit(&mut self, py: Python, data: &str) -> PyResult<()> {
        let tick = self.live()?.tick();
        let state =
            State::edited(data, &PythonPolicy::new(self.policy.as_ref(py))).map_err(|e| e.0)?;
        if state.tick() != tick {
            return Err(invalid("state.tick 与暂停位置不一致"));
        }
        self.state = Some(state);
        Ok(())
    }
    fn _inspect(&self, py: Python, path: Vec<&PyAny>, shallow: bool) -> PyResult<PyObject> {
        super::selection::read(py, self.live()?, path, shallow)
    }
    fn _seed(&self) -> PyResult<u64> {
        Ok(self.live()?.seed())
    }
    fn snapshot(&self) -> PyResult<String> {
        self.live()?.snapshot().map_err(invalid)
    }
    fn _precisions(&self) -> PyResult<(u32, u32)> {
        Ok(self.live()?.precisions())
    }
    #[staticmethod]
    #[pyo3(signature = (data, policy, version, full, *, control=false))]
    fn restore(
        py: Python,
        data: &str,
        policy: PyObject,
        version: String,
        full: bool,
        control: bool,
    ) -> PyResult<Self> {
        let adapter = PythonPolicy::new(policy.as_ref(py));
        let state = if control {
            State::restore_control(data, &version, &adapter)
        } else {
            State::restore(data, &version, &adapter)
        }
        .map_err(|e| e.0)?;
        let _ = full; // 保留旧调用签名，自动断言由构建模式决定。
        Ok(Self {
            state: Some(state),
            policy,
        })
    }
    #[getter]
    fn tick(&self) -> PyResult<u32> {
        Ok(self.live()?.tick())
    }
    fn bankrupt(&self, py: Python) -> PyResult<PyObject> {
        let state = self.live()?;
        let out = PyDict::new(py);
        for (id, outstanding) in state.bankrupt_outstanding() {
            let row = PyDict::new(py);
            let mut stock: std::collections::BTreeMap<_, _> = state
                .balances(id)
                .into_iter()
                .filter_map(|(g, b)| (b[0] != 0).then_some((g, b[0])))
                .collect();
            row.set_item("cash", stock.remove(&0).unwrap_or(0))?;
            row.set_item("inventory", stock)?;
            row.set_item("outstanding", outstanding)?;
            out.set_item(id, row)?;
        }
        Ok(out.into())
    }
    fn verify(&self) -> PyResult<()> {
        self.live()?.verify().map_err(invalid)
    }
    fn balances(&self, e: u32) -> PyResult<Vec<(u32, [i64; 3])>> {
        Ok(self.live()?.balances(e))
    }
    fn settled_count(&self, e: u32) -> PyResult<u64> {
        Ok(self.live()?.settled_count(e))
    }
    fn due_at(&self, t: u32) -> PyResult<Vec<u64>> {
        Ok(self.live()?.due_at(t))
    }

    #[pyo3(signature = (*, reports=true, moves=true, defaults=true))]
    fn run_tick(
        &mut self,
        py: Python,
        reports: bool,
        moves: bool,
        defaults: bool,
    ) -> PyResult<PyObject> {
        let policy = PythonPolicy::for_tick(self.policy.as_ref(py), self.live()?)?;
        let mut state = self.state.take().unwrap();
        state.set_output(reports, moves);
        let (next, report) = py.allow_threads(|| state.advance(&policy)).map_err(|e| {
            let _ = e.0.value(py).setattr("ese_stage", policy.current_phase());
            e.0
        })?;
        let result = encode_report(py, report, reports, moves, defaults)?;
        self.state = Some(next);
        Ok(result.into())
    }
}

fn encode_report(
    py: Python,
    report: TickReport,
    reports: bool,
    moves: bool,
    defaults: bool,
) -> PyResult<&PyDict> {
    let out = PyDict::new(py);
    out.set_item("tick", report.tick)?;
    if defaults {
        out.set_item("defaults", record(py, &report.defaults)?)?;
    }
    if moves {
        out.set_item("moves", encode_moves(py, report.moves))?;
    }
    if !reports {
        return Ok(out);
    }
    out.set_item("expired", report.expired)?;
    out.set_item("cleared_past", report.cleared_past)?;
    out.set_item("skipped", report.skipped)?;
    out.set_item("proposed", report.proposed)?;
    out.set_item("layoffs", record(py, &report.layoffs)?)?;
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
