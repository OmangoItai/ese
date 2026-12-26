//! Conservative byte budgets for the initial state. Future business data is unbounded.
use super::plan::ExpansionPlan;
use crate::world::Preflight;
use crate::World;
use pyo3::prelude::*;
use std::mem::size_of;

#[derive(FromPyObject)]
pub(super) struct ExecutionPolicy {
    pub batch_size: u32,
    pub warning_bytes: u64,
    pub confirmed: bool,
}

#[derive(FromPyObject)]
pub(super) struct LoadLimits {
    pub max_file_bytes: u64,
    pub max_entities: u64,
    pub max_goods: u64,
    pub max_holdings: u64,
}

#[pyclass(frozen, get_all)]
#[derive(Clone)]
pub(super) struct ResourceEstimate {
    pub generation_memory: u64,
    pub runtime_memory: u64,
    pub disk: u64,
}

const MIB: u128 = 1 << 20;
// Fixed-width ledger record and per-index storage. Include Vec capacity,
// ordered map nodes, allocators, the encoder's staging buffer and scratch space.
const HOLDING: u128 = size_of::<(u32, [i64; 3])>() as u128;
const ROW: u128 = size_of::<(Vec<(u32, [i64; 3])>, u64)>() as u128;

impl ResourceEstimate {
    fn new(
        (entities, goods, holdings, refs): (u64, u64, u64, u64),
        bytes: Option<u64>,
    ) -> Result<Self, String> {
        let (e, g, h, r) = (
            entities as u128,
            goods as u128,
            holdings as u128,
            refs as u128,
        );
        let checked =
            |n: u128| u64::try_from(n).map_err(|_| "CAPACITY: 资源估算超过 u64".to_owned());
        // Definition uses decimal digits, punctuation and the four category names.
        // The encoded quantity is exact after build, bounded above before build.
        let disk = match bytes {
            Some(n) => n as u128,
            None => 2048 + 160 * e + 96 * g + 36 * h + 128 * r,
        };
        let base = 16 * MIB + (ROW + 384) * e + 1024 * g + HOLDING * 4 * h + 192 * r;
        Ok(Self {
            generation_memory: checked(base + 4 * disk)?,
            runtime_memory: checked(base * 3 + 512 * e + 128 * h)?,
            disk: checked(disk)?,
        })
    }

    pub fn plan(plan: &ExpansionPlan) -> Result<Self, String> {
        let mut estimate = Self::new(plan.dimensions(), None)?;
        estimate.generation_memory = estimate
            .generation_memory
            .checked_add(plan.working_bytes())
            .ok_or("CAPACITY: 生成工作区超出 u64")?;
        Ok(estimate)
    }

    pub fn file(p: &Preflight) -> Result<Self, String> {
        // Unknown cardinality of nested definition lists before decoding. The
        // shortest serialized ID takes two bytes (digit plus separator).
        let mut estimate = Self::new((p.entities, p.goods, p.holdings, 0), Some(p.file_bytes))?;
        let variable = p.file_bytes.saturating_mul(32);
        estimate.generation_memory = estimate.generation_memory.saturating_add(variable);
        estimate.runtime_memory = estimate.runtime_memory.saturating_add(variable);
        Ok(estimate)
    }

    pub(crate) fn world(w: &World, bytes: Option<u64>) -> Result<Self, String> {
        let d = w.definition()?;
        let mut refs = d.labels.values().map(Vec::len).sum::<usize>();
        refs += d
            .enterprises
            .values()
            .map(|(products, _)| products.len())
            .sum::<usize>();
        refs += d
            .recipes
            .values()
            .map(|(a, b, _, _)| 1 + a.len() + b.len())
            .sum::<usize>();
        refs += w
            .catalogue
            .good_ids()
            .map(|g| w.catalogue.labels_of(g).len())
            .sum::<usize>();
        Self::new(
            (
                w.n_entities() as u64,
                w.catalogue.n_goods() as u64,
                w.ledger.slots().count() as u64,
                refs as u64,
            ),
            bytes,
        )
    }

    pub fn peak(&self) -> u64 {
        self.generation_memory
            .max(self.runtime_memory)
            .max(self.disk)
    }

    pub fn check(&self, policy: &ExecutionPolicy) -> Result<(), String> {
        if policy.batch_size == 0 {
            return Err("SCHEMA: batch_size 必须为正".into());
        }
        if !policy.confirmed && self.peak() >= policy.warning_bytes {
            return Err(format!(
                "RESOURCE_CONFIRMATION_REQUIRED: {} bytes",
                self.peak()
            ));
        }
        Ok(())
    }
}

pub(crate) fn startup(w: &World, threshold: u64, confirmed: bool) -> PyResult<()> {
    let size = ResourceEstimate::world(w, None)
        .map_err(super::invalid)?
        .runtime_memory;
    if size >= threshold {
        let message = format!("RESOURCE_CONFIRMATION_REQUIRED: 内核启动预计 {size} bytes");
        if !confirmed {
            return Err(super::invalid(message));
        }
        Python::with_gil(|py| {
            py.import("warnings")?
                .call_method1("warn", (message,))
                .map(|_| ())
        })?;
    }
    Ok(())
}
