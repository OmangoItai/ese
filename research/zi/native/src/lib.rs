//! One native process per auction. Only transport inputs and record proposed trades.
use std::cell::RefCell;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::OnceLock;

fn path(name: &str) -> PathBuf {
    static ROOT: OnceLock<PathBuf> = OnceLock::new();
    ROOT.get_or_init(|| PathBuf::from(std::env::var_os("ESEY_ZI_RUN").unwrap_or_default()))
        .join(name)
}

pub fn case_number() -> u32 {
    static CASE: OnceLock<u32> = OnceLock::new();
    *CASE.get_or_init(|| {
        fs::read_to_string(path("case.txt"))
            .ok()
            .and_then(|s| s.parse().ok())
            .unwrap_or(u32::MAX)
    })
}

// Header: first tick as a little-endian u32. Each tick has 12 (ID, price) pairs.
fn pair(data: &[u8], tick: u32, position: u32) -> Option<u32> {
    let first = u32::from_le_bytes(data.get(..4)?.try_into().ok()?);
    let index = u64::from(tick.checked_sub(first)?) * 24 + u64::from(position) * 2 + 4;
    let i = usize::try_from(index).ok()?;
    let id = *data.get(i)?;
    let price = *data.get(i.checked_add(1)?)?;
    if !(3..=14).contains(&id) || !(1..=200).contains(&price) {
        return None;
    }
    Some(u32::from(u16::from_be_bytes([id, price])))
}

pub fn quotation(tick: u32, position: u32) -> u32 {
    thread_local! {
        static CACHE: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };
    }
    // A missing or invalid block produces an out-of-range trader index.
    CACHE.with_borrow_mut(|data| {
        if let Some(value) = pair(data, tick, position) {
            return value;
        }
        *data = fs::read(path("quotes.bin")).unwrap_or_default();
        pair(data, tick, position).unwrap_or(u32::MAX)
    })
}

static RECORD_FAILED: AtomicBool = AtomicBool::new(false);

pub fn record_failed() -> u32 {
    u32::from(RECORD_FAILED.load(Ordering::Acquire))
}

pub fn observe(
    tick: u32,
    bid_id: u64,
    ask_id: u64,
    bid: u32,
    ask: u32,
    buyer: u32,
    seller: u32,
    price: u32,
) -> u32 {
    let write = OpenOptions::new()
        .append(true)
        .open(path("proposals.csv"))
        .and_then(|mut out| {
            writeln!(
                out,
                "{tick},{bid_id},{ask_id},{bid},{ask},{buyer},{seller},{price}"
            )
        });
    if let Err(error) = write {
        // Do not unwind across the extension boundary. Even if diagnostics
        // cannot be written, the host must reject the run at the next boundary.
        let _ = fs::write(path("error.txt"), format!("proposals.csv: {error}"));
        RECORD_FAILED.store(true, Ordering::Release);
        return 0;
    }
    1
}
