// ESE v2 L0 会计内核 —— 实现 CONTRACT.md / contract.yaml (contract_version 3) 的 M1 契约。
//
// v3 核心口径：核心抽象由「三槽 + 写死撮合器」改为「主体标签 + 两种可写策略 + 订单偏序」。
// 内核只做两件事：
//   1. 把两种策略投影成「本 tick 全部订单的偏序」(market_key, subject_key) —— 字典序两层 sort
//   2. 按偏序执行成交（一手交钱一手交货），用 SFC 四式记账落账
// 无内置撮合器枚举、无内置分配制度枚举、无「先到先得」。
//
// 策略是用户代码（Python 子集）。M1 阶段尚无 L1 IR 编译器（M2 交付），策略键函数
// 通过契约 8 的 custom_batch 同进程批量回调求值：内核生成候选订单后，把订单 ctx 列
// 交给 Python 侧策略函数算出 market_key / subject_key，内核再排序成交。M2 起编译进
// IR 的键函数替代回调。
//
// 执行语义（快照，contract.yaml.execution_semantics）：
//   每 tick 四阶段：read_snapshot -> compute_decisions(生成候选订单) -> order(偏序排序)
//   -> commit(逐订单成交)。决策/报价/候选全部只读 tick-1 末快照；tick 内无因果、无顺序。
//
// PRNG（counter-based，无共享状态）：noise = f(seed, tick, row, col)，
//   与遍历顺序无关；日志/指标/偏序排序不消耗 PRNG，只有带噪声的策略决策消耗。
//
// state_hash：增量维护——每格 (account, entity) 的 cell hash 异或和，
//   每事件只更新 4 格，不每 tick 全量遍历（ARCHITECTURE 写法约束 ⑥）。
//   XOR 可交换 -> state_hash 与事件应用顺序无关，A10 顺序无关的直接保证。
//
// 限定写法：Vec + 整数索引 + i64 定点 + counter-based PRNG，无高级 Rust 特性。
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};
use std::cmp::Ordering;
use std::fs;
use std::time::Instant;

// ---------- 全局公理（contract.yaml: units / accounts / entity_kinds / event_types） ----------
const MONEY_UNIT: i64 = 1_000_000;
const FIXED_ONE: i64 = 1_000_000;
const NACC: usize = 7;
const SIGN: [i64; NACC] = [1, 1, 1, 1, -1, -1, -1];
const CASH: u8 = 0;
const GOODS: u8 = 1;
const DEPOSIT: u8 = 2;
const LOAN_ASSET: u8 = 3;
const LOAN_LIAB: u8 = 4;
const DEPOSIT_LIAB: u8 = 5;
const EQUITY: u8 = 6;
const K_HH: u8 = 0;
const K_FIRM: u8 = 1;
const K_BANK: u8 = 2;
const K_GOVT: u8 = 3;
const K_SINK: u8 = 4;
const E_EXCHANGE: u32 = 0;
const E_LEND: u32 = 1;
const E_RESERVE: u32 = 2;
const E_INTEREST: u32 = 3;
const E_SETTLE: u32 = 4;
const E_DEFAULT: u32 = 5;
const E_BANKRUPTCY: u32 = 6;
const LOG_COLS: usize = 9;
const WORLD_COLS: usize = 11; // v3 新增 labels 列
const RUN_MARK: i64 = 1;
// 估值：家庭对 1 单位商品的效用锚点（定点）。利润率 profit_rate = VALUATION - price。
const VALUATION: i64 = 1_210_000;

fn sign(acc: u8) -> i64 { SIGN[acc as usize] }
fn clamp_i64(x: i128) -> i64 { x.max(i64::MIN as i128).min(i64::MAX as i128) as i64 }

