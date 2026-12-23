use super::{invalid, KernelResult, Map, State};

impl State {
    pub(in crate::runtime) fn validate_business(&self) -> KernelResult<()> {
        let b = &self.business;
        let n = self.ledger.n_entities();
        let valid = |e: u32| e > 0 && e < n && e != self.bank;
        if !b.bankrupt.is_subset(&b.enterprises)
            || b.enterprises
                .iter()
                .chain(b.workers.keys())
                .any(|&e| !valid(e) || e == self.government)
            || b.period == Some(0)
            || b.wage.is_some() != b.period.is_some()
            || b.wage.is_some_and(|w| w < 0)
            || b.debts.iter().any(|(&id, d)| {
                id >= b.next_debt || !valid(d.debtor) || !valid(d.creditor) || d.outstanding <= 0
            })
            || b.payroll.iter().any(|p| {
                !b.enterprises.contains(&p.enterprise)
                    || !b.workers.contains_key(&p.household)
                    || p.earned <= 0
                    || p.due < self.tick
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
            if !b.enterprises.contains(&e) || b.wage.is_none() {
                return Err(invalid("雇佣主体无效"));
            }
            for (&h, &q) in m {
                let total = used.entry(h).or_default();
                *total += q as i128;
                if q <= 0 || *total > b.workers.get(&h).copied().unwrap_or(0) as i128 {
                    return Err(invalid("就业人数无效"));
                }
            }
        }
        let mut assigned = Map::<u32, i128>::new();
        for t in &b.tasks {
            if t.due < self.tick
                || t.batches <= 0
                || t.workers < 0
                || !b.enterprises.contains(&t.enterprise)
                || !b.recipes.contains_key(&t.recipe)
            {
                return Err(invalid("在制任务无效"));
            }
            *assigned.entry(t.enterprise).or_default() += t.workers as i128;
        }
        for &e in &b.enterprises {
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
                        !b.workers.contains_key(&e)
                    } else {
                        !b.enterprises.contains(&e)
                    })
                || (o.good_id == 0 && e == self.bank)
                || (o.good_id >= 2 && !self.book.catalogue().is_registered(o.good_id))
            {
                return Err(invalid("存档挂单无效"));
            }
        }
        Ok(())
    }
}
