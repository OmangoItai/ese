//! One esey native process owns one period. Only the household's own observations
//! cross its decision boundary. Matching sees the published book and arrival keys.
mod model;

use model::{Order, Quote};
use std::fs::{self, File};
use std::io::{BufRead, BufReader, BufWriter, Lines, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Clone, Default)]
struct Home {
    base: [i64; 3],
    carry: [i64; 2],
    draws: [(u64, i64); 2],
    observed: [[i64; 3]; 3],
    assets: [i64; 3],
    quotes: [Quote; 3],
    done: bool,
}

struct Period {
    tick: i64,
    ticks: i64,
    h100: i64,
    homes: Vec<Home>,
    input: Lines<BufReader<File>>,
    quotes: BufWriter<File>,
    reads: BufWriter<File>,
    proposals: BufWriter<File>,
}

// Subject submissions may be scheduled in any order, even on different workers.
static PERIOD: Mutex<Option<Period>> = Mutex::new(None);
static FAILED: AtomicBool = AtomicBool::new(false);

fn dir() -> Result<PathBuf> {
    Ok(std::env::var_os("ESEY_SCARF_PERIOD")
        .ok_or("missing period input")?
        .into())
}

fn fail(error: Box<dyn std::error::Error>, attempted: Option<i64>) {
    if FAILED.swap(true, Ordering::SeqCst) {
        return;
    }
    // access() has released the lock. A static BufWriter is not dropped on
    // process exit, and an early pause skips the normal end-of-period flush.
    let mut message = error.to_string();
    let mut slot = PERIOD.lock().unwrap_or_else(|e| e.into_inner());
    let mut tick = attempted;
    if let Some(p) = slot.as_mut() {
        tick.get_or_insert(p.tick);
        for (name, stream) in [
            ("quotes", &mut p.quotes),
            ("reads", &mut p.reads),
            ("proposals", &mut p.proposals),
        ] {
            if let Err(e) = stream.flush() {
                message.push_str(&format!("\nfailed to flush {name}: {e}"));
            }
        }
    }
    if let Ok(path) = dir() {
        if let Some(tick) = tick {
            let _ = fs::write(path.join("error_tick"), tick.to_string());
        }
        let _ = fs::write(path.join("error.txt"), message);
    }
}

fn read(input: &mut Lines<BufReader<File>>) -> Result<String> {
    Ok(input.next().ok_or("missing period inputs")??)
}

fn pair(line: &str) -> Result<(&str, &str)> {
    Ok(line.split_once(' ').ok_or("expected two input values")?)
}

impl Period {
    fn new() -> Result<Self> {
        let dir = dir()?;
        let mut input = BufReader::new(File::open(dir.join("inputs"))?).lines();
        let line = read(&mut input)?;
        let (ticks, h) = pair(&line)?;
        let ticks: i64 = ticks.parse()?;
        let h100: i64 = h.parse()?;
        if ticks <= 0 || !matches!(h100, 0 | 2 | 4 | 8) {
            return Err("invalid tick count or integration step".into());
        }
        let mut homes = vec![Home::default(); if h100 == 0 { 15 } else { 3 }];
        if h100 == 0 {
            for home in &mut homes {
                let line = read(&mut input)?;
                let (a, b) = pair(&line)?;
                home.carry = [a.parse()?, b.parse()?];
            }
        }
        let create = |name| File::create_new(dir.join(name)).map(BufWriter::new);
        Ok(Self {
            tick: 0,
            ticks,
            h100,
            homes,
            input,
            quotes: create("quotes")?,
            reads: create("reads")?,
            proposals: create("proposals")?,
        })
    }

    fn start(&mut self, tick: i64) -> Result<i64> {
        if tick != self.tick + 1 {
            return Err("non-consecutive tick".into());
        }
        if tick == self.ticks + 1 {
            if self.input.next().is_some() {
                return Err("unused period inputs".into());
            }
            self.quotes.flush()?;
            self.reads.flush()?;
            self.proposals.flush()?;
            return Ok(1);
        }
        self.tick = tick;
        for home in &mut self.homes {
            home.done = false;
            if self.h100 == 0 {
                for draw in &mut home.draws {
                    let line = read(&mut self.input)?;
                    let (arrival, shock) = pair(&line)?;
                    *draw = (arrival.parse()?, shock.parse()?);
                    if !(-4..=4).contains(&draw.1) {
                        return Err("shock outside [-4,4]".into());
                    }
                }
            }
        }
        Ok(0)
    }

