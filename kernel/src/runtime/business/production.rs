use super::{
    amount, invalid, unlink, ActiveTask, Basket, Business, KernelResult, Set, StartedRecipe, State,
    Task, WorkInProgress, Workforce,
};
use crate::runtime::{LogMove, TickQueues};
use crate::{Cell, HOLD};
use std::sync::Arc;

impl WorkInProgress {
    pub(super) fn insert(
        &mut self,
        mut job: ActiveTask,
        labor: &mut Workforce,
    ) -> KernelResult<()> {
        let id = self.next_id;
        self.next_id = id.checked_add(1).ok_or("在制任务序号溢出")?;
        let t = &job.task;
        let next = self.next_position.entry(t.enterprise).or_default();
        job.position = *next;
        *next = next.checked_add(1).ok_or("企业在制序号溢出")?;
        let occupied = labor.occupied.entry(t.enterprise).or_default();
        *occupied = occupied.checked_add(t.workers).ok_or("在制占用溢出")?;
        self.completion.entry(t.due).or_default().push(id);
        self.by_firm.entry(t.enterprise).or_default().insert(id);
        self.tasks.insert(id, job);
        self.started.push(id);
        Ok(())
    }
}

impl Business {
    // 配方表只在 P0 更换。每个版本只分配一次产出和用工信息。
    pub(super) fn start_terms(&mut self, recipe: u32) -> KernelResult<Arc<StartedRecipe>> {
        let (_, outputs, workers, duration) = self
            .definition
            .recipes
            .get(&recipe)
            .ok_or("在制任务配方不存在")?;
        Ok(self
            .work
            .recipes
            .entry(recipe)
            .or_insert_with(|| {
                Arc::new(StartedRecipe {
                    outputs: outputs.clone(),
                    workers: *workers,
                    duration: *duration,
                })
            })
            .clone())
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
        self.labor.occupied.get(&e).copied().unwrap_or(0)
    }
}

impl State {
    fn inventory_change(
        &mut self,
        e: u32,
        goods: &Basket,
        batches: i64,
        output: bool,
    ) -> KernelResult<()> {
        for (&good_id, &q) in goods {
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
        let Some(ids) = self.business.work.completion.remove(&self.tick) else {
            return Ok(());
        };
        let mut release = Set::new();
        for id in ids {
            let b = &mut self.business;
            let job = b.work.tasks.remove(&id).ok_or("完工索引缺少任务")?;
            let t = &job.task;
            let e = t.enterprise;
            unlink(&mut b.work.by_firm, e, id);
            let occupied = b.labor.occupied.get_mut(&e).ok_or("在制占用缺失")?;
            *occupied = occupied
                .checked_sub(t.workers)
                .filter(|&n| n >= 0)
                .ok_or("在制占用无效")?;
            if !b.work.by_firm.contains_key(&e) {
                b.labor.occupied.remove(&e);
                b.work.next_position.remove(&e);
            }
            b.work.completed.push((e, job.position));
            if b.bankrupt.contains(&e) {
                b.review(e);
                release.insert(e);
            }
            self.inventory_change(e, &job.terms()?.outputs, t.batches, true)?;
        }
        for e in release {
            self.release_surplus(e)?;
        }
        Ok(())
    }
    pub(in crate::runtime) fn produce(&mut self, queues: &mut TickQueues) -> KernelResult<()> {
        let definition = Arc::clone(&self.business.definition);
        for (enterprise, recipe, planned) in std::mem::take(&mut queues.production) {
            self.business.planned_recipe(enterprise, recipe, planned)?;
            let (inputs, outputs, staff, duration) = &definition.recipes[&recipe];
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
            self.inventory_change(enterprise, inputs, batches, false)?;
            if *duration == 0 {
                self.inventory_change(enterprise, outputs, batches, true)?;
            } else {
                let terms = self.business.start_terms(recipe)?;
                self.business.work.insert(
                    ActiveTask {
                        task: Task {
                            enterprise,
                            recipe,
                            batches,
                            workers,
                            due,
                        },
                        started: Some(terms),
                        position: 0,
                    },
                    &mut self.business.labor,
                )?;
            }
        }
        Ok(())
    }
}
