//! Recheck the typed FFI payload before reserving an entity-sized vector.
use super::*;

fn ascending(ids: impl IntoIterator<Item = u32>, name: &str) -> Result<(), String> {
    let mut previous = None;
    for id in ids {
        if previous.is_some_and(|prev| prev >= id) {
            return Err(format!("SCHEMA: {name} IDs must be strictly increasing"));
        }
        previous = Some(id);
    }
    Ok(())
}

impl ExpansionPlan {
    fn source(&self, index: u32) -> Result<(), String> {
        if index as usize >= self.sources.len() {
            return Err(format!("SCHEMA: invalid source index {index}"));
        }
        Ok(())
    }

    fn segments<T>(&self, segments: &[OverrideSegment<T>], count: u32) -> Result<(), String> {
        let mut last = 0;
        for s in segments {
            self.source(s.source)?;
            if s.start < last || s.stop <= s.start || s.stop > count {
                return Err("SCHEMA: overlapping, empty, or out-of-range override".into());
            }
            last = s.stop;
        }
        Ok(())
    }

    fn holding_list(&self, items: &[StaticHolding], recipe: bool) -> Result<(), String> {
        ascending(items.iter().map(|x| x.good_id), "commodity")?;
        for item in items {
            self.good(item.good_id)?;
            let qty = item.qty.nonnegative(self.precision, false)?;
            if recipe && qty == 0 {
                return Err("NUMERIC: recipe quantity must be positive after rounding".into());
            }
        }
        Ok(())
    }

    fn good(&self, id: u32) -> Result<&GoodPlan, String> {
        self.goods
            .binary_search_by_key(&id, |g| g.good_id)
            .map(|i| &self.goods[i])
            .map_err(|_| format!("REFERENCE: unregistered good {id}"))
    }

    fn batch(&self, batch: &BatchPlan, outputs: &BTreeSet<u32>) -> Result<(), String> {
        self.source(batch.source)?;
        let ctx = program::Context::new(self.seed, batch, self.precision)?;
        let check = |field: &NumericFieldPlan, integer: bool| -> Result<(), String> {
            self.segments(&field.segments, batch.count)?;
            ctx.field(field, integer)?;
            Ok(())
        };
        let labels = match (&batch.fields, batch.kind.as_str()) {
            (BatchFields::Household(h), "Household") => {
                check(&h.people_per_household, true)?;
                check(&h.money, false)?;
                &h.labels
            }
            (BatchFields::Enterprise(e), "Enterprise") => {
                if e.industry.is_some() {
                    return Err("SCHEMA: unsupported industry in manual plan".into());
                }
                check(&e.money, false)?;
                check(&e.wage, false)?;
                self.segments(&e.products.segments, batch.count)?;
                for products in e.products.rules() {
                    match products {
                        ProductRule::Explicit(ids) => {
                            ascending(ids.iter().copied(), "products")?;
                            if ids.iter().any(|g| !outputs.contains(g)) {
                                return Err("REFERENCE: product has no recipe".into());
                            }
                        }
                        ProductRule::Sample { k, candidates } => {
                            if *k as usize > candidates.len() {
                                return Err("CAPACITY: sample exceeds candidates".into());
                            }
                            ascending(candidates.iter().map(|g| g.good_id), "candidates")?;
                            for g in candidates {
                                if self.good(g.good_id)?.key != g.good_key
                                    || !outputs.contains(&g.good_id)
                                {
                                    return Err(
                                        "REFERENCE: invalid candidate key or missing recipe".into(),
                                    );
                                }
                            }
                        }
                    }
                }
                ascending(e.stock.iter().map(|x| x.good_id), "stock")?;
                for item in &e.stock {
                    if self.good(item.good_id)?.key != item.good_key {
                        return Err("REFERENCE: stock key and ID disagree".into());
                    }
                    check(&item.rule, false)?;
                }
                if let Some(field) = &e.stock_per_product {
                    check(field, false)?;
                    // Both plans may contain synthetic zero segments (whole-map
                    // replacement or a first stock_per_product on a slice).
                    // Check intersections at segment boundaries, never per entity.
                    let mut cuts = BTreeSet::from([0]);
                    for s in &e.products.segments {
                        cuts.extend([s.start, s.stop]);
                    }
                    for s in &field.segments {
                        cuts.extend([s.start, s.stop]);
                    }
                    for item in &e.stock {
                        for s in &item.rule.segments {
                            cuts.extend([s.start, s.stop]);
                        }
                    }
                    for i in cuts.into_iter().take_while(|&i| i < batch.count) {
                        if field.get(i).nonzero() {
                            for item in &e.stock {
                                if item.rule.get(i).nonzero()
                                    && e.products.get(i).contains(item.good_id)
                                {
                                    return Err(format!(
                                        "SCHEMA: duplicate stock for good {} at index {i}",
                                        item.good_id
                                    ));
                                }
                            }
                        }
                    }
                }
                &e.labels
            }
            _ => return Err("SCHEMA: batch kind does not match fields".into()),
        };
        self.segments(&labels.segments, batch.count)?;
        for ids in labels.rules() {
            ascending(ids.iter().copied(), "entity labels")?;
        }
        Ok(())
    }