// ---------- counter-based PRNG（contract.yaml.prng: splitmix64, 无共享 state） ----------
fn splitmix64(mut z: u64) -> u64 {
    z = z.wrapping_add(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

// 决策噪声按 (seed, tick, row, col) 独立派生：与遍历顺序、事件顺序无关（A10 / A5）
fn noise_fixed(seed: u64, tick: u32, row: u32, col: u32) -> i64 {
    let z = seed ^ ((tick as u64) << 32) ^ ((row as u64) << 16) ^ (col as u64);
    ((splitmix64(z) >> 32) as i64) % FIXED_ONE
}

// 单格 hash：state_hash = 全部格 hash 的异或和（XOR 可交换 -> 与顺序无关，可增量维护）
fn cell_hash_of(acc: u8, e: u32, v: i64) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    h ^= acc as u64; h = h.wrapping_mul(0x100000001b3);
    h ^= e as u64; h = h.wrapping_mul(0x100000001b3);
    h ^= v as u64; h = h.wrapping_mul(0x100000001b3);
    h
}

// 遍历序（A10 用）：mode 0/1/2 都是 0..n 的置换，只改内部迭代顺序，不改结果
fn traverse(i: usize, n: usize, mode: u8) -> usize {
    match mode {
        1 => n - 1 - i,
        2 => (i + n / 2) % n,
        _ => i,
    }
}

// ---------- 列式文件读写（ESEWRLD1 / ESELOG1，无对象 / 无 JSON） ----------
fn read_le_u32(b: &[u8], p: usize) -> u32 { u32::from_le_bytes([b[p],b[p+1],b[p+2],b[p+3]]) }
fn read_le_u64(b: &[u8], p: usize) -> u64 {
    let mut a = [0u8; 8]; a.copy_from_slice(&b[p..p+8]); u64::from_le_bytes(a)
}
fn read_le_i64(b: &[u8], p: usize) -> i64 {
    let mut a = [0u8; 8]; a.copy_from_slice(&b[p..p+8]); i64::from_le_bytes(a)
}
fn col_size(dtype: u8) -> usize { match dtype { 0 => 1, 1 => 4, _ => 8 } }

struct ColumnFile { cols: Vec<Vec<i64>>, dtypes: Vec<u8> }
fn read_column_file(path: &str, magic: &[u8; 8], ncols: usize) -> Result<ColumnFile, String> {
    let b = fs::read(path).map_err(|e| e.to_string())?;
    if b.len() < 12 || &b[0..8] != magic { return Err(format!("bad magic in {}", path)); }
    let n = read_le_u32(&b, 8) as usize;
    if n != ncols { return Err(format!("column_count {} != {}", n, ncols)); }
    let mut p = 12usize;
    let mut cols = Vec::with_capacity(n);
    let mut dtypes = Vec::with_capacity(n);
    for _ in 0..n {
        let _id = b[p]; let dtype = b[p+1]; let count = read_le_u64(&b, p+2) as usize;
        p += 10;
        let sz = col_size(dtype) * count;
        if p + sz > b.len() { return Err("truncated column".into()); }
        let mut v = Vec::with_capacity(count);
        for i in 0..count {
            let q = p + i * col_size(dtype);
            v.push(match dtype {
                0 => b[q] as i64,
                1 => read_le_u32(&b, q) as i64,
                _ => read_le_i64(&b, q),
            });
        }
        p += sz;
        cols.push(v); dtypes.push(dtype);
    }
    Ok(ColumnFile { cols, dtypes })
}

fn write_column_file(path: &str, magic: &[u8; 8], dtypes: &[u8], cols: &[Vec<i64>]) -> Result<(), String> {
    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(magic);
    out.extend_from_slice(&(cols.len() as u32).to_le_bytes());
    for (i, col) in cols.iter().enumerate() {
        out.push(i as u8); out.push(dtypes[i]); out.extend_from_slice(&(col.len() as u64).to_le_bytes());
        for &x in col {
            match dtypes[i] {
                0 => out.push(x as u8),
                1 => out.extend_from_slice(&(x as u32).to_le_bytes()),
                _ => out.extend_from_slice(&x.to_le_bytes()),
            }
        }
    }
    fs::write(path, out).map_err(|e| e.to_string())
}

// ---------- World（contract.yaml.world，v3 含 labels 列） ----------
struct World {
    #[allow(dead_code)] n: usize,
    #[allow(dead_code)] kind: Vec<u8>,
    #[allow(dead_code)] weight: Vec<u32>,
    labels: Vec<u32>,          // v3：主体标签位图（策略作用对象）
    balance: Vec<Vec<i64>>,    // [account][entity]
    goods_initial: i64,
    fin_net: i64,              // sum(A-L) 的增量维护（不含 GOODS）
    goods_total: i64,          // sum(GOODS) 的增量维护
    households: Vec<u32>,
    firms: Vec<u32>,
    banks: Vec<u32>,
    cell_hash: Vec<u64>,       // [entity * NACC + account]，增量 state_hash 用
    state_hash: u64,           // 全部 cell_hash 的异或和
}
impl World {
    fn load(path: &str) -> Result<World, String> {
        let f = read_column_file(path, b"ESEWRLD1", WORLD_COLS)?;
        let n = f.cols[0].len();
        if f.cols.iter().any(|c| c.len() != n) { return Err("world column length mismatch".into()); }
        let kind: Vec<u8> = f.cols[0].iter().map(|&x| x as u8).collect();
        let weight: Vec<u32> = f.cols[1].iter().map(|&x| x as u32).collect();
        let labels: Vec<u32> = f.cols[10].iter().map(|&x| x as u32).collect();
        let mut balance: Vec<Vec<i64>> = Vec::new();
        for a in 0..NACC { balance.push(f.cols[2 + a].clone()); }
        let goods_initial: i64 = balance[GOODS as usize].iter().sum();
        let mut fin_net = 0i64;
        for e in 0..n {
            for a in 0..NACC { fin_net += balance[a][e] * sign(a as u8); }
        }
        fin_net -= goods_initial; // A-L 不含 GOODS
        let mut households = Vec::new(); let mut firms = Vec::new(); let mut banks = Vec::new();
        for e in 0..n {
            match kind[e] {
                K_HH => households.push(e as u32),
                K_FIRM => firms.push(e as u32),
                K_BANK => banks.push(e as u32),
                _ => {}
            }
        }
        if households.is_empty() || firms.is_empty() { return Err("world needs households and firms".into()); }
        let mut cell_hash = vec![0u64; n * NACC];
        let mut state_hash = 0u64;
        for e in 0..n {
            for a in 0..NACC {
                let ch = cell_hash_of(a as u8, e as u32, balance[a][e]);
                cell_hash[e * NACC + a] = ch;
                state_hash ^= ch;
            }
        }
        Ok(World { n, kind, weight, labels, balance, goods_initial, fin_net, goods_total: goods_initial,
                   households, firms, banks, cell_hash, state_hash })
    }
    fn apply_delta(&mut self, acc: u8, e: u32, d: i64) {
        let idx = e as usize * NACC + acc as usize;
        let new = self.balance[acc as usize][e as usize] + d;
        self.balance[acc as usize][e as usize] = new;
        self.state_hash ^= self.cell_hash[idx];
        let ch = cell_hash_of(acc, e, new);
        self.cell_hash[idx] = ch;
        self.state_hash ^= ch;
    }
    fn net_worth(&self, e: usize) -> i64 {
        self.balance[CASH as usize][e] + self.balance[GOODS as usize][e]
            + self.balance[DEPOSIT as usize][e] + self.balance[LOAN_ASSET as usize][e]
            - self.balance[LOAN_LIAB as usize][e] - self.balance[DEPOSIT_LIAB as usize][e]
            - self.balance[EQUITY as usize][e]
    }
}

// ---------- Config（spec -> 内核参数） ----------
// v3：spec 只承载运行标量（world/ticks/strategies/experiment），无可写策略逻辑、无三槽枚举。
struct Config {
    ticks: u32,
    seed: u64,
    logging: bool,
}
impl Config {
    fn from_spec(spec_json: &str, seed: u64, logging: bool) -> Result<Config, String> {
        // v3 spec 形态：{spec_version:2, world, ticks, strategies, experiment}
        let v: serde_json::Value = serde_json::from_str(spec_json).map_err(|e| e.to_string())?;
        let ver = v["spec_version"].as_u64().unwrap_or(0);
        if ver != 2 { return Err(format!("spec_version {} != 2（v3 口径）", ver)); }
        let ticks = v["ticks"].as_u64().unwrap_or(200) as u32;
        Ok(Config { ticks, seed, logging })
    }
}

// ---------- 事件日志（contract.yaml.event_log） ----------
struct EventLog { cols: Vec<Vec<i64>>, dtypes: Vec<u8> }
impl EventLog {
    fn new() -> Self {
        EventLog { cols: (0..LOG_COLS).map(|_| Vec::new()).collect(),
                   dtypes: vec![1,1,1,1,1,2,2,2,2] }
    }
    fn append(&mut self, tick: u32, seq: u32, etype: u32, row: u32, col: u32,
              amount: i64, price: i64, qty: i64, aux: i64) {
        let r = [tick as i64, seq as i64, etype as i64, row as i64, col as i64, amount, price, qty, aux];
        for i in 0..LOG_COLS { self.cols[i].push(r[i]); }
    }
    fn save(&self, path: &str) -> Result<(), String> {
        write_column_file(path, b"ESELOG1\0", &self.dtypes, &self.cols)
    }
}

// ---------- 指标累计（contract.yaml.metrics） ----------
#[derive(Default)]
struct Accum {
    exch: i64, qty_sum: i64, amount_sum: i64, nominal: i64,
    lend: i64, lend_sum: i64, defaults: i64, bankruptcies: i64, runs: i64,
}
impl Accum {
    fn add(&mut self, etype: u32, amount: i64, qty: i64, price: i64, aux: i64) {
        match etype {
            E_EXCHANGE => { self.exch += 1; self.qty_sum += qty; self.amount_sum += amount;
                            self.nominal += ((qty as i128 * price as i128) / FIXED_ONE as i128) as i64; }
            E_LEND => { self.lend += 1; self.lend_sum += amount; }
            E_DEFAULT => self.defaults += 1,
            E_BANKRUPTCY => self.bankruptcies += 1,
            E_RESERVE => if aux == RUN_MARK { self.runs += 1 },
            _ => {}
        }
    }
}

// 四式模板：每事件 4 条 (row, col, account, delta)。posting 0/1 的 row=a，posting 2/3 的 row=b。
fn template(etype: u32, a: u32, b: u32, v: i64, c: i64) -> [(u32,u32,u8,i64); 4] {
    match etype {
        E_EXCHANGE => [(a,b,CASH,-v), (a,b,GOODS,v), (b,a,CASH,v), (b,a,GOODS,-v)],
        E_LEND => [(a,b,DEPOSIT,v), (a,b,LOAN_LIAB,v), (b,a,LOAN_ASSET,v), (b,a,DEPOSIT_LIAB,v)],
        E_RESERVE => [(a,b,CASH,v), (a,b,DEPOSIT,-v), (b,a,CASH,-v), (b,a,DEPOSIT_LIAB,-v)],
        E_INTEREST => [(a,b,DEPOSIT,-v), (a,b,EQUITY,-v), (b,a,LOAN_ASSET,v), (b,a,EQUITY,v)],
        E_SETTLE => [(a,b,DEPOSIT,-v), (a,b,LOAN_LIAB,-v), (b,a,DEPOSIT_LIAB,-v), (b,a,LOAN_ASSET,-v)],
        E_DEFAULT => [(a,b,LOAN_LIAB,-v), (a,b,GOODS,-c), (b,a,LOAN_ASSET,-v), (b,a,GOODS,c)],
        E_BANKRUPTCY => [(a,b,EQUITY,-v), (a,b,CASH,-c), (b,a,EQUITY,v), (b,a,CASH,c)],
        _ => [(a,b,CASH,0), (a,b,CASH,0), (b,a,CASH,0), (b,a,CASH,0)],
    }
}

// 待提交事件（决策阶段收集，提交阶段按确定性顺序应用）
#[derive(Clone, Copy)]
struct Ev { row: u32, col: u32, etype: u32, amount: i64, price: i64, qty: i64, aux: i64 }

// 候选订单（读快照阶段生成）。v3：订单是偏序的作用对象，字段开放。
// M1 固定最小字段集：买家 h / 卖家 f / 价格 / 量；利润率与标签由内核补算，供策略键函数读取。
#[derive(Clone, Copy)]
struct Order {
    h: u32,           // 买家（家庭）
    f: u32,           // 卖家（企业）
    price: i64,       // 买方出价（bid，定点）
    ask: i64,         // 卖方要价（ask，定点）
    qty: i64,         // 数量（定点）
    profit_rate: i64, // 利润率 = VALUATION - price（定点，越大买家越有利）
}

// ---------- Kernel ----------
struct Kernel {
    w: World,
    c: Config,
    log: EventLog,
    acc: Accum,
    event_id: u64,
    state_hashes: Vec<u64>,
}

impl Kernel {
    fn new(w: World, c: Config) -> Self {
        Kernel { w, c, log: EventLog::new(), acc: Accum::default(), event_id: 0,
                 state_hashes: Vec::new() }
    }

    fn check_invariants(&self, ps: &[(u32,u32,u8,i64); 4]) {
        let mut total = 0i64;
        for &(_, _, acc, d) in ps.iter() { total += d * sign(acc); }
        assert_eq!(total, 0, "every_outflow_has_counterparty_inflow violated at event {}", self.event_id);
        let rsum_a = ps[0].3 * sign(ps[0].2) + ps[1].3 * sign(ps[1].2);
        let rsum_b = ps[2].3 * sign(ps[2].2) + ps[3].3 * sign(ps[3].2);
        assert_eq!(rsum_a, 0, "row_and_column_sums_zero (row a) violated at event {}", self.event_id);
        assert_eq!(rsum_b, 0, "row_and_column_sums_zero (row b) violated at event {}", self.event_id);
        let mut goods_delta = 0i64;
        let mut fin_delta = 0i64;
        for &(_, _, acc, d) in ps.iter() {
            if acc == GOODS { goods_delta += d; } else { fin_delta += d * sign(acc); }
        }
        assert_eq!(self.w.goods_total + goods_delta, self.w.goods_initial,
                   "goods_conservation violated at event {}", self.event_id);
        assert_eq!(self.w.fin_net + fin_delta, self.w.goods_total + goods_delta,
                   "net_wealth_equals_real_assets violated at event {}", self.event_id);
    }

    fn emit(&mut self, tick: u32, seq: u32, ev: &Ev, c: i64) {
        let ps = template(ev.etype, ev.row, ev.col, ev.amount, c);
        self.check_invariants(&ps);
        let mut fin_delta = 0i64;
        let mut goods_delta = 0i64;
        for &(row, _, acc, d) in ps.iter() {
            self.w.apply_delta(acc, row, d);
            if acc == GOODS { goods_delta += d; } else { fin_delta += d * sign(acc); }
        }
        self.w.fin_net += fin_delta;
        self.w.goods_total += goods_delta;
        if self.c.logging {
            self.log.append(tick, seq, ev.etype, ev.row, ev.col, ev.amount, ev.price, ev.qty, ev.aux);
        }
        self.acc.add(ev.etype, ev.amount, ev.qty, ev.price, ev.aux);
        self.event_id += 1;
    }

    // 生成 tick 的候选订单（快照读 + 报价；不预设成交顺序）。
    // 每个家庭面对多个卖家（跨战略/民生标签）各下一单，形成跨标的订单池，
    // market（分块）与 subject（块内序）都才有真实作用对象；买家现金有限则形成争抢。
    fn gen_orders(&self, tick: u32, traversal: u8) -> Vec<Order> {
        let nh = self.w.households.len();
        let nf = self.w.firms.len();
        // 战略卖家属前 1/3（gen_world 口径：firms 前 1/3 有战略标签），民生卖家后 2/3。
        let n_strategic = nf / 3;
        let mut orders: Vec<Order> = Vec::with_capacity(nh * 2);
        for i in 0..nh {
            let idx = traverse(i, nh, traversal);
            let h = self.w.households[idx];
            let cash = self.w.balance[CASH as usize][h as usize];
            // 买方出价 bid（随现金）；卖方要价 ask（随库存：库存越少越惜售）。
            let bid = 900_000 + (cash / MONEY_UNIT).min(400_000);
            // 每单额度约 300 元（定点），使每卖家面对的买家总需求显著大于其 1000 元库存，
            // 订单偏序真实决定「谁买到、谁被淘汰」。
            let qty = 300_000_000 + cash % 100_000_000;
            // 两个候选卖家：一个战略、一个民生（各自轮转），跨标的分块 + 买家现金争抢
            let f_strat = self.w.firms[(h as usize + tick as usize) % n_strategic.max(1)];
            let f_civil = self.w.firms[n_strategic + (h as usize + tick as usize) % (nf - n_strategic).max(1)];
            let ask = 1_000_000; // M1 默认卖方要价（pricing 的入参之一）
            orders.push(Order { h, f: f_strat, price: bid, ask, qty, profit_rate: VALUATION - bid });
            orders.push(Order { h, f: f_civil, price: bid, ask, qty, profit_rate: VALUATION - bid });
        }
        orders
    }

    // 契约 4/5：按 (market_key, subject_key) 字典序排序，逐订单成交、扣库存到耗尽。
    // tiebreaker 用 (seller_id, buyer_id) 访存优先。成交价 = pricing(bid, ask)（策略代码给，
    // 无 pricing 时默认中间价），内核不预置定价原则。
    fn settle_orders(&mut self, py: Python, orders: &[Order],
                     market_keys: &[i64], subject_keys: &[i64],
                     pricing_cb: &Option<PyObject>) -> PyResult<Vec<Ev>> {
        let mut idx: Vec<usize> = (0..orders.len()).collect();
        idx.sort_by(|&a, &b| {
            (market_keys[a], subject_keys[a], orders[a].f, orders[a].h)
                .cmp(&(market_keys[b], subject_keys[b], orders[b].f, orders[b].h))
        });
        let mut events: Vec<Ev> = Vec::with_capacity(orders.len());
        if self.w.n < 10 { std::eprintln!("[dbg] w.n={} orders.len={}", self.w.n, orders.len()); }
        let mut sold: Vec<i64> = vec![0i64; self.w.n];
        let mut spent: Vec<i64> = vec![0i64; self.w.n];
        for &i in idx.iter() {
            let o = orders[i];
            // 成交价：pricing 回调算（无则中间价）
            let deal_price = if let Some(func) = pricing_cb {
                let args = PyTuple::new(py, vec![o.price.to_object(py), o.ask.to_object(py)]);
                let p: i64 = func.as_ref(py).call1(args)?.extract()?;
                p
            } else {
                (o.price as i128 + o.ask as i128) as i64 / 2
            };
            let v = (o.qty as i128 * deal_price as i128 / FIXED_ONE as i128) as i64;
            if v <= 0 { continue; }
            let goods_val = self.w.balance[GOODS as usize][o.f as usize] - sold[o.f as usize];
            if goods_val < v { continue; } // 卖家库存耗尽（按偏序，靠后的订单拿不到）
            let cash_left = self.w.balance[CASH as usize][o.h as usize] - spent[o.h as usize];
            if cash_left < v { continue; } // 买家现金耗尽（一笔多单时按偏序先到先得）
            sold[o.f as usize] += v;
            spent[o.h as usize] += v;
            events.push(Ev { row: o.h, col: o.f, etype: E_EXCHANGE, amount: v,
                             price: deal_price, qty: o.qty, aux: 0 });
        }
        Ok(events)
    }

    // 快照四阶段主循环（contract.yaml.execution_semantics）
    fn run(&mut self, traversal: u8,
           market_cb: &Option<PyObject>, subject_cb: &Option<PyObject>,
           pricing_cb: &Option<PyObject>, py: Python) -> PyResult<()> {
        let ticks = self.c.ticks;
        for tick in 0..ticks {
            // ---- 1/2 读快照 + 生成候选订单 ----
            let orders = self.gen_orders(tick, traversal);
            // ---- 3 order：求 (market_key, subject_key) 并排序 ----
            let market_keys = compute_keys(py, market_cb, &orders, &self.w, "market")?;
            let subject_keys = compute_keys(py, subject_cb, &orders, &self.w, "subject")?;
            // ---- 序→结：按偏序排好完整序列后，逐单成交（events 已按偏序，提交即按此序记账）----
            let events = self.settle_orders(py, &orders, &market_keys, &subject_keys, pricing_cb)?;
            // ---- 4 commit：逐事件查不变量（保持偏序顺序，不重排）----
            for (seq, ev) in events.iter().enumerate() {
                let ev = *ev;
                self.emit(tick, seq as u32, &ev, 0);
            }
            self.state_hashes.push(self.w.state_hash);
        }
        Ok(())
    }

    // 契约 7：12 个指标，真实计算
    fn metrics(&self) -> Vec<(String, f64)> {
        let a = &self.acc;
        let n = self.w.households.len().max(1);
        let price_level = if a.qty_sum > 0 { a.nominal as f64 / a.qty_sum as f64 } else { 0.0 };
        let nominal_yuan = a.nominal as f64 / MONEY_UNIT as f64;
        let volume_yuan = a.amount_sum as f64 / MONEY_UNIT as f64;
        let mut nw: Vec<f64> = self.w.households.iter().map(|&e| self.w.net_worth(e as usize) as f64).collect();
        nw.sort_by(|x, y| x.partial_cmp(y).unwrap_or(Ordering::Equal));
        let sum: f64 = nw.iter().sum();
        let mut gini = 0.0;
        if sum.abs() > 1e-9 {
            let num: f64 = nw.iter().enumerate().map(|(i, x)| (2.0 * (i + 1) as f64 - n as f64 - 1.0) * x).sum();
            gini = num / (n as f64 * sum);
        }
        let welfare: f64 = nw.iter().sum::<f64>() / n as f64 / MONEY_UNIT as f64;
        let loan_total: i64 = self.w.balance[LOAN_LIAB as usize].iter().sum();
        let equity_total: i64 = self.w.balance[EQUITY as usize].iter().sum();
        let deposit_total: i64 = self.w.balance[DEPOSIT as usize].iter().sum();
        let cash_total: i64 = self.w.balance[CASH as usize].iter().sum();
        vec![
            ("total_output".into(), a.qty_sum as f64 / FIXED_ONE as f64),
            ("volume".into(), volume_yuan),
            ("real_consumption".into(), if price_level > 0.0 { nominal_yuan / price_level } else { 0.0 }),
            ("price_level".into(), price_level),
            ("bankruptcies".into(), a.bankruptcies as f64),
            ("default_rate".into(), a.defaults as f64 / (a.lend.max(1) as f64)),
            ("welfare".into(), welfare),
            ("gini".into(), gini),
            ("credit_total".into(), a.lend_sum as f64 / MONEY_UNIT as f64),
            ("leverage".into(), loan_total as f64 / equity_total.max(1) as f64),
            ("money_multiplier".into(), deposit_total as f64 / cash_total.max(1) as f64),
            ("bank_runs".into(), a.runs as f64),
        ]
    }

    fn event_counts(&self) -> Vec<(String, i64)> {
        vec![("exchange".into(), self.acc.exch), ("lend".into(), self.acc.lend),
             ("default".into(), self.acc.defaults), ("bankruptcy".into(), self.acc.bankruptcies),
             ("total".into(), self.event_id as i64)]
    }
}

// 通过 custom_batch 回调（或内置默认）为订单求 key。
// M1 内置默认：无回调时 market_key=0 / subject_key=0（偏序退化为稳定序，仍是确定性）。
fn compute_keys(py: Python, cb: &Option<PyObject>, orders: &[Order], w: &World,
                _kind: &str) -> PyResult<Vec<i64>> {
    let n = orders.len();
    if let Some(func) = cb {
        let mut py_orders: Vec<PyObject> = Vec::with_capacity(n);
        for o in orders.iter() {
            let d = PyDict::new(py);
            let _ = d.set_item("h", o.h as i64);
            let _ = d.set_item("f", o.f as i64);
            let _ = d.set_item("price", o.price);
            let _ = d.set_item("ask", o.ask);
            let _ = d.set_item("qty", o.qty);
            let _ = d.set_item("profit_rate", o.profit_rate);
            let _ = d.set_item("seller_labels", w.labels[o.f as usize] as i64);
            let _ = d.set_item("buyer_labels", w.labels[o.h as usize] as i64);
            py_orders.push(d.into_py(py));
        }
        let pylist = PyList::new(py, py_orders);
        let args = PyTuple::new(py, vec![pylist.to_object(py)]);
        let key = func.as_ref(py).call1(args)?;
        let list: Vec<i64> = key.extract()?;
        if list.len() != n {
            return Err(pyo3::exceptions::PyValueError::new_err(
                format!("键函数返回 {} 个 key，期望 {}", list.len(), n)));
        }
        Ok(list)
    } else {
        Ok(vec![0i64; n])
    }
}

fn to_dict(py: Python, k: &Kernel, runtime_sec: f64, log_sha: &str) -> PyResult<PyObject> {
    let d = PyDict::new(py);
    let m = PyDict::new(py);
    for (name, val) in k.metrics() { m.set_item(name, val)?; }
    let ec = PyDict::new(py);
    for (name, val) in k.event_counts() { ec.set_item(name, val)?; }
    d.set_item("metrics", m)?;
    d.set_item("event_counts", ec)?;
    d.set_item("state_hashes", k.state_hashes.clone())?;
    d.set_item("runtime_sec", runtime_sec)?;
    d.set_item("log_sha256", log_sha)?;
    Ok(d.into())
}

// ---------- PyO3 导出（契约 8：同进程，无隔离语义） ----------
// market_cb / subject_cb：策略键函数批量回调（M1 用，M2 起编译进 IR 替代）。均为可选；
// None 时走内置默认 key（稳定序），供 A10 顺序无关 / A5 重放用。
// traversal：A10 顺序无关判定用的遍历序置换（0/1/2），结果必须逐字节一致。
#[pyfunction]
#[pyo3(signature = (spec_json, world_path, logging, log_path, seed, traversal=0,
                    market_cb=None, subject_cb=None, pricing_cb=None))]
