//! 只读句柄持有轮初版本。只转换本次查询需要的记录。
use super::{invalid, record};
use crate::runtime::Global;
use pyo3::{exceptions::PyKeyError, prelude::*};
use std::sync::Arc;

#[pyclass(frozen)]
pub(super) struct PublishedGlobal(pub(super) Arc<Global>);

#[pymethods]
impl PublishedGlobal {
    #[new]
    fn new(snapshot: &str) -> PyResult<Self> {
        serde_json::from_str(snapshot).map(Self).map_err(invalid)
    }

    #[getter]
    fn tick(&self) -> u32 {
        self.0.tick
    }

    fn length(&self, group: &str) -> PyResult<usize> {
        let g = &self.0;
        Ok(match group {
            "entities" => g.entities.len(),
            "households" => g.households.len(),
            "enterprises" => g.enterprises.len(),
            "production" => g.production.len(),
            "recipes" => g.recipes.len(),
            "inventory" => g.goods.len(),
            "debts" => g.debts.len(),
            "transit" => g.transit.len(),
            _ => return Err(PyKeyError::new_err(group.to_owned())),
        })
    }

    fn keys(&self, group: &str) -> PyResult<Vec<u64>> {
        let g = &self.0;
        Ok(match group {
            "entities" => g.entities.keys().copied().map(u64::from).collect(),
            "households" => g.households.keys().copied().map(u64::from).collect(),
            "enterprises" => g.enterprises.keys().copied().map(u64::from).collect(),
            "production" => g.production.keys().copied().map(u64::from).collect(),
            "recipes" => g.recipes.keys().copied().map(u64::from).collect(),
            "inventory" => g.goods.iter().copied().map(u64::from).collect(),
            "debts" => g.debts.keys().copied().collect(),
            "transit" => g.transit.keys().copied().collect(),
            _ => return Err(PyKeyError::new_err(group.to_owned())),
        })
    }

    fn row(&self, py: Python<'_>, group: &str, key: u64) -> PyResult<PyObject> {
        let g = &self.0;
        let missing = || PyKeyError::new_err(key);
        let id = || u32::try_from(key).map_err(|_| missing());
        Ok(match group {
            "entities" => return Ok(g.entities.get(&id()?).ok_or_else(missing)?.cash.into_py(py)),
            "households" => record(py, g.households.get(&id()?).ok_or_else(missing)?)?,
            "enterprises" => record(py, g.enterprises.get(&id()?).ok_or_else(missing)?)?,
            "production" => record(py, g.production.get(&id()?).ok_or_else(missing)?)?,
            "recipes" => record(py, g.recipes.get(&id()?).ok_or_else(missing)?)?,
            "debts" => record(py, g.debts.get(&key).ok_or_else(missing)?)?,
            "transit" => record(py, g.transit.get(&key).ok_or_else(missing)?)?,
            _ => return Err(missing()),
        }
        .into())
    }

    fn inventory(&self, e: u32, good: u32) -> PyResult<i64> {
        let g = &self.0;
        g.goods
            .binary_search(&good)
            .map_err(|_| PyKeyError::new_err(good))?;
        let entity = g.entities.get(&e).ok_or_else(|| PyKeyError::new_err(e))?;
        Ok(entity.inventory.get(&good).copied().unwrap_or(0))
    }

    fn capacity(&self, e: u32, recipe: u32) -> PyResult<Option<i64>> {
        self.0
            .capacity(e, recipe)
            .map_err(|_| PyKeyError::new_err(recipe))
    }

    fn total(&self, field: &str, good_id: Option<u32>) -> PyResult<i128> {
        self.0.total(field, good_id).map_err(invalid)
    }
}
