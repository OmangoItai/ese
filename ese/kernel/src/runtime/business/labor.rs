use super::{invalid, unlink, Business, Debt, KernelResult, Pay, State, Workforce};
use crate::runtime::{random, summary::Layoff};

impl Workforce {
    pub(super) fn change(&mut self, e: u32, h: u32, delta: i64) -> KernelResult<()> {
        for id in [e, h] {
            let total = self.employed.entry(id).or_default();
            *total = total
                .checked_add(delta)
                .filter(|&n| n >= 0)
                .ok_or("人数溢出")?;
            if *total == 0 {
                self.employed.remove(&id);
            }
        }
        Ok(())
    }
}

impl Business {
    pub(super) fn employed(&self, e: u32) -> KernelResult<i64> {
        Ok(self.labor.employed.get(&e).copied().unwrap_or(0))
    }
    fn release(&mut self, e: u32, h: u32, n: i64, tick: u32) -> KernelResult<()> {
        let m = self.labor.links.get_mut(&e).ok_or("无雇佣")?;
        let p = m.get_mut(&h).ok_or("无雇佣")?;
        if n <= 0 || n > p.count {
            return Err(invalid("裁员人数越界"));
        }
        p.accrue(self.definition.enterprises[&e].1, tick)?;
        p.count -= n;
        if p.count == 0 && p.earned == 0 {
            m.remove(&h);
            unlink(&mut self.labor.employers, h, e);
        }
        if m.is_empty() {
            self.labor.links.remove(&e);
        }
        self.labor.changed.insert((e, h));
        self.labor.change(e, h, -n)
    }
}

impl Pay {
    pub(super) fn accrue(&mut self, wage: i64, tick: u32) -> KernelResult<()> {
        let elapsed = tick.checked_sub(self.last).ok_or("计薪时点无效")?;
        self.earned = (i128::from(self.count) * i128::from(wage))
            .checked_mul(i128::from(elapsed))
            .and_then(|v| v.checked_add(i128::from(self.earned)))
            .and_then(|v| i64::try_from(v).ok())
            .ok_or("工资溢出")?;
        self.last = tick;
        Ok(())
    }
}

impl State {
    // 连续预留正额工资的 ID。只保留这批临时应付款，欠薪由统一偿债路径登记。
    pub(super) fn post_payroll(&mut self) -> KernelResult<Vec<Debt>> {
        let b = &mut self.business;
        let mut wages = Vec::new();
        if self.tick % b.definition.pay_period != 0 {
            return Ok(wages);
        }
        for (&e, rows) in &mut b.labor.links {
            let wage = b.definition.enterprises[&e].1;
            if b.bankrupt.contains(&e) {
                b.changes.review.insert(e);
            }
            for (&h, p) in &mut *rows {
                p.accrue(wage, self.tick)?;
                if p.earned > 0 {
                    b.next_debt = b.next_debt.checked_add(1).ok_or("债务 ID 溢出")?;
                    wages.push(Debt {
                        creditor: h,
                        debtor: e,
                        due: self.tick,
                        outstanding: std::mem::take(&mut p.earned),
                        wage: true,
                    });
                }
            }
            rows.retain(|&h, p| {
                if p.count == 0 {
                    unlink(&mut b.labor.employers, h, e);
                }
                p.count != 0
            });
        }
        b.labor.links.retain(|_, m| !m.is_empty());
        Ok(wages)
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
        std::mem::swap(&mut self.labor, &mut labor.labor);
    }

    pub(in crate::runtime) fn hire(
        &mut self,
        tick: u32,
        a: u32,
        b: u32,
        q: i64,
    ) -> KernelResult<bool> {
        let used = self.employed(a)?;
        if q <= 0 || q > self.definition.households[&a].0 - used {
            return Ok(false);
        }
        let row = self.labor.links.entry(b).or_default();
        let p = row.entry(a).or_insert_with(|| {
            self.labor.employers.entry(a).or_default().insert(b);
            Pay {
                household: a,
                enterprise: b,
                count: 0,
                earned: 0,
                last: tick,
            }
        });
        p.accrue(self.definition.enterprises[&b].1, tick)?;
        p.count = p.count.checked_add(q).ok_or("人数溢出")?;
        self.labor.changed.insert((b, a));
        self.labor.change(b, a, q)?;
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
            let h = self.labor.links[&e]
                .iter()
                .find_map(|(&h, p)| {
                    i -= p.count;
                    (i < 0).then_some(h)
                })
                .unwrap();
            self.release(e, h, 1, tick)?;
            n -= 1;
        }
        Ok(actual)
    }
}