    fn decide(&mut self, values: &[i64], out: &mut [i64]) -> Result<()> {
        // ID, active orders, A/B/C assets, then (average, demand, supply) for each good.
        if values.len() != 14 || values[1] != 0 || values[0] < 3 {
            return Err("unexpected household fields or unexpired order".into());
        }
        let i = (values[0] - 3) as usize;
        let home = self.homes.get_mut(i).ok_or("unknown household")?;
        if home.done {
            return Err("duplicate household".into());
        }
        let assets: [i64; 3] = values[2..5].try_into()?;
        let signals: [[i64; 3]; 3] =
            std::array::from_fn(|j| [values[5 + 3 * j], values[6 + 3 * j], values[7 + 3 * j]]);
        let trial = self.h100 != 0;
        let quotes = if trial {
            model::probe(i, assets, &mut home.base, signals, self.tick, self.h100)?
        } else {
            let mut prices = [(0, false); 2];
            for j in 0..2 {
                prices[j] = if self.tick == 1 {
                    let carried = home.carry[j];
                    (if carried == 0 { signals[j][0] } else { carried }, false)
                } else {
                    let old = home.quotes[j];
                    let left = old.qty.abs() - (assets[j] - home.assets[j]).abs();
                    if left < 0 {
                        return Err("filled more than submitted".into());
                    }
                    model::learn(old, signals[j][0], left)
                };
                if !(100..=2000000).contains(&prices[j].0) {
                    return Err("invalid expected price".into());
                }
            }
            model::auction(i / 5, assets, prices, home.draws.map(|d| d.1))
        };
        for (j, q) in quotes.iter().enumerate() {
            out[3 * j] = q.qty;
            out[3 * j + 1] = if trial || q.qty < 0 { q.limit } else { 100 };
            out[3 * j + 2] = if trial || q.qty > 0 { q.limit } else { 2000000 };
        }
        home.assets = assets;
        home.quotes = quotes;
        home.observed = signals;
        home.done = true;
        Ok(())
    }

