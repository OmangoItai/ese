use super::{amount, invalid, Business, KernelResult, Pay, State};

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
    fn release(&mut self, e: u32, h: u32, n: i64) -> KernelResult<()> {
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
    pub(super) fn layoff(&mut self, e: u32, h: u32, n: i64) -> KernelResult<()> {
        if n > self.employed(e)? - self.assigned(e) {
            return Err(invalid("在制任务占用人员不可裁员"));
        }
        self.release(e, h, n)
    }
}

impl State {
    pub(super) fn hire(&mut self, a: u32, b: u32, q: i64) -> KernelResult<bool> {
        let used: i64 = self
            .business
            .employment
            .values()
            .filter_map(|m| m.get(&a))
            .sum();
        if self.business.workers[&a] - used < q {
            return Ok(false);
        }
        *self
            .business
            .employment
            .entry(b)
            .or_default()
            .entry(a)
            .or_default() += q;
        self.business.employed(b)?;

        Ok(true)
    }

    // 每轮末记录本轮雇佣对应的已赚工资，离职不删除已计项。
    pub(in crate::runtime) fn accrue(&mut self) -> KernelResult<()> {
        let b = &mut self.business;
        let (Some(w), Some(period)) = (b.wage, b.period) else {
            return Ok(());
        };
        let due = self
            .tick
            .checked_add(period - self.tick % period)
            .ok_or_else(|| invalid("发薪时间溢出"))?;
        for (&enterprise, m) in &b.employment {
            for (&household, &n) in m {
                let v = amount(w, n)?;
                if v == 0 {
                    continue;
                }
                if let Some(p) = b.payroll.iter_mut().find(|p| {
                    p.enterprise == enterprise && p.household == household && p.due == due
                }) {
                    p.earned = p.earned.checked_add(v).ok_or_else(|| invalid("工资溢出"))?;
                } else {
                    b.payroll.push(Pay {
                        enterprise,
                        household,
                        due,
                        earned: v,
                    });
                }
            }
        }
        Ok(())
    }

    pub(super) fn post_payroll(&mut self) -> KernelResult<()> {
        let b = &mut self.business;
        for p in std::mem::take(&mut b.payroll) {
            if p.due <= self.tick {
                b.debt(p.household, p.enterprise, p.due, p.earned)?;
            } else {
                b.payroll.push(p);
            }
        }

        Ok(())
    }
    pub(super) fn release_surplus(&mut self, e: u32) -> KernelResult<()> {
        let keep = self.business.assigned(e);
        let mut n = self.business.employed(e)?;
        if keep == 0 {
            self.business.employment.remove(&e);
            return Ok(());
        }
        while n > keep {
            let mut i = (self.draw()? % n as u64) as i64;
            let h = self.business.employment[&e]
                .iter()
                .find_map(|(&h, &q)| {
                    i -= q;
                    (i < 0).then_some(h)
                })
                .unwrap();
            self.business.release(e, h, 1)?;
            n -= 1;
        }
        Ok(())
    }
}
