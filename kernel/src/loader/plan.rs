//! Typed, owned copy of a single revision's expansion plan.
//! No Python references or callbacks survive extraction.
use crate::world::{Basket, Definition, EntityKind};
use crate::World;
use pyo3::FromPyObject;
use std::collections::{BTreeMap, BTreeSet};

mod arithmetic;
mod decimal;
mod dimensions;
mod expand;
pub(super) mod preview;
mod program;
mod rule;
use super::{random::Stream, NativeDiagnostic};
pub(crate) use decimal::Decimal;
use rule::{NumericRule, ProductRule};
#[cfg(test)]
mod tests;
mod validate;

#[derive(FromPyObject)]
pub(crate) struct ExpansionPlan {
    pub format_version: u32,
    pub generator_version: u32,
    pub revision: u64,
    pub seed: u64,
    pub precision: u32,
    pub rate_precision: u32,
    pub pay_period: u32,
    pub tax_ratio: (i64, i64),
    pub institutions: Vec<InstitutionPlan>,
    pub goods: Vec<GoodPlan>,
    pub recipes: Vec<RecipePlan>,
    pub batches: Vec<BatchPlan>,
    pub initial_mi: Vec<InitialPricePlan>,
    pub sources: Vec<SourceSpan>,
}

#[derive(FromPyObject)]
pub(crate) struct SourceSpan {
    pub origin: String,
    pub line: u32,
    pub column: u32,
}

