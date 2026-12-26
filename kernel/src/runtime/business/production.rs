use super::{
    amount, invalid, ActiveTask, Basket, Business, KernelResult, Set, StartedRecipe, State, Task,
};
use crate::runtime::{LogMove, TickQueues};
use crate::{Cell, HOLD};
use std::sync::Arc;

impl Business {
    // Legacy checkpoints only recorded the recipe ID. Resolve it once on load,
    // before a newly mounted macro can change the recipe table.
    pub(in crate::runtime) fn bind_legacy_tasks(&mut self) -> KernelResult<()> {
        for job in &mut self.tasks {
            if job.started.is_none() {
                let (_, outputs, workers, duration) = self
                    .definition
                    .recipes
                    .get(&job.task.recipe)
                    .ok_or("在制任务配方不存在")?;
                job.started = Some(Arc::new(StartedRecipe {
                    outputs: outputs.clone(),
                    workers: *workers,
                    duration: *duration,
                }));
            }
        }
        Ok(())
    }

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
            .filter(|job| job.task.enterprise == e)
            .map(|job| job.task.workers)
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
        for job in std::mem::take(&mut self.business.tasks) {
            let t = &job.task;
            if t.due == self.tick {
                self.inventory_change(t.enterprise, job.terms()?.outputs.clone(), t.batches, true)?;
                if self.business.bankrupt.contains(&t.enterprise) {
                    release.insert(t.enterprise);
                }
            } else {
                self.business.tasks.push(job);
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
            let terms = StartedRecipe {
                outputs: outputs.clone(),
                workers: *staff,
                duration: *duration,
            };
            self.inventory_change(enterprise, inputs.clone(), batches, false)?;
            if terms.duration == 0 {
                self.inventory_change(enterprise, terms.outputs, batches, true)?;
            } else {
                self.business.tasks.push(ActiveTask {
                    task: Task {
                        enterprise,
                        recipe,
                        batches,
                        workers,
                        due,
                    },
                    started: Some(Arc::new(terms)),
                });
            }
        }
        Ok(())
    }
}
