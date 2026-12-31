//! Native equivalents of the driver's committed reports and append-only journals.
use crate::{
    error,
    policy::Native,
    runtime::{State, TickReport},
    values::Value,
    views, Cell, Context, Json, Options, Program, Res, HOLD, STATE_NAMES,
};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::File,
    io::{BufRead, BufReader, Seek, SeekFrom, Write},
};

type Balances = BTreeMap<(u32, u8, u32), i64>;

fn balances(state: &State) -> Balances {
    let mut cells = Balances::new();
    for (entity, good, amounts) in state.report_ledger().slots() {
        for (index, &qty) in amounts.iter().enumerate() {
            if qty != 0 {
                cells.insert((entity, index as u8, good), qty);
            }
        }
    }
    cells
}

#[derive(Serialize, Deserialize)]
struct AssetRow {
    tick: u32,
    seq: usize,
    kind: Json,
    good_id: u32,
    src: Option<(u32, String)>,
    dst: Option<(u32, String)>,
    qty: i64,
}

struct Journal {
    file: File,
    offset: u64,
    initial: Balances,
}

impl Journal {
    fn append(&mut self, program: &dyn Program, state: &State, report: &TickReport) -> Res<()> {
        // Prepare all user labels before appending anything from this tick.
        let policy = Native::new(program, state.is_allocate());
        let endpoint = |c: Cell| (c.entity_id, STATE_NAMES[c.state as usize].to_owned());
        let mut bytes = Vec::new();
        for (seq, m) in report.moves.iter().enumerate() {
            let kind = program.invoke(
                &mut Context::new(&policy, "kind"),
                "kind",
                vec![Value::str(m.template)],
            )?;
            let kind = crate::json_value(&kind)?;
            let row = AssetRow {
                tick: report.tick,
                seq,
                kind,
                good_id: m.good_id,
                src: m.from.map(endpoint),
                dst: m.to.map(endpoint),
                qty: m.qty,
            };
            serde_json::to_writer(&mut bytes, &row).map_err(error)?;
            bytes.push(b'\n');
        }
        self.file.write_all(&bytes).map_err(error)
    }

    fn replay(&mut self) -> Res<Balances> {
        let mut cells = self.initial.clone();
        self.file
            .seek(SeekFrom::Start(self.offset))
            .map_err(error)?;
        let mut previous = None;
        for line in BufReader::new(&self.file).lines() {
            let row: AssetRow = serde_json::from_str(&line.map_err(error)?).map_err(error)?;
            let pos = (row.tick, row.seq);
            if previous.is_some_and(|p| p >= pos)
                || row.qty <= 0
                || (row.src.is_none() && row.dst.is_none())
            {
                return Err("流水顺序、数量或账格无效".into());
            }
            previous = Some(pos);
            for (endpoint, delta) in [(row.src, -row.qty), (row.dst, row.qty)] {
                let Some((entity, name)) = endpoint else {
                    continue;
                };
                let index = STATE_NAMES
                    .iter()
                    .position(|&s| s == name)
                    .ok_or("未知账格状态")?;
                let key = (entity, index as u8, row.good_id);
                let next = cells
                    .get(&key)
                    .copied()
                    .unwrap_or(0)
                    .checked_add(delta)
                    .filter(|&v| v >= 0)
                    .ok_or("流水与初值不符")?;
                if next == 0 {
                    cells.remove(&key);
                } else {
                    cells.insert(key, next);
                }
            }
        }
        Ok(cells)
    }
}

pub(crate) struct Reports {
    log: Option<File>,
    default_log: Option<File>,
    moves: Option<Journal>,
    reports: Vec<Json>,
    seed: u64,
    hashes: Vec<String>,
    detailed: bool,
    ticks: u32,
    fingerprint: Option<Sha256>,
}

