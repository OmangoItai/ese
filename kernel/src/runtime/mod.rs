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
mod schedule;
mod snapshot;
mod summary;
mod tick;
use business::Business;
pub(crate) use business::BusinessView;
pub use policy::Declarations;
pub(crate) use policy::{
    Decision, DecisionResult, DecisionScope, EnterpriseView, OrderView, Policy, Proposal,
    Submission, TickQueues,
};
pub(crate) use schedule::plan::{Edit, Instruction, Plan, Queue};
use schedule::{plan::Authority, Requests, Schedule};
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
    ledger: Ledger,
    book: OrderBook,
    clearing: ClearingTable,
    // 排程和下次调用轮次随整轮副本提交，存档由 13f 接入。
    #[serde(skip)]
    schedule: Schedule,
    // 挂载和恢复时按本世界的主体标签生成。轮初副本共享只读名单。
    #[serde(skip)]
    scopes: std::sync::Arc<[DecisionScope]>,
    // 按挂载后的作用域位置索引，不能用函数编号或当轮最小成员代替。
    #[serde(skip)]
    next_decision: std::sync::Arc<[u32]>,
    #[serde(skip)]
    next_allocation: u32,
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
    initial_hold: Vec<(u32, u32, i64)>,
    initial: Map<u32, i128>,
    #[serde(skip)]
    moves: Vec<LogMove>,
}

impl State {
    // 货款的两个操作数都带定点精度，写回货币账格前除去一重缩放。
    pub(super) fn gross(&self, qty: i64, price: i64) -> KernelResult<i64> {
        let unit = 10_i128
            .checked_pow(self.business.definition.precision)
            .ok_or_else(|| invalid("精度溢出"))?;
        let product = i128::from(qty) * i128::from(price);
        i64::try_from(crate::fixed::round_even(product, unit)).map_err(|_| invalid("成交金额溢出"))
    }
    pub(crate) fn tick(&self) -> u32 {
        self.tick
    }
    pub(crate) fn public_rules(&self) -> (&Map<u32, i64>, &Map<String, i64>, (i64, i64)) {
        (&self.mi, &self.gov, self.tax)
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
