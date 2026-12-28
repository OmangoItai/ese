//! §4.8 偿债后裁决，新旧破产账户在同一批中按银行指令持续清算。
use super::{invalid, unlink, KernelResult, Map, Proposal, Set, State};
use crate::runtime::{
    policy::{CaseDebt, CaseOrder},
    EnterpriseView, Liquidation,
};
use crate::{Cell, Move, HOLD};

impl State {
    // 分别扫描各类记录一次。银行获得本次偿债后的实值，不读取上一轮的 gi。
    pub(super) fn bankruptcy_cases(&self) -> KernelResult<Map<u32, EnterpriseView<'_>>> {
        let b = &self.business;
        let mut cases = Map::new();
        for &e in b.definition.enterprises.keys() {
            if !b.closed.contains(&e) {
                cases.insert(
                    e,
                    EnterpriseView {
                        bankrupt: b.bankrupt.contains(&e),
                        cash: self.hold(e, 0),
                        inventory: self.ledger.holdings(e).into_iter().collect(),
                        employed: b.employed(e)?,
                        ..Default::default()
                    },
                );
            }
        }
        for (&id, d) in &b.debts {
            let debt = CaseDebt {
                creditor_id: d.creditor,
                debtor_id: d.debtor,
                outstanding: d.outstanding,
                due_tick: d.due,
                wage: d.wage,
            };
            if let Some(case) = cases.get_mut(&d.creditor) {
                case.claims.insert(id, debt);
            }
            if let Some(case) = cases.get_mut(&d.debtor) {
                case.debts.insert(id, debt);
            }
        }
        for (&id, p) in &self.pending {
            let o = self.book.get(id).ok_or("在途记录缺少成交单")?;
            let order = CaseOrder {
                seller_id: o.seller_id,
                buyer_id: o.buyer_id,
                good_id: o.good_id,
                qty: p.goods,
                due_tick: o.deleted_at,
                net: p.net,
            };
            for e in [o.seller_id, o.buyer_id] {
                if let Some(case) = cases.get_mut(&e) {
                    case.pending_orders.insert(id, order);
                }
            }
        }
        for job in b.work.tasks.values() {
            let t = &job.task;
            cases
                .get_mut(&t.enterprise)
                .ok_or("在制企业无效")?
                .production
                .push(t);
        }
        for p in b.labor.links.values().flat_map(|m| m.values()) {
            let case = cases.get_mut(&p.enterprise).ok_or("计薪企业无效")?;
            // 查询未到发薪日的应计额时不改动实际计薪游标。
            let mut segment = p.clone();
            segment.accrue(b.definition.enterprises[&p.enterprise].1, self.tick)?;
            case.accrued_wages = case
                .accrued_wages
                .checked_add(segment.earned)
                .ok_or("应计工资溢出")?;
        }
        Ok(cases)
    }

    fn recipient(&self, e: u32, to: u32) -> KernelResult<()> {
        if !(1..self.ledger.n_entities()).contains(&to)
            || e == to
            || self.business.bankrupt.contains(&to)
        {
            return Err(invalid("清算接收方或买家无效"));
        }
        Ok(())
    }

    fn reduce_debt(&mut self, e: u32, id: u64, amount: i64) -> KernelResult<u32> {
        let debt = self
            .business
            .debts
            .get_mut(&id)
            .ok_or("清算债务不存在或已结清")?;
        if debt.debtor != e || !(1..=debt.outstanding).contains(&amount) {
            return Err(invalid("抵债或核销的债务人或金额无效"));
        }
        let creditor = debt.creditor;
        debt.outstanding -= amount;
        self.business.change_debt(id);
        Ok(creditor)
    }

    fn move_asset(&mut self, e: u32, recipient: u32, good_id: u32, qty: i64) -> KernelResult<()> {
        self.transfer(Move {
            kind: "liquidation",
            from: Cell::new(e, good_id, HOLD),
            to: Cell::new(recipient, good_id, HOLD),
            good_id,
            qty,
        })
    }

    pub(super) fn liquidate(&mut self, actions: Vec<Liquidation>) -> KernelResult<()> {
        use Liquidation::*;
        // 拍卖至 P3.3 才搬账，已承诺的数量在本批后续处置中不可复用。
        let mut reserved = Map::<(u32, u32), i64>::new();
        for action in actions {
            let e = match action {
                SettleInKind { e, .. }
                | Auction { e, .. }
                | WriteOff { e, .. }
                | TransferAsset { e, .. }
                | AssignClaim { e, .. } => e,
            };
            if !self.business.bankrupt.contains(&e) || self.business.closed.contains(&e) {
                return Err(invalid("处置对象必须是尚未结束清算的破产企业"));
            }
            self.business.review(e);
            match action {
                Auction { good_id, qty, .. }
                | SettleInKind { good_id, qty, .. }
                | TransferAsset { good_id, qty, .. } => {
                    let cash = good_id == 0 && matches!(action, TransferAsset { .. });
                    if !cash && (good_id < 2 || !self.book.catalogue().is_registered(good_id)) {
                        return Err(invalid("清算资产类别无效"));
                    }
                    let prior = reserved.get(&(e, good_id)).copied().unwrap_or(0);
                    if qty <= 0
                        || i128::from(qty) + i128::from(prior) > i128::from(self.hold(e, good_id))
                    {
                        return Err(invalid(
                            "清算数量无效、可用库存或现金不足，或重复承诺拍卖库存",
                        ));
                    }
                }
                _ => (),
            }
            match action {
                SettleInKind {
                    debt_id,
                    good_id,
                    qty,
                    amount,
                    ..
                } => {
                    let creditor = self.reduce_debt(e, debt_id, amount)?;
                    self.move_asset(e, creditor, good_id, qty)?;
                }
                WriteOff {
                    debt_id, amount, ..
                } => {
                    self.reduce_debt(e, debt_id, amount)?;
                }
                TransferAsset {
                    recipient_id,
                    good_id,
                    qty,
                    ..
                } => {
                    self.recipient(e, recipient_id)?;
                    self.move_asset(e, recipient_id, good_id, qty)?;
                }
                AssignClaim {
                    recipient_id,
                    debt_id,
                    ..
                } => {
                    self.recipient(e, recipient_id)?;
                    let d = self
                        .business
                        .debts
                        .get_mut(&debt_id)
                        .ok_or("转让债权不存在或已结清")?;
                    if d.creditor != e
                        || d.debtor == recipient_id
                        || recipient_id == self.business.definition.bank_id
                    {
                        return Err(invalid("债权权属或受让方资格无效"));
                    }
                    self.business.assign_claim(debt_id, recipient_id);
                }
                Auction {
                    buyer_id,
                    good_id,
                    qty,
                    price,
                    ..
                } => {
                    self.recipient(e, buyer_id)?;
                    if price < 0 {
                        return Err(invalid("清算拍卖单价不能为负"));
                    }
                    self.gross(qty, price)?;
                    let duration = self.book.catalogue().delivery_duration(good_id)?;
                    self.tick
                        .checked_add(duration)
                        .ok_or("清算拍卖交付时间溢出")?;
                    *reserved.entry((e, good_id)).or_default() += qty;
                    let mut proposal = Proposal::custom(e, buyer_id, good_id, qty, price);
                    proposal.liquidation = true;
                    self.schedule.queues_mut(self.tick).goods.push(proposal);
                }
            }
        }
        Ok(())
    }

    fn disposed(&self, e: u32) -> bool {
        let b = &self.business;
        self.hold(e, 0) == 0
            && self.ledger.holdings(e).is_empty()
            && !b.work.by_firm.contains_key(&e)
            && !b.index.owners.contains_key(&e)
            && !self.book.has_filled_of(e)
            // 旧档在发薪当轮解除雇佣后可能只剩零额游标，不构成待付工资。
            && b.labor.links.get(&e).is_none_or(|rows| {
                rows.values().all(|p| p.count == 0 && p.earned == 0)
            })
    }

    pub(super) fn disposed_enterprises(&self) -> KernelResult<Set<u32>> {
        Ok(self
            .business
            .bankrupt
            .iter()
            .copied()
            .filter(|&e| self.disposed(e))
            .collect())
    }

    pub(in crate::runtime) fn close_liquidations(&mut self) -> KernelResult<()> {
        for e in std::mem::take(&mut self.business.changes.review) {
            if self.disposed(e) {
                let labor = &mut self.business.labor;
                if let Some(rows) = labor.links.remove(&e) {
                    for h in rows.into_keys() {
                        unlink(&mut labor.employers, h, e);
                    }
                }
                self.business.closed.insert(e);
            }
        }
        Ok(())
    }
}
