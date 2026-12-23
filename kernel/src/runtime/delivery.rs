use super::summary::Receipt;
use super::{invalid, KernelResult, Pending, Policy, Proposal, State};
use crate::ordering::is_permutation;
use crate::Ledger;

impl State {
    pub(super) fn clear<P: Policy>(&mut self, policy: &P) -> Result<Vec<u64>, P::Error> {
        let ids = self.clearing.due_at(self.tick);
        let order = policy.order_due(&ids)?;
        if !is_permutation(&order, &ids) {
            return Err(invalid("order_due 必须返回到期 ID 排列").into());
        }
        for &id in &order {
            let p = self
                .pending
                .remove(&id)
                .ok_or_else(|| invalid("缺少在途记录"))?;
            let o = self.book.take_filled(id)?;
            self.transfer(Ledger::t3_settle(o.buyer_id, o.good_id, p.goods))?;
            self.transfer(Ledger::t3_settle(o.seller_id, 0, p.net))?;
            self.ledger.bump_settled(o.seller_id);
            if o.buyer_id != o.seller_id {
                self.ledger.bump_settled(o.buyer_id);
            }
            self.clearing.remove(self.tick, id);
        }
        Ok(order)
    }
    pub(super) fn trade(&mut self, f: &Proposal, gross: i64) -> KernelResult<Receipt> {
        let id = if let Some(src) = &f.source {
            self.book
                .fill_pair(src.ask_order, src.bid_order, f.qty, f.price, self.tick)?
        } else {
            self.book.issue_delivery(
                f.seller_id,
                f.buyer_id,
                f.good_id,
                f.qty,
                f.price,
                self.tick,
            )?
        };
        let due = self
            .book
            .get(id)
            .ok_or_else(|| invalid("缺少新成交单"))?
            .deleted_at;
        self.transfer(Ledger::t2_fill(f.seller_id, f.good_id, f.qty))?;
        self.transfer(Ledger::t2_fill(f.buyer_id, 0, gross))?;
        let tax = (gross as i128 * self.tax.0 as i128 / self.tax.1 as i128) as i64;
        self.transfer(Ledger::t4_tax(self.government, tax))?;
        self.clearing.insert(due, id);
        self.pending.insert(
            id,
            Pending {
                goods: f.qty,
                net: gross - tax,
                tax,
            },
        );

        Ok(Receipt {
            order_id: id,
            due_at: due,
            tax,
            price: f.price,
            qty: f.qty,
        })
    }
}
