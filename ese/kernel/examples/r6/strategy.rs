//! R6.1。每个决策主体一个作用域。按 P3.1 实际登记的订单号撮合和撤单。
use crate::market::Groups;
use crate::runtime::{
    Decision, DecisionScope, DueDebt, Edit, EnterpriseView, Instruction, Liquidation, Plan, Policy,
    Proposal, Queue, State, Submission,
};
use crate::{Declarations, Fill, Listing, Order, OrderStatus};
use std::collections::BTreeMap;
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::sync::{Arc, OnceLock};

const FIRST: u32 = 3; // 0 汇点，1 银行，2 政府。
const PRODUCT: u32 = 3;

#[derive(Clone, Copy, Default, serde::Serialize)]
pub struct Counts {
    pub decisions: u64,
    pub cancellations: u64,
    pub goods_orders: u64,
    pub loan_orders: u64,
    pub labor_orders: u64,
    pub goods_matches: u64,
    pub loan_matches: u64,
    pub labor_matches: u64,
    pub goods_admitted: u64,
    pub loans_admitted: u64,
    pub labor_admitted: u64,
}

pub struct Strategy {
    n: u32,
    h: u32,
    tick: u32,
    decisions: AtomicU64,
    cancel_requests: AtomicU64,
    // 一轮仅一次 market。三类准入各自 FIFO，商品和用工可以并行。
    market_counts: OnceLock<Counts>,
    admitted: [AtomicU64; 3],
}

impl Strategy {
    pub fn new(n: u32) -> Self {
        Self {
            n,
            h: n - n / 6,
            tick: 1,
            decisions: AtomicU64::new(0),
            cancel_requests: AtomicU64::new(0),
            market_counts: OnceLock::new(),
            admitted: Default::default(),
        }
    }

    pub fn begin(&mut self, tick: u32) {
        *self = Self {
            tick,
            ..Self::new(self.n)
        };
    }

    pub fn counts(&self) -> Counts {
        let m = self.market_counts.get().expect("本轮未执行 market");
        Counts {
            decisions: self.decisions.load(Relaxed),
            goods_admitted: self.admitted[0].load(Relaxed),
            loans_admitted: self.admitted[1].load(Relaxed),
            labor_admitted: self.admitted[2].load(Relaxed),
            ..*m
        }
    }

    fn employer(&self, household: u32) -> u32 {
        let i = household - FIRST;
        FIRST + self.h + if i < 12 { i / 6 } else { 2 + (i - 12) / 5 }
    }

    fn buyer(&self, good: u32, seller: u32) -> u32 {
        let i = seller - FIRST;
        match good {
            PRODUCT => FIRST + (i + 1) % self.n,
            0 => FIRST + (i + self.n - 1) % self.n,
            1 => self.employer(seller),
            _ => unreachable!(),
        }
    }

    fn workers(&self, firm: u32) -> i64 {
        if firm < FIRST + self.h + 2 {
            24
        } else {
            20
        }
    }

    // 每张挂单独立登记。商品卖单只能在下一轮由所属主体按原 ID 撤销。
    fn listing(&self, e: u32, good: u32, sell: bool, next_tick: u32) -> Listing {
        Listing {
            good_id: good,
            seller_id: if sell { e } else { 0 },
            buyer_id: if sell { 0 } else { e },
            qty: match (good, sell) {
                (PRODUCT, true) => 2,
                (1, true) => 4,
                (1, false) => self.workers(e),
                _ => 1,
            },
            price_min: 0,
            price_max: 0,
            duration: (good == 0).then_some(1),
            deleted_at: if good == PRODUCT && sell {
                u32::MAX
            } else {
                next_tick
            },
        }
    }

