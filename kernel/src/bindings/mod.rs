use crate::{MONEY_GOOD_ID, SINK_ENTITY_ID, STATE_NAMES, USER_GOOD_ID_START, WORLD_VERSION};
use pyo3::exceptions::PyValueError as Invalid;
use pyo3::prelude::*;
use serde::Serialize;
mod channels;
mod declarations;
mod engine;
mod orders;
mod plan;
mod policy;
mod views;
mod world;

use declarations::{parse_decide, parse_gov_decl};

pub use orders::OrderBookView;
pub use views::{GoodView, LedgerView};
pub use world::WorldBuilder;

pub(crate) fn register(m: &PyModule) -> PyResult<()> {
    m.add("kernel", Py::new(m.py(), channels::Kernel)?)?;
    m.add("WORLD_VERSION", WORLD_VERSION)?;
    m.add("LABOR_GOOD_ID", 1u32)?;
    m.add("MONEY_GOOD_ID", MONEY_GOOD_ID)?;
    m.add("USER_GOOD_ID_START", USER_GOOD_ID_START)?;
    m.add("SINK_ENTITY_ID", SINK_ENTITY_ID)?;
    m.add("STATE_NAMES", STATE_NAMES.to_vec())?;
    m.add_class::<engine::Engine>()?;
    m.add_class::<GoodView>()?;
    m.add_class::<WorldBuilder>()?;
    m.add_class::<LedgerView>()?;
    m.add_class::<OrderBookView>()?;
    Ok(())
}

fn invalid(e: impl ToString) -> PyErr {
    Invalid::new_err(e.to_string())
}
fn record<'p, T: Serialize>(py: Python<'p>, v: &T) -> PyResult<&'p PyAny> {
    py.import("json")?
        .call_method1("loads", (serde_json::to_string(v).map_err(invalid)?,))
}
