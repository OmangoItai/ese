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
            || b.labor.links.values().flat_map(|m| m.values()).any(|p| {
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
        for (&e, m) in &b.labor.links {
            if !b.definition.enterprises.contains_key(&e) {
                return Err(invalid("雇佣主体无效"));
            }
            for (&h, p) in m {
                if !valid(h)
                    || !b.household(h)
                    || p.count < 0
                    || !b
                        .labor
                        .employers
                        .get(&h)
                        .is_some_and(|owners| owners.contains(&e))
                {
                    return Err(invalid("就业人数无效"));
                }
                for id in [e, h] {
                    *used.entry(id).or_default() += i128::from(p.count);
                }
                if used[&h] > i128::from(b.definition.households[&h].0) {
                    return Err(invalid("就业人数无效"));
                }
            }
        }
        if used
            .iter()
            .any(|(&id, &n)| i128::from(b.labor.employed.get(&id).copied().unwrap_or(0)) != n)
            || b.labor.employed.keys().any(|id| !used.contains_key(id))
            || b.labor.employers.values().map(|s| s.len()).sum::<usize>()
                != b.labor.links.values().map(|m| m.len()).sum::<usize>()
        {
            return Err(invalid("人数或雇佣反向索引不符"));
        }
        for (&id, d) in &b.debts {
            if ![d.creditor, d.debtor]
                .iter()
                .all(|e| b.index.owners.get(e).is_some_and(|s| s.contains(&id)))
                || b.index.overdue.contains(&id) != (d.due < self.tick)
                || b.index.due.get(&d.due).is_some_and(|s| s.contains(&id)) != (d.due >= self.tick)
            {
                return Err(invalid("债务索引不符"));
            }
        }
        let mut assigned = Map::<u32, i128>::new();
        for (&id, job) in &b.work.tasks {
            let t = &job.task;
            if !b
                .work
                .by_firm
                .get(&t.enterprise)
                .is_some_and(|s| s.contains(&id))
                || t.due < self.tick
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
        if b.work.completion.values().map(Vec::len).sum::<usize>() != b.work.tasks.len()
            || b.work.completion.iter().any(|(&t, ids)| {
                ids.windows(2).any(|pair| pair[0] >= pair[1])
                    || ids
                        .iter()
                        .any(|id| b.work.tasks.get(id).map(|job| job.task.due) != Some(t))
            })
        {
            return Err(invalid("完工索引不符"));
        }
        for &e in b.definition.enterprises.keys() {
            let count = b.employed(e)? as i128;
            let required = assigned.get(&e).copied().unwrap_or(0);
            if i128::from(b.assigned(e)) != required
                || count < required
                || (b.bankrupt.contains(&e) && count != required)
            {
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
