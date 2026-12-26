use super::{invalid, Business, KernelResult, Pay, State};
use crate::runtime::{random, summary::Layoff};

impl Business {
    pub(super) fn employed(&self, e: u32) -> KernelResult<i64> {
        self.employment
            .get(&e)
            .into_iter()
            .flat_map(|m| m.values())
            .try_fold(0i64, |a, &v| {
                a.checked_add(v).ok_or_else(|| invalid("人数溢出"))
            })
    }
    fn settle_segment(&mut self, e: u32, h: u32, tick: u32) -> KernelResult<()> {
        let count = self
            .employment
            .get(&e)
            .and_then(|m| m.get(&h))
            .copied()
            .unwrap_or(0);
        let key = (e, h);
        let i = match self
            .payroll
            .binary_search_by_key(&key, |p| (p.enterprise, p.household))
        {
            Ok(i) => i,
            Err(i) => {
                self.payroll.insert(
                    i,
                    Pay {
                        enterprise: e,
                        household: h,
                        last: tick,
                        earned: 0,
                    },
                );
                i
            }
        };
        self.payroll[i].accrue(count, self.definition.enterprises[&e].1, tick)
    }

    fn release(&mut self, e: u32, h: u32, n: i64, tick: u32) -> KernelResult<()> {
        if self
            .employment
            .get(&e)
            .map_or(true, |m| !m.contains_key(&h))
        {
            return Err(invalid("无雇佣"));
        }
        self.settle_segment(e, h, tick)?;
        let m = self
            .employment
            .get_mut(&e)
            .ok_or_else(|| invalid("无雇佣"))?;
        let q = m.get_mut(&h).ok_or_else(|| invalid("无雇佣"))?;
        if n <= 0 || n > *q {
            return Err(invalid("裁员人数越界"));
        }
        *q -= n;
        if *q == 0 {
            m.remove(&h);
        }
        if m.is_empty() {
            self.employment.remove(&e);
        }
        Ok(())
    }
}

impl Pay {
    pub(super) fn accrue(&mut self, count: i64, wage: i64, tick: u32) -> KernelResult<()> {
        let elapsed = tick.checked_sub(self.last).ok_or("计薪时点无效")?;
        let earned = (count as i128 * wage as i128)
            .checked_mul(elapsed as i128)
            .and_then(|v| v.checked_add(self.earned as i128))
            .and_then(|v| i64::try_from(v).ok())
            .ok_or("工资溢出")?;
        self.earned = earned;
        self.last = tick;
        Ok(())
    }
}

impl State {
    pub(super) fn post_payroll(&mut self) -> KernelResult<()> {
        let b = &mut self.business;
        if self.tick % b.definition.pay_period != 0 {
            return Ok(());
        }
        for mut p in std::mem::take(&mut b.payroll) {
            let count = b
                .employment
                .get(&p.enterprise)
                .and_then(|m| m.get(&p.household))
                .copied()
                .unwrap_or(0);
            p.accrue(count, b.definition.enterprises[&p.enterprise].1, self.tick)?;
            if p.earned > 0 {
                b.debt(p.household, p.enterprise, self.tick, p.earned, true)?;
                p.earned = 0;
            }
            if count > 0 {
                b.payroll.push(p);
            }
        }
        Ok(())
    }

    pub(super) fn release_surplus(&mut self, e: u32) -> KernelResult<()> {
        let count = self.business.employed(e)? - self.business.assigned(e);
        let actual = self.business.layoff(e, count, self.tick, &mut || {
            random::draw(self.seed, self.tick, &mut self.seq)
        })?;
        self.record_release(actual)
    }
}

impl Business {
    // 用工分支独占雇佣、计薪和在制占用。定义只读共享，不复制账本和债务。
    pub(in crate::runtime) fn split_labor(&mut self) -> Business {
        let mut labor = Business::new(self.definition.clone());
        self.swap_labor(&mut labor);
        labor
    }

    pub(in crate::runtime) fn swap_labor(&mut self, labor: &mut Business) {
        std::mem::swap(&mut self.employment, &mut labor.employment);
        std::mem::swap(&mut self.payroll, &mut labor.payroll);
        std::mem::swap(&mut self.tasks, &mut labor.tasks);
    }

    pub(in crate::runtime) fn hire(
        &mut self,
        tick: u32,
        a: u32,
        b: u32,
        q: i64,
    ) -> KernelResult<bool> {
        let used: i128 = self
            .employment
            .values()
            .filter_map(|m| m.get(&a))
            .map(|&v| i128::from(v))
            .sum();
        if used + i128::from(q) > i128::from(self.definition.households[&a].0) {
            return Ok(false);
        }
        self.settle_segment(b, a, tick)?;
        let n = self.employment.entry(b).or_default().entry(a).or_default();
        *n = n.checked_add(q).ok_or("人数溢出")?;
        self.employed(b)?;
        Ok(true)
    }

    pub(in crate::runtime) fn execute_layoffs(
        &mut self,
        layoffs: Vec<(u32, i64)>,
        tick: u32,
        mut draw: impl FnMut() -> KernelResult<u64>,
    ) -> KernelResult<Vec<Layoff>> {
        let mut results = Vec::with_capacity(layoffs.len());
        for (entity_id, requested) in layoffs {
            let actual = self.layoff(entity_id, requested, tick, &mut draw)?;
            results.push(Layoff {
                entity_id,
                requested,
                actual,
            });
        }
        Ok(results)
    }

    fn layoff(
        &mut self,
        e: u32,
        count: i64,
        tick: u32,
        draw: &mut impl FnMut() -> KernelResult<u64>,
    ) -> KernelResult<i64> {
        if !self.definition.enterprises.contains_key(&e) || count < 0 {
            return Err(invalid("裁员计划无效"));
        }
        let mut n = self.employed(e)?;
        let available = n - self.assigned(e);
        if available < 0 {
            return Err(invalid("在制占用超过雇佣人数"));
        }
        let actual = count.min(available);
        for _ in 0..actual {
            let mut i = (draw()? % n as u64) as i64;
            let h = self.employment[&e]
                .iter()
                .find_map(|(&h, &q)| {
                    i -= q;
                    (i < 0).then_some(h)
                })
                .unwrap();
            self.release(e, h, 1, tick)?;
            n -= 1;
        }
        Ok(actual)
    }
}
