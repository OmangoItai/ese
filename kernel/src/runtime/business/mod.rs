//! 业务记录及各类交易的分派。字段顺序也是存档顺序。
use super::{invalid, KernelResult, Map, Proposal, State};
use crate::world::{Basket, Definition, Enterprise};
use crate::{Cell, Listing, HOLD};
use serde::{Deserialize, Serialize};
use std::collections::BTreeSet as Set;
use std::sync::Arc;

mod finance;
mod global;
pub(super) use global::Basis;
pub(crate) use global::Global;
mod labor;
mod liquidation;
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

// The public task view stays unchanged. Only the checkpoint needs the terms
// in force when the inputs were consumed, before any later P0 intervention.
#[derive(Clone, Serialize, Deserialize)]
struct StartedRecipe {
    outputs: Basket,
    workers: i64,
    duration: u32,
}

#[derive(Clone, Serialize, Deserialize)]
struct ActiveTask {
    #[serde(flatten)]
    task: Task,
    #[serde(default)]
    started: Option<Arc<StartedRecipe>>,
}

impl ActiveTask {
    fn terms(&self) -> KernelResult<&StartedRecipe> {
        self.started
            .as_deref()
            .ok_or_else(|| invalid("缺少开工配方"))
    }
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
    pub(in crate::runtime) definition: Arc<Definition>,
    debts: Map<u64, Debt>,
    next_debt: u64,
    pub(super) bankrupt: Set<u32>,
    #[serde(default)]
    closed: Set<u32>,
    employment: Map<u32, Basket>,
    payroll: Vec<Pay>,
    income: Map<u32, i128>,
    tasks: Vec<ActiveTask>,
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
    pub(super) fn new(definition: impl Into<Arc<Definition>>) -> Self {
        Self {
            definition: definition.into(),
            debts: Map::new(),
            next_debt: 0,
            bankrupt: Set::new(),
            closed: Set::new(),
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
        if self.bankrupt.contains(&e) {
            return Err(invalid("破产企业不能新增挂单"));
        }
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
            production: self
                .tasks
                .iter()
                .map(|job| &job.task)
                .filter(|t| t.enterprise == e)
                .collect(),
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
}

// Standalone reports read the committed values, never the noisy public view.
// The Python driver obtains these same fields from its snapshot.
#[allow(dead_code)]
impl State {
    pub(crate) fn seed(&self) -> u64 {
        self.seed
    }

    pub(crate) fn report_ledger(&self) -> &crate::Ledger {
        &self.ledger
    }

    pub(crate) fn bankrupt_outstanding(&self) -> Map<u32, i128> {
        let mut totals: Map<_, _> = self.business.bankrupt.iter().map(|&e| (e, 0)).collect();
        for debt in self.business.debts.values() {
            if let Some(amount) = totals.get_mut(&debt.debtor) {
                *amount += i128::from(debt.outstanding);
            }
        }
        totals
    }
}
