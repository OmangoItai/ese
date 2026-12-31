// Included only by the isolated R6.1 build, in bindings::engine.
// Keep the normal PythonPolicy, TickRunner.step and quiet-mode report path.
#[pyclass]
pub(super) struct R6Probe {
    log: crate::record::Recorder,
    strategy: PyObject,
    start: Option<std::time::Instant>,
}

#[pymethods]
impl R6Probe {
    #[new]
    fn new(path: std::path::PathBuf, n: u32, smoke: bool, strategy: PyObject) -> PyResult<Self> {
        Ok(Self {
            log: crate::record::Recorder::open(&path, n, smoke).map_err(invalid)?,
            start: None,
            strategy,
        })
    }
    fn generate(&mut self) -> PyResult<std::path::PathBuf> {
        self.log.generate().map_err(invalid)
    }
    fn loaded(&mut self, fingerprint: &str) -> PyResult<()> {
        self.log.loaded(fingerprint).map_err(invalid)
    }
    fn ready(&mut self, engine: &Engine) -> PyResult<()> {
        self.log.ready(engine.live()?).map_err(invalid)
    }
    fn stop(&self) -> PyResult<Option<&'static str>> {
        let reason = self.log.stop().map_err(invalid)?;
        if reason.is_some() {
            crate::platform::phase("verify");
        }
        Ok(reason)
    }
    fn begin(&mut self) {
        self.start = Some(self.log.begin());
    }
    fn end(&self, reason: &str, verified: bool, error: Option<String>) -> PyResult<()> {
        self.log.end(reason, error, verified).map_err(invalid)
    }
}

fn r6_commit(py: Python, policy: &PyAny, next: &State, report: &TickReport) -> PyResult<()> {
    let end = std::time::Instant::now();
    let mut probe = policy.getattr("_r6")?.extract::<PyRefMut<R6Probe>>()?;
    let elapsed = end.duration_since(
        probe
            .start
            .take()
            .ok_or_else(|| invalid("timing_missing"))?,
    );
    let counts: std::collections::BTreeMap<String, u64> =
        probe.strategy.call_method0(py, "counts")?.extract(py)?;
    probe
        .log
        .commit(next, report, elapsed.as_nanos(), serde_json::json!(counts))
        .map_err(invalid)
}
