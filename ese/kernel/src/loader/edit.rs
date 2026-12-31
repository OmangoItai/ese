//! Offline editing keeps untouched records in Rust. The regular expander only sees
//! the catalogue, institutions, changed rows and new batches.
use super::{
    finish, invalid, BatchView, BuildStats, ExecutionPolicy, ExpansionPlan, InitialWorld,
    NativeBuildResult, ResourceEstimate,
};
use crate::world::{EntityKind, Recipe, World};
use pyo3::prelude::*;
use std::collections::{BTreeMap, BTreeSet};

#[pyclass(frozen)]
pub(super) struct EditBase(InitialWorld);

#[pymethods]
impl EditBase {
    #[new]
    fn new(base: &InitialWorld) -> PyResult<Self> {
        if base.source.is_none() {
            return Err(invalid("SCHEMA: edits require a loaded initial world"));
        }
        Ok(Self(base.clone()))
    }

    #[getter]
    fn institutions(&self) -> PyResult<(u32, u32)> {
        let d = self.0.world.immutable_definition().map_err(invalid)?;
        Ok((d.bank_id, d.government_id))
    }

    #[getter]
    fn goods(&self) -> PyResult<Vec<(u32, Vec<u32>, u32)>> {
        let c = &self.0.world.catalogue;
        c.good_ids()
            .map(|g| {
                Ok((
                    g,
                    c.labels_of(g).to_vec(),
                    c.delivery_duration(g).map_err(invalid)?,
                ))
            })
            .collect()
    }

    #[getter]
    fn recipes(&self) -> PyResult<BTreeMap<u32, Recipe>> {
        Ok(self
            .0
            .world
            .immutable_definition()
            .map_err(invalid)?
            .recipes
            .clone())
    }

    #[getter]
    fn entity_label_ids(&self) -> PyResult<BTreeSet<u32>> {
        let d = self.0.world.immutable_definition().map_err(invalid)?;
        Ok(d.labels.values().flatten().copied().collect())
    }

    fn labels_of(&self, id: u32) -> PyResult<Vec<u32>> {
        let d = self.0.world.immutable_definition().map_err(invalid)?;
        Ok(d.labels.get(&id).cloned().unwrap_or_default())
    }

    fn estimate(&self, plan: ExpansionPlan, targets: Vec<u32>) -> PyResult<ResourceEstimate> {
        self.layout(&plan, &targets).map(|x| x.0).map_err(invalid)
    }