    fn clear(&mut self, raw: &[i64], out: &mut [i64]) -> Result<()> {
        let trial = self.h100 != 0;
        let goods = if trial { 3 } else { 2 };
        let tick = self.tick;
        if self.homes.iter().any(|h| !h.done) || raw.is_empty() || (raw.len() - 1) % 9 != 0 {
            return Err("incomplete household calls or malformed book".into());
        }
        let mut ids = vec![[None; 3]; self.homes.len()];
        let mut orders = Vec::new();
        for row in raw[1..].chunks_exact(9) {
            let (id, buyer, seller, good, qty, low, high) =
                (row[0], row[1], row[2], row[3], row[4], row[5], row[6]);
            if (buyer == 0) == (seller == 0)
                || buyer.max(seller) < 3
                || !(2..(2 + goods as i64)).contains(&good)
                || row[7] != tick
                || row[8] != tick + 1
            {
                return Err("invalid order owner, product or expiry".into());
            }
            let i = (buyer.max(seller) - 3) as usize;
            let g = (good - 2) as usize;
            let home = self.homes.get(i).ok_or("unknown order owner")?;
            let q = home.quotes[g];
            let buy = buyer != 0;
            if ids[i][g].replace(id).is_some()
                || buy != (q.qty > 0)
                || qty != q.qty.abs()
                || low != (if buy && !trial { 100 } else { q.limit })
                || high != (if !buy && !trial { 2000000 } else { q.limit })
            {
                return Err("order differs from submitted quote".into());
            }
            if !trial {
                orders.push(Order {
                    id,
                    owner: i,
                    good: g,
                    buy,
                    qty,
                    limit: if buy { high } else { low },
                    arrival: home.draws[g].0,
                });
            }
        }
        // Only after all decisions have returned may the recorder inspect the rows together.
        for g in 0..goods {
            let [p, d, s] = self.homes[0].observed[g];
            writeln!(
                self.reads,
                "{tick},{},{},{},{}",
                g + 2,
                optional(p),
                optional(d),
                optional(s)
            )?;
        }
        for (i, home) in self.homes.iter().enumerate() {
            if home.observed != self.homes[0].observed {
                return Err("inconsistent public signals".into());
            }
            for g in 0..goods {
                let q = home.quotes[g];
                if (q.qty != 0) != ids[i][g].is_some()
                    || (trial && q.price != self.homes[0].quotes[g].price)
                {
                    return Err("missing quote or inconsistent trial price".into());
                }
                let (n, d) = q.target;
                let (net, den) = model::reduced(n - i128::from(home.assets[g]) * d, d);
                let side = if q.qty > 0 {
                    "buy"
                } else if q.qty < 0 {
                    "sell"
                } else {
                    "none"
                };
                let [a, b, c] = home.assets;
                write!(
                    self.quotes,
                    "{tick},{},{},{a},{b},{c},{},{n},{d},{net},{den},",
                    i + 3,
                    g + 2,
                    q.price
                )?;
                if trial {
                    write!(self.quotes, ",,")?;
                } else {
                    write!(self.quotes, "{},{},", home.draws[g].0, home.draws[g].1)?;
                }
                writeln!(
                    self.quotes,
                    "{},{},{side},{},{},{},{}",
                    q.qty.abs(),
                    q.limit,
                    optional(ids[i][g].unwrap_or(-1)),
                    q.reason,
                    q.price_clip as u8,
                    q.limit_clip as u8
                )?;
            }
        }
        let trades = model::match_orders(&orders);
        out[0] = trades.len() as i64;
        let mut volume = [0; 2];
        let mut amounts = [0_i128; 2];
        let mut filled = vec![[0; 2]; self.homes.len()];
        for (j, &(bid, ask, qty, price)) in trades.iter().enumerate() {
            let b = orders[bid];
            let s = orders[ask];
            let g = b.good;
            out[4 * j + 1..4 * j + 5].copy_from_slice(&[bid as i64, ask as i64, qty, price]);
            writeln!(
                self.proposals,
                "{tick},{},{},{},{},{},{qty},{price}",
                g + 2,
                s.owner + 3,
                b.owner + 3,
                s.id,
                b.id
            )?;
            filled[b.owner][g] += qty;
            filled[s.owner][g] += qty;
            volume[g] += qty;
            amounts[g] += i128::from(qty) * i128::from(price);
        }
        // Accepted quantities, prices and settlement are checked before the host carries these prices.
        if tick == self.ticks && !trial {
            let mut carry = BufWriter::new(File::create_new(dir()?.join("carry"))?);
            for (i, home) in self.homes.iter().enumerate() {
                for g in 0..2 {
                    let q = home.quotes[g];
                    let average = model::average(amounts[g], volume[g]);
                    let (price, clip) = model::learn(q, average, q.qty.abs() - filled[i][g]);
                    writeln!(carry, "{price},{}", clip as u8)?;
                }
            }
            carry.flush()?;
        }
        Ok(())
    }
}

fn optional(n: i64) -> String {
    if n < 0 {
        String::new()
    } else {
        n.to_string()
    }
}

fn access<T>(f: impl FnOnce(&mut Period) -> Result<T>) -> Result<T> {
    let mut slot = PERIOD.lock().map_err(|_| "period lock failed")?;
    if slot.is_none() {
        *slot = Some(Period::new()?);
    }
    f(slot.as_mut().ok_or("missing period")?)
}

/// The caller pauses before the first unrequested tick and on any input error.
pub fn begin_tick(tick: i64) -> i64 {
    if FAILED.load(Ordering::SeqCst) {
        return -1;
    }
    match access(|p| p.start(tick)) {
        Ok(status) => status,
        Err(e) => {
            fail(e, Some(tick));
            -1
        }
    }
}

pub fn scale() -> i64 {
    match access(|p| Ok(if p.h100 == 0 { 10000 } else { 100000000 })) {
        Ok(n) => n,
        Err(e) => {
            fail(e, None);
            0
        }
    }
}

pub fn household(row: &[i64], _: &[usize], out: &mut [i64], _: &[usize]) {
    if let Err(e) = access(|p| p.decide(row, out)) {
        fail(e, None);
        out.fill(0);
    }
}

pub fn clear_books(book: &[i64], _: &[usize], out: &mut [i64], _: &[usize]) {
    if FAILED.load(Ordering::SeqCst) {
        return;
    }
    if let Err(e) = access(|p| p.clear(book, out)) {
        fail(e, None);
        if let Some(count) = out.first_mut() {
            *count = -1;
        }
    }
}