fn run(py: Python, spec_json: &str, world_path: &str, logging: bool, log_path: &str,
       seed: u64, traversal: u8, market_cb: Option<PyObject>, subject_cb: Option<PyObject>,
       pricing_cb: Option<PyObject>) -> PyResult<PyObject> {
    let t0 = Instant::now();
    let w = World::load(world_path).map_err(|e| pyo3::exceptions::PyValueError::new_err(e))?;
    let c = Config::from_spec(spec_json, seed, logging).map_err(|e| pyo3::exceptions::PyValueError::new_err(e))?;
    let mut k = Kernel::new(w, c);
    k.run(traversal, &market_cb, &subject_cb, &pricing_cb, py)?;
    if logging {
        k.log.save(log_path).map_err(|e| pyo3::exceptions::PyIOError::new_err(e))?;
    }
    to_dict(py, &k, t0.elapsed().as_secs_f64(), "")
}

#[pyfunction]
fn replay(py: Python, log_path: &str, world_path: &str, seed: u64) -> PyResult<PyObject> {
    let t0 = Instant::now();
    let w = World::load(world_path).map_err(|e| pyo3::exceptions::PyValueError::new_err(e))?;
    let f = read_column_file(log_path, b"ESELOG1\0", LOG_COLS).map_err(|e| pyo3::exceptions::PyValueError::new_err(e))?;
    let c = Config { ticks: 0, seed, logging: false };
    let mut k = Kernel::new(w, c);
    let n = f.cols[0].len();
    let mut cur_tick: i32 = -1;
    for i in 0..n {
        let tick = f.cols[0][i] as u32;
        if tick as i32 != cur_tick {
            k.state_hashes.push(k.w.state_hash);
            cur_tick = tick as i32;
        }
        let ev = Ev { row: f.cols[3][i] as u32, col: f.cols[4][i] as u32, etype: f.cols[2][i] as u32,
                      amount: f.cols[5][i], price: f.cols[6][i], qty: f.cols[7][i], aux: f.cols[8][i] };
        k.emit(tick, f.cols[1][i] as u32, &ev, 0);
    }
    k.state_hashes.push(k.w.state_hash);
    to_dict(py, &k, t0.elapsed().as_secs_f64(), "")
}

