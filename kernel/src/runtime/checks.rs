use super::{invalid, KernelResult, Map, State};
use crate::{Ledger, OrderStatus, GONE, HOLD, IN_TRANSIT};
pub(super) fn totals(ledger: &Ledger) -> Map<u32, i128> {
    let mut sums = Map::new();
    for (_, good, balances) in ledger.slots() {
        *sums.entry(good).or_default() += balances.iter().map(|&x| x as i128).sum::<i128>();
    }
    sums.retain(|_, v| *v != 0);
    sums
}
impl State {
    pub(crate) fn check(&self, full: bool) -> KernelResult<()> {
        if full {
            let actual = totals(&self.ledger);
            let mut expected = self.initial.clone();
            for (&g, &v) in &self.business.inputs {
                *expected.entry(g).or_default() -= v;
            }
            for (&g, &v) in &self.business.outputs {
                *expected.entry(g).or_default() += v;
            }
            expected.retain(|_, v| *v != 0);
            if actual != expected {
                return Err(invalid(format!("A2 总量不符 {actual:?} != {expected:?}")));
            }
            for (e, good, balances) in self.ledger.slots() {
                if balances.iter().any(|&x| x < 0)
                    || (good != 0 && !self.book.catalogue().is_registered(good))
                    || (e == 0 && balances[HOLD as usize] != 0)
                    || (e != 0
                        && (balances[IN_TRANSIT as usize] != 0 || balances[GONE as usize] != 0))
                {
                    return Err(invalid(format!("A4 非法账格 entity={e} good_id={good}")));
                }
            }
        }
        let mut expected = Map::<u32, i128>::new();
        if self
            .clearing
            .entries()
            .windows(2)
            .any(|pair| pair[0] >= pair[1])
            || self.pending.len() != self.clearing.len()
            || self.pending.len() + self.book.open_orders().len() != self.book.len()
        {
            return Err(invalid("A3 订单与清算数量不符"));
        }
        for &(t, id) in self.clearing.entries() {
            let o = self
                .book
                .get(id)
                .ok_or_else(|| invalid(format!("A3 缺少订单 {id}")))?;
            let p = self
                .pending
                .get(&id)
                .ok_or_else(|| invalid(format!("A3 缺少在途记录 {id}")))?;
            if o.deleted_at != t
                || o.good_id < 2
                || o.price_min != o.price_max
                || o.qty <= 0
                || o.created_at
                    .checked_add(self.book.catalogue().delivery_duration(o.good_id)?)
                    != Some(t)
                || o.status != OrderStatus::Filled
                || p.goods != o.qty
                || p.net as i128 + p.tax as i128 != o.price_min as i128 * o.qty as i128
                || p.goods < 0
                || p.net < 0
                || p.tax < 0
            {
                return Err(invalid(format!("A3 订单 {id} 税后金额或商品不符")));
            }
            *expected.entry(o.good_id).or_default() += p.goods as i128;
            *expected.entry(0).or_default() += p.net as i128;
        }
        for (g, b) in self.ledger.entries(0) {
            *expected.entry(g).or_default() -= b[IN_TRANSIT as usize] as i128;
        }
        for (g, diff) in expected {
            if diff != 0 {
                return Err(invalid(format!("A3 good_id={g} 在途差额 {diff}")));
            }
        }
        Ok(())
    }
}
