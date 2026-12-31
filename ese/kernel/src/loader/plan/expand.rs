use super::program::{Channel, Context};
use super::*;

impl ProductRule {
    pub(super) fn select(&self, stream: Stream, i: u32) -> Result<Vec<u32>, String> {
        match self {
            Self::Explicit(products) => Ok(products.clone()),
            Self::Sample { k, candidates } => {
                let indices = stream.at(i.into()).sample(candidates.len(), *k as usize)?;
                let mut ids = indices
                    .into_iter()
                    .map(|n| candidates[n].good_id)
                    .collect::<Vec<_>>();
                // Sampling order only determines membership. Kernel records
                // use sorted product IDs, as do the per-product streams.
                ids.sort_unstable();
                Ok(ids)
            }
        }
    }
}

impl BatchPlan {
    pub(super) fn expand(
        &self,
        seed: u64,
        batch_size: u32,
        goods: &[GoodPlan],
        world: &mut World,
        def: &mut Definition,
    ) -> Result<Vec<NativeDiagnostic>, String> {
        let mut ctx = Context::new(seed, self, def.precision)?;
        let money_path = ctx.channel("money");
        let indices = (0..self.count)
            .step_by(batch_size as usize)
            .flat_map(|start| start..start.saturating_add(batch_size).min(self.count));
        match &self.fields {
            BatchFields::Household(h) => {
                let people = ctx.field(&h.people_per_household, true)?;
                let people_path = ctx.channel("people_per_household");
                let money = ctx.field(&h.money, false)?;
                for i in indices {
                    let id = self.first_entity_id + i;
                    ctx.begin(i)?;
                    def.entity_kinds.push(EntityKind::Household);
                    def.household_count += 1;
                    // configure() posts the deposit once, independently of population.
                    def.households.insert(
                        id,
                        (
                            people.get(&mut ctx, &people_path, i)?,
                            money.get(&mut ctx, &money_path, i)?,
                        ),
                    );
                    let labels = h.labels.get(i);
                    if !labels.is_empty() {
                        def.labels.insert(id, labels.clone());
                    }
                }
            }
            BatchFields::Enterprise(e) => {
                let wage = ctx.field(&e.wage, false)?;
                let wage_path = ctx.channel("wage");
                let money = ctx.field(&e.money, false)?;
                let product_stream = Stream::new(seed, "entity", &self.key, "f:products");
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
                // One stream per selected good in the batch, never one per entity.
                let mut paths = BTreeMap::<u32, Channel>::new();
                for i in indices {
                    let id = self.first_entity_id + i;
                    ctx.begin(i)?;
                    def.entity_kinds.push(EntityKind::Enterprise);
                    let products = e.products.get(i).select(product_stream, i)?;
                    world.seed_money(id, money.get(&mut ctx, &money_path, i)?)?;
                    for (g, path, rule) in &stock {
                        world.seed_holding(id, *g, rule.get(&mut ctx, path, i)?)?;
                    }
                    if let Some(rule) = &per_product {
                        for &g in &products {
                            let path = paths.entry(g).or_insert_with(|| {
                                let n =
                                    goods.binary_search_by_key(&g, |item| item.good_id).unwrap();
                                ctx.channel(&format!("stock_per_product:{}", goods[n].key))
                            });
                            world.seed_holding(id, g, rule.get(&mut ctx, path, i)?)?;
                        }
                    }
                    def.enterprises
                        .insert(id, (products, wage.get(&mut ctx, &wage_path, i)?));
                    let labels = e.labels.get(i);
                    if !labels.is_empty() {
                        def.labels.insert(id, labels.clone());
                    }
                }
            }
        }
        Ok(ctx.diagnostics())
    }
}
