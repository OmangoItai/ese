//! 业务记录及各类交易的分派。字段顺序也是存档顺序。
use super::{invalid, KernelResult, Map, Proposal, State};
use crate::world::{Basket, Definition, Enterprise};
use crate::{Cell, Listing, HOLD};
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet as Set;

mod finance;
mod labor;
mod production;
mod validation;

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Debt {
    creditor: u32,
    debtor: u32,
    due: u32,
    outstanding: i64,
    wage: bool,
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
    last: u32,
    earned: i64,
}

#[derive(Clone, Serialize, Deserialize)]
pub(super) struct Business {
    pub(in crate::runtime) definition: Definition,
    debts: Map<u64, Debt>,
    next_debt: u64,
    pub(super) bankrupt: Set<u32>,
    employment: Map<u32, Basket>,
    payroll: Vec<Pay>,
    income: Map<u32, i128>,
    tasks: Vec<Task>,
    pub(super) inputs: Map<u32, i128>,
    pub(super) outputs: Map<u32, i128>,
}

pub(crate) struct BusinessView<'a> {
    pub enterprise: Option<&'a Enterprise>,
    pub debts: Map<u64, &'a Debt>,
    pub income: Option<i128>,
    pub employment: Vec<(u32, u32, i64)>,
    pub production: Vec<&'a Task>,
    pub payroll: Vec<&'a Pay>,
}

fn amount(a: i64, b: i64) -> KernelResult<i64> {
    i64::try_from(i128::from(a) * i128::from(b)).map_err(|_| invalid("数量溢出"))
}

impl Business {
    pub(super) fn new(definition: Definition) -> Self {
        Self {
            definition,
            debts: Map::new(),
            next_debt: 0,
            bankrupt: Set::new(),
            employment: Map::new(),
            payroll: Vec::new(),
            income: Map::new(),
            tasks: Vec::new(),
            inputs: Map::new(),
            outputs: Map::new(),
        }
    }
    pub(super) fn household(&self, e: u32) -> bool {
        self.definition.households.contains_key(&e)
    }
    pub(super) fn validate_listing(&self, bank: u32, l: &Listing) -> KernelResult<()> {
        let e = l.seller_id.max(l.buyer_id);
        if l.good_id == 0 && e == bank {
            return Err(invalid("银行不能参与借贷"));
        }
        if l.good_id == 1
            && (if l.seller_id != 0 {
                !self.household(e)
            } else {
                !self.definition.enterprises.contains_key(&e)
            })
        {
            return Err(invalid("雇佣主体或固定工资无效"));
        }
        Ok(())
    }
    pub(super) fn own(&self, e: u32) -> BusinessView<'_> {
        BusinessView {
            enterprise: self.definition.enterprises.get(&e),
            income: self
                .household(e)
                .then(|| self.income.get(&e).copied().unwrap_or(0)),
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
            0 => self.lend(f),
            1 => self.hire(f.seller_id, f.buyer_id, f.qty),
            _ => unreachable!("一般商品由交付模块处理"),
        }
    }
}
