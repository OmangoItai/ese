//! R6.1a–d. Same measurement and post-commit assertions for both runtimes.
use crate::{
    initial::{self, CASH, M, PRODUCT, RAW, T},
    platform::{self, phase},
    runtime::{State, TickReport},
};
use serde_json::{json, Value};
use std::{
    fs::File,
    io::Write,
    path::{Path, PathBuf},
    time::Instant,
};

pub type Res<T> = Result<T, String>;
fn err(e: impl std::fmt::Display) -> String {
    format!("process_error: {e}")
}
fn sample() -> Res<platform::Sample> {
    let m = platform::sample().map_err(|e| format!("monitor_error: {e}"))?;
    // The independent watchdog may be between two polls at this instant.
    if m.available_bytes <= 524_288_000 {
        return Err(format!("memory: {}", m.available_bytes));
    }
    Ok(m)
}
fn append(file: &mut File, row: Value) -> Res<()> {
    let mut data = serde_json::to_vec(&row).map_err(err)?;
    data.push(b'\n');
    file.write_all(&data)
        .and_then(|_| file.flush())
        .map_err(err)
}

pub struct Recorder {
    path: PathBuf,
    stages: File,
    ticks: File,
    n: u32,
    first: i64,
    previous: i64,
    total: u128,
    last: u32,
    moves: u64,
    fingerprint: String,
    smoke: bool,
}

impl Recorder {
    pub fn open(path: &Path, n: u32, smoke: bool) -> Res<Self> {
        if cfg!(debug_assertions) || !cfg!(target_os = "windows") {
            return Err("R6.1 requires Windows Release".into());
        }
        let valid = if smoke {
            (14..50_000).contains(&n) && n % 6 == 2
        } else {
            matches!(n, 5_000_000 | 500_000 | 50_000)
        };
        if !valid {
            return Err("invalid R6.1 size".into());
        }
        platform::init(&path.join("phase.txt")).map_err(err)?;
        Ok(Self {
            path: path.into(),
            stages: File::create_new(path.join("stages.jsonl")).map_err(err)?,
            ticks: File::create_new(path.join("ticks.jsonl")).map_err(err)?,
            n,
            first: 0,
            previous: 0,
            total: 0,
            last: 0,
            moves: 0,
            fingerprint: String::new(),
            smoke,
        })
    }
    fn stage(&mut self, stage: &str) -> Res<()> {
        phase(stage);
        let m = sample()?;
        self.first = m.private_bytes;
        self.previous = self.first;
        let mut row = json!(m);
        row["stage"] = json!(stage);
        row["pid"] = json!(std::process::id());
        row["fingerprint"] = json!(self.fingerprint);
        row["seed"] = json!(initial::SEED);
        append(&mut self.stages, row)
    }
    pub fn generate(&mut self) -> Res<PathBuf> {
        self.stage("generate")?;
        let path = self.path.join("initial.bin");
        self.fingerprint = initial::generate(&path, self.n, true).map_err(err)?;
        self.stage("load")?;
        Ok(path)
    }
    pub fn load(&mut self, path: &Path) -> Res<crate::World> {
        let world = initial::load(path, self.n, &self.fingerprint, true).map_err(err)?;
        self.stage("initialize")?;
        Ok(world)
    }
    pub fn loaded(&mut self, fingerprint: &str) -> Res<()> {
        if fingerprint != self.fingerprint {
            return Err("loaded world fingerprint differs".into());
        }
        self.stage("initialize")
    }
    pub fn ready(&mut self, state: &State) -> Res<()> {
        if state.tick() != 1
            || state.is_allocate()
            || state.seed() != initial::SEED
            || state.precisions() != (0, 6)
            || state.report_ledger().n_entities() != self.n + 3
            || state.global_info().debts.len() != 0
            || state.global_info().transit.len() != 0
        {
            return Err("initial state mismatch".into());
        }
        self.moves = state.report_ledger().move_count();
        self.stage("ready")
    }

