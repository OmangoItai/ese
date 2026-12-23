use super::{invalid, Business, Debt, KernelResult, Set, State};
use crate::ordering::is_permutation;
use crate::runtime::{EnterpriseView, Policy};
use crate::{Cell, Move, HOLD};

impl Business {
    pub(super) fn debt(
        &mut self,
        creditor: u32,
        debtor: u32,
        due: u32,
        outstanding: i64,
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

    pub(super) fn lend(&mut self, a: u32, b: u32, q: i64, due: u32) -> KernelResult<bool> {
        if self.hold(a, 0) < q {
            return Ok(false);
        }
        let mut terms = self
            .business
            .terms
            .iter()
            .filter(|&&(x, y, p, _)| (x, y, p) == (a, b, q));
        let &(_, _, _, v) = terms
            .next()
            .ok_or_else(|| invalid("需显式提供借贷应付额"))?;
        if terms.next().is_some() {
            return Err(invalid("借贷约定不唯一"));
        }
        self.cash(a, b, q)?;
        self.business.debt(a, b, due, v)?;

        Ok(true)
    }

    pub(in crate::runtime) fn service<P: Policy>(&mut self, policy: &P) -> Result<(), P::Error> {
        self.post_payroll()?;
        self.repay(policy)?;
        self.process_bankruptcy(policy)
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
        let states = b
            .enterprises
            .difference(&b.bankrupt)
            .map(|&e| {
                (
                    e,
                    EnterpriseView {
                        business: b.own(e),
                        cash: self.hold(e, 0),
                        inventory: self.ledger.holdings(e).into_iter().collect(),
                    },
                )
            })
            .collect();
        let ids = policy.declare_bankruptcy(states)?;
        let mut seen = Set::new();
        for &e in &ids {
            if !b.enterprises.contains(&e) || b.bankrupt.contains(&e) || !seen.insert(e) {
                return Err(invalid("declare_bankruptcy 破产企业无效或重复").into());
            }
        }
        for e in ids {
            self.business.bankrupt.insert(e);
            self.book.discard_open_of(e);
            self.release_surplus(e)?;
        }
        Ok(())
    }
}
