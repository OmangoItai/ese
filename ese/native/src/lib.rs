//! Native strategy host. The simulation itself is the same Rust code as the Python extension.
#![allow(dead_code, unused_imports)]
pub const MONEY_GOOD_ID: u32 = 0;
pub const USER_GOOD_ID_START: u32 = 2;
pub const SINK_ENTITY_ID: u32 = 0;

#[path = "../../../kernel/src/catalogue.rs"]
mod catalogue;
#[path = "../../../kernel/src/clearing.rs"]
mod clearing;
#[path = "../../../kernel/src/debug_market.rs"]
mod debug_market;
#[path = "../../../kernel/src/fixed.rs"]
mod fixed;
#[path = "../../../kernel/src/ledger.rs"]
mod ledger;
#[path = "../../../kernel/src/market.rs"]
mod market;
#[path = "../../../kernel/src/ordering.rs"]
mod ordering;
#[path = "../../../kernel/src/orders.rs"]
mod orders;
#[path = "../../../kernel/src/runtime/mod.rs"]
mod runtime;
#[path = "../../../kernel/src/world.rs"]
mod world;

pub use catalogue::GoodsCatalogue;
pub use clearing::ClearingTable;
pub use ledger::{Cell, Ledger, Move, MoveError, GONE, HOLD, IN_TRANSIT, STATE_NAMES};
pub use market::Fill;
pub use orders::{Listing, Order, OrderBook, OrderStatus};
pub use runtime::Declarations;
pub use world::{decode_world, encode_world, Definition, EntityKind, World, WORLD_VERSION};
#[cfg(test)]
#[path = "../../../kernel/src/tests/mod.rs"]
mod tests;
#[cfg(test)]
pub use debug_market::*;

mod control;
mod information;
mod plan;
mod policy;
mod report;
mod views;

pub use control::{run, Options};
pub use information::{Field, Published};
pub use policy::Context;
pub use serde_json::{self, Value as Json};

pub type Res<T> = Result<T, String>;
pub type Rule = (&'static str, Option<u32>, &'static [u32], &'static str);
pub type Macro = (&'static str, &'static str, &'static str);

/// Generated strategy functions execute on the calling worker. All arguments and
/// private plan edits stay local to this invocation, even for parallel scopes.
pub trait Program: Sync {
    fn entries(&self) -> &'static [&'static str];
    fn decisions(&self) -> &'static [Rule];
    fn priority(&self) -> &'static [(u32, u64)];
    fn macros(&self) -> &'static [Macro];
    fn invoke(&self, ctx: &mut Context<'_>, name: &str, args: Vec<Json>) -> Res<Json>;
}

fn error(e: impl std::fmt::Display) -> String {
    e.to_string()
}
fn decode<T: serde::de::DeserializeOwned>(value: Json) -> Res<T> {
    serde_json::from_value(value).map_err(error)
}
