//! Sample individual fields with the expander's evaluators. No World, entity
//! registry, ledger or formal generator state is created during a preview.
use super::{program, BatchFields, ExpansionPlan, NumericRule, Stream};
use crate::loader::invalid;
use pyo3::prelude::*;
use std::collections::BTreeMap;

type Samples = BTreeMap<String, (i128, u32, i64, i64)>;

#[derive(Default)]
struct Totals {
    sum: i128,
    count: u32,
    low: i64,
    high: i64,
}

impl Totals {
    fn push(&mut self, value: i64) {
        self.sum += i128::from(value);
        self.low = if self.count == 0 {
            value
        } else {
            self.low.min(value)
        };
        self.high = self.high.max(value);
        self.count += 1;
    }

    fn summary(&self, n: u32) -> (i128, u32, i64, i64) {
        // Sparse inventories omit zero entries.
        (
            self.sum,
            n,
            if self.count < n { 0 } else { self.low },
            self.high,
        )
    }
}

#[pyfunction]
pub(in crate::loader) fn preview_sample(
    py: Python,
    plan: ExpansionPlan,
    limit: u32,
) -> PyResult<Samples> {
    py.allow_threads(move || {
        if limit == 0 {
            return Err("SCHEMA: sample_size must be positive".into());
        }
        plan.validate()?;
        let mut result = Samples::new();
        // Domain separation also applies when formal and preview seeds coincide.
        let seed = Stream::new(plan.seed, "preview", "rules", "seed")
            .at(0)
            .next_u64()?;
        for kind in ["Household", "Enterprise"] {
            sample_kind(&plan, seed, kind, limit, &mut result)?;
        }
        let prices = Stream::new(seed, "initial_mi", "auto:0", "f:initial_mi");
        for (i, price) in plan.initial_mi.iter().enumerate() {
            if !matches!(price.rule, NumericRule::Constant(_)) {
                let quote = program::price(&price.rule, plan.precision, &prices, i as u32)?;
                result.insert(
                    format!("initial_mi:{}", price.good_id),
                    (quote.into(), 1, quote, quote),
                );
            }
        }
        Ok::<_, String>(result)
    })
    .map_err(invalid)
}

fn sample_kind(
    plan: &ExpansionPlan,
    seed: u64,
    kind: &str,
    limit: u32,
    out: &mut Samples,
) -> Result<(), String> {
    let batches = plan.batches.iter().filter(|b| b.kind == kind);
    let total: u64 = batches.clone().map(|b| u64::from(b.count)).sum();
    if total == 0 {
        return Ok(());
    }
    let n = limit.min((total as u32).saturating_sub(1).max(1));
    let offset = Stream::new(seed, "preview", kind, "offset")
        .at(0)
        .below(total.into())?;
    // Equal-inclusion systematic sample. In increasing ID order we can visit
    // only the selected batches, without constructing a vector of indices.
    let mut positions = (0..u64::from(n))
        .map(|j| (j * total + offset) / u64::from(n))
        .peekable();
    let mut base = 0;
    let mut money = Totals::default();
    let mut measure = Totals::default();
    let mut inventories = BTreeMap::<u32, Totals>::new();
    for b in batches {
        let first = base;
        base += u64::from(b.count);
        if !positions.peek().is_some_and(|&p| p < base) {
            continue;
        }
        let mut ctx = program::Context::new(seed, b, plan.precision)?;
        let cash_path = ctx.channel("money");
        let indices =
            std::iter::from_fn(|| positions.next_if(|p| *p < base).map(|p| (p - first) as u32));
        match &b.fields {
            BatchFields::Household(h) => {
                let cash = ctx.field(&h.money, false)?;
                let people = ctx.field(&h.people_per_household, true)?;
                let path = ctx.channel("people_per_household");
                for i in indices {
                    ctx.begin(i)?;
                    money.push(cash.get(&mut ctx, &cash_path, i)?);
                    measure.push(people.get(&mut ctx, &path, i)?);
                }
            }
            BatchFields::Enterprise(e) => {
                let cash = ctx.field(&e.money, false)?;
                let wage = ctx.field(&e.wage, false)?;
                let path = ctx.channel("wage");
                let stock = e
                    .stock
                    .iter()
                    .map(|s| {
                        Ok((
                            s.good_id,
                            ctx.channel(&format!("stock:{}", s.good_key)),
                            ctx.field(&s.rule, false)?,
                        ))
                    })
                    .collect::<Result<Vec<_>, String>>()?;
                let per_product = e
                    .stock_per_product
                    .as_ref()
                    .map(|f| ctx.field(f, false))
                    .transpose()?;
                let stream = Stream::new(seed, "entity", &b.key, "f:products");
                let mut paths = BTreeMap::new();
                for i in indices {
                    ctx.begin(i)?;
                    money.push(cash.get(&mut ctx, &cash_path, i)?);
                    measure.push(wage.get(&mut ctx, &path, i)?);
                    for (g, channel, rule) in &stock {
                        let value = rule.get(&mut ctx, channel, i)?;
                        if value != 0 {
                            inventories.entry(*g).or_default().push(value);
                        }
                    }
                    if let Some(rule) = &per_product {
                        for g in e.products.get(i).select(stream, i)? {
                            let channel = paths.entry(g).or_insert_with(|| {
                                let pos = plan
                                    .goods
                                    .binary_search_by_key(&g, |item| item.good_id)
                                    .unwrap();
                                ctx.channel(&format!("stock_per_product:{}", plan.goods[pos].key))
                            });
                            let value = rule.get(&mut ctx, channel, i)?;
                            if value != 0 {
                                inventories.entry(g).or_default().push(value);
                            }
                        }
                    }
                }
            }
        }
    }
    out.insert(format!("money:{kind}"), money.summary(n));
    if kind == "Household" {
        out.insert("population".into(), measure.summary(n));
    } else {
        out.insert("wages".into(), measure.summary(n));
        for g in &plan.goods {
            out.insert(
                format!("stock:{}", g.good_id),
                inventories.entry(g.good_id).or_default().summary(n),
            );
        }
    }
    Ok(())
}
