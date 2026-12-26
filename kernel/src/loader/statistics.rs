//! Aggregate an immutable initial world without copying entity records into Python.
use super::{invalid, InitialWorld};
use crate::{EntityKind, World, HOLD, MONEY_GOOD_ID};
use pyo3::prelude::*;
use std::collections::{BTreeMap, HashSet};

type Histogram = BTreeMap<i64, u64>;

#[pyclass(frozen, get_all)]
#[derive(Default)]
pub(super) struct Statistics {
    households: u32,
    enterprises: u32,
    household_cash: Histogram,
    enterprise_cash: Histogram,
    populations: Histogram,
    wages: Histogram,
    stock: BTreeMap<u32, Histogram>,
    suppliers: BTreeMap<u32, Vec<(u32, u32)>>,
    // Each sum contains at most u32::MAX nonnegative i64 quantities.
    population: i128,
    opening: BTreeMap<u32, i128>,
}

#[pyfunction]
pub(super) fn statistics(
    py: Python,
    world: &InitialWorld,
    exclude: Vec<u32>,
    histograms: bool,
) -> PyResult<Statistics> {
    py.allow_threads(move || collect(&world.world, exclude, histograms))
        .map_err(invalid)
}

fn count(bins: &mut Histogram, value: i64) {
    if value != 0 {
        *bins.entry(value).or_default() += 1;
    }
}

fn collect(world: &World, exclude: Vec<u32>, histograms: bool) -> Result<Statistics, String> {
    let d = world.immutable_definition()?;
    let mut edited = HashSet::with_capacity(exclude.len());
    for id in exclude {
        if !matches!(
            d.entity_kinds.get(id as usize),
            Some(EntityKind::Household | EntityKind::Enterprise)
        ) || !edited.insert(id)
        {
            return Err(format!("REFERENCE: invalid or repeated edited entity {id}"));
        }
    }
    let mut result = Statistics {
        opening: world.catalogue.good_ids().map(|g| (g, 0)).collect(),
        ..Statistics::default()
    };
    for (&id, &(people, cash)) in &d.households {
        if edited.contains(&id) {
            continue;
        }
        result.households += 1;
        result.population += i128::from(people);
        if histograms {
            count(&mut result.populations, people);
            count(&mut result.household_cash, cash);
        }
    }
    // The definition is sorted by ID, even when the entity kinds alternate.
    for (&id, (products, wage)) in &d.enterprises {
        if edited.contains(&id) {
            continue;
        }
        result.enterprises += 1;
        if histograms {
            count(&mut result.wages, *wage);
        }
        for &good in products {
            let ranges = result.suppliers.entry(good).or_default();
            match ranges.last_mut() {
                Some((_, end)) if *end == id => *end += 1,
                _ => ranges.push((id, id + 1)),
            }
        }
    }
    for (id, good, balances) in world.ledger.slots() {
        let kind = d.entity_kinds[id as usize];
        if kind == EntityKind::Enterprise && edited.contains(&id) {
            continue;
        }
        let qty = balances[HOLD as usize];
        if good == MONEY_GOOD_ID {
            // Household deposits were counted from the definition above.
            if histograms && kind == EntityKind::Enterprise {
                count(&mut result.enterprise_cash, qty);
            }
        } else if qty != 0 {
            // Editing a household cannot replace its general goods.
            *result.opening.entry(good).or_default() += i128::from(qty);
            if histograms && matches!(kind, EntityKind::Household | EntityKind::Enterprise) {
                count(result.stock.entry(good).or_default(), qty);
            }
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Definition;

    fn sample() -> World {
        use EntityKind::*;
        let mut w = World::new(9);
        for g in [2, 7] {
            w.catalogue.register_good(g, &[], 0).unwrap();
        }
        for (id, qty) in [(1, 1), (2, 2), (3, 9), (4, 9), (5, 100), (8, 4)] {
            w.seed_holding(id, 2, qty).unwrap();
        }
        for id in [1, 2, 4, 5, 8] {
            w.seed_money(id, 10).unwrap();
        }
        w.configure(Definition {
            entity_kinds: vec![
                Sink, Bank, Government, Household, Enterprise, Enterprise, Enterprise, Household,
                Enterprise,
            ],
            bank_id: 1,
            government_id: 2,
            labels: BTreeMap::new(),
            household_count: 2,
            households: [(3, (i64::MAX, 20)), (7, (2, 30))].into(),
            enterprises: [
                (4, (vec![2], 3)),
                (5, (vec![2, 7], 4)),
                (6, (vec![2], 3)),
                (8, (vec![2], 0)),
            ]
            .into(),
            recipes: [(0, (BTreeMap::new(), [(2, 1), (7, 1)].into(), 1, 1))].into(),
            precision: 0,
            rate_precision: 6,
            pay_period: 1,
            initial_mi: [(2, 1), (7, 1)].into(),
            tax_ratio: (0, 1),
        })
        .unwrap();
        w
    }

    #[test]
    fn sparse_totals_and_ranges_without_histograms() {
        let s = collect(&sample(), vec![], false).unwrap();
        assert_eq!((s.households, s.enterprises), (2, 4));
        assert_eq!(s.population, i128::from(i64::MAX) + 2);
        assert_eq!(s.opening, [(2, 125), (7, 0)].into());
        assert_eq!(s.suppliers[&2], [(4, 7), (8, 9)]);
        assert_eq!(s.suppliers[&7], [(5, 6)]);
        assert!(s.household_cash.is_empty() && s.enterprise_cash.is_empty());
        assert!(s.populations.is_empty() && s.wages.is_empty() && s.stock.is_empty());
    }

    #[test]
    fn edits_keep_household_goods_and_split_supplier_ranges() {
        let s = collect(&sample(), vec![5, 3], true).unwrap();
        assert_eq!((s.households, s.enterprises), (1, 3));
        assert_eq!(s.population, 2);
        assert_eq!(s.opening, [(2, 25), (7, 0)].into());
        assert_eq!(s.suppliers[&2], [(4, 5), (6, 7), (8, 9)]);
        assert!(!s.suppliers.contains_key(&7));
        assert_eq!(s.populations, [(2, 1)].into());
        assert_eq!(s.wages, [(3, 2)].into());
        assert_eq!(s.household_cash, [(30, 1)].into());
        assert_eq!(s.enterprise_cash, [(10, 2)].into());
        assert_eq!(s.stock[&2], [(4, 1), (9, 2)].into());
    }

    #[test]
    fn only_unique_household_and_enterprise_ids_can_be_excluded() {
        let w = sample();
        for ids in [vec![0], vec![1], vec![2], vec![9], vec![5, 5]] {
            assert!(collect(&w, ids, true).is_err());
        }
    }
}