    // 按作用域最小 ID 合并后，同一主体在商品和借贷各有先卖后买两张单，
    // 用工只有一张。先核对位置与身份，再用主体 ID 直接定位对手。每组 O(N)。
    fn match_group(
        &self,
        orders: &crate::orders::OpenOrders,
        good: u32,
    ) -> Result<Vec<Fill>, String> {
        let group = crate::market::category(good);
        let stride = if good == 1 { 1 } else { 2 };
        if orders.len(group) != self.n as usize * stride {
            return Err(format!(
                "标的 {good} 的有效挂单数不符，实有 {}",
                orders.len(group)
            ));
        }
        let next = self.tick.checked_add(1).ok_or("挂单到期轮次溢出")?;
        let mut ids = Vec::with_capacity(orders.len(group));
        for (index, order) in orders.group(group).enumerate() {
            let e = FIRST + (index / stride) as u32;
            let sell = if good == 1 {
                e < FIRST + self.h
            } else {
                index % 2 == 0
            };
            let l = self.listing(e, good, sell, next);
            if order.status != OrderStatus::Open
                || order.created_at != self.tick
                || order.deleted_at != l.deleted_at
                || order.good_id != good
                || order.seller_id != l.seller_id
                || order.buyer_id != l.buyer_id
                || order.price_min != 0
                || order.price_max != 0
                || order.duration != l.duration.unwrap_or(0)
                || order.qty != l.qty
            {
                return Err(format!("主体 {e} 标的 {good} 的实际挂单不符：{order:?}"));
            }
            ids.push(order.order_id);
        }
        let sellers = if good == 1 { self.h } else { self.n };
        let mut fills = Vec::with_capacity(sellers as usize);
        for i in 0..sellers {
            let seller_id = FIRST + i;
            let buyer_id = self.buyer(good, seller_id);
            fills.push(Fill {
                seller_id,
                buyer_id,
                ask_order: ids[i as usize * stride],
                bid_order: ids[(buyer_id - FIRST) as usize * stride + (stride - 1)],
                good_id: good,
                qty: if good == 1 { 4 } else { 1 },
                price: 0,
                duration: (good == 0).then_some(1),
            });
        }
        Ok(fills)
    }
}

impl Policy for Strategy {
    type Error = String;

    fn phase(&self, name: &'static str) {
        crate::phase(name);
    }

    fn is_allocate(&self) -> Result<bool, String> {
        Ok(false)
    }

    fn same_decision(
        &self,
        previous: &Self,
        slot: Option<usize>,
        old: Option<usize>,
    ) -> Result<bool, String> {
        Ok(self.n == previous.n && slot == old)
    }

    fn decision_scopes(
        &self,
        count: u32,
        _: &BTreeMap<u32, Vec<u32>>,
    ) -> Result<Vec<DecisionScope>, String> {
        if self.n < 14 || self.n % 6 != 2 || count.checked_sub(FIRST) != Some(self.n) {
            return Err("R6.1 主体数或世界登记不符".into());
        }
        Ok((FIRST..count)
            .map(|e| DecisionScope {
                slot: 0,
                members: vec![e],
            })
            .collect())
    }

    fn decide(
        &self,
        _: usize,
        subjects: Vec<Decision<'_>>,
        mut plan: Plan,
    ) -> Result<Submission, String> {
        let [s] = subjects.as_slice() else {
            return Err("决策作用域必须恰含一个主体".into());
        };
        let e = s.entity;
        let firm = e >= FIRST + self.h;
        if !(FIRST..FIRST + self.n).contains(&e)
            || firm != s.business.enterprise.is_some()
            || !s.business.debts.is_empty()
            || !s.business.production.is_empty()
        {
            return Err(format!("主体 {e} 的身份、偿债或完工状态不符"));
        }
        let next = self.tick.checked_add(1).ok_or("挂单到期轮次溢出")?;
        let mut add = |kind, item| {
            plan.record(Edit {
                tick: self.tick,
                kind,
                position: None,
                value: Some(item),
            })
        };
        match (self.tick, s.orders.as_slice()) {
            (1, []) => {}
            (t, [view]) if t > 1 => {
                let o = view.order;
                if o.status != OrderStatus::Open
                    || o.created_at != t - 1
                    || o.deleted_at != u32::MAX
                    || o.good_id != PRODUCT
                    || o.seller_id != e
                    || o.buyer_id != 0
                    || o.qty != 1
                {
                    return Err(format!("主体 {e} 的待撤卖单不符：{o:?}"));
                }
                add(
                    Queue::Cancels,
                    Instruction::Cancel {
                        entity_id: e,
                        order_id: o.order_id,
                    },
                )?;
                self.cancel_requests.fetch_add(1, Relaxed);
            }
            _ => return Err(format!("主体 {e} 的上轮余单数不符")),
        }
        for (kind, good, sell) in [
            (Queue::GoodsOrders, PRODUCT, true),
            (Queue::GoodsOrders, PRODUCT, false),
            (Queue::LoanOrders, 0, true),
            (Queue::LoanOrders, 0, false),
            (Queue::LaborOrders, 1, !firm),
        ] {
            add(kind, Instruction::Order(self.listing(e, good, sell, next)))?;
        }
        if firm {
            if self.tick > 1 {
                add(
                    Queue::Layoffs,
                    Instruction::Layoff {
                        entity_id: e,
                        count: self.workers(e),
                    },
                )?;
            }
            add(
                Queue::Production,
                Instruction::Production {
                    entity_id: e,
                    recipe: 0,
                    batches: 1,
                },
            )?;
        }
        let (edits, clear_orders) = plan.finish();
        self.decisions.fetch_add(1, Relaxed);
        Ok(Submission {
            edits,
            interval: 1,
            clear_orders,
        })
    }

