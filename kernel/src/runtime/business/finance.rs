use super::{invalid, Business, Debt, KernelResult, Set, State};
use crate::ordering::is_permutation;
use crate::runtime::{summary::LoanDefault, Policy};
use crate::{Cell, Move, HOLD};

impl Business {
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
        self.debts.insert(
            id,
            Debt {
                creditor,
                debtor,
                due,
                outstanding,
                wage,
            },
        );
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
        self.post_payroll()?;
        let due = self
            .business
            .debts
            .values()
            .filter(|d| !d.wage && d.due == self.tick)
            .map(|d| d.outstanding)
            .collect();
        self.record_due(due)?;
        self.repay(policy)?;
        // 仅在原到期轮取偿债后的余额。事件随本轮报告提交，不进入 State。
        let defaults: Vec<_> = self
            .business
            .debts
            .iter()
            .filter(|(_, d)| !d.wage && d.due == self.tick && d.outstanding > 0)
            .map(|(&debt_id, d)| LoanDefault {
                tick: self.tick,
                debt_id,
                creditor_id: d.creditor,
                debtor_id: d.debtor,
                default_amount: d.outstanding,
            })
            .collect();
        for d in &defaults {
            self.record_default(d.default_amount)?;
        }
        self.process_bankruptcy(policy)?;
        Ok(defaults)
    }

    fn repay<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        let debts: std::collections::BTreeMap<_, _> = self
            .business
            .debts
            .iter()
            .filter(|(_, d)| d.due <= self.tick)
            .map(|(&id, d)| (id, (d.outstanding, self.hold(d.debtor, 0))))
            .collect();
        let ids: Vec<_> = debts.keys().copied().collect();
        if let Some(payments) = policy.order_debts(debts)? {
            let ordered: Vec<_> = payments.iter().map(|&(id, _)| id).collect();
            if !is_permutation(&ordered, &ids) {
                return Err(invalid("order_debts 必须返回到期债务排列").into());
            }
            for (id, amount) in payments {
                self.pay_debt(id, Some(amount))?;
            }
        } else {
            for id in ids {
                self.pay_debt(id, None)?;
            }
        }
        Ok(())
    }

    fn pay_debt(&mut self, id: u64, amount: Option<i64>) -> KernelResult<()> {
        let d = &self.business.debts[&id];
        let limit = self.hold(d.debtor, 0).min(d.outstanding);
        let q = amount.unwrap_or(limit);
        if !(0..=limit).contains(&q) {
            return Err(invalid("order_debts 实付额超出可偿还范围"));
        }
        if q == 0 {
            return Ok(());
        }
        if d.wage {
            let income = self.business.income.entry(d.creditor).or_default();
            *income = income.checked_add(q as i128).ok_or("家庭收入溢出")?;
        }
        self.cash(d.debtor, d.creditor, q)?;
        let d = self.business.debts.get_mut(&id).unwrap();
        d.outstanding -= q;
        if d.outstanding == 0 {
            self.business.debts.remove(&id);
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
            self.book.discard_open_of(e);
            self.release_surplus(e)?;
        }
        self.liquidate(actions)?;
        Ok(())
    }
}
