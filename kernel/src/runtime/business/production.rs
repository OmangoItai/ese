use super::{amount, invalid, Basket, Business, KernelResult, Set, State, Task};
use crate::runtime::{LogMove, TickQueues};
use crate::{Cell, HOLD};

impl Business {
    pub(in crate::runtime) fn planned_recipe(
        &self,
        enterprise: u32,
        recipe: u32,
        planned: i64,
    ) -> KernelResult<&crate::world::Recipe> {
        let def = &self.definition;
        let (allowed, _) = def.enterprises.get(&enterprise).ok_or("生产主体无效")?;
        let spec = def.recipes.get(&recipe).ok_or("配方不存在")?;
        if planned < 0 || spec.1.keys().any(|g| !allowed.contains(g)) {
            return Err(invalid("生产范围或计划倍数无效"));
        }
        Ok(spec)
    }

    pub(super) fn assigned(&self, e: u32) -> i64 {
        self.tasks
            .iter()
            .filter(|t| t.enterprise == e)
            .map(|t| t.workers)
            .sum()
    }
}

impl State {
    fn inventory_change(
        &mut self,
        e: u32,
        goods: Basket,
        batches: i64,
        output: bool,
    ) -> KernelResult<()> {
        for (good_id, q) in goods {
            let qty = amount(q, batches)?;
            let cell = Cell::new(e, good_id, HOLD);
            let delta = if output { qty } else { -qty };
            self.ledger.change_inventory(e, good_id, delta)?;
            let totals = if output {
                &mut self.business.outputs
            } else {
                &mut self.business.inputs
            };
            let total = totals.entry(good_id).or_default();
            *total = total.checked_add(qty as i128).ok_or("生产累计溢出")?;
            self.moves.push(LogMove {
                template: "production",
                from: (!output).then_some(cell),
                to: output.then_some(cell),
                qty,
                good_id,
            });
        }
        Ok(())
    }
    pub(in crate::runtime) fn complete(&mut self) -> KernelResult<()> {
        let mut release = Set::new();
        for t in std::mem::take(&mut self.business.tasks) {
            if t.due == self.tick {
                self.inventory_change(
                    t.enterprise,
                    self.business.definition.recipes[&t.recipe].1.clone(),
                    t.batches,
                    true,
                )?;
                if self.business.bankrupt.contains(&t.enterprise) {
                    release.insert(t.enterprise);
                }
            } else {
                self.business.tasks.push(t);
            }
        }
        for e in release {
            self.release_surplus(e)?;
        }
        Ok(())
    }
    pub(in crate::runtime) fn produce(&mut self, queues: &mut TickQueues) -> KernelResult<()> {
        for (enterprise, recipe, planned) in std::mem::take(&mut queues.production) {
            let (inputs, outputs, staff, duration) =
                self.business.planned_recipe(enterprise, recipe, planned)?;
            let mut batches = planned;
            for (&g, &q) in inputs {
                if q > 0 {
                    batches = batches.min(self.hold(enterprise, g) / q);
                }
            }
            if *staff > 0 {
                let free = self.business.employed(enterprise)? - self.business.assigned(enterprise);
                batches = batches.min(free / staff);
            }
            if batches == 0 {
                continue;
            }
            let workers = amount(*staff, batches)?;
            let due = self.tick.checked_add(*duration).ok_or("完工时间溢出")?;
            let immediate = (*duration == 0).then(|| outputs.clone());
            self.inventory_change(enterprise, inputs.clone(), batches, false)?;
            if let Some(goods) = immediate {
                self.inventory_change(enterprise, goods, batches, true)?;
            } else {
                self.business.tasks.push(Task {
                    enterprise,
                    recipe,
                    batches,
                    workers,
                    due,
                });
            }
        }
        Ok(())
    }
}