#[pymodule]
fn ese_kernel(_py: Python, m: &PyModule) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(run, m)?)?;
    m.add_function(wrap_pyfunction!(replay, m)?)?;
    Ok(())
}

// ---------- 单元测试 ----------
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn templates_are_balanced() {
        for etype in 0..7u32 {
            let ps = template(etype, 7, 11, 1_000_000, 250_000);
            let total: i64 = ps.iter().map(|&(_, _, acc, d)| d * sign(acc)).sum();
            assert_eq!(total, 0, "etype {} 借贷不平", etype);
            assert_eq!(ps.len(), 4);
        }
    }

    #[test]
    fn noise_is_counter_based() {
        let a = noise_fixed(42, 3, 7, 9);
        assert_eq!(a, noise_fixed(42, 3, 7, 9));
        assert_ne!(a, noise_fixed(42, 3, 8, 9));
        assert_ne!(a, noise_fixed(43, 3, 7, 9));
        assert!((0..FIXED_ONE).contains(&a));
    }

    #[test]
    fn traverse_is_permutation() {
        for n in [1usize, 2, 5, 100, 4000] {
            for mode in 0..3u8 {
                let mut seen = vec![false; n];
                for i in 0..n { seen[traverse(i, n, mode)] = true; }
                assert!(seen.iter().all(|&x| x), "mode {} n {} 非置换", mode, n);
            }
        }
    }

    #[test]
    fn cell_hash_xor_is_commutative() {
        let h1 = cell_hash_of(0, 1, 100) ^ cell_hash_of(1, 2, 200);
        let h2 = cell_hash_of(1, 2, 200) ^ cell_hash_of(0, 1, 100);
        assert_eq!(h1, h2);
    }
}
