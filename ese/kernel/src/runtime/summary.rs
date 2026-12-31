use super::{invalid, KernelResult, Proposal, State};
use crate::{Cell, Move};

// 生产的投入或产出只有一端是账格，另一端在 JSONL 中记 null。
#[derive(Clone)]
#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct LogMove {
    pub(crate) template: &'static str,
    pub(crate) good_id: u32,
    pub(crate) from: Option<Cell>,
    pub(crate) to: Option<Cell>,
    pub(crate) qty: i64,
}

#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct Receipt {
    pub order_id: u64,
    pub due_at: u32,
    pub tax: i64,
    pub price: i64,
    pub qty: i64,
}
#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) enum Accepted {
    Special(Proposal),
    Goods(Receipt),
}

#[derive(serde::Serialize)]
#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct Layoff {
    pub entity_id: u32,
    pub requested: i64,
    pub actual: i64,
}

#[derive(serde::Serialize)]
#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct LoanDefault {
    pub tick: u32,
    pub debt_id: u64,
    pub creditor_id: u32,
    pub debtor_id: u32,
    pub default_amount: i64,
}

#[cfg_attr(test, derive(Debug, PartialEq))]
pub(crate) struct TickReport {
    pub defaults: Vec<LoanDefault>,
    pub layoffs: Vec<Layoff>,
    pub tick: u32,
    pub expired: usize,
    pub cleared_past: Vec<u64>,
    pub skipped: usize,
    pub proposed: usize,
    pub accepted: Vec<Accepted>,
    pub cleared_now: Vec<u64>,
    pub(crate) moves: Vec<LogMove>,
}

impl State {
    pub(super) fn transfer(&mut self, m: Move) -> KernelResult<()> {
        self.ledger.apply(m).map_err(invalid)?;
        if m.qty > 0 {
            self.moves.push(LogMove {
                template: m.kind,
                good_id: m.good_id,
                from: Some(m.from),
                to: Some(m.to),
                qty: m.qty,
            });
        }
        Ok(())
    }
}
