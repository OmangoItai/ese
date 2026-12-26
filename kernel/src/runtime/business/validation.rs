use super::{invalid, KernelResult, Map, State};

impl State {
    pub(in crate::runtime) fn validate_business(&self) -> KernelResult<()> {
        let b = &self.business;
        let n = self.ledger.n_entities();
        let period = b.definition.pay_period;
        let last_payday = self.tick.saturating_sub(1) / period * period;
        let valid = |e: u32| e > 0 && e < n && e != self.business.definition.bank_id;
        if self.disposed_enterprises()? != b.closed {
            return Err(invalid("清算终止记录与剩余资产或履约状态不符"));
        }
        if b.bankrupt
            .iter()
            .any(|id| !b.definition.enterprises.contains_key(id))
            || b.debts.iter().any(|(&id, d)| {
                id >= b.next_debt
                    || !valid(d.debtor)
                    || !valid(d.creditor)
                    || d.due == 0
                    || d.outstanding <= 0
                    || (d.wage
                        && (!b.household(d.creditor)
                            || !b.definition.enterprises.contains_key(&d.debtor)
                            || d.due >= self.tick
                            || d.due % period != 0))
            })
            || b.income
                .iter()
                .any(|(&h, &v)| !valid(h) || !b.household(h) || v < 0)
            || b.payroll
                .windows(2)
                .any(|w| (w[0].enterprise, w[0].household) >= (w[1].enterprise, w[1].household))
            || b.payroll.iter().any(|p| {
                !b.definition.enterprises.contains_key(&p.enterprise)
                    || b.closed.contains(&p.enterprise)
                    || !valid(p.household)
                    || !b.household(p.household)
                    || p.earned < 0
                    || p.last < last_payday
                    || p.last >= self.tick
            })
            || b.inputs
                .iter()
                .chain(&b.outputs)
                .any(|(&g, &v)| !self.book.catalogue().is_registered(g) || v < 0)
        {
            return Err(invalid("业务状态无效"));
        }
        let mut used = Map::<u32, i128>::new();
        for (&e, m) in &b.employment {
            if !b.definition.enterprises.contains_key(&e) {
                return Err(invalid("雇佣主体无效"));
            }
            for (&h, &q) in m {
                let total = used.entry(h).or_default();
                *total += q as i128;
                if !valid(h)
                    || !b.household(h)
                    || q <= 0
                    || *total > i128::from(b.definition.households[&h].0)
                    || b.payroll
                        .binary_search_by_key(&(e, h), |p| (p.enterprise, p.household))
                        .is_err()
                {
                    return Err(invalid("就业人数无效"));
                }
            }
        }
        let mut assigned = Map::<u32, i128>::new();
        for job in &b.tasks {
            let t = &job.task;
            if t.due < self.tick
                || t.batches <= 0
                || t.workers < 0
                || !b.definition.enterprises.contains_key(&t.enterprise)
                || !b.definition.recipes.contains_key(&t.recipe)
            {
                return Err(invalid("在制任务无效"));
            }
            let terms = job.terms()?;
            if terms.workers.checked_mul(t.batches) != Some(t.workers)
                || terms.duration == 0
                || t.due
                    .checked_sub(terms.duration)
                    .map_or(true, |start| start == 0 || start >= self.tick)
                || terms.outputs.is_empty()
                || terms
                    .outputs
                    .iter()
                    .any(|(g, &q)| q <= 0 || !b.definition.enterprises[&t.enterprise].0.contains(g))
            {
                return Err(invalid("在制任务配方或用工无效"));
            }
            *assigned.entry(t.enterprise).or_default() += t.workers as i128;
        }
        for &e in b.definition.enterprises.keys() {
            let count = b.employed(e)? as i128;
            let required = assigned.get(&e).copied().unwrap_or(0);
            if count < required || (b.bankrupt.contains(&e) && count != required) {
                return Err(invalid("任务占用人数不符"));
            }
        }
        for o in self.book.open_orders() {
            let e = o.seller_id.max(o.buyer_id);
            if e == 0
                || e >= n
                || b.bankrupt.contains(&e)
                || o.qty <= 0
                || (o.seller_id != 0 && o.buyer_id != 0)
                || (o.good_id == 1
                    && if o.seller_id != 0 {
                        !b.household(e)
                    } else {
                        !b.definition.enterprises.contains_key(&e)
                    })
                || (o.good_id == 0 && e == self.business.definition.bank_id)
                || (o.good_id == 1
                    && o.buyer_id != 0
                    && self
                        .business
                        .definition
                        .enterprises
                        .get(&e)
                        .map_or(true, |(_, wage)| {
                            o.price_min != *wage || o.price_max != *wage
                        }))
                || (o.good_id >= 2 && !self.book.catalogue().is_registered(o.good_id))
            {
                return Err(invalid("存档挂单无效"));
            }
        }
        Ok(())
    }
}
