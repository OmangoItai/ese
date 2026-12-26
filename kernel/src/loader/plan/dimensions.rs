//! Count sparse records over override intervals. No per-entity estimates and no
//! multiplication of an enterprise count by its candidate catalogue size.
use super::*;
use std::num::Saturating as Sat;

fn widths<T>(
    count: u32,
    base: &T,
    runs: &[OverrideSegment<T>],
    width: impl Fn(&T) -> u64,
) -> Sat<u64> {
    let mut rest = count;
    let mut total = Sat(0);
    for r in runs {
        let n = r.stop.saturating_sub(r.start);
        rest = rest.saturating_sub(n);
        total += Sat(n as u64) * Sat(width(&r.rule));
    }
    total + Sat(rest as u64) * Sat(width(base))
}

impl NumericFieldPlan {
    fn slots(&self, count: u32) -> Sat<u64> {
        widths(count, &self.base, &self.segments, |v| v.nonzero() as u64)
    }
    fn work(&self) -> Sat<u64> {
        let mut sum = Sat(self.base.working_bytes());
        for s in &self.segments {
            sum += Sat(s.rule.working_bytes());
        }
        if self.bounds.is_some() {
            sum += Sat(65536);
        }
        sum
    }
}

impl Enterprise {
    fn selected_stock(&self, count: u32) -> Sat<u64> {
        let Some(field) = &self.stock_per_product else {
            return Sat(0);
        };
        let mut cuts = vec![0, count];
        for s in &self.products.segments {
            cuts.extend([s.start, s.stop]);
        }
        for s in &field.segments {
            cuts.extend([s.start, s.stop]);
        }
        cuts.sort_unstable();
        let mut n = Sat(0);
        for pair in cuts.windows(2) {
            if field.get(pair[0]).nonzero() {
                n += Sat(u64::from(pair[1] - pair[0])) * Sat(self.products.get(pair[0]).width());
            }
        }
        n
    }
}

impl ExpansionPlan {
    pub(crate) fn dimensions(&self) -> (u64, u64, u64, u64) {
        let (mut entities, mut holdings, mut extra) = (Sat(3u64), Sat(0u64), Sat(0u64));
        for bank in &self.institutions {
            holdings += Sat((bank.money.digits != "0") as u64) + Sat(bank.stock.len() as u64);
            extra += Sat(bank.label_ids.len() as u64);
        }
        for good in &self.goods {
            extra += Sat(good.label_ids.len() as u64);
        }
        for recipe in &self.recipes {
            extra += Sat(1) + Sat(recipe.inputs.len() as u64) + Sat(recipe.outputs.len() as u64);
        }
        for batch in &self.batches {
            let count = batch.count;
            entities += Sat(u64::from(count));
            let (money, labels) = match &batch.fields {
                BatchFields::Household(h) => (&h.money, &h.labels),
                BatchFields::Enterprise(e) => {
                    extra += widths(
                        count,
                        &e.products.base,
                        &e.products.segments,
                        ProductRule::width,
                    );
                    holdings += e.selected_stock(count);
                    for item in &e.stock {
                        holdings += item.rule.slots(count);
                    }
                    (&e.money, &e.labels)
                }
            };
            holdings += money.slots(count);
            extra += widths(count, &labels.base, &labels.segments, |v| v.len() as u64);
        }
        (entities.0, self.goods.len() as u64, holdings.0, extra.0)
    }

    pub(crate) fn working_bytes(&self) -> u64 {
        let mut work = Sat(0u64);
        for g in &self.goods {
            work += Sat(g.key.len() as u64);
        }
        for p in &self.initial_mi {
            work += Sat(p.rule.working_bytes());
        }
        for b in &self.batches {
            work += Sat(b.key.len() as u64) + Sat(2048);
            for v in &b.variables {
                work += Sat(v.rule.working_bytes()) + Sat(v.key.len() as u64) + Sat(65536);
            }
            let labels = match &b.fields {
                BatchFields::Household(h) => {
                    work += h.money.work() + h.people_per_household.work();
                    &h.labels
                }
                BatchFields::Enterprise(e) => {
                    work += e.money.work() + e.wage.work();
                    for f in &e.stock {
                        work += f.rule.work() + Sat(f.good_key.len() as u64);
                    }
                    if let Some(f) = &e.stock_per_product {
                        work += f.work();
                    }
                    for products in e.products.rules() {
                        let cost = if e
                            .stock_per_product
                            .as_ref()
                            .is_some_and(|f| f.bounds.is_some())
                        {
                            65536
                        } else {
                            256
                        };
                        work += Sat(256);
                        match products {
                            ProductRule::Explicit(ids) => work += Sat(cost) * Sat(ids.len() as u64),
                            ProductRule::Sample { candidates, .. } => {
                                for g in candidates {
                                    work += Sat(cost) + Sat(g.good_key.len() as u64);
                                }
                            }
                        }
                    }
                    &e.labels
                }
            };
            for ids in labels.rules() {
                work += Sat(128) + Sat(ids.len() as u64) * Sat(4);
            }
        }
        work.0
    }
}