    pub fn stop(&self) -> Res<Option<&'static str>> {
        if self.smoke && self.last == 3 {
            return Ok(Some("smoke"));
        }
        if self.path.join("STOP").try_exists().map_err(err)? {
            return Ok(Some("manual"));
        }
        if self.last == T as u32 {
            return Ok(Some("number_overflow"));
        }
        Ok(None)
    }
    pub fn begin(&self) -> Instant {
        let clock = Instant::now();
        phase("P0");
        clock
    }

    pub fn commit(
        &mut self,
        state: &State,
        r: &TickReport,
        elapsed: u128,
        counts: Value,
    ) -> Res<()> {
        phase("audit");
        let m = sample()?;
        let tick = self.last + 1;
        if elapsed == 0 || r.tick != tick || state.tick() != tick + 1 {
            return Err("timing_missing: non-contiguous or untimed tick".into());
        }
        self.total += elapsed;
        let mut row = json!(m);
        row["delta_bytes"] = json!(m.private_bytes - self.previous);
        row["growth_bytes"] = json!(m.private_bytes - self.first);
        row["tick"] = json!(tick);
        row["elapsed_ns"] = json!(elapsed);
        row["cumulative_ns"] = json!(self.total);
        self.previous = m.private_bytes;
        row.as_object_mut()
            .unwrap()
            .extend(counts.as_object().ok_or("missing counters")?.clone());
        let result = self.audit(state, r, &mut row);
        row["full_load"] = json!(result.is_ok());
        if let Err(ref message) = result {
            row["error"] = json!(message);
        }
        for (key, source) in [
            ("goods_per_s", "goods_trades"),
            ("loans_per_s", "loan_trades"),
            ("labor_per_s", "labor_trades"),
        ] {
            if let Some(count) = row[source].as_u64() {
                row[key] = json!(count as f64 * 1e9 / elapsed as f64);
            }
        }
        phase("write");
        append(&mut self.ticks, row)?;
        self.last = tick;
        result
    }

    fn audit(&mut self, state: &State, r: &TickReport, row: &mut Value) -> Res<()> {
        // One-tick, zero-noise published flow counts only successful transactions.
        let mi = serde_json::to_value(state.market_info()).map_err(err)?;
        let goods = &mi["goods"]["3"];
        let loans = &mi["loans"];
        let labor = &mi["labor"];
        let book = state.macro_orders();
        let gi = state.global_info();
        let ledger = state.report_ledger();
        let tick = r.tick;
        let n = u64::from(self.n);
        let f = n / 6;
        let h = n - f;
        let old = u64::from(tick > 1);
        let firm_start = 3 + h as u32;
        let moves = ledger
            .move_count()
            .checked_sub(self.moves)
            .ok_or("move count regressed")?;
        self.moves = ledger.move_count();
        row["moves"] = json!(moves);
        row["proposed"] = json!(r.proposed);
        row["expired"] = json!(r.expired);
        row["skipped"] = json!(r.skipped);
        row["defaults"] = json!(r.defaults.len());
        row["delivered"] = json!(r.cleared_now.len());
        row["delivered_past"] = json!(r.cleared_past.len());
        row["goods_trades"] = goods["trades"].clone();
        row["loan_trades"] = loans["trades"].clone();
        row["labor_trades"] = labor["trades"].clone();
        row["goods_volume"] = goods["volume"].clone();
        row["lent"] = loans["volume"].clone();
        row["hired"] = labor["volume"].clone();
        row["laid_off"] = labor["layoffs"].clone();
        row["in_transit"] = json!(gi.transit.len());
        row["outstanding"] = json!(gi.debts.len());
        row["open_orders"] = json!(book.len(0) + book.len(1) + book.len(2));
        let trades = |name: &str| row[name].as_u64().unwrap_or(0);
        let accepted = trades("goods_trades") + trades("loan_trades") + trades("labor_trades");
        row["rejected"] = json!(i128::from(r.proposed as u64) - i128::from(accepted));
        let due = loans["due_amount"].as_u64().ok_or("missing due amount")?;
        let unpaid = loans["default_amount"]
            .as_u64()
            .ok_or("missing unpaid amount")?;
        row["repaid"] = json!(due.checked_sub(unpaid).ok_or("negative repayment")?);
        // Old debts are paid before decisions. New IDs follow ascending lender ID.
        let mut created = 0u64;
        let mut overdue = 0u64;
        let mut debt_ok = true;
        for &key in gi.debts.keys() {
            let debt = &gi.debts[&key];
            overdue += u64::from(debt.due_tick <= tick);
            if debt.due_tick == tick + 1 {
                let seller = 3 + created as u32;
                let buyer = if seller == 3 { self.n + 2 } else { seller - 1 };
                debt_ok &= debt.creditor_id == seller
                    && debt.debtor_id == buyer
                    && debt.outstanding == 1
                    && key == u64::from(tick - 1) * n + created;
                created += 1;
            }
        }
        row["debts_created"] = json!(created);
        row["overdue"] = json!(overdue);
        let mut started = 0i128;
        let mut finished = 0i128;
        let mut occupied = 0i128;
        let mut invalid = None;
        for id in 3..self.n + 3 {
            let firm = id >= firm_start;
            let raw = ledger.balance(crate::Cell::new(id, RAW, crate::HOLD));
            let product = ledger.balance(crate::Cell::new(id, PRODUCT, crate::HOLD));
            let cash = ledger.balance(crate::Cell::new(id, 0, crate::HOLD));
            let correct = if firm {
                let prior = i64::from(tick - 1);
                let used = i128::from(M - prior) - i128::from(raw);
                let produced = i128::from(product) - i128::from(M - T + prior);
                started += used;
                finished += produced;
                let e = &gi.enterprises[&id];
                occupied += i128::from(e.occupied);
                used == 1
                    && produced == 1
                    && !e.bankrupt
                    && e.occupied == 0
                    && e.employed == if id < firm_start + 2 { 24 } else { 20 }
            } else {
                let household = &gi.households[&id];
                raw == 0 && product == M && household.employed == 4 && household.available == 0
            };
            if !correct || cash != CASH || ledger.settled_count(id) != 2 * u64::from(tick) {
                invalid.get_or_insert(id);
            }
        }
        row["production"] = json!(started);
        row["completed"] = json!(finished);
        row["occupied"] = json!(occupied);
        if let Some(id) = invalid {
            return Err(format!("balance, employment or delivery mismatch at {id}"));
        }
        if !debt_ok || gi.tick != tick || state.is_allocate() {
            return Err("debt identity or mode mismatch".into());
        }
        if r.layoffs.len() as u64 != old * f
            || r.layoffs.iter().enumerate().any(|(i, l)| {
                l.entity_id != firm_start + i as u32
                    || l.actual != l.requested
                    || l.actual != if i < 2 { 24 } else { 20 }
            })
        {
            return Err("layoff mismatch".into());
        }
        if book.len(0) as u64 != n
            || book.group(0).enumerate().any(|(i, o)| {
                o.seller_id != 3 + i as u32
                    || o.buyer_id != 0
                    || o.good_id != PRODUCT
                    || o.qty != 1
                    || o.created_at != tick
                    || o.deleted_at != u32::MAX
            })
        {
            return Err("residual sell order mismatch".into());
        }
        for (key, expected) in [
            ("decisions", n),
            ("goods_orders", 2 * n),
            ("loan_orders", 2 * n),
            ("labor_orders", n),
            ("goods_matches", n),
            ("loan_matches", n),
            ("labor_matches", h),
            ("goods_admitted", n),
            ("loans_admitted", n),
            ("labor_admitted", h),
            ("goods_trades", n),
            ("loan_trades", n),
            ("labor_trades", h),
            ("goods_volume", n),
            ("lent", n),
            ("delivered", n),
            ("delivered_past", 0),
            ("cancellations", old * n),
            ("repaid", old * n),
            ("defaults", 0),
            ("overdue", 0),
            ("hired", 4 * h),
            ("laid_off", old * 4 * h),
            ("production", f),
            ("completed", f),
            ("occupied", 0),
            ("in_transit", 0),
            ("outstanding", n),
            ("debts_created", n),
            ("open_orders", n),
            ("expired", 0),
            ("skipped", 0),
            ("rejected", 0),
            ("proposed", 2 * n + h),
            ("moves", (3 + old) * n),
        ] {
            if row[key].as_u64() != Some(expected) {
                return Err(format!("{key}: expected {expected}, actual {}", row[key]));
            }
        }
        Ok(())
    }
    pub fn end(&self, reason: &str, error: Option<String>, verified: bool) -> Res<()> {
        let mut cause = reason;
        let mut trigger = None;
        if let Some(message) = &error {
            for tag in ["timing_missing", "monitor_error", "process_error", "memory"] {
                if let Some((_, value)) = message.split_once(&format!("{tag}: ")) {
                    cause = tag;
                    if tag == "memory" {
                        trigger = value.parse::<u64>().ok();
                    }
                    break;
                }
            }
        }
        let mut file = File::create_new(self.path.join("end.json")).map_err(err)?;
        append(
            &mut file,
            json!({"reason":cause,"error":error,"verified":verified,"last_tick":self.last,
                   "trigger_available_bytes":trigger}),
        )
    }
}
