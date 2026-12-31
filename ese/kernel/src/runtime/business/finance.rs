use super::{invalid, unlink, Business, Debt, DebtIndex, KernelResult, Set, State};
use crate::ordering::is_permutation;
use crate::runtime::{summary::LoanDefault, DueDebt, Policy};
use crate::{Cell, Move, HOLD};

impl DebtIndex {
    pub(super) fn register(&mut self, id: u64, d: &Debt, next_tick: u32) {
        self.owners.entry(d.creditor).or_default().insert(id);
        self.owners.entry(d.debtor).or_default().insert(id);
        if d.due < next_tick {
            self.overdue.insert(id);
        } else {
            self.due.entry(d.due).or_default().insert(id);
        }
    }
}

impl Business {
    pub(super) fn change_debt(&mut self, id: u64) {
        let d = self.debts[&id];
        self.index.changed.insert(id);
        self.review(d.debtor);
        self.review(d.creditor);
        if d.outstanding == 0 {
            self.debts.remove(&id);
            self.index.overdue.remove(&id);
            unlink(&mut self.index.due, d.due, id);
            unlink(&mut self.index.owners, d.debtor, id);
            unlink(&mut self.index.owners, d.creditor, id);
        }
    }
    pub(super) fn assign_claim(&mut self, id: u64, to: u32) {
        let d = self.debts.get_mut(&id).unwrap();
        let old = std::mem::replace(&mut d.creditor, to);
        unlink(&mut self.index.owners, old, id);
        self.index.owners.entry(to).or_default().insert(id);
        self.review(old);
        self.change_debt(id);
    }

    pub(super) fn debt(
        &mut self,
        creditor: u32,
        debtor: u32,
        due: u32,
        outstanding: i64,
        wage: bool,
    ) -> KernelResult<()> {
        let id = self.next_debt;
        self.next_debt = id.checked_add(1).ok_or_else(|| invalid("债务 ID 溢出"))?;
        let d = Debt {
            creditor,
            debtor,
            due,
            outstanding,
            wage,
        };
        self.index.register(id, &d, 0);
        self.debts.insert(id, d);
        self.change_debt(id);
        Ok(())
    }
}

impl State {
    fn cash(&mut self, a: u32, b: u32, qty: i64) -> KernelResult<()> {
        self.transfer(Move {
            kind: "cash",
            from: Cell::new(a, 0, HOLD),
            to: Cell::new(b, 0, HOLD),
            good_id: 0,
            qty,
        })
    }

    pub(in crate::runtime) fn loan_amount(
        &self,
        f: &super::Proposal,
        tick: u32,
    ) -> KernelResult<(u32, i64)> {
        let duration = f
            .duration
            .filter(|&n| n > 0)
            .ok_or("借款 duration 必须为正")?;
        let due = tick.checked_add(duration).ok_or("还款时间溢出")?;
        let unit = 10_i128.pow(self.business.definition.rate_precision);
        // 本金已按世界精度存储。将整数部分与余数分开，避免再将本金乘以利率单位。
        let interest = (i128::from(f.qty) * i128::from(f.price))
            .checked_mul(i128::from(duration))
            .ok_or("借贷本息溢出")?;
        let whole = i128::from(f.qty)
            .checked_add(interest.div_euclid(unit))
            .ok_or("借贷本息溢出")?;
        let rem = interest.rem_euclid(unit);
        let up = rem > unit - rem || (rem == unit - rem && whole % 2 != 0);
        let balance = whole
            .checked_add(i128::from(up))
            .and_then(|x| i64::try_from(x).ok())
            .ok_or("借贷本息溢出")?;
        if balance <= 0 {
            return Err(invalid("借贷本息必须为正"));
        }
        Ok((due, balance))
    }

    pub(in crate::runtime) fn lend(&mut self, f: &super::Proposal) -> KernelResult<bool> {
        if self.hold(f.seller_id, 0) < f.qty {
            return Ok(false);
        }
        let (due, balance) = self.loan_amount(f, self.tick)?;
        self.cash(f.seller_id, f.buyer_id, f.qty)?;
        self.business
            .debt(f.seller_id, f.buyer_id, due, balance, false)?;
        Ok(true)
    }

