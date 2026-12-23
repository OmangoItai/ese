use super::{invalid, Business, KernelResult, Pay, State};
use crate::runtime::TickQueues;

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
    fn accrue(&mut self, count: i64, wage: i64, tick: u32) -> KernelResult<()> {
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
    pub(super) fn hire(&mut self, a: u32, b: u32, q: i64) -> KernelResult<bool> {
        let used: i128 = self
            .business
            .employment
            .values()
            .filter_map(|m| m.get(&a))
            .map(|&v| i128::from(v))
            .sum();
        if used + i128::from(q) > i128::from(self.business.definition.households[&a].0) {
            return Ok(false);
        }
        self.business.settle_segment(b, a, self.tick)?;
        let n = self
            .business
            .employment
            .entry(b)
            .or_default()
            .entry(a)
            .or_default();
        *n = n.checked_add(q).ok_or("人数溢出")?;
        self.business.employed(b)?;
        Ok(true)
    }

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
        let keep = self.business.assigned(e);
        self.layoff(e, self.business.employed(e)? - keep)
    }

    pub(in crate::runtime) fn execute_layoffs(
        &mut self,
        queues: &mut TickQueues,
    ) -> KernelResult<()> {
        for (e, count) in std::mem::take(&mut queues.layoffs) {
            self.layoff(e, count)?;
        }
        Ok(())
    }

    pub(super) fn layoff(&mut self, e: u32, count: i64) -> KernelResult<()> {
        if !self.business.definition.enterprises.contains_key(&e) || count < 0 {
            return Err(invalid("裁员计划无效"));
        }
        let mut n = self.business.employed(e)?;
        if count > n - self.business.assigned(e) {
            return Err(invalid("在制任务占用人员不可裁员"));
        }
        for _ in 0..count {
            let mut i = (self.draw()? % n as u64) as i64;
            let h = self.business.employment[&e]
                .iter()
                .find_map(|(&h, &q)| {
                    i -= q;
                    (i < 0).then_some(h)
                })
                .unwrap();
            self.business.release(e, h, 1, self.tick)?;
            n -= 1;
        }
        Ok(())
    }
}
