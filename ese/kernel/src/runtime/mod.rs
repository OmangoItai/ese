//! 每轮消耗当前状态并按直接依赖调度，仅成功时交回下一轮状态。
use crate::{ClearingTable, Ledger, OrderBook};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap as Map;
mod allocation;
#[cfg(test)]
pub(crate) mod allocations;
mod business;
mod checks;
mod decision;
mod delivery;
mod execution;
mod information;
mod noise;
mod policy;
mod random;
#[cfg(test)]
mod regression;
mod schedule;
mod snapshot;
mod summary;
#[cfg(test)]
mod tests;
mod tick;
use business::Business;
pub(crate) use business::{BusinessView, Debt, Global, Pay, Task};
pub(crate) use information::Market;
pub use policy::Declarations;
pub(crate) use policy::{
    Decision, DecisionScope, DueDebt, EnterpriseView, Liquidation, OrderView, Policy, Proposal,
    SubjectFields, Submission, TickQueues,
};
pub(crate) use schedule::plan::{Edit, Instruction, Plan, Queue};
use schedule::{plan::Authority, Requests, Schedule};
pub(crate) use summary::{Accepted, LogMove, TickReport};

type KernelResult<T> = Result<T, String>;

// 测试在真实任务的入口和出口同步，不向用户策略暴露调度钩子。
#[inline]
fn stage<T>(_policy: &impl Policy, _name: &'static str, run: impl FnOnce() -> T) -> T {
    #[cfg(test)]
    _policy.checkpoint(_name, true);
    let result = run();
    #[cfg(test)]
    _policy.checkpoint(_name, false);
    result
}

fn invalid(e: impl ToString) -> String {
    e.to_string()
}
#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct Pending {
    pub(crate) goods: i64,
    pub(crate) net: i64,
    pub(crate) tax: i64,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
enum Mode {
    Market,
    Allocate,
}

impl Mode {
    fn from_policy<P: Policy>(policy: &P) -> Result<Self, P::Error> {
        Ok(if policy.is_allocate()? {
            Self::Allocate
        } else {
            Self::Market
        })
    }

    // 存档只接受字符串，拒绝 serde 枚举也可接受的单键对象。
    fn read_name<'de, D: serde::Deserializer<'de>>(data: D) -> Result<Self, D::Error> {
        use serde::de::IntoDeserializer;
        let name = String::deserialize(data)?;
        Self::deserialize(name.into_deserializer())
    }
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct State {
    version: u32,
    tick: u32,
    ledger: Ledger,
    book: OrderBook,
    clearing: ClearingTable,
    // 只存已提交的未来排程。轮内增量和当轮市场拟成交不属于 State。
    schedule: Schedule,
    // 按完整成员名单关联调用轮次，恢复时重新绑定策略槽位。
    scopes: std::sync::Arc<[DecisionScope]>,
    next_decision: std::sync::Arc<[u32]>,
    #[serde(skip)]
    decision_due: Map<u32, Vec<usize>>,
    #[serde(skip)]
    window: information::Window,
    #[serde(skip)]
    output: Option<(bool, bool)>,
    next_allocation: Option<u32>,
    business: Business,
    pending: Map<u64, Pending>,
    tax: (i64, i64),
    gov: Map<String, i64>,
    seed: u64,
    seq: u64,
    mi: Map<u32, i64>,
    mi_period: u32,
    mi_noise: u32,
    gi_noise: u32,
    gi: std::sync::Arc<Global>,
    basis: std::sync::Arc<business::Basis>,
    market: std::sync::Arc<information::Market>,
    history: information::History,
    #[serde(skip)]
    working: information::Working,
    strategy_version: String,
    #[serde(deserialize_with = "Mode::read_name")]
    mode: Mode,
    // 下一轮 P0 的 (allocate_mode, clear)。未发出请求时沿用原有存档字节。
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) pending_switch: Option<(bool, bool)>,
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
    pub(crate) fn set_output(&mut self, reports: bool, moves: bool) {
        self.output = Some((reports, moves));
    }
    pub(super) fn detailed(&self) -> bool {
        self.output.is_none_or(|x| x.0)
    }
    #[allow(dead_code)] // 仅原生宿主使用
    pub(crate) fn shared_market(&self) -> std::sync::Arc<Market> {
        self.market.clone()
    }
    pub(crate) fn tick(&self) -> u32 {
        self.tick
    }
    pub(crate) fn precisions(&self) -> (u32, u32) {
        let def = &self.business.definition;
        (def.precision, def.rate_precision)
    }
    pub(crate) fn is_allocate(&self) -> bool {
        self.mode == Mode::Allocate
    }
    pub(crate) fn pending_switch(&self) -> Option<(bool, bool)> {
        self.pending_switch
    }
    pub(crate) fn set_pending_switch(&mut self, signal: Option<(bool, bool)>) {
        self.pending_switch = signal;
    }
    pub(crate) fn catalogue(&self) -> std::sync::Arc<crate::GoodsCatalogue> {
        self.book.catalogue().clone()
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
