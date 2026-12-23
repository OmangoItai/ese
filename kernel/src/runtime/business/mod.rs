//! 业务记录及各类交易的分派。字段顺序也是存档顺序。
use super::{invalid, KernelResult, Map, Proposal, State};
use crate::{Cell, GoodsCatalogue, Listing, HOLD};
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet as Set;

mod finance;
mod labor;
mod production;
mod validation;

type Basket = Map<u32, i64>;
// 世界显式给出每批投入、产出、耗时。内核不推算可开工批量。
type Recipe = (Basket, Basket, u32);
// 已约定的 (出借人,借款人,本金,应付额)，不推断报价、利率或期限。
type Terms = (u32, u32, i64, i64);

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Debt {
    creditor: u32,
    debtor: u32,
    due: u32,
    outstanding: i64,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Task {
    enterprise: u32,
    recipe: u32,
    batches: i64,
    workers: i64,
    due: u32,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Pay {
    enterprise: u32,
    household: u32,
    due: u32,
    earned: i64,
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub(super) struct Business {
    enterprises: Set<u32>,
    workers: Basket,
    pub(super) wage: Option<i64>,
    period: Option<u32>,
    terms: Vec<Terms>,
    recipes: Map<u32, Recipe>,
    debts: Map<u64, Debt>,
    next_debt: u64,
    pub(super) bankrupt: Set<u32>,
    employment: Map<u32, Basket>,
    payroll: Vec<Pay>,
    tasks: Vec<Task>,
    pub(super) inputs: Map<u32, i128>,
    pub(super) outputs: Map<u32, i128>,
}

pub(crate) type BusinessConfig = (
    Vec<u32>,
    Basket,
    Option<i64>,
    Option<u32>,
    Vec<Terms>,
    Map<u32, Recipe>,
);

pub(crate) struct BusinessView<'a> {
    pub debts: Map<u64, &'a Debt>,
    pub employment: Vec<(u32, u32, i64)>,
    pub production: Vec<&'a Task>,
    pub payroll: Vec<&'a Pay>,
}

fn amount(a: i64, b: i64) -> KernelResult<i64> {
    a.checked_mul(b).ok_or_else(|| invalid("数量溢出"))
}

impl Business {
    pub(super) fn new(
        definition: BusinessConfig,
        n: u32,
        bank: u32,
        gov: u32,
        cat: &GoodsCatalogue,
    ) -> KernelResult<Self> {
        let (enterprises, workers, wage, period, terms, recipes) = definition;
        let enterprises: Set<_> = enterprises.into_iter().collect();
        let valid = |e: u32| (1..n).contains(&e) && e != bank;
        if enterprises
            .iter()
            .chain(workers.keys())
            .any(|&e| !valid(e) || e == gov)
            || workers
                .iter()
                .any(|(h, &q)| q < 0 || enterprises.contains(h))
            || wage.is_some_and(|w| w < 0)
            || period == Some(0)
            || wage.is_some() != period.is_some()
        {
            return Err(invalid("企业、家庭或工资参数无效"));
        }
        for (a, b, q, v) in &terms {
            if !valid(*a) || !valid(*b) || *q <= 0 || *v <= 0 {
                return Err(invalid("借贷约定无效"));
            }
        }
        for (ins, outs, d) in recipes.values() {
            if *d == 0
                || ins
                    .iter()
                    .chain(outs)
                    .any(|(&g, &q)| !cat.is_registered(g) || q <= 0)
            {
                return Err(invalid("配方无效"));
            }
        }
        Ok(Self {
            enterprises,
            workers,
            wage,
            period,
            terms,
            recipes,
            ..Self::default()
        })
    }
    pub(super) fn validate_listing(&self, bank: u32, l: &Listing) -> KernelResult<()> {
        let e = l.seller_id.max(l.buyer_id);
        if l.good_id == 0 && e == bank {
            return Err(invalid("银行不能参与借贷"));
        }
        if l.good_id == 1
            && (self.wage.is_none()
                || if l.seller_id != 0 {
                    !self.workers.contains_key(&e)
                } else {
                    !self.enterprises.contains(&e)
                })
        {
            return Err(invalid("雇佣主体或固定工资无效"));
        }
        Ok(())
    }
    pub(super) fn own(&self, e: u32) -> BusinessView<'_> {
        BusinessView {
            debts: self
                .debts
                .iter()
                .filter(|(_, v)| v.creditor == e || v.debtor == e)
                .map(|(&id, d)| (id, d))
                .collect(),
            employment: self
                .employment
                .iter()
                .flat_map(|(&c, m)| {
                    m.iter()
                        .filter_map(move |(&h, &q)| (e == c || e == h).then_some((c, h, q)))
                })
                .collect(),
            production: self.tasks.iter().filter(|t| t.enterprise == e).collect(),
            payroll: self
                .payroll
                .iter()
                .filter(|p| p.enterprise == e || p.household == e)
                .collect(),
        }
    }
}

impl State {
    pub(super) fn hold(&self, e: u32, g: u32) -> i64 {
        self.ledger.balance(Cell::new(e, g, HOLD))
    }

    pub(super) fn special(&mut self, f: &Proposal) -> KernelResult<bool> {
        match f.good_id {
            0 => {
                let due = f
                    .source
                    .and_then(|src| self.book.get(src.bid_order))
                    .ok_or_else(|| invalid("现金成交缺少买单"))?
                    .deleted_at;
                self.lend(f.seller_id, f.buyer_id, f.qty, due)
            }
            1 => self.hire(f.seller_id, f.buyer_id, f.qty),
            _ => unreachable!("一般商品由交付模块处理"),
        }
    }
}