    pub(crate) fn validate(&self) -> Result<(), String> {
        if self.format_version != 1 || self.generator_version != 1 {
            return Err("VERSION: incompatible format_version or generator_version".into());
        }
        if self.pay_period == 0
            || self.precision > 38
            || self.rate_precision > 38
            || self.tax_ratio.1 <= 0
            || !(0..=self.tax_ratio.1).contains(&self.tax_ratio.0)
        {
            return Err("SCHEMA: invalid precision, pay_period or tax_ratio".into());
        }
        if self.institutions.len() != 2 {
            return Err("SCHEMA: expected bank and government".into());
        }
        let mut keys = BTreeSet::new();
        ascending(self.goods.iter().map(|g| g.good_id), "goods")?;
        for g in &self.goods {
            self.source(g.source)?;
            if g.good_id < 2 || g.key.is_empty() || !keys.insert(&g.key) {
                return Err("SCHEMA: reserved commodity or invalid good key".into());
            }
            ascending(g.label_ids.iter().copied(), "good labels")?;
        }
        if !self
            .initial_mi
            .iter()
            .map(|x| x.good_id)
            .eq(self.goods.iter().map(|g| g.good_id))
        {
            return Err(
                "REFERENCE: initial_mi must match every good exactly once in ID order".into(),
            );
        }
        for item in &self.initial_mi {
            self.source(item.source)?;
            program::validate_price(&item.rule, self.precision)?;
        }
        for (inst, (kind, id)) in self
            .institutions
            .iter()
            .zip([("Bank", 1), ("Government", 2)])
        {
            self.source(inst.source)?;
            if inst.kind != kind || inst.entity_id != id {
                return Err("SCHEMA: invalid institution kind or ID".into());
            }
            inst.money.nonnegative(self.precision, false)?;
            self.holding_list(&inst.stock, false)?;
            ascending(inst.label_ids.iter().copied(), "institution labels")?;
        }
        keys.clear();
        ascending(self.recipes.iter().map(|r| r.recipe_id), "recipes")?;
        let mut outputs = BTreeSet::new();
        for recipe in &self.recipes {
            self.source(recipe.source)?;
            if recipe.key.is_empty()
                || !keys.insert(&recipe.key)
                || recipe.workers < 0
                || recipe.outputs.is_empty()
            {
                return Err("SCHEMA: invalid recipe key, workers, or output".into());
            }
            self.holding_list(&recipe.inputs, true)?;
            self.holding_list(&recipe.outputs, true)?;
            outputs.extend(recipe.outputs.iter().map(|x| x.good_id));
        }
        keys.clear();
        let mut next = 3u32;
        let mut enterprises = false;
        for batch in &self.batches {
            if batch.key.is_empty() || !keys.insert(&batch.key) || batch.first_entity_id != next {
                return Err("SCHEMA: duplicate batch key or incorrect ID sequence".into());
            }
            next = next
                .checked_add(batch.count)
                .ok_or("CAPACITY: n_entities overflows u32")?;
            if batch.kind == "Enterprise" {
                enterprises = true;
            } else if enterprises {
                return Err("SCHEMA: household batch after enterprise in new world".into());
            }
            self.batch(batch, &outputs).map_err(|e| {
                match self.sources.get(batch.source as usize) {
                    Some(s) => format!(
                        "{e} (batch {}, revision {}, {}:{}:{})",
                        batch.key, self.revision, s.origin, s.line, s.column
                    ),
                    None => e,
                }
            })?;
        }
        Ok(())
    }
}
