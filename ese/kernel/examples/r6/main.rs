//! Standalone R6.1 native host. Compile the same modules as ese/ese/native.
#![allow(dead_code, unused_imports)]
pub const MONEY_GOOD_ID: u32 = 0;
pub const USER_GOOD_ID_START: u32 = 2;
pub const SINK_ENTITY_ID: u32 = 0;

#[path = "../../src/catalogue.rs"]
mod catalogue;
#[path = "../../src/clearing.rs"]
mod clearing;
#[path = "../../src/debug_market.rs"]
mod debug_market;
#[path = "../../src/fixed.rs"]
mod fixed;
#[path = "../../src/ledger.rs"]
mod ledger;
#[path = "../../src/market.rs"]
mod market;
#[path = "../../src/ordering.rs"]
mod ordering;
#[path = "../../src/orders.rs"]
mod orders;
#[path = "../../src/philox.rs"]
mod philox;
#[path = "../../src/runtime/mod.rs"]
mod runtime;
#[path = "../../src/selection.rs"]
mod selection;
#[path = "../../src/units.rs"]
mod units;
#[path = "../../src/world.rs"]
mod world;

pub use catalogue::GoodsCatalogue;
pub use clearing::ClearingTable;
pub use ledger::{Cell, Ledger, Move, MoveError, GONE, HOLD, IN_TRANSIT, STATE_NAMES};
pub use market::Fill;
pub use orders::{Listing, Order, OrderBook, OrderStatus};
pub use runtime::Declarations;
pub use world::{decode_world, encode_world, Definition, EntityKind, World, WORLD_VERSION};
#[cfg(test)]
#[path = "../../src/tests/mod.rs"]
mod tests;
#[cfg(test)]
pub use debug_market::*;

#[path = "world.rs"]
mod initial;
mod platform;
mod record;
mod strategy;
use platform::phase;
use record::{Recorder, Res};
use runtime::State;
use std::path::PathBuf;
use strategy::Strategy;

fn run(log: &mut Recorder, n: u32) -> Res<&'static str> {
    let path = log.generate()?;
    let world = log.load(&path)?;
    let mut policy = Strategy::new(n);
    let mut state =
        State::new_with_information(&world, initial::SEED, "R6.1".into(), &policy, (1, "0", "0"))?;
    drop(world);
    state.set_output(false, false);
    log.ready(&state)?;
    loop {
        if let Some(reason) = log.stop()? {
            phase("verify");
            state.verify()?;
            return Ok(reason);
        }
        policy.begin(state.tick());
        let clock = log.begin();
        let (next, report) = state.advance(&policy)?;
        let elapsed = clock.elapsed().as_nanos();
        state = next;
        log.commit(
            &state,
            &report,
            elapsed,
            serde_json::to_value(policy.counts()).map_err(|e| e.to_string())?,
        )?;
    }
}

fn main() -> Res<()> {
    let mut args = std::env::args_os().skip(1);
    let mut value = |key: &str| {
        if args.next().as_deref() != Some(std::ffi::OsStr::new(key)) {
            return Err(format!("expected {key}"));
        }
        args.next().ok_or_else(|| format!("missing {key} value"))
    };
    let path = PathBuf::from(value("--output")?);
    let n = value("--subjects")?
        .to_string_lossy()
        .parse()
        .map_err(|_| "invalid N")?;
    if args.next().as_deref() != Some(std::ffi::OsStr::new("--confirm-large")) {
        return Err("expected explicit --confirm-large".into());
    }
    let smoke = match args.next() {
        None => false,
        Some(s)
            if s == "--smoke" && args.next().is_some_and(|x| x == "3") && args.next().is_none() =>
        {
            true
        }
        _ => return Err("invalid options".into()),
    };
    let mut log = Recorder::open(&path, n, smoke)?;
    match run(&mut log, n) {
        Ok(reason) => log.end(reason, None, true),
        Err(message) => {
            let reason = if message.starts_with("timing_missing") {
                "timing_missing"
            } else if message.contains("ID 溢出") || message.contains("轮次溢出") {
                "number_overflow"
            } else {
                "assertion"
            };
            log.end(reason, Some(message.clone()), false)?;
            Err(message)
        }
    }
}