impl Reports {
    pub fn new(program: &dyn Program, options: &Options, state: &State) -> Res<Self> {
        if options.moves.is_some() && !program.entries().contains(&"kind") {
            return Err("启用资产流水需要 kind(template)".into());
        }
        // Open first so two paths to the same newly created file also compare equal.
        let mut paths = Vec::new();
        let mut open = |path, replay| {
            options.check_path(path)?;
            let file = File::options()
                .create(true)
                .append(true)
                .read(replay)
                .open(path)
                .map_err(error)?;
            for other in &paths {
                if same_file::is_same_file(other, path).map_err(error)? {
                    return Err("资产流水、违约事件与逐轮报告必须使用不同文件".to_string());
                }
            }
            paths.push(path);
            Ok(file)
        };
        let log = options.log.as_deref().map(|p| open(p, false)).transpose()?;
        let default_log = options
            .default_log
            .as_deref()
            .map(|p| open(p, false))
            .transpose()?;
        let moves = if let Some(path) = &options.moves {
            let mut file = open(path, true)?;
            let offset = file.seek(SeekFrom::End(0)).map_err(error)?;
            Some(Journal {
                file,
                offset,
                initial: balances(state),
            })
        } else {
            None
        };
        if let Some(path) = &options.save {
            options.check_save(path)?;
        }
        let mut result = Self {
            log,
            default_log,
            moves,
            seed: state.seed(),
            reports: Vec::new(),
            hashes: Vec::new(),
            fingerprint: options.hash_enabled().then(Sha256::new),
            ticks: 0,
            detailed: options.detailed(),
        };
        result.hash(state)?;
        Ok(result)
    }

    fn hash(&mut self, state: &State) -> Res<()> {
        let Some(fingerprint) = self.fingerprint.as_mut() else {
            return Ok(());
        };
        // Same serialization as State::snapshot, without retaining every snapshot.
        let mut hash = Sha256::new();
        serde_json::to_writer(&mut hash, state).map_err(error)?;
        let digest = hash.finalize();
        fingerprint.update(digest);
        self.hashes.push(format!("{digest:x}"));
        Ok(())
    }

    pub fn record(&mut self, program: &dyn Program, state: &State, tick: TickReport) -> Res<()> {
        self.hash(state)?;
        if let Some(journal) = &mut self.moves {
            journal.append(program, state, &tick)?;
        }
        if let Some(file) = &mut self.default_log {
            for event in &tick.defaults {
                serde_json::to_writer(&mut *file, event).map_err(error)?;
                writeln!(file).map_err(error)?;
            }
        }
        self.ticks += 1;
        if !self.detailed {
            return Ok(());
        }
        let report = views::report(tick);
        if let Some(file) = &mut self.log {
            writeln!(file, "{report}").map_err(error)?;
        } else {
            self.reports.push(report);
        }
        Ok(())
    }

    pub fn finish(mut self, state: &State, status: &str, allocate_mode: bool) -> Res<Json> {
        for file in [&self.log, &self.default_log].into_iter().flatten() {
            file.sync_all().map_err(error)?;
        }
        let replay = if let Some(journal) = &mut self.moves {
            journal.file.sync_all().map_err(error)?;
            let end = balances(state);
            let first = journal.replay()? == end;
            let second = journal.replay()? == end;
            Some(first && second)
        } else {
            None
        };
        let defaults: Vec<_> = self
            .reports
            .iter()
            .flat_map(|r| r["defaults"].as_array().unwrap())
            .collect();
        let ledger = state.report_ledger();
        let mut bankrupt = json!({});
        for (e, outstanding) in state.bankrupt_outstanding() {
            let inventory: BTreeMap<_, _> = ledger.holdings(e).into_iter().collect();
            bankrupt[e.to_string()] = json!({
                "cash":ledger.balance(Cell::new(e, 0, HOLD)), "inventory":inventory, "outstanding":outstanding
            });
        }
        let mut result = json!({
            "status":status, "tick":state.tick(),
            "mode":if allocate_mode {"allocate"} else {"market"},
            "seed":self.seed, "ticks":self.ticks, "defaults":defaults, "replay_match":replay,
            "fingerprint":self.fingerprint.map(|h| format!("{:x}", h.finalize()))
        });
        result["reports"] = Json::Array(self.reports);
        result["bankrupt"] = bankrupt;
        result["state_hash"] = Json::Array(self.hashes.into_iter().map(Json::String).collect());
        Ok(result)
    }
}
