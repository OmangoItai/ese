use super::{amount, invalid, Basket, Business, KernelResult, Set, State, Task};
use crate::runtime::{Declarations, LogMove};
use crate::{Cell, HOLD};

impl Business {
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
            *totals.entry(good_id).or_default() += qty as i128;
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
                    self.business.recipes[&t.recipe].1.clone(),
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
    pub(in crate::runtime) fn produce(&mut self, d: &Declarations) -> KernelResult<()> {
        for &(e, h, n) in &d.fires {
            self.business.layoff(e, h, n)?;
        }
        for &(enterprise, recipe, batches, workers) in &d.starts {
            if !self.business.enterprises.contains(&enterprise) || batches <= 0 || workers < 0 {
                return Err(invalid("生产主体或批量无效"));
            }
            let (inputs, _, duration) = self
                .business
                .recipes
                .get(&recipe)
                .ok_or_else(|| invalid("配方不存在"))?;
            let due = self
                .tick
                .checked_add(*duration)
                .ok_or_else(|| invalid("完工时间溢出"))?;
            if workers > self.business.employed(enterprise)? - self.business.assigned(enterprise) {
                return Err(invalid("员工不足，须给出可执行批量"));
            }
            self.inventory_change(enterprise, inputs.clone(), batches, false)?;
            self.business.tasks.push(Task {
                enterprise,
                recipe,
                batches,
                workers,
                due,
            });
        }
        Ok(())
    }
}
