//! ESE 商品目录、世界文件、账本、订单、撮合及 Python 绑定。
//! runtime 模块负责策略调度、成交与交付、核账及存档。

// 注意：non_local_definitions 来自 pyo3 0.20 的 #[pymethods] 宏展开，与本文件代码无关；
// 升级 pyo3 才根治，本轮不为此改绑定的主版本。
#![allow(non_local_definitions)]

use pyo3::prelude::*;
// ---------- 商品与主体保留 ID（ese/docs/design/kernel/kernel.md §0.2） ----------
// 货币 good_id = 0；劳动力为 1，用户商品 id 从 2 起；sink 是实体，entity_id = 0（维度不同，不冲突）。
pub const MONEY_GOOD_ID: u32 = 0;
pub const USER_GOOD_ID_START: u32 = 2;
pub const SINK_ENTITY_ID: u32 = 0;

mod bindings;
mod catalogue;
mod clearing;
mod debug_market;
mod fixed;
mod ledger;
mod loader;
mod market;
mod ordering;
mod orders;
mod philox;
mod runtime;
mod selection;
mod units;
mod world;

pub use catalogue::GoodsCatalogue;
pub use clearing::ClearingTable;
pub use debug_market::{
    candidate_ids, good_sequence, market_phase, market_phase_into, match_good, match_good_into,
    order_sequence, MatchOutcome, PriceHook,
};
pub use ledger::{Cell, Ledger, Move, MoveError, GONE, HOLD, IN_TRANSIT, STATE_NAMES};
pub use market::Fill;
pub use orders::{Listing, Order, OrderBook, OrderStatus};
pub use runtime::Declarations;
pub use world::{
    decode_world, encode_world, encoded_size, Definition, EntityKind, World, WORLD_VERSION,
};

pub use bindings::{GoodView, LedgerView, OrderBookView, WorldBuilder};

#[pymodule]
fn ese_kernel(_py: Python, m: &PyModule) -> PyResult<()> {
    bindings::register(m)?;
    loader::register(m)
}

#[cfg(test)]
mod tests;
