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
#[path = "../../../kernel/src/philox.rs"]
mod philox;
#[path = "../../../kernel/src/runtime/mod.rs"]
mod runtime;
#[path = "../../../kernel/src/selection.rs"]
mod selection;
#[path = "../../../kernel/src/units.rs"]
mod units;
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

mod actual;
mod control;
mod edits;
mod workspace;
mod generated;
use generated::numeric;
pub use generated::runtime as values;
mod information;
mod input;
mod matches;
mod plan;
mod policy;
mod report;
mod views;

pub use control::{run, Options};
pub use information::{Field, Published};
pub use input::json_value;
pub use policy::Context;
pub use serde_json::{self, Value as Json};

pub type Res<T> = Result<T, String>;
pub type Rule = (&'static str, Option<u32>, &'static [u32], &'static str);
pub type Macro = (&'static str, &'static str, &'static str);

/// Generated strategy functions execute on the calling worker. All arguments and
/// private plan edits stay local to this invocation, even for parallel scopes.
pub trait Program: Sync {
    /// Literal and requested scales (amount, rate), in generated slot order.
    fn constants(&self, _actual: bool) -> Vec<(values::Value, bool, bool)> {
        Vec::new()
    }
    fn entries(&self) -> &'static [&'static str];
    fn decisions(&self) -> &'static [Rule];
    fn priority(&self) -> &'static [(u32, u64)];
    fn macros(&self) -> &'static [Macro];
    /// None means a dynamic access, Some(&[]) a provably unused argument.
    fn fields(&self, _name: &str, _arg: usize) -> Option<&'static [&'static str]> {
        None
    }
    fn invoke(&self, ctx: &mut Context<'_>, name: &str, args: Vec<values::Value>) -> values::V;
}

fn error(e: impl std::fmt::Display) -> String {
    e.to_string()
}
fn decode<T: serde::de::DeserializeOwned>(value: Json) -> Res<T> {
    serde_json::from_value(value).map_err(error)
}
