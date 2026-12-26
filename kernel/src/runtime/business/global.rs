//! 轮末发布全局信息。资产只处理本轮触及的账格；在制和债务按稳定身份保留读数。
use super::{Basket, KernelResult, Map, State};
use crate::runtime::noise::Noise;
use serde::{Deserialize, Serialize};
use std::sync::Arc;

const GLOBAL: u64 = 0x67695f6e6f697365;
#[derive(Clone, Default, Serialize, Deserialize)]
pub(crate) struct Entity {
    pub(crate) cash: i64,
    pub(crate) inventory: Basket,
}
#[derive(Clone, Default, Serialize, Deserialize)]
pub(crate) struct Household {
    pub(crate) population: i64,
    pub(crate) employed: i64,
    pub(crate) available: i64,
}
#[derive(Clone, Default, Serialize, Deserialize)]
pub(crate) struct Firm {
    pub(crate) products: Vec<u32>,
    pub(crate) wage: i64,
    pub(crate) bankrupt: bool,
    pub(crate) employed: i64,
    pub(crate) occupied: i64,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct RecipeRow {
    pub(crate) inputs: Basket,
    pub(crate) outputs: Basket,
    pub(crate) workers: i64,
    pub(crate) duration: u32,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Transit {
    pub(crate) seller_id: u32,
    pub(crate) buyer_id: u32,
    pub(crate) good_id: u32,
    pub(crate) qty: i64,
    pub(crate) due_tick: u32,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct TaskRow {
    pub(crate) recipe: u32,
    pub(crate) batches: i64,
    pub(crate) occupied: i64,
    pub(crate) due_tick: u32,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Claim {
    pub(crate) creditor_id: u32,
    pub(crate) debtor_id: u32,
    pub(crate) outstanding: i64,
    pub(crate) due_tick: u32,
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub(crate) struct Global {
    pub(crate) tick: u32,
    pub(crate) goods: Vec<u32>,
    pub(crate) households: Arc<Map<u32, Household>>,
    pub(crate) enterprises: Arc<Map<u32, Firm>>,
    pub(crate) recipes: Arc<Map<u32, RecipeRow>>,
    pub(crate) entities: Arc<Map<u32, Entity>>,
    pub(crate) transit: Arc<Map<u64, Transit>>,
    pub(crate) production: Arc<Map<u32, Vec<TaskRow>>>,
    pub(crate) debts: Arc<Map<u64, Claim>>,
}

// 与公开值分开保存。一次雇佣的取样两端共用，不能由两端各自取样。
#[derive(Clone, Default, Serialize, Deserialize)]
pub(in crate::runtime) struct Basis {
    active: std::collections::BTreeSet<u32>,
    employment: Map<u32, Map<u32, (i64, i64)>>,
    available: Arc<Basket>,
    outstanding: Map<u64, i64>,
}

impl Global {
    pub(crate) fn total(&self, field: &str, good_id: Option<u32>) -> KernelResult<i128> {
        match (field, good_id) {
            ("cash", None) => Ok(self.entities.values().map(|e| i128::from(e.cash)).sum()),
            ("inventory", Some(g)) if self.goods.binary_search(&g).is_ok() => Ok(self
                .entities
                .values()
                .filter_map(|e| e.inventory.get(&g))
                .map(|&v| i128::from(v))
                .sum()),
            ("population", None) => Ok(self
                .households
                .values()
                .map(|h| i128::from(h.population))
                .sum()),
            ("employed", None) => Ok(self
                .households
                .values()
                .map(|h| i128::from(h.employed))
                .sum()),
            _ => Err("全局统计名称或商品 ID 无效".into()),
        }
    }

    pub(crate) fn capacity(&self, e: u32, r: u32) -> KernelResult<Option<i64>> {
        let firm = self.enterprises.get(&e).ok_or("企业 ID 无效")?;
        let stock = &self.entities.get(&e).ok_or("主体 ID 无效")?.inventory;
        let recipe = self.recipes.get(&r).ok_or("配方 ID 无效")?;
        if firm.bankrupt || recipe.outputs.keys().any(|g| !firm.products.contains(g)) {
            return Ok(Some(0));
        }
        let free = firm
            .employed
            .checked_sub(firm.occupied)
            .ok_or("可用员工溢出")?
            .max(0);
        let staff = (recipe.workers > 0).then(|| free / recipe.workers);
        Ok(recipe
            .inputs
            .iter()
            .filter(|(_, v)| **v > 0)
            .map(|(g, q)| stock.get(g).copied().unwrap_or(0) / q)
            .chain(staff)
            .min())
    }
}

impl State {
    pub(crate) fn global_info(&self) -> Arc<Global> {
        self.gi.clone()
    }

    pub(in crate::runtime) fn initialize_global(&mut self) -> KernelResult<()> {
        let def = &self.business.definition;
        let mut gi = Global {
            goods: def.initial_mi.keys().copied().collect(),
            recipes: def
                .recipes
                .iter()
                .map(|(&id, (inputs, outputs, workers, duration))| {
                    (
                        id,
                        RecipeRow {
                            inputs: inputs.clone(),
                            outputs: outputs.clone(),
                            workers: *workers,
                            duration: *duration,
                        },
                    )
                })
                .collect::<Map<_, _>>()
                .into(),
            ..Default::default()
        };
        let noise = |stage| Noise::new(self.seed, 0, GLOBAL, stage, self.gi_noise);
        let mut seq = 0;
        for id in 1..self.ledger.n_entities() {
            let mut entity = Entity::default();
            for (g, row) in self.ledger.entries(id) {
                let value = noise(0).value(row[0], &mut seq)?;
                if g == 0 {
                    entity.cash = value;
                } else if value > 0 {
                    entity.inventory.insert(g, value);
                }
            }
            Arc::make_mut(&mut gi.entities).insert(id, entity);
        }
        seq = 0;
        for (&id, (products, wage)) in &def.enterprises {
            Arc::make_mut(&mut gi.enterprises).insert(
                id,
                Firm {
                    products: products.clone(),
                    wage: noise(1).value(*wage, &mut seq)?,
                    ..Default::default()
                },
            );
            Arc::make_mut(&mut gi.production).insert(id, vec![]);
        }
        seq = 0;
        let mut basis = Basis::default();
        for (&id, &(n, _)) in &def.households {
            let available = noise(2).value(n, &mut seq)?;
            Arc::make_mut(&mut gi.households).insert(
                id,
                Household {
                    population: available,
                    employed: 0,
                    available,
                },
            );
            Arc::make_mut(&mut basis.available).insert(id, n);
        }
        self.gi = Arc::new(gi);
        self.basis = Arc::new(basis);
        Ok(())
    }

    pub(in crate::runtime) fn validate_global(&self) -> KernelResult<()> {
        let def = &self.business.definition;
        let g = &self.gi;
        if g.tick != self.tick - 1
            || g.goods.iter().ne(def.initial_mi.keys())
            || g.entities.keys().copied().ne(1..self.ledger.n_entities())
            || g.households.keys().ne(def.households.keys())
            || g.enterprises.keys().ne(def.enterprises.keys())
            || g.recipes.keys().ne(def.recipes.keys())
            || g.production.keys().ne(def.enterprises.keys())
            || g.enterprises
                .values()
                .any(|e| e.employed < 0 || e.occupied < 0 || e.wage < 0)
            || g.entities.values().any(|e| {
                e.cash < 0
                    || e.inventory
                        .iter()
                        .any(|(k, v)| *v < 0 || !def.initial_mi.contains_key(k))
            })
            || g.households
                .values()
                .any(|h| h.available < 0 || h.employed < 0 || h.population < 0)
        {
            return Err("全局统计版本或读数无效".into());
        }
        Ok(())
    }

    pub(in crate::runtime) fn publish_global(&mut self) -> KernelResult<()> {
        let tick = self.tick;
        let noise = |stage| Noise::new(self.seed, tick, GLOBAL, stage, self.gi_noise);
        let gi = Arc::make_mut(&mut self.gi);
        gi.tick = tick;

        let basis = Arc::make_mut(&mut self.basis);
        // 收支相抵为零的账格保留原读数。生产的单端变动也在 moves 里。
        let mut changed = Map::<(u32, u32), i128>::new();
        for item in &self.moves {
            for (endpoint, sign) in [(item.from, -1), (item.to, 1)] {
                if let Some(cell) = endpoint.filter(|c| c.entity_id != 0 && c.state == crate::HOLD)
                {
                    let delta = changed.entry((cell.entity_id, cell.good_id)).or_default();
                    *delta = delta
                        .checked_add(i128::from(item.qty) * sign)
                        .ok_or("全局信息账格累计溢出")?;
                }
            }
        }
        let mut seq = 0;
        for ((e, g), delta) in changed {
            if delta == 0 {
                continue;
            }
            let value = noise(0).value(
                self.ledger.balance(crate::Cell::new(e, g, crate::HOLD)),
                &mut seq,
            )?;
            let row = Arc::make_mut(&mut gi.entities)
                .get_mut(&e)
                .ok_or("全局统计缺少主体")?;
            if g == 0 {
                row.cash = value;
            } else if value == 0 {
                row.inventory.remove(&g);
            } else {
                row.inventory.insert(g, value);
            }
        }
        let b = &self.business;
        let mut households = Map::<u32, (i64, i64)>::new();
        let mut firms = Basket::new();
        let mut links = Map::new();
        seq = 0;
        for (&e, workers) in &b.employment {
            let mut row = Map::new();
            for (&h, &actual) in workers {
                let value = match basis.employment.get(&e).and_then(|m| m.get(&h)) {
                    Some(&(n, value)) if n == actual => value,
                    _ => noise(3).value(actual, &mut seq)?,
                };
                row.insert(h, (actual, value));
                let (raw, shown) = households.entry(h).or_default();
                *raw = raw.checked_add(actual).ok_or("就业人数溢出")?;
                *shown = shown.checked_add(value).ok_or("就业读数溢出")?;
                let employed = firms.entry(e).or_default();
                *employed = employed.checked_add(value).ok_or("雇佣读数溢出")?;
            }
            links.insert(e, row);
        }
        for old in basis.employment.values() {
            for &h in old.keys() {
                households.entry(h).or_default();
            }
        }
        for &e in basis.employment.keys() {
            firms.entry(e).or_default();
        }
        basis.employment = links;
        seq = 0;
        for (h, (used, employed)) in households {
            let available = b.definition.households[&h]
                .0
                .checked_sub(used)
                .filter(|n| *n >= 0)
                .ok_or("就业人数越界")?;
            let row = Arc::make_mut(&mut gi.households)
                .get_mut(&h)
                .ok_or("全局统计缺少家庭")?;
            if basis.available.get(&h) != Some(&available) {
                Arc::make_mut(&mut basis.available).insert(h, available);
                row.available = noise(2).value(available, &mut seq)?;
            }
            row.employed = employed;
            row.population = row.available.checked_add(employed).ok_or("人口读数溢出")?;
        }
        for (e, n) in firms {
            Arc::make_mut(&mut gi.enterprises)
                .get_mut(&e)
                .ok_or("全局统计缺少企业")?
                .employed = n;
        }
        for e in &b.bankrupt {
            if !gi.enterprises.get(e).ok_or("全局统计缺少企业")?.bankrupt {
                Arc::make_mut(&mut gi.enterprises)
                    .get_mut(e)
                    .unwrap()
                    .bankrupt = true;
            }
        }
        seq = 0;
        Arc::make_mut(&mut gi.transit).retain(|id, _| self.pending.contains_key(id));
        for (&id, p) in &self.pending {
            if let std::collections::btree_map::Entry::Vacant(slot) =
                Arc::make_mut(&mut gi.transit).entry(id)
            {
                let o = self.book.get(id).ok_or("在途订单不存在")?;
                slot.insert(Transit {
                    seller_id: o.seller_id,
                    buyer_id: o.buyer_id,
                    good_id: o.good_id,
                    qty: noise(4).value(p.goods, &mut seq)?,
                    due_tick: o.deleted_at,
                });
            }
        }
        seq = 0;
        Arc::make_mut(&mut gi.debts).retain(|id, _| b.debts.contains_key(id));
        basis.outstanding.retain(|id, _| b.debts.contains_key(id));
        for (&id, d) in &b.debts {
            if basis.outstanding.insert(id, d.outstanding) == Some(d.outstanding) {
                Arc::make_mut(&mut gi.debts)
                    .get_mut(&id)
                    .ok_or("全局统计缺少债务")?
                    .creditor_id = d.creditor;
            } else {
                Arc::make_mut(&mut gi.debts).insert(
                    id,
                    Claim {
                        creditor_id: d.creditor,
                        debtor_id: d.debtor,
                        outstanding: noise(5).value(d.outstanding, &mut seq)?,
                        due_tick: d.due,
                    },
                );
            }
        }
        // 任务按追加顺序保存，生产期间批数和占用不会改变。
        for e in std::mem::take(&mut basis.active) {
            let rows = Arc::make_mut(&mut gi.production)
                .get_mut(&e)
                .ok_or("全局统计缺少生产记录")?;
            let firm = Arc::make_mut(&mut gi.enterprises)
                .get_mut(&e)
                .ok_or("全局统计缺少企业")?;
            rows.retain(|t| t.due_tick > tick);
            if !rows.is_empty() {
                basis.active.insert(e);
            }
            firm.occupied = rows
                .iter()
                .try_fold(0i64, |n, t| n.checked_add(t.occupied))
                .ok_or("在制占用溢出")?;
        }
        seq = 0;
        for job in &b.tasks {
            let t = &job.task;
            if t.due.checked_sub(job.terms()?.duration) != Some(tick) {
                continue;
            }
            basis.active.insert(t.enterprise);
            let row = TaskRow {
                recipe: t.recipe,
                batches: noise(6).value(t.batches, &mut seq)?,
                occupied: noise(6).value(t.workers, &mut seq)?,
                due_tick: t.due,
            };
            let firm = Arc::make_mut(&mut gi.enterprises)
                .get_mut(&t.enterprise)
                .ok_or("全局统计缺少企业")?;
            firm.occupied = firm
                .occupied
                .checked_add(row.occupied)
                .ok_or("在制占用溢出")?;
            Arc::make_mut(&mut gi.production)
                .get_mut(&t.enterprise)
                .ok_or("全局统计缺少生产记录")?
                .push(row);
        }
        Ok(())
    }
}