#[derive(FromPyObject)]
pub(crate) struct InstitutionPlan {
    pub kind: String,
    pub entity_id: u32,
    pub money: Decimal,
    pub stock: Vec<StaticHolding>,
    pub label_ids: Vec<u32>,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct StaticHolding {
    pub good_id: u32,
    pub qty: Decimal,
}

#[derive(FromPyObject)]
pub(crate) struct GoodPlan {
    pub key: String,
    pub good_id: u32,
    pub delivery_duration: u32,
    pub label_ids: Vec<u32>,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct RecipePlan {
    pub key: String,
    pub recipe_id: u32,
    pub inputs: Vec<StaticHolding>,
    pub outputs: Vec<StaticHolding>,
    pub workers: i64,
    pub duration: u32,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct InitialPricePlan {
    pub good_id: u32,
    pub rule: NumericRule,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct BatchPlan {
    pub key: String,
    pub kind: String,
    pub count: u32,
    pub first_entity_id: u32,
    pub variables: Vec<VariableDecl>,
    pub fields: BatchFields,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct VariableDecl {
    pub key: String,
    pub rule: NumericRule,
    pub bounds: Option<Bounds>,
}

#[derive(FromPyObject)]
pub(crate) struct Bounds {
    pub low: Option<Decimal>,
    pub high: Option<Decimal>,
}

#[derive(FromPyObject)]
pub(crate) struct OverrideSegment<T> {
    pub start: u32,
    pub stop: u32,
    pub rule: T,
    pub source: u32,
}

#[derive(FromPyObject)]
pub(crate) struct FieldPlan<T> {
    pub base: T,
    pub segments: Vec<OverrideSegment<T>>,
}

#[derive(FromPyObject)]
pub(crate) struct NumericFieldPlan {
    pub base: NumericRule,
    pub segments: Vec<OverrideSegment<NumericRule>>,
    pub bounds: Option<Bounds>,
}

#[derive(FromPyObject)]
pub(crate) enum BatchFields {
    #[pyo3(transparent)]
    Household(Household),
    #[pyo3(transparent)]
    Enterprise(Enterprise),
}

#[derive(FromPyObject)]
pub(crate) struct Household {
    pub people_per_household: NumericFieldPlan,
    pub money: NumericFieldPlan,
    pub labels: FieldPlan<Vec<u32>>,
}

#[derive(FromPyObject)]
pub(crate) struct Enterprise {
    pub products: FieldPlan<ProductRule>,
    pub wage: NumericFieldPlan,
    pub money: NumericFieldPlan,
    pub stock: Vec<StockField>,
    pub stock_per_product: Option<NumericFieldPlan>,
    pub industry: Option<String>,
    pub labels: FieldPlan<Vec<u32>>,
}

#[derive(FromPyObject)]
pub(crate) struct StockField {
    pub good_id: u32,
    pub good_key: String,
    pub rule: NumericFieldPlan,
}

fn at<'a, T>(base: &'a T, segments: &'a [OverrideSegment<T>], index: u32) -> &'a T {
    let pos = segments.partition_point(|seg| seg.stop <= index);
    match segments.get(pos) {
        Some(seg) if seg.start <= index => &seg.rule,
        _ => base,
    }
}

impl<T> FieldPlan<T> {
    fn get(&self, index: u32) -> &T {
        at(&self.base, &self.segments, index)
    }

    fn rules(&self) -> impl Iterator<Item = &T> {
        std::iter::once(&self.base).chain(self.segments.iter().map(|s| &s.rule))
    }
}

impl NumericFieldPlan {
    fn get(&self, index: u32) -> &NumericRule {
        at(&self.base, &self.segments, index)
    }
}

impl ExpansionPlan {
    #[cfg(test)]
    pub(crate) fn expand(self, batch_size: u32) -> Result<World, String> {
        self.expand_with_diagnostics(batch_size)
            .map(|(world, _)| world)
    }

    pub(crate) fn expand_with_diagnostics(
        self,
        batch_size: u32,
    ) -> Result<(World, Vec<NativeDiagnostic>), String> {
        if batch_size == 0 {
            return Err("SCHEMA: batch_size must be positive".into());
        }
        self.validate()?;
        let n = self.dimensions().0 as u32; // checked by validate()
        let mut world = World::new(n);
        let p = self.precision;
        let mut def = Definition {
            bank_id: 1,
            government_id: 2,
            entity_kinds: Vec::with_capacity(n as usize),
            precision: p,
            rate_precision: self.rate_precision,
            pay_period: self.pay_period,
            tax_ratio: self.tax_ratio,
            labels: BTreeMap::new(),
            household_count: 0,
            households: BTreeMap::new(),
            enterprises: BTreeMap::new(),
            recipes: BTreeMap::new(),
            initial_mi: Basket::new(),
        };
        def.entity_kinds
            .extend([EntityKind::Sink, EntityKind::Bank, EntityKind::Government]);
        for g in &self.goods {
            world
                .catalogue_mut()
                .register_good(g.good_id, &g.label_ids, g.delivery_duration)?;
        }
        let price_stream = Stream::new(self.seed, "initial_mi", "auto:0", "f:initial_mi");
        for (i, price) in self.initial_mi.iter().enumerate() {
            let amount = program::price(&price.rule, p, &price_stream, i as u32)
                .map_err(|e| format!("{e} initial_mi[{}]", price.good_id))?;
            def.initial_mi.insert(price.good_id, amount);
        }
        let basket = |items: Vec<StaticHolding>| -> Result<Basket, String> {
            items
                .into_iter()
                .map(|x| Ok((x.good_id, x.qty.stored(p)?)))
                .collect()
        };
        for r in self.recipes {
            def.recipes.insert(
                r.recipe_id,
                (basket(r.inputs)?, basket(r.outputs)?, r.workers, r.duration),
            );
        }
        for inst in self.institutions {
            if !inst.label_ids.is_empty() {
                def.labels.insert(inst.entity_id, inst.label_ids);
            }
            world.seed_money(inst.entity_id, inst.money.stored(p)?)?;
            for item in inst.stock {
                world.seed_holding(inst.entity_id, item.good_id, item.qty.stored(p)?)?;
            }
        }
        let mut diagnostics = Vec::new();
        for batch in self.batches {
            diagnostics.extend(batch.expand(
                self.seed,
                batch_size,
                &self.goods,
                &mut world,
                &mut def,
            )?);
        }
        world.configure(def)?;
        Ok((world, diagnostics))
    }
}
