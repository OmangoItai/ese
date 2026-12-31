//! The loader boundary owns all input data before releasing the GIL.
mod continuous;
mod edit;
mod files;
mod plan;
mod random;
#[cfg(test)]
mod reference;
mod resource;
mod statistics;

use crate::{bindings::world::world_fingerprint, encode_world, world, World, WORLD_VERSION};
use plan::ExpansionPlan;
use pyo3::{exceptions::PyValueError, prelude::*};
pub(crate) use resource::startup;
use resource::{ExecutionPolicy, LoadLimits, ResourceEstimate};
use std::{collections::BTreeMap, path::PathBuf, sync::Arc};

fn invalid(message: impl ToString) -> PyErr {
    PyValueError::new_err(message.to_string())
}

pub(crate) fn check_direct_load(p: &world::Preflight, confirmed: bool) -> Result<(), String> {
    let estimate = ResourceEstimate::file(p)?;
    let policy = ExecutionPolicy {
        batch_size: 10_000,
        warning_bytes: 1_000_000_000,
        confirmed,
    };
    estimate.check(&policy)?;
    if estimate.peak() >= policy.warning_bytes {
        Python::with_gil(|py| -> PyResult<()> {
            py.import("warnings")?
                .call_method1("warn", (format!("加载预计 {} bytes", estimate.peak()),))?;
            Ok(())
        })
        .map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[pyclass(frozen)]
#[derive(Clone)]
pub(crate) struct InitialWorld {
    pub(crate) world: Arc<World>,
    pub(crate) warning_bytes: u64,
    estimate: ResourceEstimate,
    fingerprint: String,
    source: Option<Arc<files::Source>>,
}

#[pymethods]
impl InitialWorld {
    #[getter]
    fn n_entities(&self) -> u32 {
        self.world.n_entities()
    }

    #[getter]
    fn estimate(&self) -> ResourceEstimate {
        self.estimate.clone()
    }

    #[getter]
    fn fingerprint(&self) -> &str {
        &self.fingerprint
    }

    #[getter]
    fn initial_mi(&self) -> PyResult<BTreeMap<u32, i64>> {
        Ok(self
            .world
            .immutable_definition()
            .map_err(invalid)?
            .initial_mi
            .clone())
    }

    #[getter]
    fn parameters(&self) -> PyResult<(u32, u32, u32, (i64, i64))> {
        let d = self.world.immutable_definition().map_err(invalid)?;
        Ok((d.precision, d.rate_precision, d.pay_period, d.tax_ratio))
    }

    fn labels(&self) -> PyResult<BTreeMap<u32, Vec<u32>>> {
        Ok(self
            .world
            .immutable_definition()
            .map_err(invalid)?
            .labels
            .clone())
    }

    fn kind(&self, id: u32) -> PyResult<String> {
        let d = self.world.immutable_definition().map_err(invalid)?;
        d.entity_kinds
            .get(id as usize)
            .map(|k| format!("{k:?}"))
            .ok_or_else(|| invalid("REFERENCE: entity_id"))
    }

    fn holdings(&self, id: u32) -> PyResult<Vec<(u32, i64)>> {
        if id >= self.n_entities() {
            return Err(invalid("REFERENCE: entity_id"));
        }
        Ok(self
            .world
            .ledger
            .entries(id)
            .into_iter()
            .map(|(good, balances)| (good, balances[crate::HOLD as usize]))
            .collect())
    }

    // 实际值访问只投影所选账格或定义字段，不复制整户库存、产品列表或配方表。
    fn _unit_value(&self, field: &str, id: u32, good_id: Option<u32>) -> PyResult<i64> {
        let d = self.world.immutable_definition().map_err(invalid)?;
        let missing = || pyo3::exceptions::PyKeyError::new_err((field.to_owned(), id, good_id));
        match (field, good_id) {
            ("holdings", Some(g)) if id < self.n_entities() => {
                if g != crate::MONEY_GOOD_ID && !self.world.catalogue.is_registered(g) {
                    return Err(missing());
                }
                Ok(self
                    .world
                    .ledger
                    .balance(crate::Cell::new(id, g, crate::HOLD)))
            }
            ("deposit", None) => d.households.get(&id).map(|row| row.1).ok_or_else(missing),
            ("wage", None) => d.enterprises.get(&id).map(|row| row.1).ok_or_else(missing),
            ("initial_mi", None) => d.initial_mi.get(&id).copied().ok_or_else(missing),
            ("inputs" | "outputs", Some(g)) => {
                let recipe = d.recipes.get(&id).ok_or_else(missing)?;
                let basket = if field == "inputs" {
                    &recipe.0
                } else {
                    &recipe.1
                };
                basket.get(&g).copied().ok_or_else(missing)
            }
            _ => Err(missing()),
        }
    }

    fn household(&self, id: u32) -> PyResult<Option<(i64, i64)>> {
        Ok(self
            .world
            .immutable_definition()
            .map_err(invalid)?
            .households
            .get(&id)
            .copied())
    }

    fn enterprise(&self, id: u32) -> PyResult<Option<world::Enterprise>> {
        Ok(self
            .world
            .immutable_definition()
            .map_err(invalid)?
            .enterprises
            .get(&id)
            .cloned())
    }
}

#[pyclass(frozen, get_all)]
#[derive(Clone)]
struct BatchView {
    key: String,
    kind: String,
    first_entity_id: u32,
    count: u32,
}

#[pyclass(frozen, get_all)]
#[derive(Clone)]
struct BuildStats {
    generated_entities: u64,
    nonzero_holdings: u64,
    peak_resident_bytes: Option<u64>,
    encoded_bytes: u64,
}

#[derive(Clone)]
#[pyclass(frozen, get_all)]
pub(crate) struct NativeDiagnostic {
    pub batch_key: String,
    pub batch_index: u32,
    pub field_path: String,
    pub actual: String,
    pub expected: String,
    pub message: String,
    pub count: u64,
    pub source: u32,
}

#[pyclass(frozen, get_all)]
struct NativeBuildResult {
    world: InitialWorld,
    batches: Vec<BatchView>,
    stats: BuildStats,
    fingerprint: String,
    diagnostics: Vec<NativeDiagnostic>,
}

fn finish(
    world: World,
    warning_bytes: u64,
    source: Option<files::Source>,
) -> Result<InitialWorld, String> {
    let encoded = encode_world(&world)?;
    let estimate = ResourceEstimate::world(&world, Some(encoded.len() as u64))?;
    let fingerprint = world_fingerprint(&encoded);
    Ok(InitialWorld {
        world: Arc::new(world),
        warning_bytes,
        estimate,
        fingerprint,
        source: source.map(Arc::new),
    })
}

#[pyfunction]
fn estimate(plan: ExpansionPlan) -> PyResult<ResourceEstimate> {
    plan.validate().map_err(invalid)?;
    ResourceEstimate::plan(&plan).map_err(invalid)
}

#[pyfunction]
fn expand(py: Python, plan: ExpansionPlan, policy: ExecutionPolicy) -> PyResult<NativeBuildResult> {
    py.allow_threads(move || {
        let estimate = ResourceEstimate::plan(&plan)?;
        estimate.check(&policy)?;
        let batches = plan
            .batches
            .iter()
            .map(|b| BatchView {
                key: b.key.clone(),
                kind: b.kind.clone(),
                first_entity_id: b.first_entity_id,
                count: b.count,
            })
            .collect();
        let (expanded, diagnostics) = plan.expand_with_diagnostics(policy.batch_size)?;
        let world = finish(expanded, policy.warning_bytes, None)?;
        let stats = BuildStats {
            generated_entities: u64::from(world.world.n_entities() - 1),
            nonzero_holdings: world.world.ledger.slots().count() as u64,
            encoded_bytes: world.estimate.disk,
            peak_resident_bytes: None,
        };
        Ok::<_, String>(NativeBuildResult {
            fingerprint: world.fingerprint.clone(),
            world,
            batches,
            stats,
            diagnostics,
        })
    })
    .map_err(invalid)
}

#[pyclass(frozen, get_all)]
struct LoadPreflight {
    world_version: u32,
    file_bytes: u64,
    estimate: ResourceEstimate,
}

#[pyfunction]
fn preflight(path: PathBuf, limits: LoadLimits) -> PyResult<LoadPreflight> {
    let p = world::preflight(&path).map_err(invalid)?;
    if p.entities > limits.max_entities
        || p.goods > limits.max_goods
        || p.holdings > limits.max_holdings
        || p.file_bytes > limits.max_file_bytes
    {
        return Err(invalid("CAPACITY: world exceeds load limits"));
    }
    Ok(LoadPreflight {
        world_version: WORLD_VERSION,
        file_bytes: p.file_bytes,
        estimate: ResourceEstimate::file(&p).map_err(invalid)?,
    })
}

#[pyclass(frozen, get_all)]
struct LoadedWorld {
    world: InitialWorld,
    definition: InitialWorld,
    stats: BuildStats,
}

#[pyfunction]
fn load(py: Python, path: PathBuf, policy: ExecutionPolicy) -> PyResult<LoadedWorld> {
    let source = files::Source::open(&path)?;
    py.allow_threads(move || {
        let loaded =
            world::load_world_checked(&path, |info| ResourceEstimate::file(info)?.check(&policy))?;
        let world = finish(loaded, policy.warning_bytes, Some(source))?;
        let stats = BuildStats {
            generated_entities: 0,
            nonzero_holdings: world.world.ledger.slots().count() as u64,
            encoded_bytes: world.estimate.disk,
            peak_resident_bytes: None,
        };
        // Keep the structured edit base separate from the published world.
        let definition = InitialWorld {
            world: Arc::new((*world.world).clone()),
            ..world.clone()
        };
        Ok::<_, String>(LoadedWorld {
            world,
            definition,
            stats,
        })
    })
    .map_err(invalid)
}

pub(crate) fn register(m: &PyModule) -> PyResult<()> {
    m.add_class::<InitialWorld>()?;
    let loader = PyModule::new(m.py(), "loader")?;
    loader.add_function(wrap_pyfunction!(estimate, loader)?)?;
    loader.add_function(wrap_pyfunction!(expand, loader)?)?;
    loader.add_function(wrap_pyfunction!(preflight, loader)?)?;
    loader.add_function(wrap_pyfunction!(load, loader)?)?;
    loader.add_function(wrap_pyfunction!(files::export, loader)?)?;
    loader.add_class::<edit::EditBase>()?;
    loader.add_function(wrap_pyfunction!(statistics::statistics, loader)?)?;
    loader.add_function(wrap_pyfunction!(plan::preview::preview_sample, loader)?)?;
    m.add_submodule(loader)
}
