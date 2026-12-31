//! 业务记录及各类交易的分派。字段顺序也是存档顺序。
use super::{invalid, KernelResult, Map, Proposal, State, SubjectFields};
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
mod pages;
mod production;
#[cfg(test)]
mod tests;
mod validation;
mod wire;

#[derive(Clone, Copy, Serialize, Deserialize)]
pub(crate) struct Debt {
    pub(crate) creditor: u32,
    pub(crate) debtor: u32,
    pub(crate) due: u32,
    pub(crate) outstanding: i64,
    pub(crate) wage: bool,
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Task {
    pub(crate) enterprise: u32,
    pub(crate) recipe: u32,
    pub(crate) batches: i64,
    pub(crate) workers: i64,
    pub(crate) due: u32,
}

// The public task view stays unchanged. Only the checkpoint needs the terms
// in force when the inputs were consumed, before any later P0 intervention.
#[derive(Clone, Serialize, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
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
    #[serde(skip)]
    position: u64,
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
    pub(crate) enterprise: u32,
    pub(crate) household: u32,
    pub(crate) last: u32,
    pub(crate) earned: i64,
    #[serde(skip)]
    pub(crate) count: i64,
}

#[derive(Clone, Default)]
struct Workforce {
    links: Map<u32, Map<u32, Pay>>,
    employers: Map<u32, Set<u32>>,
    employed: Basket,
    occupied: Basket,
    changed: Set<(u32, u32)>,
}

#[derive(Clone, Default)]
struct DebtIndex {
    owners: Map<u32, Set<u64>>,
    due: Map<u32, Set<u64>>,
    overdue: Set<u64>,
    changed: Set<u64>,
}

#[derive(Clone, Default)]
struct WorkInProgress {
    tasks: Map<u64, ActiveTask>,
    by_firm: Map<u32, Set<u64>>,
    completion: Map<u32, Vec<u64>>,
    recipes: Map<u32, Arc<StartedRecipe>>,
    next_id: u64,
    next_position: Map<u32, u64>,
    completed: Vec<(u32, u64)>,
    started: Vec<u64>,
}

#[derive(Default, Clone)]
struct Updates {
    transit: Set<u64>,
    bankrupt: Set<u32>,
    review: Set<u32>,
}

#[derive(Clone, Deserialize)]
#[serde(try_from = "wire::Records")]
pub(super) struct Business {
    pub(in crate::runtime) definition: Arc<Definition>,
    debts: Map<u64, Debt>,
    next_debt: u64,
    pub(super) bankrupt: Set<u32>,
    closed: Set<u32>,
    labor: Workforce,
    index: DebtIndex,
    changes: Updates,
    income: Map<u32, i128>,
    work: WorkInProgress,
    pub(super) inputs: Map<u32, i128>,
    pub(super) outputs: Map<u32, i128>,
}

#[derive(Default)]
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
            labor: Workforce::default(),
            index: DebtIndex::default(),
            changes: Updates::default(),
            income: Map::new(),
            work: WorkInProgress::default(),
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
    #[cfg(test)]
    pub(super) fn own(&self, e: u32) -> BusinessView<'_> {
        self.selected(e, SubjectFields::new(None))
    }
    pub(super) fn selected<'a>(&'a self, e: u32, fields: SubjectFields) -> BusinessView<'a> {
        let mut result = BusinessView::default();
        if fields.production_goods || fields.wage_per_tick {
            result.enterprise = self.definition.enterprises.get(&e);
        }
        if fields.income && self.household(e) {
            result.income = Some(self.income.get(&e).copied().unwrap_or(0));
        }
        if fields.debts {
            result.debts = self
                .index
                .owners
                .get(&e)
                .into_iter()
                .flatten()
                .map(|&id| (id, &self.debts[&id]))
                .collect();
        }
        if fields.production {
            result.production = self
                .work
                .by_firm
                .get(&e)
                .into_iter()
                .flatten()
                .map(|id| &self.work.tasks[id].task)
                .collect();
        }
        if fields.payroll || fields.employment {
            let mut record = |p: &'a Pay| {
                if fields.payroll {
                    result.payroll.push(p);
                }
                if fields.employment && p.count > 0 {
                    result.employment.push((p.enterprise, p.household, p.count));
                }
            };
            if let Some(rows) = self.labor.links.get(&e) {
                rows.values().for_each(record);
            } else if let Some(firms) = self.labor.employers.get(&e) {
                for firm in firms {
                    record(&self.labor.links[firm][&e]);
                }
            }
        }
        result
    }
    fn review(&mut self, e: u32) {
        if self.bankrupt.contains(&e) && !self.closed.contains(&e) {
            self.changes.review.insert(e);
        }
    }
    pub(in crate::runtime) fn touch_pending(&mut self, id: u64, seller: u32, buyer: u32) {
        self.changes.transit.insert(id);
        self.review(seller);
        self.review(buyer);
    }
}

fn unlink<K: Copy + Ord>(map: &mut Map<u32, Set<K>>, e: u32, key: K) {
    if let Some(entries) = map.get_mut(&e) {
        entries.remove(&key);
        if entries.is_empty() {
            map.remove(&e);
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
        let b = &self.business;
        b.bankrupt
            .iter()
            .map(|&e| {
                let total = b
                    .index
                    .owners
                    .get(&e)
                    .into_iter()
                    .flatten()
                    .map(|id| &b.debts[id])
                    .filter(|d| d.debtor == e)
                    .map(|d| i128::from(d.outstanding))
                    .sum();
                (e, total)
            })
            .collect()
    }
}