    pub(in crate::runtime) fn service<P: Policy>(
        &mut self,
        policy: &P,
    ) -> Result<Vec<LoanDefault>, P::Error> {
        let first = self.business.next_debt;
        let wages = self.post_payroll()?;
        let matured = self
            .business
            .index
            .due
            .remove(&self.tick)
            .unwrap_or_default();
        self.record_due(
            matured
                .iter()
                .map(|id| self.business.debts[id].outstanding)
                .collect(),
        )?;
        let mut ids = std::mem::take(&mut self.business.index.overdue);
        ids.extend(matured.iter().copied());
        self.repay(policy, ids, first, &wages)?;

        // 按原到期批次检查一次。次轮的逾期集合不会再次产生违约。
        let defaults: Vec<_> = matured
            .into_iter()
            .filter_map(|debt_id| {
                self.business.debts.get(&debt_id).map(|d| LoanDefault {
                    tick: self.tick,
                    debt_id,
                    creditor_id: d.creditor,
                    debtor_id: d.debtor,
                    default_amount: d.outstanding,
                })
            })
            .collect();
        for d in &defaults {
            self.record_default(d.default_amount)?;
        }
        if policy.has_declare_bankruptcy() {
            self.process_bankruptcy(policy)?;
        }
        Ok(defaults)
    }

    fn repay<P: Policy>(
        &mut self,
        policy: &P,
        old: Set<u64>,
        first: u64,
        wages: &[Debt],
    ) -> Result<(), P::Error> {
        let ids = old.into_iter().chain(first..self.business.next_debt);
        let wage = |id: u64| (id >= first).then(|| wages[(id - first) as usize]);
        if policy.has_order_debts() {
            let ids: Vec<_> = ids.collect();
            let debts: Vec<_> = ids
                .iter()
                .map(|&id| {
                    let d = wage(id).unwrap_or_else(|| self.business.debts[&id]);
                    DueDebt {
                        id,
                        debtor_id: d.debtor,
                        creditor_id: d.creditor,
                        due_tick: d.due,
                        is_wage: d.wage,
                        outstanding: d.outstanding,
                        cash: self.hold(d.debtor, 0),
                    }
                })
                .collect();
            if let Some(payments) = policy.order_debts(&debts)? {
                let ordered: Vec<_> = payments.iter().map(|&(id, _)| id).collect();
                if !is_permutation(&ordered, &ids) {
                    return Err(invalid("order_debts 必须返回到期债务排列").into());
                }
                for (id, amount) in payments {
                    self.pay_debt(id, wage(id), Some(amount))?;
                }
            } else {
                for id in ids {
                    self.pay_debt(id, wage(id), None)?;
                }
            }
        } else {
            for id in ids {
                self.pay_debt(id, wage(id), None)?;
            }
        }
        Ok(())
    }

    fn pay_debt(&mut self, id: u64, wage: Option<Debt>, amount: Option<i64>) -> KernelResult<()> {
        let mut d = wage.unwrap_or_else(|| self.business.debts[&id]);
        let limit = self.hold(d.debtor, 0).min(d.outstanding);
        let q = amount.unwrap_or(limit);
        if !(0..=limit).contains(&q) {
            return Err(invalid("order_debts 实付额超出可偿还范围"));
        }
        if q > 0 {
            if d.wage {
                let income = self.business.income.entry(d.creditor).or_default();
                *income = income.checked_add(q as i128).ok_or("家庭收入溢出")?;
            }
            self.cash(d.debtor, d.creditor, q)?;
            d.outstanding -= q;
        }
        let b = &mut self.business;
        if wage.is_some() {
            if d.outstanding > 0 {
                b.index.owners.entry(d.creditor).or_default().insert(id);
                b.index.owners.entry(d.debtor).or_default().insert(id);
                b.debts.insert(id, d);
                b.change_debt(id);
            }
        } else if q > 0 {
            b.debts.get_mut(&id).unwrap().outstanding = d.outstanding;
            b.change_debt(id);
        }
        if d.outstanding > 0 {
            b.index.overdue.insert(id);
        }
        Ok(())
    }

    fn process_bankruptcy<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        let b = &self.business;
        let (ids, actions) = policy.declare_bankruptcy(self.bankruptcy_cases()?)?;
        let mut seen = Set::new();
        for &e in &ids {
            if !b.definition.enterprises.contains_key(&e)
                || b.bankrupt.contains(&e)
                || !seen.insert(e)
            {
                return Err(invalid("declare_bankruptcy 破产企业无效或重复").into());
            }
        }
        if !seen.is_empty() {
            self.schedule.discard_entities(|e| seen.contains(&e));
        }
        for e in ids {
            self.business.bankrupt.insert(e);
            self.business.changes.bankrupt.insert(e);
            self.business.review(e);
            self.book.discard_open_of(e);
            self.release_surplus(e)?;
        }
        self.liquidate(actions)?;
        Ok(())
    }
}