    fn regulate(&self, tick: u32, bank: u32, government: u32) -> Result<Declarations, String> {
        if (tick, bank, government) != (self.tick, 1, 2) {
            return Err("当前轮次、银行或政府登记不符".into());
        }
        Ok(Declarations {
            tax_ratio: (0, 1),
            bank_id: bank,
            government_id: government,
            gov_next: vec![],
        })
    }

    fn market(&self, state: &Arc<State>) -> Result<Groups<Fill>, String> {
        let orders = state.macro_orders();
        let goods = self.match_group(&orders, PRODUCT)?;
        let loans = self.match_group(&orders, 0)?;
        let labor = self.match_group(&orders, 1)?;
        // P2 逐户确认了未到期的唯一旧单，P3.2 逐单确认只有本轮新单。
        self.market_counts
            .set(Counts {
                cancellations: self.cancel_requests.load(Relaxed),
                goods_orders: orders.len(0) as u64,
                loan_orders: orders.len(1) as u64,
                labor_orders: orders.len(2) as u64,
                goods_matches: goods.len() as u64,
                loan_matches: loans.len() as u64,
                labor_matches: labor.len() as u64,
                ..Default::default()
            })
            .map_err(|_| "本轮重复 market")?;
        Ok([goods, loans, labor])
    }

    fn admit(&self, proposal: &Proposal) -> Result<bool, String> {
        let group = crate::market::category(proposal.good_id);
        let index = self.admitted[group].fetch_add(1, Relaxed);
        let good = [PRODUCT, 0, 1][group];
        let max = if good == 1 { self.h } else { self.n };
        if index >= u64::from(max)
            || proposal.good_id != good
            || proposal.source.is_none()
            || proposal.seller_id != FIRST + index as u32
            || proposal.seller_id == proposal.buyer_id
            || proposal.buyer_id != self.buyer(good, proposal.seller_id)
            || proposal.qty != if good == 1 { 4 } else { 1 }
            || proposal.price != 0
            || proposal.duration != (good == 0).then_some(1)
        {
            return Err(format!("标的 {good} 第 {} 笔送审数据不符", index + 1));
        }
        Ok(true)
    }

    fn allocate(&self, _: Plan) -> Result<Submission, String> {
        Err("R6.1 仅允许 market 模式".into())
    }
    fn has_order_due(&self) -> bool {
        false
    }
    fn has_order_debts(&self) -> bool {
        false
    }
    fn has_declare_bankruptcy(&self) -> bool {
        false
    }
    fn order_due(&self, _: &[&Order]) -> Result<Vec<u64>, String> {
        Err("应使用默认交付顺序".into())
    }
    fn order_debts(&self, _: &[DueDebt]) -> Result<Option<Vec<(u64, i64)>>, String> {
        Err("应使用默认偿债顺序".into())
    }
    fn declare_bankruptcy(
        &self,
        _: BTreeMap<u32, EnterpriseView<'_>>,
    ) -> Result<(Vec<u32>, Vec<Liquidation>), String> {
        Err("不应调用破产策略".into())
    }
}
