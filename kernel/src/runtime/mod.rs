//! 串行内核。调用者持有已提交状态，每轮在副本上执行。
use crate::{ClearingTable, Ledger, OrderBook};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap as Map;
mod allocation;
mod business;
mod checks;
mod decision;
mod delivery;
mod execution;
mod policy;
mod random;
mod snapshot;
mod summary;
mod tick;
use business::Business;
pub(crate) use business::{BusinessConfig, BusinessView};
pub use policy::Declarations;
pub(crate) use policy::{Decision, EnterpriseView, OrderView, Policy, Proposal};
pub(crate) use snapshot::InitialState;
pub(crate) use summary::{Accepted, LogMove, TickReport};

type KernelResult<T> = Result<T, String>;
fn invalid(e: impl ToString) -> String {
    e.to_string()
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Pending {
    goods: i64,
    net: i64,
    tax: i64,
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct State {
    version: u32,
    tick: u32,
    bank: u32,
    government: u32,
    ledger: Ledger,
    book: OrderBook,
    clearing: ClearingTable,
    business: Business,
    pending: Map<u64, Pending>,
    tax: (i64, i64),
    gov: Map<String, i64>,
    seed: u64,
    seq: u64,
    mi: Map<u32, i64>,
    strategy_version: String,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    custom: bool,
    labels: Map<u32, Vec<u32>>,
    initial: Map<u32, i128>,
    #[serde(skip)]
    moves: Vec<LogMove>,
}

impl State {
    pub(crate) fn tick(&self) -> u32 {
        self.tick
    }
    pub(crate) fn balances(&self, e: u32) -> Vec<(u32, [i64; 3])> {
        self.ledger.entries(e)
    }
    pub(crate) fn settled_count(&self, e: u32) -> u64 {
        self.ledger.settled_count(e)
    }
    pub(crate) fn due_at(&self, t: u32) -> Vec<u64> {
        self.clearing.due_at(t)
    }
}