    fn expand(
        &self,
        py: Python,
        plan: ExpansionPlan,
        targets: Vec<u32>,
        policy: ExecutionPolicy,
    ) -> PyResult<NativeBuildResult> {
        py.allow_threads(move || {
            let (estimate, n) = self.layout(&plan, &targets)?;
            estimate.check(&policy)?;
            let original = &self.0.world;
            let mut spans = BTreeMap::new();
            let mut batches = Vec::new();
            for (b, &first) in plan.batches.iter().zip(&targets) {
                if first >= original.n_entities() {
                    batches.push(BatchView {
                        key: b.key.clone(),
                        kind: b.kind.clone(),
                        first_entity_id: first,
                        count: b.count,
                    });
                }
                if b.count != 0 {
                    spans.insert(first, (b.first_entity_id, b.count));
                }
            }
            batches.sort_by_key(|b| b.first_entity_id);
            let (patch, diagnostics) = plan.expand_with_diagnostics(policy.batch_size)?;
            let merged = merge(original, &patch, n, spans)?;
            let mut world = finish(merged, policy.warning_bytes, None)?;
            world.source = self.0.source.clone();
            let stats = BuildStats {
                generated_entities: u64::from(n - original.n_entities()),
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
}

impl EditBase {
    fn layout(
        &self,
        plan: &ExpansionPlan,
        targets: &[u32],
    ) -> Result<(ResourceEstimate, u32), String> {
        plan.validate()?;
        let old = &self.0.world;
        let d = old.immutable_definition()?;
        if (d.precision, d.rate_precision, d.pay_period, d.tax_ratio)
            != (
                plan.precision,
                plan.rate_precision,
                plan.pay_period,
                plan.tax_ratio,
            )
            || plan.batches.len() != targets.len()
        {
            return Err("SCHEMA: incompatible edit parameters or missing targets".into());
        }
        // Existing keys can be sparse. New ones start beyond the previous high water mark.
        check_ids(
            old.catalogue.good_ids(),
            plan.goods.iter().map(|g| g.good_id),
            2,
        )?;
        check_ids(
            d.recipes.keys().copied(),
            plan.recipes.iter().map(|r| r.recipe_id),
            0,
        )?;
        let mut next = old.n_entities();
        let mut updates = BTreeSet::new();
        let mut additions = Vec::new();
        for (b, &id) in plan.batches.iter().zip(targets) {
            if id < old.n_entities() {
                if b.count != 1
                    || !updates.insert(id)
                    || !matches!(
                        (d.entity_kinds[id as usize], b.kind.as_str()),
                        (EntityKind::Household, "Household")
                            | (EntityKind::Enterprise, "Enterprise")
                    )
                {
                    return Err("REFERENCE: invalid or repeated edited entity".into());
                }
            } else {
                additions.push((id, b.count));
            }
        }
        additions.sort_unstable();
        for (id, count) in additions {
            if id != next {
                return Err("REFERENCE: discontinuous append".into());
            }
            next = next
                .checked_add(count)
                .ok_or("CAPACITY: entity ID overflow")?;
        }
        let a = ResourceEstimate::world(old, None)?;
        let b = ResourceEstimate::plan(plan)?;
        let add = |x: u64, y| x.checked_add(y).ok_or("CAPACITY: edit estimate overflow");
        let combined = add(a.generation_memory, b.generation_memory)?;
        let estimate = ResourceEstimate {
            generation_memory: add(combined, combined)?,
            runtime_memory: add(a.runtime_memory, b.runtime_memory)?,
            disk: add(a.disk, b.disk)?,
        };
        Ok((estimate, next))
    }
}

fn check_ids(
    old: impl Iterator<Item = u32>,
    mut new: impl Iterator<Item = u32>,
    start: u32,
) -> Result<(), String> {
    let mut next = u64::from(start);
    for id in old {
        if new.next() != Some(id) {
            return Err("REFERENCE: removed or renumbered ID".into());
        }
        next = u64::from(id) + 1;
    }
    for id in new {
        if u64::from(id) != next {
            return Err("REFERENCE: invalid new ID".into());
        }
        next += 1;
    }
    Ok(())
}

fn merge(
    old: &World,
    patch: &World,
    n: u32,
    mut spans: BTreeMap<u32, (u32, u32)>,
) -> Result<World, String> {
    let original = old.immutable_definition()?;
    let changed = patch.immutable_definition()?;
    let mut result = World::new(n);
    result.catalogue = patch.catalogue.clone();
    for (good, balances) in old.ledger.entries(crate::SINK_ENTITY_ID) {
        result
            .ledger
            .set_balance(crate::SINK_ENTITY_ID, good, balances)?;
    }
    let mut d = original.clone();
    d.recipes = changed.recipes.clone();
    d.initial_mi = changed.initial_mi.clone();
    spans.insert(d.bank_id, (changed.bank_id, 1));
    spans.insert(d.government_id, (changed.government_id, 1));
    let mut spans = spans.into_iter().peekable();
    let mut active = None;
    for id in 1..n {
        if spans.peek().is_some_and(|&(first, _)| first == id) {
            active = spans.next();
        }
        let mut stock = (old, id);
        if let Some((first, (row, len))) = active.filter(|(first, (_, len))| id - first < *len) {
            let src = row + (id - first);
            let kind = changed.entity_kinds[src as usize];
            if id >= old.n_entities() {
                d.entity_kinds.push(kind);
            }
            if let Some(labels) = changed.labels.get(&src) {
                d.labels.insert(id, labels.clone());
            } else if !d.labels.get(&id).is_some_and(Vec::is_empty) {
                d.labels.remove(&id);
            }
            if kind == EntityKind::Household {
                d.households.insert(id, changed.households[&src]);
                // Families have no editable general stock field.
            } else {
                stock = (patch, src);
                if kind == EntityKind::Enterprise {
                    d.enterprises.insert(id, changed.enterprises[&src].clone());
                }
            }
            if id - first + 1 == len {
                active = None;
            }
        }
        let (source, src) = stock;
        if src >= source.n_entities() {
            continue;
        }
        for (good, amounts) in source.ledger.entries(src) {
            let qty = amounts[crate::HOLD as usize];
            if good != crate::MONEY_GOOD_ID {
                result.seed_holding(id, good, qty)?;
            } else if !d.households.contains_key(&id) {
                result.seed_money(id, qty)?;
            }
        }
    }
    d.household_count = d.households.len() as u32;
    // One common ledger and definition validator also posts the deposits exactly once.
    result.configure(d)?;
    Ok(result)
}
