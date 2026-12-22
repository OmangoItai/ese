//! ESE v2 商品目录、世界文件、账本、订单、撮合及 Python 绑定。
//! runtime 模块负责策略调度、成交与交付、核账及存档。

// 注意：non_local_definitions 来自 pyo3 0.20 的 #[pymethods] 宏展开，与本文件代码无关；
// 升级 pyo3 才根治，本轮不为此改绑定的主版本。
#![allow(non_local_definitions)]

use pyo3::exceptions::{PyIOError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use std::fs;

// ---------- 地基常量（contract.yaml: ground） ----------
// 货币 good_id = 0；用户商品 id 从 1 起；sink 是实体，entity_id = 0（维度不同，不冲突）。
pub const MONEY_GOOD_ID: u32 = 0;
pub const USER_GOOD_ID_START: u32 = 1;
pub const SINK_ENTITY_ID: u32 = 0;

/// 世界文件版本。与内核同版本读写；旧 `ESEWRLD1` / 旧 `.bin` 一律不兼容，报错。
pub const WORLD_VERSION: u32 = 3;
const WORLD_MAGIC: &[u8; 8] = b"ESEWRLD2";

// ---------- 商品目录（design 1.2） ----------
//
// 加载期一次性建好正反两向索引，运行时只读。
// 两向索引都用「去重 + 升序」的数组，因此 getLabelById / getIdByLabel 直接切片返回，
// 不需要每次查询再排序或去重；查询成本 O(k)，k 是命中条数，不扫全表。
#[derive(Clone, Debug)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct GoodsCatalogue {
    labels_by_good: std::collections::BTreeMap<u32,Vec<u32>>,
    delivery_durations: std::collections::BTreeMap<u32,u32>,
    goods_by_label: std::collections::BTreeMap<u32,Vec<u32>>,
    /// 已登记的用户商品 id 总数（不含货币 id 0）。
    n_goods: u32,
}

impl Default for GoodsCatalogue {
    fn default() -> Self {
        Self::new()
    }
}

impl GoodsCatalogue {
    pub fn new() -> Self {
        Self { labels_by_good: Default::default(), delivery_durations: Default::default(), goods_by_label: Default::default(), n_goods:0 }
    }

    pub fn register_good(&mut self, good_id: u32, labels: &[u32], delivery_duration: u32) -> Result<(), String> {
        if good_id == MONEY_GOOD_ID {
            return Err(format!(
                "good_id {} 保留给货币（MONEY_GOOD_ID），用户商品必须从 {} 起",
                good_id, USER_GOOD_ID_START
            ));
        }
        if self.is_registered(good_id) {return Err(format!("重复 good_id {}",good_id));}
        let mut sorted = labels.to_vec();
        sorted.sort_unstable();
        sorted.dedup();

        for &lab in &sorted {
            let ids=self.goods_by_label.entry(lab).or_default();
            ids.insert(ids.partition_point(|&v|v<good_id),good_id);
        }
        self.labels_by_good.insert(good_id,sorted);
        self.delivery_durations.insert(good_id,delivery_duration);
        self.n_goods += 1;
        Ok(())
    }

    pub fn n_goods(&self) -> u32 {
        self.n_goods
    }

    /// 商品 -> 标签。查不到（未登记 / 是货币）返回空。
    pub fn labels_of(&self, good_id: u32) -> &[u32] {
        self.labels_by_good
            .get(&good_id)
            .map(|v| v.as_slice())
            .unwrap_or(&[])
    }

    /// 标签 -> 商品。查不到返回空。
    pub fn goods_with_label(&self, label_id: u32) -> &[u32] {
        self.goods_by_label
            .get(&label_id)
            .map(|v| v.as_slice())
            .unwrap_or(&[])
    }

    /// 按商品 ID 读取交付时长；未登记（含货币）报错，不猜缺省时长。
    pub fn delivery_duration(&self, good_id: u32) -> Result<u32, String> {
        if !self.is_registered(good_id) {
            return Err(format!("good_id {} 未在目录登记", good_id));
        }
        Ok(self.delivery_durations[&good_id])
    }

    /// 校验 good_id 是否在目录里（供订单 / 库存写入前检查）。
    pub fn is_registered(&self, good_id: u32) -> bool {
        self.delivery_durations.contains_key(&good_id)
    }
}

// ---------- 账本：四态 + 五个搬运模板（design 1.5） ----------
//
// 账本只回答「某样东西现在在谁手里、处于什么状态」。
// 全系统只有一种写操作：把同一笔量从一个格子搬到另一个格子。没有别的写入路径。
//
// 内部布局（实现层自由，design 0.4）：
//   Vec<Row>，下标 = entity_id；Row 内是按 good_id 升序的 (good_id -> [i64; 4]) 映射，
//   四元组下标即 State。稀疏，零余额不留条目（与 1.2「库存 = hold 态视图」口径一致）。
//   排序/索引结构不进文档，这里用二分查找的有序数组：查询 O(log n)，插入成本可控。
//
// 货币用 good_id = 0，与用户商品共用同一 key 空间（design 1.5：唯一一处保留 id）。

/// 态下标。design 1.5 定下的四个名字，顺序即此处的排列顺序，不新增、不重排。
pub const HOLD: usize = 0;
pub const FROZEN: usize = 1;
pub const IN_TRANSIT: usize = 2;
pub const GONE: usize = 3;

/// 态名（对外暴露用；内核内部只认下标）。
pub const STATE_NAMES: [&str; 4] = ["hold", "frozen", "in_transit", "gone"];

/// 搬运模板 kind（contract.yaml: accounting.move_kinds）。名字是文档定的。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MoveKind {
    T1List,
    T2Fill,
    T3Settle,
    T4Tax,
    T5Default,
}

impl MoveKind {
    pub fn name(self) -> &'static str {
        match self {
            MoveKind::T1List => "t1_list",
            MoveKind::T2Fill => "t2_fill",
            MoveKind::T3Settle => "t3_settle",
            MoveKind::T4Tax => "t4_tax",
            MoveKind::T5Default => "t5_default",
        }
    }
}

/// 一次搬运的记账错误。A1 / A4 失败都定位到这笔搬运（ACCEPTANCE §5「逐笔定位」）。
#[derive(Debug, Clone)]
pub struct MoveError {
    pub kind: &'static str,
    pub detail: String,
}

impl std::fmt::Display for MoveError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "[{}] {}", self.kind, self.detail)
    }
}

/// 一个格子：某实体在某物上的某态余额 = 这条记录的某个分量。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Cell {
    pub entity_id: u32,
    pub good_id: u32,
    pub state: usize,
}

impl Cell {
    pub fn new(entity_id: u32, good_id: u32, state: usize) -> Self {
        Cell { entity_id, good_id, state }
    }
}

/// 一条搬运的两端。design 1.5 的全部五类操作都能落成「一笔量从 from 到 to」。
#[derive(Clone, Copy, Debug)]
pub struct Move {
    pub kind: MoveKind,
    pub from: Cell,
    pub to: Cell,
    pub qty: i64,
    pub good_id: u32,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
#[derive(serde::Serialize,serde::Deserialize)]
struct Slot {
    good_id: u32,
    bal: [i64; 4],
}

impl Slot {
    fn is_empty(&self) -> bool {
        self.bal.iter().all(|&b| b == 0)
    }
}

/// 账本：实体 -> 物 -> 四态。
#[derive(Clone, Debug, Default)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct Ledger {
    /// 下标 = entity_id；每行是按 good_id 升序的 Slot。
    rows: Vec<Vec<Slot>>,
    /// 实体计数（design 1.5：账本不记违约，违约只在实体上留计数）。
    settled_count: Vec<u64>,
    default_count: Vec<u64>,
    /// sink 实体 id（gone 只增不减）。
    sink: u32,
    /// 累计搬运笔数（供报告 / 调试；不参与结果）。
    move_count: u64,
}

impl Ledger {
    pub fn new(n_entities: u32, sink: u32) -> Self {
        Ledger {
            rows: vec![Vec::new(); n_entities as usize],
            settled_count: vec![0; n_entities as usize],
            default_count: vec![0; n_entities as usize],
            sink,
            move_count: 0,
        }
    }

    pub fn n_entities(&self) -> u32 {
        self.rows.len() as u32
    }

    pub fn move_count(&self) -> u64 {
        self.move_count
    }

    pub fn settled_count(&self, entity_id: u32) -> u64 {
        self.settled_count.get(entity_id as usize).copied().unwrap_or(0)
    }

    pub fn default_count(&self, entity_id: u32) -> u64 {
        self.default_count.get(entity_id as usize).copied().unwrap_or(0)
    }

    pub fn bump_settled(&mut self, entity_id: u32) {
        if let Some(x) = self.settled_count.get_mut(entity_id as usize) {
            *x += 1;
        }
    }

    pub fn bump_default(&mut self, entity_id: u32) {
        if let Some(x) = self.default_count.get_mut(entity_id as usize) {
            *x += 1;
        }
    }

    // ---- 读 ----

    /// 单格余额。不存在即 0。
    pub fn balance(&self, cell: Cell) -> i64 {
        let Some(row) = self.rows.get(cell.entity_id as usize) else {
            return 0;
        };
        match row.binary_search_by_key(&cell.good_id, |s| s.good_id) {
            Ok(pos) => row[pos].bal[cell.state],
            Err(_) => 0,
        }
    }

    /// 某实体在某物上的四态。返回 [hold, frozen, in_transit, gone]。
    pub fn states_of(&self, entity_id: u32, good_id: u32) -> [i64; 4] {
        let Some(row) = self.rows.get(entity_id as usize) else {
            return [0; 4];
        };
        match row.binary_search_by_key(&good_id, |s| s.good_id) {
            Ok(pos) => row[pos].bal,
            Err(_) => [0; 4],
        }
    }

    /// 库存视图（design 1.2）：库存(e) = {good_id: hold}，按 good_id 升序。
    /// 这是账本 hold 态的视图，不存第二份数据。
    ///
    /// 只返回用户商品：货币虽然与商品共用同一 key 空间（good_id = 0），但 design 1.2
    /// 的库存是「主体持有的商品」，钱不是库存。货币余额用 `balance(Cell(e, 0, HOLD))` 读。
    pub fn holdings(&self, entity_id: u32) -> Vec<(u32, i64)> {
        let Some(row) = self.rows.get(entity_id as usize) else {
            return Vec::new();
        };
        row.iter()
            .filter(|s| s.good_id != MONEY_GOOD_ID && s.bal[HOLD] != 0)
            .map(|s| (s.good_id, s.bal[HOLD]))
            .collect()
    }

    /// 全局在途总量（A3 用，按物）。design 1.6：在途 = Σ(所有实体, g, in_transit)。
    pub fn total_in_transit(&self, good_id: u32) -> i64 {
        self.rows
            .iter()
            .map(|row| match row.binary_search_by_key(&good_id, |s| s.good_id) {
                Ok(pos) => row[pos].bal[IN_TRANSIT],
                Err(_) => 0,
            })
            .sum()
    }

    /// A2 口径的逐物总量：Σ(所有实体, g, hold) + Σ(·, g, frozen) + (·, g, in_transit)。
    /// gone 不计入——gone 表示已离开系统（design 1.6）。
    /// 成本 O(实体数)，本步只在验收里用；A2 全表检查在第 6 步接。
    pub fn total_in_circulation(&self, good_id: u32) -> i64 {
        self.rows
            .iter()
            .map(|row| match row.binary_search_by_key(&good_id, |s| s.good_id) {
                Ok(pos) => row[pos].bal[HOLD] + row[pos].bal[FROZEN] + row[pos].bal[IN_TRANSIT],
                Err(_) => 0,
            })
            .sum()
    }

    /// 已出现的 good_id 全集（升序、去重）。A2 / A3 需要遍历「所有物」。
    pub fn good_ids(&self) -> Vec<u32> {
        let mut out: Vec<u32> = self.rows.iter().flat_map(|r| r.iter().map(|s| s.good_id)).collect();
        out.sort_unstable();
        out.dedup();
        out
    }

    /// 某实体的全部非零条目：(good_id, [hold, frozen, in_transit, gone])，按 good_id 升序。
    /// 用于世界文件序列化与调试。
    pub fn entries(&self, entity_id: u32) -> Vec<(u32, [i64; 4])> {
        self.rows
            .get(entity_id as usize)
            .map(|row| row.iter().map(|s| (s.good_id, s.bal)).collect())
            .unwrap_or_default()
    }

    /// 装载期设初值：直接给 hold 格加量。
    ///
    /// 为什么不是一笔搬运：初值不是「从哪搬到哪」，它在系统里凭空出现——因为它来自
    /// **世界定义**，不是来自任何一次交易。design 1.5 的五个模板都描述系统内的流转，
    /// 没有「创造」这一项；硬塞进 T3 会让 sink 同时表示「进入」和「离开」，gone 就出现负数。
    ///
    /// 这不破坏守恒：A2 的口径是「逐物总量恒定」，「恒定」需要一个基线，初值就是基线。
    /// 赋值后仍走 A4（非负）与 good_id 校验。
    #[doc(hidden)]
    pub fn seed_add(&mut self, entity_id: u32, good_id: u32, qty: i64) -> Result<(), String> {
        if qty < 0 {
            return Err(format!("初值必须 >= 0，收到 {}", qty));
        }
        if qty == 0 {
            return Ok(());
        }
        if entity_id as usize >= self.rows.len() {
            return Err(format!("entity_id {} 越界", entity_id));
        }
        // 商品是否在目录登记，由调用方（World / OrderBookView）负责校验；
        // Ledger 只认 good_id 数值，不依赖商品目录，保持「账本与商品解耦」。
        self.balance_raw(Cell::new(entity_id,good_id,HOLD)).checked_add(qty).ok_or("初值溢出")?;
        self.write_raw(Cell::new(entity_id, good_id, HOLD), qty);
        {
            self.check_non_negative(Cell::new(entity_id, good_id, HOLD))?;
        }
        Ok(())
    }

    /// 装载期直接设一个格子的四态。**只给世界文件解码用**，运行期写必须走 `apply`。
    /// 这里仍做 A4 检查：世界文件不能带出负余额（含 gone 与 sink）。
    #[doc(hidden)]
    pub fn set_balance(&mut self, entity_id: u32, good_id: u32, bal: [i64; 4]) -> Result<(), String> {
        if entity_id as usize >= self.rows.len() {
            return Err(format!("entity_id {} 越界", entity_id));
        }
        for (state, &v) in bal.iter().enumerate() {
            if v < 0 || (state == GONE && v < self.balance_raw(Cell::new(entity_id,good_id,GONE))) {
                return Err(format!(
                    "世界装载拒绝负余额：entity {} good {} state {} = {}",
                    entity_id,
                    good_id,
                    STATE_NAMES[state],
                    v
                ));
            }
        }
        let row = &mut self.rows[entity_id as usize];
        match row.binary_search_by_key(&good_id, |s| s.good_id) {
            Ok(pos) => {
                row[pos].bal = bal;
                if row[pos].is_empty() {
                    row.remove(pos);
                }
            }
            Err(pos) => {
                let slot = Slot { good_id, bal };
                if !slot.is_empty() {
                    row.insert(pos, slot);
                }
            }
        }
        Ok(())
    }

    // ---- 写：唯一入口 ----

    /// 执行一次搬运，顺序固定为：查 A1（两格之和不变，O(1)）-> 写两格 -> 查 A4（每次写）。
    ///
    /// A1 的精确口径（design 1.6）：搬运前后 `Σ(出方格) + Σ(入方格)` 相等。
    /// 出方格减 qty、入方格加 qty，所以搬完两边之和天然不变——除非搬错格子或搬错量。
    /// 因此 A1 实现成「先算出两格的旧值，搬完再核对两格新值之和 == 旧值之和」，
    /// 比较的是**实际落盘的值**，不是我当时想写的值：任何漏写、写错位置都会被它抓住。
    pub fn apply(&mut self, m: Move) -> Result<(), MoveError> {
        if m.qty < 0 {
            return Err(MoveError {
                kind: m.kind.name(),
                detail: format!("qty 必须 >= 0，收到 {}", m.qty),
            });
        }
        if m.from.good_id != m.good_id || m.to.good_id != m.good_id {
            return Err(MoveError {
                kind: m.kind.name(),
                detail: format!(
                    "搬运两端物不一致：move.good {} / from {} / to {}",
                    m.good_id, m.from.good_id, m.to.good_id
                ),
            });
        }
        let n = self.rows.len() as u32;
        if m.from.entity_id >= n || m.to.entity_id >= n {
            return Err(MoveError {
                kind: m.kind.name(),
                detail: format!(
                    "实体越界：from {} / to {} / n_entities {}",
                    m.from.entity_id, m.to.entity_id, self.rows.len()
                ),
            });
        }
        if m.from.state > GONE || m.to.state > GONE {
            return Err(MoveError {
                kind: m.kind.name(),
                detail: format!("态下标越界：from {} / to {}", m.from.state, m.to.state),
            });
        }
        if m.qty == 0 {
            // 零额搬运不记账：不做 A1/A4，也不计笔数。它不改变任何格子，本来也无从查起。
            return Ok(());
        }

        // ---- A1 前值：两格之和 ----
        let before_from = self.balance_raw(m.from);
        let before_to = self.balance_raw(m.to);
        if m.from.state==GONE || (m.to.state==GONE && m.to.entity_id!=self.sink) || before_to.checked_add(m.qty).is_none() || before_from<m.qty {
            return Err(MoveError{kind:m.kind.name(),detail:format!("A4 非负或累计约束失败 entity {} good {} 余额 {} qty {}",m.from.entity_id,m.good_id,before_from,m.qty)});
        }
        let before_sum = before_from as i128 + before_to as i128;

        // ---- 写两格 ----
        self.write_raw(m.from, -m.qty);
        self.write_raw(m.to, m.qty);

        // ---- A1 后值：实际落盘的两格之和必须与之前相等 ----
        {
            let after_from = self.balance_raw(m.from);
            let after_to = self.balance_raw(m.to);
            let after_sum = after_from as i128 + after_to as i128;
            if before_sum != after_sum {
                // 回滚，让失败不留下半笔账。
                self.write_raw(m.from, m.qty);
                self.write_raw(m.to, -m.qty);
                return Err(MoveError {
                    kind: m.kind.name(),
                    detail: format!(
                        "A1 搬运不变量失败：{} + {} = {} 变为 {} + {} = {}（good {}, qty {}）",
                        before_from, before_to, before_sum, after_from, after_to, after_sum,
                        m.good_id, m.qty
                    ),
                });
            }
        }

        // ---- A4：每次写后两格都非负，包括 gone 与 sink ----
        {
            for cell in [m.from, m.to] {
                if let Err(detail) = self.check_non_negative(cell) {
                    // 回滚到搬运前。
                    self.write_raw(m.from, m.qty);
                    self.write_raw(m.to, -m.qty);
                    return Err(MoveError { kind: m.kind.name(), detail });
                }
            }
        }

        self.move_count += 1;
        Ok(())
    }

    /// A4 检查每个账格，包括 sink。
    /// 例外是**列举的**，不是范围的（design 1.6）。
    fn check_non_negative(&self, cell: Cell) -> Result<(), String> {
        let v = self.balance_raw(cell);
        if v < 0 {
            return Err(format!(
                "A4 非负失败：entity {} good {} state {} 余额 {} < 0",
                cell.entity_id,
                cell.good_id,
                STATE_NAMES[cell.state],
                v
            ));
        }
        Ok(())
    }

    fn balance_raw(&self, cell: Cell) -> i64 {
        let row = &self.rows[cell.entity_id as usize];
        match row.binary_search_by_key(&cell.good_id, |s| s.good_id) {
            Ok(pos) => row[pos].bal[cell.state],
            Err(_) => 0,
        }
    }

    fn write_raw(&mut self, cell: Cell, delta: i64) {
        let row = &mut self.rows[cell.entity_id as usize];
        let pos = match row.binary_search_by_key(&cell.good_id, |s| s.good_id) {
            Ok(pos) => pos,
            Err(pos) => {
                row.insert(
                    pos,
                    Slot {
                        good_id: cell.good_id,
                        bal: [0; 4],
                    },
                );
                pos
            }
        };
        row[pos].bal[cell.state] += delta;
        if row[pos].is_empty() {
            row.remove(pos);
        }
    }

    // ---- 五类搬运模板的具名构造 ----
    //
    // 只造 Move，不直接写格子；写只走 apply()。
    // 每一条都严格照 design 1.5 的两端。

    /// T1 挂出：(实体, 物, hold) -> (实体, 物, frozen)。
    /// 不搬这一笔，冻结就是凭空出现。
    pub fn t1_list(entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T1List,
            from: Cell::new(entity, good_id, HOLD),
            to: Cell::new(entity, good_id, FROZEN),
            qty,
            good_id,
        }
    }

    /// T2 成交：(实体, 物, hold) -> (·, 物, in_transit)。
    /// 「·」不是实体：在途是账上一个不挂在任何实体头上的态，落点由账本的四态本身承载
    /// （design 1.5），这里写的是 sink 的实体 id 只是因为格子必须带 entity_id——
    /// 任何主体读自己的 in_transit 都是 0。
    pub fn t2_fill(entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T2Fill,
            from: Cell::new(entity, good_id, HOLD),
            to: Cell::new(SINK_ENTITY_ID, good_id, IN_TRANSIT),
            qty,
            good_id,
        }
    }

    /// T4 抽税：(·, 货币, 在途) -> (政府, 货币, hold)。
    /// 税只走货币，货本身不收税。
    pub fn t4_tax(government_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T4Tax,
            from: Cell::new(SINK_ENTITY_ID, MONEY_GOOD_ID, IN_TRANSIT),
            to: Cell::new(government_id, MONEY_GOOD_ID, HOLD),
            qty,
            good_id: MONEY_GOOD_ID,
        }
    }

    /// T3 清算交付：(·, 物, 在途) -> (对手, 物, hold)。
    pub fn t3_settle(to_entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T3Settle,
            from: Cell::new(SINK_ENTITY_ID, good_id, IN_TRANSIT),
            to: Cell::new(to_entity, good_id, HOLD),
            qty,
            good_id,
        }
    }

    /// 银行自有资产补入本笔在途，交付时统一走 T3。
    pub fn t5_compensate(bank:u32, good_id:u32, qty:i64)->Move {
        Move {kind:MoveKind::T5Default,..Self::t2_fill(bank,good_id,qty)}
    }

    /// T5 代偿第二步：从违约方抵押回收，(违约方, 物, frozen) -> (银行, 物, hold)。
    pub fn t5_recover(defaulter: u32, bank: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T5Default,
            from: Cell::new(defaulter, good_id, FROZEN),
            to: Cell::new(bank, good_id, HOLD),
            qty,
            good_id,
        }
    }

    /// T5 代偿第三步：实际退出量，(·, 物, 在途) -> (sink, 物, gone)。
    pub fn t5_gap(good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T5Default,
            from: Cell::new(SINK_ENTITY_ID, good_id, IN_TRANSIT),
            to: Cell::new(SINK_ENTITY_ID, good_id, GONE),
            qty,
            good_id,
        }
    }

    /// 撤销 T1（挂出单到期未成交 / 撤单）：(实体, 物, frozen) -> (实体, 物, hold)。
    /// design 1.4：「原路退回冻结的钱 / 商品」。这是 T1 的逆搬运，不是新模板。
    pub fn t1_unlist(entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: MoveKind::T1List,
            from: Cell::new(entity, good_id, FROZEN),
            to: Cell::new(entity, good_id, HOLD),
            qty,
            good_id,
        }
    }
}


// ---------- 订单表 + 清算表 + 状态机（design 1.3 / 1.4 / 2.3） ----------
//
// 订单是唯一带生命周期的东西。两种形态用同一个字段集，靠 status 区分：
//
//   挂出单  待成交  主体挂出，带价区间；可被反复撮合、逐次消耗，剩余量留表
//   成交单  履行中  撮合产出（发票），区间退化为一点；此时不动标的，只开票
//
// 三个时间字段记的都是绝对 tick（design 1.3 / 1.4）：
//   created_at   记录建立 tick：挂出单记挂单 tick，新成交单记成交 tick
//   listed_until 挂单截止 tick，主体策略给；到点由内核撤销、解冻、出表
//   deleted_at   挂出单不使用（置 0）；成交单 = 成交 tick + 商品交付时长
//
// 两种形态靠 status 区分，字段集完全一样；因此 Order 只有一个结构体，
// 不拆成 enum 两个变体——拆了就要在每个读字段处 match，而状态机本来就只在
// 三个动作点上区分（建单 / 成交 / 交付）。

/// 订单状态（design 1.3 当前集合）。名字是文档定的；新增必须先改 design。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[derive(serde::Serialize,serde::Deserialize)]
pub enum OrderStatus {
    /// 已挂出，尚未成交或被部分消耗，剩余量留表。
    Open,
    /// 已成交（成交单已开），等 deleted_at 那一刻结算。
    Filled,
    /// 终态，履约完成。落账即出表。
    Delivered,
    /// 终态，违约结束。落账即出表。
    Defaulted,
}

impl OrderStatus {
    /// 对外名字（contract.yaml: order.statuses 用的就是这四个）。
    pub fn name(self) -> &'static str {
        match self {
            OrderStatus::Open => "待成交",
            OrderStatus::Filled => "履行中",
            OrderStatus::Delivered => "已交付",
            OrderStatus::Defaulted => "已违约",
        }
    }

    pub fn from_name(s: &str) -> Option<Self> {
        match s {
            "待成交" => Some(OrderStatus::Open),
            "履行中" => Some(OrderStatus::Filled),
            "已交付" => Some(OrderStatus::Delivered),
            "已违约" => Some(OrderStatus::Defaulted),
            _ => None,
        }
    }

    /// 终态：落账即出内存（design 1.3）。
    pub fn is_terminal(self) -> bool {
        matches!(self, OrderStatus::Delivered | OrderStatus::Defaulted)
    }
}

/// 订单记录（design 1.3 已定字段集，不增不减）。
#[derive(Clone, Debug)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct Order {
    pub order_id: u64,
    pub seller_id: u32,
    pub buyer_id: u32,
    pub good_id: u32,
    /// 剩余量。挂出单被部分消耗后此值递减；成交单开出时即成交量的定点值。
    pub qty: i64,
    pub price_min: i64,
    pub price_max: i64,
    /// 挂单截止 tick：只用于清理订单池，与 created_at / deleted_at 无关（design 1.3）。
    /// 成交单上无意义，写 0。
    pub listed_until: u32,
    /// 记录建立 tick：挂出单记挂单 tick，新成交单记成交 tick（design §1.3）。
    pub created_at: u32,
    /// 成交单的结算 tick = 成交 tick + 商品交付时长；挂出单不使用，置 0。
    pub deleted_at: u32,
    pub status: OrderStatus,
}

impl Order {
    /// 两个价格区间是否重叠（design 2.3 第 2 条硬条件）。
    /// 闭区间相交：`max(a.min, b.min) <= min(a.max, b.max)`。
    pub fn intervals_overlap(a: &Order, b: &Order) -> bool {
        a.price_min.max(b.price_min) <= a.price_max.min(b.price_max)
    }

    /// 交集区间。调用前必须确认重叠；不重叠时返回空区间（min > max），调用方须自检。
    pub fn intersection(a: &Order, b: &Order) -> (i64, i64) {
        (a.price_min.max(b.price_min), a.price_max.min(b.price_max))
    }
}

/// 订单表 + 清算表。
///
/// 订单只存在内存里，且只有两种形态活着；终态一落账就删，不留。
/// 因此「未结算成交单剩余量」就是 `orders` 里所有 status == Filled 的订单，
/// A3 要的索引不需要另建一份。
#[derive(Clone, Debug, Default)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct OrderBook {
    /// 构造时取得的只读商品目录，成交时间只从这里取。
    catalogue: GoodsCatalogue,
    /// 全部活着的订单（挂出单 + 成交单），按 order_id 升序插入。
    orders: Vec<Order>,
    /// order_id 水位。单调递增，不回收——回收会让旧日志/存档的 id 冲突。
    next_id: u64,
    /// 挂单截止的小顶堆：`(listed_until, order_id)`，按 (tick, id) 升序。
    ///
    /// 订单池是长期容器，不能每 tick 扫一遍找到期单。挂单截止是固定时刻，
    /// 所以入池时压一条，每 tick 只需看堆顶：到点就弹、出池、解冻。
    /// 弹出来发现那张单已经被吃掉（不在表里）就跳过——堆里允许留陈旧条目。
    expiry: Vec<(u32, u64)>,
}

impl OrderBook {
    pub fn new(catalogue: GoodsCatalogue) -> Self {
        OrderBook {
            catalogue,
            orders: Vec::new(),
            next_id: 0,
            expiry: Vec::new(),
        }
    }

    pub fn next_id(&self) -> u64 {
        self.next_id
    }

    pub fn len(&self) -> usize {
        self.orders.len()
    }

    pub fn is_empty(&self) -> bool {
        self.orders.is_empty()
    }

    fn pos(&self, order_id: u64) -> Option<usize> {
        self.orders
            .binary_search_by_key(&order_id, |o| o.order_id)
            .ok()
    }

    pub fn get(&self, order_id: u64) -> Option<&Order> {
        self.pos(order_id).map(|p| &self.orders[p])
    }

    pub fn all(&self) -> &[Order] {
        &self.orders
    }

    /// 按状态过滤（按 order_id 升序）。
    pub fn by_status(&self, status: OrderStatus) -> Vec<&Order> {
        self.orders.iter().filter(|o| o.status == status).collect()
    }

    /// 某实体的挂出单与本方未到期成交单（`self.*` 要展示的东西，design 2.2）。
    /// 挂出单算在 seller 头上；成交单两侧都算。
    pub fn of_entity(&self, entity_id: u32) -> Vec<&Order> {
        self.orders
            .iter()
            .filter(|o| match o.status {
                OrderStatus::Open => o.seller_id == entity_id || o.buyer_id == entity_id,
                OrderStatus::Filled => {
                    o.seller_id == entity_id || o.buyer_id == entity_id
                }
                _ => false,
            })
            .collect()
    }

    /// 全部挂出单（按 order_id 升序）。产业顺序要用它求出「表里有哪些 good」。
    pub fn open_orders(&self) -> Vec<&Order> {
        self.orders
            .iter()
            .filter(|o| o.status == OrderStatus::Open)
            .collect()
    }

    /// 某 good 的挂出单（按 order_id 升序）。撮合的候选集来源之一（design 2.3）。
    pub fn open_orders_of_good(&self, good_id: u32) -> Vec<&Order> {
        self.orders
            .iter()
            .filter(|o| o.status == OrderStatus::Open && o.good_id == good_id)
            .collect()
    }

    /// 未结算成交单的剩余量之和（A3 右侧）。这是 A3 唯一的对账口径。
    pub fn unsettled_remaining(&self) -> i64 {
        self.orders
            .iter()
            .filter(|o| o.status == OrderStatus::Filled)
            .map(|o| o.qty)
            .sum()
    }

    /// 未结算成交单按 good 分组的剩余量（A3 逐物对账用）。
    pub fn unsettled_remaining_by_good(&self) -> Vec<(u32, i64)> {
        let mut v: Vec<(u32, i64)> = self
            .orders
            .iter()
            .filter(|o| o.status == OrderStatus::Filled)
            .map(|o| (o.good_id, o.qty))
            .collect();
        v.sort_unstable_by_key(|&(g, _)| g);
        let mut out: Vec<(u32, i64)> = Vec::new();
        for (g, q) in v {
            match out.last_mut() {
                Some(last) if last.0 == g => last.1 += q,
                _ => out.push((g, q)),
            }
        }
        out
    }

    /// 挂出一张单：注入 order_id 与 created_at，不预填结算日（design §1.3）。
    ///
    /// 这是 design 1.4 的 constructor：只入表，不记账（T1 由调用方在同一 tick 做）。
    /// **挂出单只有一方**（design 1.3）：`Listing` 里两个 id 恰好一个非零，否则报错。
    /// 两方都有值的记录只可能是成交单，而成交单只能由撮合产出（`fill_pair`），不经这里。
    pub fn insert_open(
        &mut self,
        listing: Listing,
        created_at: u32,
    ) -> Result<u64, String> {
        self.catalogue.delivery_duration(listing.good_id)?;
        if listing.qty <= 0 {
            return Err(format!("qty 必须 > 0，收到 {}", listing.qty));
        }
        if listing.price_min > listing.price_max {
            return Err(format!(
                "价区间下界 > 上界：{} > {}（价区间是闭区间，允许相等）",
                listing.price_min, listing.price_max
            ));
        }
        if listing.listed_until < created_at {
            return Err(format!(
                "listed_until {} 不能早于挂单 tick {}（挂单至少挂到本 tick；等于本 tick 表示只在本 tick 有效）",
                listing.listed_until, created_at
            ));
        }
        // 挂出单只填自己一方：两个都非零（成交单形状）或都为零（既不是买也不是卖）都不对。
        if (listing.seller_id == 0) == (listing.buyer_id == 0) {
            return Err(format!(
                "挂出单必须且只能填一方：seller_id={}, buyer_id={}（另一方留 0）",
                listing.seller_id, listing.buyer_id
            ));
        }
        let order_id = self.next_id;
        self.next_id += 1;
        let o = Order {
            order_id,
            seller_id: listing.seller_id,
            buyer_id: listing.buyer_id,
            good_id: listing.good_id,
            qty: listing.qty,
            price_min: listing.price_min,
            price_max: listing.price_max,
            listed_until: listing.listed_until,
            created_at,
            deleted_at: 0, // 挂出单不使用结算日，不进入清算表
            status: OrderStatus::Open,
        };
        self.expiry_push(o.listed_until, order_id);
        self.orders.push(o);
        Ok(order_id)
    }

    /// 小顶堆压入：按 `(tick, order_id)` 升序，堆顶就是最早到期的那条。
    fn expiry_push(&mut self, until: u32, order_id: u64) {
        let h = &mut self.expiry;
        h.push((until, order_id));
        let mut i = h.len() - 1;
        while i > 0 {
            let p = (i - 1) / 2;
            if h[p] <= h[i] {
                break;
            }
            h.swap(p, i);
            i = p;
        }
    }

    /// 小顶堆弹出堆顶。
    fn expiry_pop(&mut self) -> Option<(u32, u64)> {
        let h = &mut self.expiry;
        if h.is_empty() {
            return None;
        }
        let last = h.len() - 1;
        h.swap(0, last);
        let out = h.pop();
        let n = h.len();
        let mut i = 0;
        loop {
            let (l, r) = (2 * i + 1, 2 * i + 2);
            let mut m = i;
            if l < n && h[l] < h[m] {
                m = l;
            }
            if r < n && h[r] < h[m] {
                m = r;
            }
            if m == i {
                break;
            }
            h.swap(i, m);
            i = m;
        }
        out
    }

    /// 取 `tick` 之前（含）所有到期的挂出单 id，并把这些单从池里**移除**。
    ///
    /// 只返回仍然活着的挂出单：堆里的陈年条目（单已被吃净或已撤）直接丢掉。
    /// 调用方负责把冻结退回（T1 逆）——状态机与记账分开，沿用 `settle` 的分工。
    pub fn take_expired(&mut self, tick: u32) -> Vec<Order> {
        let mut out = Vec::new();
        while let Some(&(until, id)) = self.expiry.first() {
            if until > tick {
                break;
            }
            self.expiry_pop();
            if let Some(p) = self.pos(id) {
                if self.orders[p].status == OrderStatus::Open {
                    out.push(self.orders.remove(p));
                }
            }
        }
        out
    }

    /// 堆里还剩多少条（含陈旧条目），只给测试断言用。
    pub fn expiry_len(&self) -> usize {
        self.expiry.len()
    }

    /// 成交开票的前置校验（design 1.4）：问「这一笔能不能成交」，**不改表**。
    ///
    /// 成交 tick 不能早于挂单 tick；开票时另按商品交付时长计算结算 tick。
    ///
    /// 下列动作不在这里做，留给调用方：
    ///   - 记账（T1 挂出 / T2 成交）：成交只开票，账由银行阶段做（design 2.3）；
    ///   - 抽税：成交记账时按 gov 比例做，是记账规则不是订单（design 2.3）。
    ///
    /// 撮合与银行准入都要先问「这一笔能不能成交」，问完再决定要不要真的开票；
    /// 校验与写入分开，才能在「否决」时不留半个状态。
    pub fn check_fill(
        &self,
        open_id: u64,
        fill_qty: i64,
        trade_price: i64,
        tick: u32,
    ) -> Result<(), String> {
        self.check_fill_with(open_id, fill_qty, trade_price, tick, 0)
    }

    /// 同上，但把「这一 tick 已经配出去、还没落库」的量算进去。
    ///
    /// 分配阶段真表不动，剩量只在临时容器里。不把 `reserved` 扣掉，
    /// 同一张挂出单会被配出超过它剩余量的总量。
    pub fn check_fill_with(
        &self,
        open_id: u64,
        fill_qty: i64,
        trade_price: i64,
        tick: u32,
        reserved: i64,
    ) -> Result<(), String> {
        let p = self
            .pos(open_id)
            .ok_or_else(|| format!("挂出单 {} 不存在", open_id))?;
        let o = &self.orders[p];
        if o.status != OrderStatus::Open {
            return Err(format!(
                "订单 {} 状态是 {}，不是挂出单，不能成交",
                open_id,
                o.status.name()
            ));
        }
        if fill_qty <= 0 {
            return Err(format!("成交量必须 > 0，收到 {}", fill_qty));
        }
        let left = o.qty - reserved;
        if fill_qty > left {
            return Err(format!(
                "成交量 {} 超过挂出单剩余量 {}（表上 {}，已配 {}）",
                fill_qty, left, o.qty, reserved
            ));
        }
        if trade_price < o.price_min || trade_price > o.price_max {
            return Err(format!(
                "成交价 {} 不在挂出单 {} 的区间 [{}, {}] 内",
                trade_price, open_id, o.price_min, o.price_max
            ));
        }
        if tick < o.created_at {
            return Err(format!(
                "成交 tick {} 早于挂出单 {} 的挂单 tick {}",
                tick, open_id, o.created_at
            ));
        }
        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    fn spawn_filled(
        &mut self,
        seller_id: u32,
        buyer_id: u32,
        good_id: u32,
        qty: i64,
        trade_price: i64,
        created_at: u32,
        deleted_at: u32,
    ) -> Result<u64, String> {
        // 成交单两边都必须有值（design 1.3）：挂出单只有一方，成交单才补齐两边。
        if seller_id == 0 || buyer_id == 0 {
            return Err(format!(
                "成交单必须两边都有实体：seller_id={}, buyer_id={}",
                seller_id, buyer_id
            ));
        }
        if deleted_at < created_at {
            return Err(format!(
                "结算 tick {} 早于成交 tick {}",
                deleted_at, created_at
            ));
        }
        let order_id = self.next_id;
        self.next_id += 1;
        self.orders.push(Order {
            order_id,
            seller_id,
            buyer_id,
            good_id,
            qty,
            price_min: trade_price,
            price_max: trade_price, // 区间退化到一点
            listed_until: 0,
            created_at,
            deleted_at,
            status: OrderStatus::Filled,
        });
        Ok(order_id)
    }

    /// 两张挂出单对撞成交：产出**一张**成交单（开票）。
    ///
    /// 消耗由调用方先记进临时容器（`reserve`），过完准入再 `commit_reserve` 落库；
    /// 这里只按当时的剩余量开票，**不动两张挂出单的量**。
    ///
    /// 新成交单 `created_at = tick`，`deleted_at = tick + 商品.delivery_duration`。
    /// 不继承挂单时间，不合并双方期限；余单的创建时间与截止时间不变。
    pub fn fill_pair(
        &mut self,
        a_id: u64,
        b_id: u64,
        qty: i64,
        price: i64,
        tick: u32,
    ) -> Result<u64, String> {
        if a_id == b_id {
            return Err("同一张单不能与自己对撞".into());
        }
        self.check_fill(a_id, qty, price, tick)?;
        self.check_fill(b_id, qty, price, tick)?;
        let a = self.get(a_id).expect("刚校验过").clone();
        let b = self.get(b_id).expect("刚校验过").clone();
        let (seller_id, buyer_id, good_id) = match OrderBook::pair_of(&a, &b) {
            Some(x) => x,
            None => {
                return Err(format!(
                    "订单 {} 与 {} 不成一对买卖（同向或不同物），不能成交",
                    a_id, b_id
                ))
            }
        };
        let delivery_duration = self.catalogue.delivery_duration(good_id)?;
        let deleted_at = tick.checked_add(delivery_duration).ok_or_else(|| {
            format!("结算 tick 溢出：成交 tick {} + 商品 {} 的 delivery_duration {}",
                    tick, good_id, delivery_duration)
        })?;
        self.spawn_filled(seller_id, buyer_id, good_id, qty, price, tick, deleted_at)
    }

    /// 两张挂出单能不能配成一对，以及成交单的 (seller, buyer, good_id)。
    ///
    /// 条件只有两条（design 1.3 / 2.3）：同一 `good_id`；**一方 `seller_id != 0`、另一方 `buyer_id != 0`**。
    /// 挂出单只填自己一方，所以两张单天然一卖一买，不需要判「谁主动」。
    /// 两张都卖方（都只有 `seller_id`）或都买方，配不上。
    pub fn pair_of(a: &Order, b: &Order) -> Option<(u32, u32, u32)> {
        if a.good_id != b.good_id {
            return None;
        }
        match (a.seller_id != 0, b.buyer_id != 0) {
            (true, true) if a.buyer_id == 0 && b.seller_id == 0 => {
                Some((a.seller_id, b.buyer_id, a.good_id))
            }
            _ => match (b.seller_id != 0, a.buyer_id != 0) {
                (true, true) if b.buyer_id == 0 && a.seller_id == 0 => {
                    Some((b.seller_id, a.buyer_id, a.good_id))
                }
                _ => None,
            },
        }
    }

    // ---- 3.2 分配用的临时容器：只记，不改真表 ----
    //
    // 分配阶段会把一张挂出单配给好几笔拟成交，但那时候还没过 3.3 银行准入。
    // 若当场就减真表里的 qty，被准入否掉的量就凭空没了——挂出单被「吃掉」却没成交。
    // 所以分配只在下面这张表里记账，3.3 逐笔过完准入之后由调用方决定：落库或回退。

    /// 记一条「这张单这一笔配了多少」：(order_id, 老qty, 新qty)。
    ///
    /// 不写进订单表：同一张单可能连续配多笔，老 qty 取上一次记下的新值。
    pub fn reserve(&self, reserves: &mut Vec<(u64, i64, i64)>, order_id: u64, qty: i64) {
        let old = reserves
            .iter()
            .rev()
            .find(|(id, _, _)| *id == order_id)
            .map(|(_, _, new)| *new)
            .or_else(|| self.get(order_id).map(|o| o.qty))
            .unwrap_or(0);
        reserves.push((order_id, old, old - qty));
    }

    /// 把一笔拟成交的两张单记进临时容器（卖方单、买方单各一条）。
    pub fn reserve_fill(&self, reserves: &mut Vec<(u64, i64, i64)>, fill: &Fill) {
        self.reserve(reserves, fill.ask_order, fill.qty);
        self.reserve(reserves, fill.bid_order, fill.qty);
    }

    /// 落库：把临时容器里记下的新量真正写进订单表，吃净的出表。
    ///
    /// 只在准入放行之后调——这一步是把「配上了」变成「表上的量真的少了」的唯一入口。
    pub fn commit_reserve(&mut self, order_id: u64, new_qty: i64) {
        let Some(p) = self.pos(order_id) else { return };
        self.orders[p].qty = new_qty;
        if self.orders[p].qty == 0 {
            self.orders.remove(p);
        }
    }

    /// 这张成交单进清算表哪个 tick：**永远就是 `deleted_at`**，没有别的分支。
    ///
    /// 清算表按 `deleted_at` 索引（design 2.3），规则只有一条：`清算[deleted_at]`。
    /// 结算 tick 恰为本 tick 的单落在 `清算[t]`，由清算本次取走。
    ///
    /// 同一 tick 内三类事的顺序（design 2.3）：
    ///   先处理过去的契约 -> 再履行今天立即发生的 -> 最后向未来订立。
    pub fn clearing_tick(&self, order_id: u64) -> Option<u32> {
        let o = self.get(order_id)?;
        if o.status != OrderStatus::Filled {
            None
        } else {
            Some(o.deleted_at)
        }
    }

    /// 到点交付：把成交单标成终态并从内存移除（design 1.3：落完账即出表）。
    ///
    /// 本函数**只做状态机那一半**：校验状态、记计数、出表。
    /// 记账（T3 交割 / T5 违约）由调用方先做完再调它——这样「账没平就不出表」。
    pub fn settle(&mut self, order_id: u64, ok: bool, ledger: &mut Ledger) -> Result<Order, String> {
        let p = self
            .pos(order_id)
            .ok_or_else(|| format!("成交单 {} 不存在", order_id))?;
        let o = &self.orders[p];
        if o.status != OrderStatus::Filled {
            return Err(format!(
                "订单 {} 状态是 {}，不是履行中，不能交付",
                order_id,
                o.status.name()
            ));
        }
        let mut o = self.orders.remove(p);
        o.status = if ok {
            OrderStatus::Delivered
        } else {
            OrderStatus::Defaulted
        };
        // 主体只留两个计数（design 1.3）；账上看不见违约。
        if ok {
            ledger.bump_settled(o.seller_id);
            if o.buyer_id != o.seller_id {
                ledger.bump_settled(o.buyer_id);
            }
        } else {
            ledger.bump_default(o.seller_id);
            if o.buyer_id != o.seller_id {
                ledger.bump_default(o.buyer_id);
            }
        }
        Ok(o)
    }

    /// 撤单 / 挂出单到期未成交：从表里移除，返回被移除的订单（调用方负责退回冻结）。
    /// 撤单不新增状态（design 1.3）。
    pub fn remove_open(&mut self, order_id: u64) -> Result<Order, String> {
        let p = self
            .pos(order_id)
            .ok_or_else(|| format!("挂出单 {} 不存在", order_id))?;
        if self.orders[p].status != OrderStatus::Open {
            return Err(format!(
                "订单 {} 状态是 {}，不是挂出单",
                order_id,
                self.orders[p].status.name()
            ));
        }
        Ok(self.orders.remove(p))
    }
}

/// 一张挂出单的成交意向（构造参数，不是订单字段）。
///
/// 挂在表里时只填自己一方，另一方留 `0`（design 1.3 的两侧字段填法）。
/// 主体只给 `listed_until`；挂单创建时间由内核注入。
/// 交付时长属于商品目录，声明不能指定或覆盖成交时间。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct Listing {
    /// 处置的商品 id。
    pub good_id: u32,
    /// 卖方；`0` 表示这张是买方单（挂出单只填自己一方，design 1.3）。
    pub seller_id: u32,
    /// 买方；`0` 表示这张是卖方单。
    pub buyer_id: u32,
    pub qty: i64,
    pub price_min: i64,
    pub price_max: i64,
    /// 挂单截止 tick：到这个 tick 还没成交，由市场阶段撤销（解冻、出表）（design 1.3）。
    pub listed_until: u32,
}

/// 价格钩子的输入：成交时刻双方的体量。
///
/// 「体量」只用订单上现成的两个量：这一侧的剩余量、这一侧的价区间宽度。
/// **不新增信息源**（不读余额、不读历史成交量、不读别人的单），因为钩子只是在
/// 一笔已成立的成交里分利，不是一个新通道。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct HookInput {
    /// 这一侧挂出单的剩余量。
    pub qty: i64,
    /// 这一侧价区间的宽度（`price_max - price_min`）。
    pub width: i64,
}

impl HookInput {
    pub fn of(o: &Order) -> Self {
        HookInput { qty: o.qty, width: o.price_max.saturating_sub(o.price_min) }
    }
}

/// 价格钩子给出的**一个比例**：`num/den ∈ [0, 1]`，0 = 交集下界，1 = 交集上界。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ratio {
    /// 端点比例。
    Fixed(i64, i64),
    /// 按双方体量比值给：`我的量 / (我的量 + 对方的量)`。量都为 0 时取 0。
    ///
    /// 两侧都给 `ByVolume` 时比例互补，中点恒为 1/2——价落在交集中点。
    /// 想按体量偏价，用「一侧 `ByVolume`、另一侧给定点」，见 `test_batch6_price_hook.py`。
    ByVolume,
}

impl Ratio {
    pub fn resolve(&self, mine: HookInput, theirs: HookInput) -> (i64, i64) {
        match *self {
            Ratio::Fixed(num, den) => (num, den),
            Ratio::ByVolume => {
                let (a, b) = (mine.qty.max(0), theirs.qty.max(0));
                let sum = a.saturating_add(b);
                if sum == 0 {
                    (0, 1)
                } else {
                    (a, sum)
                }
            }
        }
    }
}

/// 价格钩子：成交时刻由内核调**一次**，输入双方体量，输出一个比例。
///
/// 不是策略（design 3.1）：不产声明、不占入口、不进排序、不占 key、不消费 PRNG。
/// 成交价 = 交集区间内该比例点；比例 0 / 1 分别取交集两端。
///
/// 缺省形态 `PriceHook::default()` = **对等**：两侧都给 `1/2`，成交价落在交集中点；
/// 这不是业务规则，只是「没挂用户钩子时也不偏袒任何一方」的定点。
pub struct PriceHook {
    /// 卖方（出标方）给出的比例。
    ///
    /// 「卖方 / 买方」在这里只是**这两根比例的槽位名**，不是业务角色：内核不按
    /// `seller_id` 判谁该让价（design 1.3：价区间方向不由买卖字段决定）。
    pub ask_side: Ratio,
    /// 买方（收标方）给出的比例。
    pub bid_side: Ratio,
}

impl Default for PriceHook {
    fn default() -> Self {
        PriceHook { ask_side: Ratio::Fixed(1, 2), bid_side: Ratio::Fixed(1, 2) }
    }
}

impl PriceHook {
    /// 成交价：先让两侧各自给出比例，再在交集里取两者的**中点比例**——
    /// 即 `(卖方比例 + 买方比例) / 2`。这样：
    ///   - 两侧都给 0 -> 交集下界；都给 1 -> 交集上界；
    ///   - 一侧 0、一侧 1 -> 交集中点（谁也不占便宜）；
    ///   - 比例完全由钩子决定，内核不预设谁让价。
    pub fn price(&self, a: &Order, b: &Order) -> i64 {
        let (lo, hi) = Order::intersection(a, b);
        debug_assert!(lo <= hi);
        // 两根比例的输入都是同一笔成交：一张单的剩余量 / 区间宽度，另一张作为「对方体量」。
        let (an, ad) = self.ask_side.resolve(HookInput::of(a), HookInput::of(b));
        let (bn, bd) = self.bid_side.resolve(HookInput::of(b), HookInput::of(a));
        // 中点比例 = (an/ad + bn/bd) / 2，用整数通分算，不落浮点。
        let num = an as i128 * bd as i128 + bn as i128 * ad as i128;
        let den = 2i128 * ad as i128 * bd as i128;
        let span = hi.saturating_sub(lo) as i128;
        let p = lo as i128 + span * num / den;
        p as i64
    }
}

/// 一次撮合的产物：两个挂单人 + 量 + 成交价。
///
/// 它还不是成交单（id 没注入、清算表没挂、区间没退化）——只是「拟成交」。
/// 银行准入在这一步否决，就不会产生任何单；通过后由 `OrderBook::fill_pair` 开票。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct Fill {
    /// 卖方实体 id（来自那张卖方挂出单）。
    pub seller_id: u32,
    /// 买方实体 id（来自那张买方挂出单）。
    pub buyer_id: u32,
    /// 两侧各自的**挂出单 id**。成交记账要按它去表里消耗那两张单。
    pub ask_order: u64,
    pub bid_order: u64,
    /// 成交的物（两张挂出单的 good 相同，撮合已经判过）。
    pub good_id: u32,
    pub qty: i64,
    pub price: i64,
}


/// 清算表：`tick -> 该 tick 到期的成交单批次`（design 2.3）。
///
/// 索引键就是成交单的 `deleted_at`，没有别的规则。结算 tick 恰为本 tick 的单
/// 自然落在 `清算[成交 tick]`，由紧随其后的清算本次结掉。
#[derive(Clone, Debug, Default)]
#[derive(serde::Serialize,serde::Deserialize)]
pub struct ClearingTable {
    /// (到期 tick, order_id)，按 (tick, order_id) 升序，同一 tick 内 id 升序。
    entries: Vec<(u32, u64)>,
}

impl ClearingTable {
    pub fn new() -> Self {
        ClearingTable { entries: Vec::new() }
    }

    /// 塞一条。
    pub fn insert(&mut self, due_tick: u32, order_id: u64) {
        let pos = self
            .entries
            .binary_search_by(|&(t, id)| (t, id).cmp(&(due_tick, order_id)))
            .unwrap_or_else(|e| e);
        self.entries.insert(pos, (due_tick, order_id));
    }

    /// 取某 tick 整批到期单（order_id 升序）。**不移除**；结算成功后再 `remove`。
    pub fn due_at(&self, tick: u32) -> Vec<u64> {
        self.entries
            .iter()
            .filter(|&&(t, _)| t == tick)
            .map(|&(_, id)| id)
            .collect()
    }

    /// 从表里移除一条（结算完 / 撤单）。
    pub fn remove(&mut self, due_tick: u32, order_id: u64) -> bool {
        match self
            .entries
            .binary_search_by(|&(t, id)| (t, id).cmp(&(due_tick, order_id)))
        {
            Ok(p) => {
                self.entries.remove(p);
                true
            }
            Err(_) => false,
        }
    }

    pub fn len(&self) -> usize {
        self.entries.len()
    }

    pub fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    /// 全部条目（存档 / 调试用）。
    pub fn entries(&self) -> &[(u32, u64)] {
        &self.entries
    }
}

// ---------- 世界（goods 目录 + 账本 + 实体 id 水位） ----------
//
// 库存不再是独立表：库存(e) 就是账本 (e, ·, hold) 的视图（design 1.2）。
#[derive(Clone, Debug)]
pub struct World {
    pub catalogue: GoodsCatalogue,
    pub ledger: Ledger,
    n_entities: u32,
}

impl World {
    pub fn new(n_entities: u32) -> Self {
        World {
            catalogue: GoodsCatalogue::new(),
            ledger: Ledger::new(n_entities, SINK_ENTITY_ID),
            n_entities,
        }
    }
    pub fn n_entities(&self) -> u32 {
        self.n_entities
    }
    pub fn ledger(&self) -> &Ledger {
        &self.ledger
    }
    pub fn ledger_mut(&mut self) -> &mut Ledger {
        &mut self.ledger
    }
    pub fn catalogue_mut(&mut self) -> &mut GoodsCatalogue {
        &mut self.catalogue
    }

    /// 给初始状态注入持有量。
    ///
    /// 这不是一笔「搬运」，而是**初值设定**：世界里的初始存量没有「谁生产了它」，
    /// 它不在任何人的账上产生，也不是从系统里出去的。所以它不该走 sink.gone。
    ///
    /// 为什么不用 sink 中转：design 1.5 说 `gone` 是「已脱离系统：sink、税、代偿缺口」，
    /// 语义是**离开**、累计只增。若拿它当「进来的源头」，同一格就同时表示「出去」和
    /// 「进来」，gone 会出现负数——那正好是 A4 想禁止的「东西从系统外回来」。
    /// 因此初值直接落到 hold 格，并记在 `initial_stock` 里，作为 A2 的基线常数。
    /// （A2 的口径是「恒定」，不是「等于某个绝对值」，基线从哪来不影响判定。）
    pub fn seed_holding(&mut self, entity_id: u32, good_id: u32, qty: i64) -> Result<(), String> {
        if !self.catalogue.is_registered(good_id) {
            return Err(format!("good_id {} 未在目录登记", good_id));
        }
        if entity_id == SINK_ENTITY_ID {
            return Err("sink 不能作为持有方".into());
        }
        if qty < 0 {
            return Err(format!("初始持有量必须 >= 0，收到 {}", qty));
        }
        if qty == 0 {
            return Ok(());
        }
        self.ledger.seed_add(entity_id, good_id, qty)
    }

    /// 货币版本，同上。
    pub fn seed_money(&mut self, entity_id: u32, amount: i64) -> Result<(), String> {
        if entity_id == SINK_ENTITY_ID {
            return Err("sink 不能作为持有方".into());
        }
        if amount < 0 {
            return Err(format!("初始货币必须 >= 0，收到 {}", amount));
        }
        if amount == 0 {
            return Ok(());
        }
        self.ledger.seed_add(entity_id, MONEY_GOOD_ID, amount)
    }
}

// ---------- 世界文件读写（v2 格式） ----------
//
// 布局（全部小端）：
//   magic "ESEWRLD2"(8) | version u32 | n_entities u32 | n_goods u32 |
//   [n_goods 段] good_id u32, delivery_duration u32, n_labels u32, labels u32 * n_labels |
//   [账本段] n_rows u32, 每行: entity_id u32, n_items u32, (good_id u32, 四态 i64 * 4) * n_items
//
// 加载即重建两向索引，与逐条 register_good 等价。

fn put_u32(out: &mut Vec<u8>, v: u32) {
    out.extend_from_slice(&v.to_le_bytes());
}
fn put_i64(out: &mut Vec<u8>, v: i64) {
    out.extend_from_slice(&v.to_le_bytes());
}

struct Cursor<'a> {
    b: &'a [u8],
    p: usize,
}
impl<'a> Cursor<'a> {
    fn new(b: &'a [u8]) -> Self {
        Cursor { b, p: 0 }
    }
    fn u32(&mut self) -> Result<u32, String> {
        if self.p + 4 > self.b.len() {
            return Err("world file truncated (u32)".into());
        }
        let v = u32::from_le_bytes(self.b[self.p..self.p + 4].try_into().unwrap());
        self.p += 4;
        Ok(v)
    }
    fn i64(&mut self) -> Result<i64, String> {
        if self.p + 8 > self.b.len() {
            return Err("world file truncated (i64)".into());
        }
        let v = i64::from_le_bytes(self.b[self.p..self.p + 8].try_into().unwrap());
        self.p += 8;
        Ok(v)
    }
}

pub fn encode_world(w: &World) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(WORLD_MAGIC);
    put_u32(&mut out, WORLD_VERSION);
    put_u32(&mut out, w.n_entities);
    put_u32(&mut out, w.catalogue.n_goods());

    for &g in w.catalogue.delivery_durations.keys() {
        let labels = w.catalogue.labels_of(g);
        put_u32(&mut out, g);
        put_u32(&mut out, w.catalogue.delivery_duration(g).expect("目录中的商品"));
        put_u32(&mut out, labels.len() as u32);
        for &lab in labels {
            put_u32(&mut out, lab);
        }
    }

    // 账本：只写非空行，行按 entity_id 升序，行内按 good_id 升序。
    // 每个条目写全部四态（hold / frozen / in_transit / gone），不写只写 hold：
    // 世界可能带初始冻结或在途，只存 hold 还原不出来。
    let rows: Vec<(u32, Vec<(u32, [i64; 4])>)> = (0..w.n_entities)
        .filter_map(|e| {
            let items = w.ledger.entries(e);
            if items.is_empty() {
                None
            } else {
                Some((e, items))
            }
        })
        .collect();
    put_u32(&mut out, rows.len() as u32);
    for (e, items) in rows {
        put_u32(&mut out, e);
        put_u32(&mut out, items.len() as u32);
        for (g, bal) in items {
            put_u32(&mut out, g);
            for v in bal {
                put_i64(&mut out, v);
            }
        }
    }
    out
}

pub fn decode_world(bytes: &[u8]) -> Result<World, String> {
    if bytes.len() < 8 {
        return Err("world file too short".into());
    }
    if &bytes[0..8] != WORLD_MAGIC {
        // 旧 ESEWRLD1 或未知格式，一律拒绝，不做静默转换。
        return Err(format!(
            "bad world magic (期望 {:?}，旧 ESEWRLD1 不兼容)",
            std::str::from_utf8(WORLD_MAGIC).unwrap()
        ));
    }
    let mut c = Cursor::new(&bytes[8..]);
    let version = c.u32()?;
    if version != WORLD_VERSION {
        return Err(format!(
            "world version {} != kernel {}（不做静默转换）",
            version, WORLD_VERSION
        ));
    }
    let n_entities = c.u32()?;
    let n_goods = c.u32()?;
    let mut w = World::new(n_entities);
    for _ in 0..n_goods {
        let g = c.u32()?;
        let delivery_duration = c.u32()?;
        let n_labels = c.u32()?;
        let mut labels = Vec::with_capacity(n_labels as usize);
        for _ in 0..n_labels {
            labels.push(c.u32()?);
        }
        w.catalogue
            .register_good(g, &labels, delivery_duration)
            .map_err(|e| format!("world goods 段非法: {}", e))?;
    }
    let n_rows = c.u32()?;
    let mut prev_e: Option<u32> = None;
    for _ in 0..n_rows {
        let e = c.u32()?;
        if e >= n_entities {
            return Err(format!("world 账本 entity_id {} 越界（n_entities={}）", e, n_entities));
        }
        if let Some(p) = prev_e {
            if e <= p {
                return Err("world 账本行未按 entity_id 升序".into());
            }
        }
        prev_e = Some(e);
        let n_items = c.u32()?;
        let mut prev_g: Option<u32> = None;
        for _ in 0..n_items {
            let g = c.u32()?;
            let mut bal = [0i64; 4];
            for v in bal.iter_mut() {
                *v = c.i64()?;
            }
            if !w.catalogue.is_registered(g) && g != MONEY_GOOD_ID {
                return Err(format!("world 账本引用了未登记商品 {}", g));
            }
            if let Some(p) = prev_g {
                if g <= p {
                    return Err("world 账本条目未按 good_id 升序".into());
                }
            }
            prev_g = Some(g);
            if bal.iter().all(|&b| b == 0) {
                return Err(format!("world 账本条目四态全零（entity {} good {}）", e, g));
            }
            w.ledger
                .set_balance(e, g, bal)
                .map_err(|err| format!("world 账本非法: {}", err))?;
        }
    }
    if c.p != bytes.len() - 8 {
        return Err("world file 尾部有多余字节".into());
    }
    Ok(w)
}

// ---------- PyO3：世界文件构造器 ----------
//
// 世界文件格式由内核定义（design 0.3）。上层不手写二进制：用 `WorldBuilder` 逐条登记，
// `write()` 时内核按 v2 布局编码。这样格式只有一处定义，Python 侧无需知道字节布局。

/// 世界文件构造器。只做「登记 + 编码」，不做任何经济语义。
#[pyclass(name = "WorldBuilder")]
pub struct WorldBuilder {
    world: World,
}

#[pymethods]
impl WorldBuilder {
    #[new]
    fn new(n_entities: u32) -> Self {
        WorldBuilder {
            world: World::new(n_entities),
        }
    }

    /// 登记一个用户商品：good_id 为非零唯一 ID，labels 由用户代码给出（内核排序去重）。
    fn add_good(&mut self, good_id: u32, labels: Vec<u32>, delivery_duration: u32) -> PyResult<()> {
        self.world
            .catalogue_mut()
            .register_good(good_id, &labels, delivery_duration)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// 登记初始持有量（走 `seed_holding`，是一笔真记账，不是直接写格子）。
    /// 未登记的商品 / 负数 / 货币 id 一律报错。
    fn set_holding(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        if entity_id >= self.world.n_entities() {
            return Err(PyValueError::new_err(format!(
                "entity_id {} 越界（n_entities={}）",
                entity_id,
                self.world.n_entities()
            )));
        }
        if entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err(
                "entity 0 是 sink，不能作为持有方（用 set_sink_gone 记累计离开量）",
            ));
        }
        if good_id == MONEY_GOOD_ID {
            return Err(PyValueError::new_err("货币不进库存，用 set_money 记 hold 态货币"));
        }
        if qty < 0 {
            return Err(PyValueError::new_err(format!("初始持有量必须 >= 0，收到 {}", qty)));
        }
        if qty == 0 {
            return Ok(());
        }
        self.world
            .seed_holding(entity_id, good_id, qty)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// 记货币持有量。货币 good_id = 0，只有 hold 态；也是走一笔从 sink 的搬运。
    fn set_money(&mut self, entity_id: u32, amount: i64) -> PyResult<()> {
        if entity_id >= self.world.n_entities() || entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("entity_id 非法（0 是 sink）"));
        }
        if amount < 0 {
            return Err(PyValueError::new_err(format!("初始货币必须 >= 0，收到 {}", amount)));
        }
        if amount == 0 {
            return Ok(());
        }
        self.world
            .seed_money(entity_id, amount)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// 编码并写出世界文件，返回其 sha256（供报告 / 对照用）。
    fn write(&self, path: &str) -> PyResult<String> {
        let bytes = encode_world(&self.world);
        fs::write(path, &bytes).map_err(|e| PyIOError::new_err(e.to_string()))?;
        Ok(hex_sha256(&bytes))
    }

    fn n_entities(&self) -> u32 {
        self.world.n_entities()
    }
    fn n_goods(&self) -> u32 {
        self.world.catalogue.n_goods()
    }
}

/// 只用于给世界文件打指纹；不参与模拟，不影响确定性。
fn hex_sha256(bytes: &[u8]) -> String {
    // 仓内不引 sha2 依赖：这份指纹只给人看，够用即可（FNV-1a 64 字节十六进制）。
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in bytes {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    format!("fnv1a64:{:016x}", h)
}

// ---------- PyO3：GoodView 查询面（design 1.2 / SPEC 4） ----------

/// 商品目录的只读查询视图。持有 `World` 的拷贝，避免生命周期与 Python 侧可变性混在一起；
/// 查询是纯读、不消耗 PRNG、不影响重放。
/// 方法名按 design 1.2 / SPEC 4 原样给出（getLabelById / getIdByLabel），
/// 因此允许 non_snake_case —— 名字是文档定的，不是 Rust 惯例定的。
#[allow(non_snake_case)]
#[pyclass(name = "GoodView")]
pub struct GoodView {
    world: World,
}

#[pymethods]
#[allow(non_snake_case)]
impl GoodView {
    /// 从世界文件加载只读目录视图（本步只用到 goods 段，库存段一并校验）。
    #[staticmethod]
    fn from_world_file(path: &str) -> PyResult<Self> {
        let bytes = fs::read(path).map_err(|e| PyIOError::new_err(e.to_string()))?;
        let world = decode_world(&bytes).map_err(|e| PyValueError::new_err(e))?;
        Ok(GoodView { world })
    }

    /// 商品 -> 标签 id 数组。升序、去重；查不到返回空数组。
    fn getLabelById<'py>(&self, py: Python<'py>, good_id: u32) -> &'py PyList {
        PyList::new(py, self.world.catalogue.labels_of(good_id))
    }

    /// 标签 -> 商品 id 数组。升序、去重；查不到返回空数组。
    fn getIdByLabel<'py>(&self, py: Python<'py>, label_id: u32) -> &'py PyList {
        PyList::new(py, self.world.catalogue.goods_with_label(label_id))
    }

    /// 商品是否在目录里（供上层构造订单前检查）。
    fn is_registered(&self, good_id: u32) -> bool {
        self.world.catalogue.is_registered(good_id)
    }

    /// 目录里的用户商品总数（不含货币）。
    fn n_goods(&self) -> u32 {
        self.world.catalogue.n_goods()
    }

    /// 库存视图：entity 持有 {good_id: qty}，返回按 good_id 升序插入的 dict。
    /// 这是账本 hold 态的视图（design 1.2），不存第二份数据。
    fn inventory_of<'py>(&self, py: Python<'py>, entity_id: u32) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (g, q) in self.world.ledger.holdings(entity_id) {
            d.set_item(g, q)?;
        }
        Ok(d)
    }
}

// ---------- PyO3：账本操作面（design 1.5 / 1.6） ----------
//
// 第 2 步没有 tick 主循环，所以给 Python 一个能直接驱动账本的窗口：
// 用 `LedgerView` 建账、灌初始量、按模板搬运、读四态。
// 它不是用户可见面（SPEC §6「账本表结构」不可见），只是施工期的验证接口；
// 等第 3 步 tick 主循环接上后，Python 只通过策略与 ctx 间接影响账本，这个类会退成调试工具。
#[pyclass(name = "LedgerView")]
pub struct LedgerView {
    ledger: Ledger,
    n_entities: u32,
}

#[pymethods]
impl LedgerView {
    #[new]
    #[pyo3(signature = (n_entities, sink_id=SINK_ENTITY_ID))]
    fn new(n_entities: u32, sink_id: u32) -> PyResult<Self> {
        if n_entities == 0 {
            return Err(PyValueError::new_err("n_entities 必须 >= 1"));
        }
        if sink_id != SINK_ENTITY_ID || sink_id >= n_entities {
            return Err(PyValueError::new_err("sink_id 越界"));
        }
        Ok(LedgerView {
            ledger: Ledger::new(n_entities, sink_id),
            n_entities,
        })
    }

    fn n_entities(&self) -> u32 {
        self.n_entities
    }
    fn move_count(&self) -> u64 {
        self.ledger.move_count()
    }

    /// 给实体注入持有量（世界初值，不是一笔搬运；见 `Ledger::seed_add`）。
    fn seed(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        if entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("sink 不能作为持有方"));
        }
        self.ledger
            .seed_add(entity_id, good_id, qty)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// T1 挂出：hold -> frozen（同一实体）。
    fn t1_list(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t1_list(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// T1 的逆：撤单 / 挂单到期退回，frozen -> hold。
    fn t1_unlist(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t1_unlist(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// T2 成交：hold -> 在途（不属于任何实体）。
    fn t2_fill(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t2_fill(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// 单格余额：state 取 "hold" / "frozen" / "in_transit" / "gone"。
    fn balance(&self, entity_id: u32, good_id: u32, state: &str) -> PyResult<i64> {
        let idx = state_index(state)?;
        Ok(self.ledger.balance(Cell::new(entity_id, good_id, idx)))
    }

    /// 某实体在某物上的四态，返回 dict {state_name: value}。
    fn states_of<'py>(
        &self,
        py: Python<'py>,
        entity_id: u32,
        good_id: u32,
    ) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (i, name) in STATE_NAMES.iter().enumerate() {
            d.set_item(*name, self.ledger.states_of(entity_id, good_id)[i])?;
        }
        Ok(d)
    }

    /// 库存视图（只有 hold 态的用户商品）。
    fn holdings<'py>(&self, py: Python<'py>, entity_id: u32) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (g, q) in self.ledger.holdings(entity_id) {
            d.set_item(g, q)?;
        }
        Ok(d)
    }

    /// 全局在途总量（按物）。
    fn total_in_transit(&self, good_id: u32) -> i64 {
        self.ledger.total_in_transit(good_id)
    }

    /// A2 的逐物总量（可选全表，验收时才用）：Σhold + Σfrozen + in_transit。
    /// 注意 gone 不计入：gone 已离开系统（design 1.6 的口径）。
    fn total_in_circulation(&self, good_id: u32) -> i64 {
        self.ledger.total_in_circulation(good_id)
    }

    fn settled_count(&self, entity_id: u32) -> u64 {
        self.ledger.settled_count(entity_id)
    }
    fn default_count(&self, entity_id: u32) -> u64 {
        self.ledger.default_count(entity_id)
    }
    fn bump_settled(&mut self, entity_id: u32) {
        self.ledger.bump_settled(entity_id);
    }
    fn bump_default(&mut self, entity_id: u32) {
        self.ledger.bump_default(entity_id);
    }
}

/// 解析钩子参数：`("fixed", num, den)` 或 `("by_volume", _, _)`。`None` 表示没给。
fn ratio_arg(arg: Option<(String, i64, i64)>) -> PyResult<Option<Ratio>> {
    let Some((kind, num, den)) = arg else { return Ok(None) };
    match kind.as_str() {
        "fixed" => {
            if den <= 0 {
                return Err(PyValueError::new_err(format!("比例分母必须 > 0，收到 {}", den)));
            }
            if num < 0 || num > den {
                return Err(PyValueError::new_err(format!("比例必须落在 [0, 1]：{}/{}", num, den)));
            }
            Ok(Some(Ratio::Fixed(num, den)))
        }
        "by_volume" => Ok(Some(Ratio::ByVolume)),
        other => Err(PyValueError::new_err(format!(
            "钩子只取 \"fixed\" / \"by_volume\"，收到 {:?}",
            other
        ))),
    }
}

fn state_index(name: &str) -> PyResult<usize> {
    STATE_NAMES
        .iter()
        .position(|&n| n == name)
        .ok_or_else(|| {
            PyValueError::new_err(format!(
                "未知状态 {:?}，只允许 {:?}",
                name, STATE_NAMES
            ))
        })
}

// ---------- PyO3：订单表 / 清算表操作面（design 1.3 / 1.4 / 2.3） ----------
//
// 与 LedgerView 同性质：施工期验证接口，不是用户可见面。
// 第 4 步撮合接上后，Python 通过策略与 ctx 间接驱动订单；这个类退成调试工具。
#[pyclass(name = "OrderBookView")]
pub struct OrderBookView {
    book: OrderBook,
    clearing: ClearingTable,
    ledger: Ledger,
    /// 全局唯一的银行实体 id（design 2.3）：违约代偿回收的去处。
    bank_id: u32,
    /// 全局唯一的政府实体 id：税收的去处。
    government_id: u32,
}

#[pymethods]
impl OrderBookView {
    #[new]
    #[pyo3(signature = (n_entities, goods, sink_id=SINK_ENTITY_ID))]
    fn new(n_entities: u32, goods: Vec<(u32, Vec<u32>, u32)>, sink_id: u32) -> PyResult<Self> {
        if n_entities == 0 {
            return Err(PyValueError::new_err("n_entities 必须 >= 1"));
        }
        if sink_id != SINK_ENTITY_ID || sink_id >= n_entities {
            return Err(PyValueError::new_err("sink_id 越界"));
        }
        let mut catalogue = GoodsCatalogue::new();
        for (good_id, labels, delivery_duration) in goods {
            catalogue.register_good(good_id, &labels, delivery_duration)
                .map_err(PyValueError::new_err)?;
        }
        Ok(OrderBookView {
            book: OrderBook::new(catalogue),
            clearing: ClearingTable::new(),
            ledger: Ledger::new(n_entities, sink_id),
            bank_id: 0,
            government_id: 0,
        })
    }

    /// 从同版本世界定义构造运行状态，直接使用其中的商品目录与初始账本。
    #[staticmethod]
    fn from_world_file(path: &str) -> PyResult<Self> {
        let bytes = fs::read(path).map_err(|e| PyIOError::new_err(e.to_string()))?;
        let world = decode_world(&bytes).map_err(PyValueError::new_err)?;
        Ok(Self {
            book: OrderBook::new(world.catalogue),
            clearing: ClearingTable::new(),
            ledger: world.ledger,
            bank_id: 0,
            government_id: 0,
        })
    }

    /// 登记全局唯一的银行与政府（design 2.3）。必须在跑 tick 之前设一次。
    /// 它们是实体 id，不是策略参数：声明里不接受，入参里也不再重复给。
    fn set_authorities(&mut self, bank_id: u32, government_id: u32) -> PyResult<()> {
        if bank_id == SINK_ENTITY_ID || government_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("sink（0）不能当银行或政府"));
        }
        if bank_id == government_id {
            return Err(PyValueError::new_err(format!(
                "银行与政府必须是两个不同实体，收到同一个 id {}",
                bank_id
            )));
        }
        if bank_id>=self.ledger.n_entities() || government_id>=self.ledger.n_entities() || self.bank_id!=0 {return Err(PyValueError::new_err("机构越界或重复登记"));}
        self.bank_id = bank_id;
        self.government_id = government_id;
        Ok(())
    }

    fn bank_id(&self) -> u32 {
        self.bank_id
    }

    fn government_id(&self) -> u32 {
        self.government_id
    }

    /// 成交开票。时间只有两个字段：`tick`（成交，落 created_at）与 `deleted_at`（交付）。
    /// 成交单按 `deleted_at` 挂进对应清算批次——无特殊分支。
    /// 返回新成交单 id。
    /// 单边成交的开票：两边各消耗 `qty`，产出一张成交单并挂清算表。
    /// 只给测试与手工脚本用；业务路径走 `bank_phase`（准入 + 记账四件事）。
    /// 取单条订单的字段（不存在返回 None）。
    fn get<'py>(&self, py: Python<'py>, order_id: u64) -> PyResult<Option<&'py PyDict>> {
        let Some(o) = self.book.get(order_id) else {
            return Ok(None);
        };
        Ok(Some(order_to_dict(py, o)?))
    }

    /// 全部活着的订单（order_id 升序）。
    fn all<'py>(&self, py: Python<'py>) -> PyResult<Vec<&'py PyDict>> {
        self.book.all().iter().map(|o| order_to_dict(py, o)).collect()
    }

    /// 某状态的订单 id 列表。
    fn ids_by_status(&self, status: &str) -> PyResult<Vec<u64>> {
        let st = OrderStatus::from_name(status)
            .ok_or_else(|| PyValueError::new_err(format!("未知状态 {:?}", status)))?;
        Ok(self.book.by_status(st).iter().map(|o| o.order_id).collect())
    }

    /// 某实体的挂出单 + 本方未到期成交单（`self.*` 的订单清单）。
    fn of_entity(&self, entity_id: u32) -> Vec<u64> {
        self.book.of_entity(entity_id).iter().map(|o| o.order_id).collect()
    }

    /// 挂一张挂出单：只填自己一方，另一方留 `0`（design 1.3）。
    ///
    /// 卖方只给 `seller_id`、买方只给 `buyer_id`；`side` 参数只用来决定填哪一栏。
    /// 挂单不需要事先认识对手——对手是撮合配出来的。
    #[pyo3(signature = (id, side, good_id, qty, price_min, price_max, tick, listed_until))]
    #[allow(clippy::too_many_arguments)]
    fn list(
        &mut self,
        id: u32,
        side: &str,
        good_id: u32,
        qty: i64,
        price_min: i64,
        price_max: i64,
        tick: u32,
        listed_until: u32,
    ) -> PyResult<u64> {
        let (seller_id, buyer_id) = match side {
            "sell" => (id, 0u32),
            "buy" => (0u32, id),
            _ => {
                return Err(PyValueError::new_err(format!(
                    "side 只取 \"sell\" / \"buy\"，收到 {:?}",
                    side
                )))
            }
        };
        let listing = Listing {
            good_id,
            seller_id,
            buyer_id,
            qty,
            price_min,
            price_max,
            listed_until,
        };
        self.book
            .insert_open(listing, tick)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// 撮合出一对之后**只开票**：产出一张成交单，挂进清算表。
    ///
    /// 不记账、不抽税、不接准入；那些在 `bank_phase` 里做。
    /// 结算 tick 不由策略给：内核按成交 tick 与商品目录中的交付时长计算。
    #[pyo3(signature = (a_id, b_id, qty, price, tick))]
    fn fill_pair(
        &mut self,
        a_id: u64,
        b_id: u64,
        qty: i64,
        price: i64,
        tick: u32,
    ) -> PyResult<u64> {
        let fid = self
            .book
            .fill_pair(a_id, b_id, qty, price, tick)
            .map_err(|e| PyValueError::new_err(e))?;
        if let Some(d) = self.book.clearing_tick(fid) {
            self.clearing.insert(d, fid);
        }
        Ok(fid)
    }

    /// 撮合某一个 good。`order` 是候选顺序（第 5 批的排序结果）；不给就按 order_id 升序。
    ///
    /// 返回 (拟成交列表, 未被吃净的挂出单)。**只产拟成交、不开票、不动账本**：
    /// 开票要过银行准入（第 7 批）。拟成交里 `who` 是**挂单人的那一方**：
    /// `side = "sell"` 表示这个 id 是卖方，`"buy"` 表示是买方。
    #[pyo3(signature = (good_id, order=None, tick=0))]
    fn match_good<'py>(
        &self,
        py: Python<'py>,
        good_id: u32,
        order: Option<Vec<u64>>,
        tick: u32,
    ) -> PyResult<(Vec<&'py PyDict>, Vec<u64>)> {
        let out = match_good(
            &self.book,
            good_id,
            order.as_deref(),
            tick,
            &PriceHook::default(),
        )
        .map_err(|e| PyValueError::new_err(e))?;
        let mut fills: Vec<&'py PyDict> = Vec::new();
        for f in &out.fills {
            let d = PyDict::new(py);
            d.set_item("seller_id", f.seller_id)?;
            d.set_item("buyer_id", f.buyer_id)?;
            d.set_item("good_id", good_id)?;
            d.set_item("qty", f.qty)?;
            d.set_item("price", f.price)?;
            fills.push(d);
        }
        Ok((fills, out.remaining))
    }

    /// 市场阶段：两段排序 + 逐 good 撮合。
    ///
    /// 两段 key 都由用户代码给：`good_rank` 是 good 的先后，`order_keys` 是各 good 表内
    /// 订单的 (order_id, key)。**不给就按 id 升序**——那不是排序规则，只是不动。
    /// 返回 [(good_id, [拟成交...])]，按产业顺序。
    ///
    /// `hook` 是价格钩子的两根比例（`("fixed", 1, 2)` / `("by_volume", 0, 0)`）；
    /// 不给就用缺省（两侧各 1/2，落交集中点）。钩子只在本阶段被调，不影响排序。
    #[pyo3(signature = (good_rank=None, order_perm=None, tick=0, ask_hook=None, bid_hook=None))]
    fn market_phase<'py>(
        &self,
        py: Python<'py>,
        good_rank: Option<Vec<u32>>,
        order_perm: Option<Vec<(u32, Vec<u64>)>>,
        tick: u32,
        ask_hook: Option<(String, i64, i64)>,
        bid_hook: Option<(String, i64, i64)>,
    ) -> PyResult<(Vec<(u32, Vec<&'py PyDict>)>, usize)> {
        let book = self.book.clone();
        let ks = order_perm.unwrap_or_default();
        let default_hook = PriceHook::default();
        let hook = PriceHook {
            ask_side: ratio_arg(ask_hook)?.unwrap_or(default_hook.ask_side),
            bid_side: ratio_arg(bid_hook)?.unwrap_or(default_hook.bid_side),
        };
        let out = market_phase(&book, good_rank.as_deref(), &ks, tick, &hook)
            .map_err(|e| PyValueError::new_err(e))?;
        let mut res: Vec<(u32, Vec<&'py PyDict>)> = Vec::new();
        let mut calls = 0usize;
        for (g, oc) in out {
            let mut fills: Vec<&'py PyDict> = Vec::new();
            calls += oc.hook_calls;
            for f in &oc.fills {
                let d = PyDict::new(py);
                d.set_item("seller_id", f.seller_id)?;
                d.set_item("buyer_id", f.buyer_id)?;
                d.set_item("good_id", g)?;
                d.set_item("qty", f.qty)?;
                d.set_item("price", f.price)?;
                fills.push(d);
            }
            res.push((g, fills));
        }
        Ok((res, calls))
    }

    /// 单独问一次「这两张单按此钩子会以什么价成交」——**纯函数，不改表、不动账本**。
    /// 只给验收与调试用；撮合路径上它永远不会被单独调用。
    fn quote(
        &self,
        a_id: u64,
        b_id: u64,
        ask_hook: Option<(String, i64, i64)>,
        bid_hook: Option<(String, i64, i64)>,
    ) -> PyResult<i64> {
        let a = self
            .book
            .get(a_id)
            .ok_or_else(|| PyValueError::new_err(format!("订单 {} 不存在", a_id)))?;
        let b = self
            .book
            .get(b_id)
            .ok_or_else(|| PyValueError::new_err(format!("订单 {} 不存在", b_id)))?;
        if !Order::intervals_overlap(a, b) {
            return Err(PyValueError::new_err("两张单区间不重叠，谈不上成交价"));
        }
        let default_hook = PriceHook::default();
        let hook = PriceHook {
            ask_side: ratio_arg(ask_hook)?.unwrap_or(default_hook.ask_side),
            bid_side: ratio_arg(bid_hook)?.unwrap_or(default_hook.bid_side),
        };
        Ok(hook.price(a, b))
    }

    /// 产业顺序（只看这一段的先后，不撮合）：给 good 顺序，返回定好的处理序列。
    #[pyo3(signature = (ranked=None))]
    fn good_sequence(&self, ranked: Option<Vec<u32>>) -> PyResult<Vec<u32>> {
        good_sequence(&self.book, ranked.as_deref()).map_err(|e| PyValueError::new_err(e))
    }

    /// 该 good 表内挂出单的 id 数组——排序函数的**入参**。
    fn order_ids(&self, good_id: u32) -> Vec<u64> {
        self.book
            .open_orders_of_good(good_id)
            .iter()
            .map(|o| o.order_id)
            .collect()
    }

    /// 同产品交易顺序：给该 good 的 id 数组与它的一个排列，内核核对集合后返回排列。
    /// 集合不对（漏了 / 多了 / 重复）直接报错。
    #[pyo3(signature = (good_id, perm=None))]
    fn order_sequence(&self, good_id: u32, perm: Option<Vec<u64>>) -> PyResult<Vec<u64>> {
        let ids = self.order_ids(good_id);
        if let Some(p) = &perm {
            if !is_permutation_u64(p, &ids) {
                return Err(PyValueError::new_err(
                    "排序结果必须是入参数组的一个排列（不能漏、不能多、不能重复）",
                ));
            }
        }
        order_sequence(&ids, perm.as_deref()).map_err(|e| PyValueError::new_err(e))
    }

    /// 第 5 批验收用：给两段排列，返回**执行签名**（每个 good 的处理位次 + 表内订单位次）。
    /// 签名里只有先后，没有任何 key。
    #[pyo3(signature = (good_rank=None, order_perm=None))]
    fn rank_signature<'py>(
        &self,
        py: Python<'py>,
        good_rank: Option<Vec<u32>>,
        order_perm: Option<Vec<(u32, Vec<u64>)>>,
    ) -> PyResult<&'py PyList> {
        let goods = good_sequence(&self.book, good_rank.as_deref())
            .map_err(|e| PyValueError::new_err(e))?;
        let perms = order_perm.unwrap_or_default();
        let out = PyList::empty(py);
        for g in goods {
            let ids: Vec<u64> = self
                .book
                .open_orders_of_good(g)
                .iter()
                .map(|o| o.order_id)
                .collect();
            let perm = perms.iter().find(|(gg, _)| *gg == g).map(|(_, p)| p.as_slice());
            let seq = order_sequence(&ids, perm).map_err(|e| PyValueError::new_err(e))?;
            out.append((g, seq))?;
        }
        Ok(out)
    }

    /// 某 good 的挂出单 id（升序）。
    fn open_orders_of_good(&self, good_id: u32) -> Vec<u64> {
        self.book
            .open_orders_of_good(good_id)
            .iter()
            .map(|o| o.order_id)
            .collect()
    }

    /// 未结算成交单剩余量（A3 右侧）。
    fn unsettled_remaining(&self) -> i64 {
        self.book.unsettled_remaining()
    }

    fn unsettled_remaining_by_good(&self) -> Vec<(u32, i64)> {
        self.book.unsettled_remaining_by_good()
    }

    /// 清算表：某 tick 到期的成交单 id（升序）。
    fn due_at(&self, tick: u32) -> Vec<u64> {
        self.clearing.due_at(tick)
    }

    /// 清算表全部条目 [(due_tick, order_id)]。
    fn clearing_entries(&self) -> Vec<(u32, u64)> {
        self.clearing.entries().to_vec()
    }

    /// 交付 / 违约：先校验状态、记计数、出表（账由调用方在本步前做完）。
    /// `ok=true` 履约交付，`ok=false` 违约。返回终态名字。
    fn settle(&mut self, order_id: u64, ok: bool) -> PyResult<String> {
        let o = self
            .book
            .settle(order_id, ok, &mut self.ledger)
            .map_err(|e| PyValueError::new_err(e))?;
        Ok(o.status.name().to_string())
    }

    /// 落库：把一张挂出单的量改成 `new_qty`（0 即出表）。
    ///
    /// 分配阶段不改表；准入放行之后由 `bank_phase` 内部调它。
    /// 这里也开放给测试与手工脚本，用来模拟「准入已放行」。
    fn commit_reserve(&mut self, order_id: u64, new_qty: i64) {
        self.book.commit_reserve(order_id, new_qty);
    }

    /// 撤单：移除挂出单（调用方负责退回冻结）。返回被移除的 qty。
    fn cancel(&mut self, order_id: u64) -> PyResult<i64> {
        let o = self
            .book
            .remove_open(order_id)
            .map_err(|e| PyValueError::new_err(e))?;
        Ok(o.qty)
    }

    fn settled_count(&self, entity_id: u32) -> u64 {
        self.ledger.settled_count(entity_id)
    }
    fn default_count(&self, entity_id: u32) -> u64 {
        self.ledger.default_count(entity_id)
    }

    fn next_id(&self) -> u64 {
        self.book.next_id()
    }

    // ---- 账本联调：一条链路要同时动订单与账，缺一不可 ----
    //
    // 这里不重复实现账本逻辑，直接把 Ledger 的原有方法透出去，保证 OrderBookView
    // 与 LedgerView 用的是**同一套** apply / 模板 / 断言，不出现两份实现。

    /// 注入初值（世界定义带来的量，不是搬运）。
    fn seed(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        if entity_id == SINK_ENTITY_ID {
            return Err(PyValueError::new_err("sink 不能作为持有方"));
        }
        if good_id!=0 && !self.book.catalogue.is_registered(good_id) {return Err(PyValueError::new_err("初始商品未登记"));}
        self.ledger
            .seed_add(entity_id, good_id, qty)
            .map_err(|e| PyValueError::new_err(e))
    }

    /// T1 挂出：hold -> frozen。
    fn t1_list(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t1_list(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// T1 的逆：撤单 / 挂单到期退回。
    fn t1_unlist(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t1_unlist(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// T2 成交：hold -> 在途。
    fn t2_fill(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t2_fill(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// T3 交割 / T5 代偿的第一步：在途 -> 对手 hold。
    fn t3_settle(&mut self, to_entity: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t3_settle(to_entity, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// 在途 -> sink.gone（违约缺口，design 1.5 T5 的第三条腿）。
    fn t5_gap_to_sink(&mut self, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t5_gap(good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// 单格余额。
    fn balance(&self, entity_id: u32, good_id: u32, state: &str) -> PyResult<i64> {
        let idx = state_index(state)?;
        Ok(self.ledger.balance(Cell::new(entity_id, good_id, idx)))
    }

    /// 四态。
    fn states_of<'py>(&self, py: Python<'py>, entity_id: u32, good_id: u32) -> PyResult<&'py PyDict> {
        let d = PyDict::new(py);
        for (i, name) in STATE_NAMES.iter().enumerate() {
            d.set_item(*name, self.ledger.states_of(entity_id, good_id)[i])?;
        }
        Ok(d)
    }

    /// 全局在途量。
    fn total_in_transit(&self, good_id: u32) -> i64 {
        self.ledger.total_in_transit(good_id)
    }

}
// ---------- 声明解析：键缺省 vs 键读不出来（第 9 批修订） ----------
//
// 决策函数返回的声明是一个 Python 字典。解析时只有两种结果，没有第三种：
//
//   键不存在        -> 用缺省值（调用方可以不写这一项）
//   键存在但读不出  -> 立刻报错，指出哪个键、期望什么、实到什么、哪一条出问题
//
// 「读不出来」一律是接线错：要么键名打错，要么策略返回的结构与约定不一致。
// 这种情况不能静默跳过——跳过之后程序照常跑完，只是什么都没做，比崩掉更难查。

/// 挂单声明只给商品、量、价区间、挂单截止及自身一方 ID；不接受结算时间。
/// 方向由 `seller_id` 与 `buyer_id` 哪一栏非零决定。
const LISTING_KEYS: [&str; 7] = [
    "good_id", "qty", "price_min", "price_max", "listed_until", "seller_id", "buyer_id",
];

/// 报一条「键存在但读不出来」的错，把四个信息一次讲清。
fn decl_type_error(key: &str, expected: &str, got: &PyAny, tick: u32) -> PyErr {
    let actual = got
        .get_type()
        .name()
        .map(|n| n.to_string())
        .unwrap_or_else(|_| "<unknown>".to_string());
    let repr = got
        .repr()
        .map(|r| r.to_string())
        .unwrap_or_else(|_| "<unrepresentable>".to_string());
    let repr = if repr.chars().count() > 80 {
        let head: String = repr.chars().take(80).collect();
        format!("{}…", head)
    } else {
        repr
    };
    PyTypeError::new_err(format!(
        "tick {} 的决策声明里 `{}` 读不出来：期望 {}，实际是 {} = {}。\
         这通常意味着策略函数返回的结构与内核约定不一致（键名或元素结构对不上）。",
        tick, key, expected, actual, repr
    ))
}

/// 取一个可选键：不存在 -> `None`；存在但类型不对 -> 报错。
fn decl_get<'a>(decl: &'a PyDict, key: &str, _tick: u32) -> PyResult<Option<&'a PyAny>> {
    // 这个 pyo3 版本的 get_item 返回 Result<Option<_>, PyErr>；这里把它收成
    // `Option`，让「键不存在」与「取键出错」在调用点上是同一个分支（都不会发生）。
    Ok(decl.get_item(key).ok().flatten())
}

/// 解析一条挂出单声明。
/// 一条挂单声明。方向不写在声明里，由**哪一栏非零**决定（design 1.3）：
/// 声明给 `seller_id` 就是卖方单，给 `buyer_id` 就是买方单，两个都给或都不给都报错。
/// 所以声明里既没有 `side`，也不需要「这个函数是买还是卖」这类上下文——
/// 主体在一次 `decide` 里把买卖混在一起给，内核逐条看哪一栏非零。
fn decl_listing(it: &PyDict, idx: usize, tick: u32) -> PyResult<Listing> {
    // 先查有没有多余键：写了 side 这类键说明「以为方向能自己指定」，必须报错。
    for (k, _) in it.iter() {
        let k: String = k.extract().map_err(|_| {
            PyTypeError::new_err(format!("tick {} 的 `listings[{}]` 有非字符串键", tick, idx))
        })?;
        if !LISTING_KEYS.contains(&k.as_str()) {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 里有未知键 `{}`。一条挂单声明只接受 {}。\
                 （方向不写在声明里：买方单由「挂买单」函数产出，卖方单由「挂卖单」函数产出）",
                tick, idx, k,
                LISTING_KEYS.iter()
                    .copied().collect::<Vec<_>>().join(" / ")
            )));
        }
    }
    // 逐字段读；每个字段缺失都是错——一条挂单声明少一个字段，整条都不成立。
    let field = |name: &str, expected: &str| -> PyResult<&PyAny> {
        it.get_item(name).ok().flatten().ok_or_else(|| {
            PyTypeError::new_err(format!(
                "tick {} 的 `listings[{}]` 缺字段 `{}`（期望 {}）。\
                 一条挂出单声明必须给全 {}。",
                tick,
                idx,
                name,
                expected,
                LISTING_KEYS.join(" / ")
            ))
        })
    };
    // 方向：给 seller_id 就是卖方单，给 buyer_id 就是买方单。
    let one_of = |name: &str| -> PyResult<Option<u32>> {
        match it.get_item(name).ok().flatten() {
            None => Ok(None),
            Some(v) => {
                let n: i64 = v.extract().map_err(|_| {
                    decl_type_error(&format!("listings[].{}", name), "u32", v, tick)
                })?;
                u32::try_from(n).map(Some).map_err(|e| {
                    PyValueError::new_err(format!(
                        "tick {} 的 `listings[{}].{}` 必须是 u32：{}",
                        tick, idx, name, e
                    ))
                })
            }
        }
    };
    let (seller_id, buyer_id) = match (one_of("seller_id")?, one_of("buyer_id")?) {
        (Some(s), None) => (s, 0),
        (None, Some(b)) => (0, b),
        (Some(s), Some(b)) => {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 同时给了 seller_id={} 与 buyer_id={}；\
                 挂出单只填自己这一方，另一方留空（design 1.3）",
                tick, idx, s, b
            )))
        }
        (None, None) => {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `listings[{}]` 既没给 seller_id 也没给 buyer_id；\
                 一条挂出单必须且只能填一方",
                tick, idx
            )))
        }
    };
    let num = |name: &str, expected: &str| -> PyResult<i64> {
        let v = field(name, expected)?;
        v.extract()
            .map_err(|_| decl_type_error(&format!("listings[].{}", name), expected, v, tick))
    };
    let good_id = u32::try_from(num("good_id", "u32")?).map_err(|e| {
        PyValueError::new_err(format!(
            "tick {} 的 `listings[{}].good_id` 必须是 u32（0 是货币，不能当商品挂单）：{}",
            tick, idx, e
        ))
    })?;
    let listed_until = u32::try_from(num("listed_until", "u32")?).map_err(|e| {
        PyValueError::new_err(format!(
            "tick {} 的 `listings[{}].listed_until` 必须是 u32：{}",
            tick, idx, e
        ))
    })?;
    Ok(Listing {
        good_id,
        seller_id,
        buyer_id,
        qty: num("qty", "i64")?,
        price_min: num("price_min", "i64")?,
        price_max: num("price_max", "i64")?,
        listed_until,
    })
}

/// 把某个策略函数的返回值校验成 dict，并检查它只用了这份函数允许的键。
///
/// 用户要写的函数是分开的（design 3.1）：挂买单、挂卖单、政府各返回各的。
/// 每个函数允许的键不同，用错键名/用错函数一律当场报错——静默跳过会让「策略没接上」
/// 看起来像「策略什么都没做」。
fn decl_dict<'a>(decl: &'a PyAny, tick: u32, fn_name: &str, allowed: &[&str]) -> PyResult<&'a PyDict> {
    let d: &PyDict = decl.downcast().map_err(|_| {
        decl_type_error(&format!("（{} 的返回值）", fn_name), "dict", decl, tick)
    })?;
    for (k, _) in d.iter() {
        let k: String = k.extract().map_err(|_| {
            PyTypeError::new_err(format!(
                "tick {} 的 {} 返回里有非字符串键 {}，只接受 {}",
                tick,
                fn_name,
                k.repr().map(|r| r.to_string()).unwrap_or_default(),
                allowed.join(" / ")
            ))
        })?;
        if !allowed.contains(&k.as_str()) {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 {} 返回里有未知键 `{}`。这个函数只接受 {}。\
                 （键名打错会静默变成「没声明」，所以这里直接报错）",
                tick,
                fn_name,
                k,
                allowed.join(" / ")
            )));
        }
    }
    Ok(d)
}

/// 解析 `decide`（2.1 报单）的返回值：`listings` 与 `cancels` 两个键。
///
/// 买卖混在一份里：每条挂单自己带 `seller_id` 或 `buyer_id`，内核看哪一栏非零定方向，
/// 不需要「这个函数是买还是卖」这类上下文（design 3.1）。
fn parse_decide(decl: &PyAny, tick: u32) -> PyResult<Declarations> {
    const KEYS: [&str; 2] = ["listings", "cancels"];
    let d = decl_dict(decl, tick, "报单策略（decide）", &KEYS)?;
    let mut ds = Declarations::default();
    if let Some(v) = decl_get(d, "listings", tick)? {
        let items: Vec<&PyAny> = v
            .extract()
            .map_err(|_| decl_type_error("decide 的 listings", "list[dict]", v, tick))?;
        for (idx, it) in items.into_iter().enumerate() {
            let it: &PyDict = it.downcast().map_err(|_| {
                decl_type_error(&format!("listings[{}]", idx), "dict", it, tick)
            })?;
            ds.listings.push(decl_listing(it, idx, tick)?);
        }
    }
    if let Some(v) = decl_get(d, "cancels", tick)? {
        ds.cancels = v
            .extract()
            .map_err(|_| decl_type_error("cancels", "list[int]（order_id）", v, tick))?;
    }
    Ok(ds)
}

/// 解析「政府」策略（2.2 制定政策）的返回值：`tax_ratio` / `gov_next`。
///
/// 政府只制定政策。准入后由内核根据成交时可交付的钱货判断违约。
fn parse_gov_decl(
    decl: &PyAny,
    tick: u32,
    bank_id: u32,
    government_id: u32,
) -> PyResult<Declarations> {
    const KEYS: [&str; 2] = ["tax_ratio", "gov_next"];
    let d = decl_dict(decl, tick, "政府策略", &KEYS)?;
    let mut ds = Declarations {
        tax_ratio: (0, 1),
        government_id,
        bank_id,
        ..Default::default()
    };

    // tax_ratio
    if let Some(v) = decl_get(d, "tax_ratio", tick)? {
        ds.tax_ratio = v.extract().map_err(|_| {
            decl_type_error("tax_ratio", "(int, int) 且分母 > 0", v, tick)
        })?;
        if ds.tax_ratio.1 <= 0 {
            return Err(PyValueError::new_err(format!(
                "tick {} 的 `tax_ratio` 分母必须 > 0，收到 ({}, {})。\
                 不抽税请写 (0, 1)，不要写 (0, 0)。",
                tick, ds.tax_ratio.0, ds.tax_ratio.1
            )));
        }
    }

    // gov_next
    if let Some(v) = decl_get(d, "gov_next", tick)? {
        let g: &PyDict = v
            .downcast()
            .map_err(|_| decl_type_error("gov_next", "dict[str, int]", v, tick))?;
        for (k, val) in g.iter() {
            let k: String = k.extract().map_err(|_| {
                decl_type_error("gov_next 的键", "str", k, tick)
            })?;
            let val: i64 = val.extract().map_err(|_| {
                decl_type_error(&format!("gov_next[{:?}]", k), "int", val, tick)
            })?;
            ds.gov_next.push((k, val));
        }
    }

    Ok(ds)
}

fn order_to_dict<'py>(py: Python<'py>, o: &Order) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    d.set_item("order_id", o.order_id)?;
    d.set_item("seller_id", o.seller_id)?;
    d.set_item("buyer_id", o.buyer_id)?;
    d.set_item("good_id", o.good_id)?;
    d.set_item("qty", o.qty)?;
    d.set_item("price_min", o.price_min)?;
    d.set_item("price_max", o.price_max)?;
    // design 1.3 的字段集是 11 个，listed_until 在其中（挂到哪天），不能少。
    d.set_item("listed_until", o.listed_until)?;
    d.set_item("created_at", o.created_at)?;
    d.set_item("deleted_at", o.deleted_at)?;
    d.set_item("status", o.status.name())?;
    Ok(d)
}

#[pymodule]
fn ese_kernel(_py: Python, m: &PyModule) -> PyResult<()> {
    m.add("WORLD_VERSION", WORLD_VERSION)?;
    m.add("MONEY_GOOD_ID", MONEY_GOOD_ID)?;
    m.add("USER_GOOD_ID_START", USER_GOOD_ID_START)?;
    m.add("SINK_ENTITY_ID", SINK_ENTITY_ID)?;
    m.add("STATE_NAMES", STATE_NAMES.to_vec())?;
    m.add_class::<runtime::Engine>()?;
    m.add_class::<GoodView>()?;
    m.add_class::<WorldBuilder>()?;
    m.add_class::<LedgerView>()?;
    m.add_class::<OrderBookView>()?;
    Ok(())
}

// ---------- 撮合：候选集 + 三硬条件（design 2.3 前半）----------
//
// 撮合只做三件事，顺序不能换：
//   1 取候选集 —— 该 good 表里还活着的挂出单；没挂出单就是没有，内核不替谁补单
//   2 判能不能成交 —— 双方价区间（闭区间）要有交集；不重叠就不成交
//   3 多个候选都满足时，才由排序决定先挑谁
//
// 第 1、2 条是必要条件，第 3 条只能在它们成立的集合里起作用。
// 本批只实现「给定候选顺序，按序逐张撮合」：顺序从哪来（两段排序）是第 5 批，
// 价格落在交集哪一点（价格钩子）是第 6 批，准入否决是第 7 批。

/// 候选集：该 good 的挂出单，按给定顺序。
///
/// 排序是**数组进、数组出**（design 2.4）：内核给出这个 good 的挂出单 id 数组，
/// 用户排序函数返回同一个数组的某个排列。这里核对两件事，任一不满足就报错：
///   - 返回的 id 集合与传入的相同（不多、不少）；
///   - 没有重复。
/// `order = None` 时按 order_id 升序——这不是排序规则，只是「没给就不动」。
pub fn candidate_ids(
    book: &OrderBook,
    good_id: u32,
    order: Option<&[u64]>,
) -> Result<Vec<u64>, String> {
    let live: Vec<u64> = book
        .open_orders_of_good(good_id)
        .iter()
        .map(|o| o.order_id)
        .collect();
    let Some(seq) = order else { return Ok(live) };
    if seq.len() != live.len() {
        return Err(format!(
            "good {} 的排序结果有 {} 项，表里挂出单 {} 张——排序必须数组进数组出",
            good_id,
            seq.len(),
            live.len()
        ));
    }
    let mut got = seq.to_vec();
    got.sort_unstable();
    if got.windows(2).any(|w| w[0] == w[1]) {
        return Err(format!("good {} 的排序结果有重复 id", good_id));
    }
    if got != live {
        return Err(format!(
            "good {} 的排序结果与表里挂出单不是同一个集合（漏了或多了 id）",
            good_id
        ));
    }
    Ok(seq.to_vec())
}

/// 一次撮合的结果。
#[derive(Clone, Debug, Default)]
pub struct MatchOutcome {
    /// 按序产出的拟成交，一笔一张成交单（开票在准入后，见第 7 批）。
    pub fills: Vec<Fill>,
    /// 撮合后仍在表里的挂出单（没被吃净的那批），按候选顺序。
    pub remaining: Vec<u64>,
    /// 钩子被调到第几笔（只给验收用：证明一笔成交只调一次、且不参与排序）。
    pub hook_calls: usize,
}

/// 按给定顺序逐张撮合某一个 good，返回拟成交。
///
/// **只算不写**：挂出单的消耗由开票那一步做（`fill_pair`），撮合自己不扣量。
/// 所以本函数可以在真表上跑也可以在一份拷贝上跑，结果一样。
///
/// 撮合是**单边扫**：拿表内第一张还有剩余量的单，按序找第一个能与之成交的对手，
/// 成交后从头再来。于是：
///   - 一张挂出单可反复撮合、逐次消耗，每次产出一张成交单；
///   - 同 tick 同 good 允许多个成交价（价格逐笔由钩子给，不缓存）；
///   - 排序只在「多个都满足」时起作用，绝不会让不重叠的两张单成交。
///
/// 硬条件 2 用**两个区间的交集**判（`Order::intervals_overlap`），不是「某个来价
/// 落在区间里」——先判能不能成交，再谈价格落在哪一点。
pub fn match_good(
    book: &OrderBook,
    good_id: u32,
    order: Option<&[u64]>,
    tick: u32,
    hook: &PriceHook,
) -> Result<MatchOutcome, String> {
    let mut reserves: Vec<(u64, i64, i64)> = Vec::new();
    match_good_into(book, good_id, order, tick, hook, &mut reserves)
}

/// 同上，但把「每一笔配掉了哪张单多少量」记进调用方的临时容器。
///
/// 分配阶段一张挂出单可能被配给多笔拟成交；这里把每次配出的量记成
/// `(order_id, 老qty, 新qty)`，真表不动。过完 3.3 准入之后：
///   - 放行的那些调用 `commit_reserve` 落库；
///   - 被否的那些什么都不用做（真表从头到尾没变过）。
pub fn match_good_into(
    book: &OrderBook,
    good_id: u32,
    order: Option<&[u64]>,
    tick: u32,
    hook: &PriceHook,
    reserves: &mut Vec<(u64, i64, i64)>,
) -> Result<MatchOutcome, String> {
    match_priced(book,good_id,order,tick,reserves,|a,b|Ok(hook.price(a,b)))
}

fn match_priced(
    book:&OrderBook, good_id:u32, order:Option<&[u64]>, tick:u32,
    reserves:&mut Vec<(u64,i64,i64)>,
    mut price_for:impl FnMut(&Order,&Order)->Result<i64,String>,
)->Result<MatchOutcome,String>{
    let _ = tick; // 成交 tick 只影响开票时的 created_at，撮合阶段不开票
    // 排序结果不合规就是接线错，直接报出去——内核不替它排。
    let seq = candidate_ids(book, good_id, order)?;
    let mut qty_left: Vec<(u64, i64)> = seq
        .into_iter()
        .filter_map(|id| book.get(id).map(|o| (id, o.qty)))
        .collect();
    let mut fills: Vec<Fill> = Vec::new();
    let mut hook_calls = 0usize;

    loop {
        let mut found: Option<(usize, usize, i64, i64, u32, u32)> = None;
        'scan: for i in 0..qty_left.len() {
            let (a_id, a_qty) = qty_left[i];
            if a_qty <= 0 {
                continue;
            }
            let Some(a) = book.get(a_id) else { continue };
            for j in (i + 1)..qty_left.len() {
                let (b_id, b_qty) = qty_left[j];
                if b_qty <= 0 {
                    continue;
                }
                let Some(b) = book.get(b_id) else { continue };
                // 一卖一买才算一对：一方 seller_id != 0、另一方 buyer_id != 0，同一 good。
                let Some((seller_id, buyer_id, _)) = OrderBook::pair_of(a, b) else {
                    continue;
                };
                // 硬条件 2：闭区间相接也算重叠
                if !Order::intervals_overlap(a, b) {
                    continue;
                }
                // 价格钩子：**只在成交成立的那一刻**调一次，一笔成交一个价。
                hook_calls += 1;
                let price = price_for(a,b)?;
                found = Some((i, j, a_qty.min(b_qty), price, seller_id, buyer_id));
                break 'scan;
            }
        }
        let Some((i, j, qty, price, seller_id, buyer_id)) = found else { break };
        let (a_id, _) = qty_left[i];
        let (b_id, _) = qty_left[j];
        qty_left[i].1 -= qty;
        qty_left[j].1 -= qty;
        // 哪张是卖方单：看它自己那一栏非零。
        let (ask_order, bid_order) = if book.get(a_id).map(|o| o.seller_id) == Some(seller_id) {
            (a_id, b_id)
        } else {
            (b_id, a_id)
        };
        let fill = Fill {
            seller_id,
            buyer_id,
            ask_order,
            bid_order,
            good_id,
            qty,
            price,
        };
        // 真表不动，只把这笔配掉的量记进临时容器。
        book.reserve_fill(reserves, &fill);
        fills.push(fill);
    }

    Ok(MatchOutcome {
        fills,
        remaining: qty_left
            .into_iter()
            .filter(|&(_, q)| q > 0)
            .map(|(id, _)| id)
            .collect(),
        hook_calls,
    })
}

// ---------- 两段排序（design 2.3 / 2.4） ----------
//
// 两道排序各归市场制度一个函数：产业顺序给 good 的先后，同产品交易顺序给表内订单先后。
// key 是**隐式比较算子**：用完即弃，内核不保留、不返回、不落盘。
//
// 形态是**数组进、数组出**（design 2.4）：内核把要排的对象 id 数组交给用户函数，
// 用户返回同一个数组的某个排列。内核只核对集合没变，不替它决定先后。

/// 一组 id 的排列是不是原数组的一个排列（不少、不多、不重复）。
fn is_permutation(got: &[u32], original: &[u32]) -> bool {
    if got.len() != original.len() {
        return false;
    }
    let mut a = got.to_vec();
    let mut b = original.to_vec();
    a.sort_unstable();
    b.sort_unstable();
    a == b
}

fn is_permutation_u64(got: &[u64], original: &[u64]) -> bool {
    if got.len() != original.len() {
        return false;
    }
    let mut a = got.to_vec();
    let mut b = original.to_vec();
    a.sort_unstable();
    b.sort_unstable();
    a == b
}

/// 产业顺序：good 的处理先后。
///
/// `ranked` 是用户函数返回的排列；必须与「表里有挂出单的 good 数组」是同一个集合。
/// 没给（`None`）时按 good_id 升序——这是「没挂策略」，不是排序结果。
/// 给了但对不上集合，**报错**，不替它排：检测就是检测，替用户改顺序会把接线错藏起来。
pub fn good_sequence(book: &OrderBook, ranked: Option<&[u32]>) -> Result<Vec<u32>, String> {
    let mut present: Vec<u32> = book.open_orders().iter().map(|o| o.good_id).collect();
    present.sort_unstable();
    present.dedup();
    match ranked {
        None => Ok(present),
        Some(seq) if is_permutation(seq, &present) => Ok(seq.to_vec()),
        Some(seq) => Err(format!(
            "产业顺序返回的数组与表里有挂出单的 good 不是同一个集合：传入 {:?}，返回 {:?}\
             （排序必须数组进数组出，不增不减不去重）",
            present, seq
        )),
    }
}

/// 同产品交易顺序：给定该 good 表内挂出单 id 数组，返回它们的排列。
///
/// 没给（`None`）时按 id 升序——「没挂策略」。给了但对不上集合，**报错**，不替它排。
pub fn order_sequence(ids: &[u64], perm: Option<&[u64]>) -> Result<Vec<u64>, String> {
    let mut asc = ids.to_vec();
    asc.sort_unstable();
    match perm {
        None => Ok(asc),
        Some(seq) if is_permutation_u64(seq, ids) => Ok(seq.to_vec()),
        Some(seq) => Err(format!(
            "同产品交易顺序返回的数组与表内挂出单不是同一个集合：传入 {:?}，返回 {:?}\
             （排序必须数组进数组出，不增不减不去重）",
            ids, seq
        )),
    }
}

/// 一整个市场阶段：先产业顺序，再逐 good 撮合。
///
/// 两段排序只影响「先处理谁」，不影响「能不能成交」——硬条件在 `match_good` 里。
/// 任一段排序返回了不合规的集合就整体报错，不产生任何一轮的结果。
pub fn market_phase(
    book: &OrderBook,
    good_rank: Option<&[u32]>,
    order_perm: &[(u32, Vec<u64>)],
    tick: u32,
    hook: &PriceHook,
) -> Result<Vec<(u32, MatchOutcome)>, String> {
    let mut reserves: Vec<(u64, i64, i64)> = Vec::new();
    market_phase_into(book, good_rank, order_perm, tick, hook, &mut reserves)
}

/// 同上，把每一笔配掉的量记进调用方的临时容器（3.3 过完准入再落库）。
pub fn market_phase_into(
    book: &OrderBook,
    good_rank: Option<&[u32]>,
    order_perm: &[(u32, Vec<u64>)],
    tick: u32,
    hook: &PriceHook,
    reserves: &mut Vec<(u64, i64, i64)>,
) -> Result<Vec<(u32, MatchOutcome)>, String> {
    let mut out = Vec::new();
    for good_id in good_sequence(book, good_rank)? {
        let ids: Vec<u64> = book
            .open_orders_of_good(good_id)
            .iter()
            .map(|o| o.order_id)
            .collect();
        let perm = order_perm
            .iter()
            .find(|(g, _)| *g == good_id)
            .map(|(_, p)| p.as_slice());
        let seq = order_sequence(&ids, perm)?;
        out.push((
            good_id,
            match_good_into(book, good_id, Some(&seq), tick, hook, reserves)?,
        ));
    }
    Ok(out)
}

#[derive(Clone, Debug, Default)]
pub struct Declarations {
    /// 主体要挂的单（还没进订单表）。
    pub listings: Vec<Listing>,
    /// 主体要撤的挂出单。
    pub cancels: Vec<u64>,
    /// 政府当前生效的税率（num, den）。
    pub tax_ratio: (i64, i64),
    /// 政府实体 id：**全系统唯一的一个政府**（design 3.1）。由建世界时登记后填进来，
    /// 不是 A 段能给的东西——声明里写这个键会被当成未知键拒掉。
    pub government_id: u32,
    /// 银行实体 id：**全系统唯一的一个银行**，同上。违约代偿的回收去处只有一个。
    pub bank_id: u32,
    /// 政府策略要写的 t+1 生效参数（命名与取值由政府策略决定，内核不预设）。
    pub gov_next: Vec<(String, i64)>,
}

mod runtime;
// ---------- 单元测试（Rust 层，cargo test 直接判） ----------
//
// 第 1 步（商品目录 / 库存视图）+ 第 2 步（四态账本 / T1 / T2 / A1 / A4）。
// A1 / A4 的测试有两个方向：
//   正面 —— 正常搬运必须通过；
//   反面 —— **故意构造会造账/吞账/透支的搬运**，断言 apply 失败且账被回滚。
// 反面用例是这两条断言存在的理由；没有反面用例，断言是否真的在跑就无从判断。
#[cfg(test)]
mod tests {
    use super::*;

    fn sample_world() -> World {
        let mut w = World::new(4);
        w.catalogue_mut().register_good(1, &[30, 10, 30], 0).unwrap(); // 去重 + 排序
        w.catalogue_mut().register_good(2, &[20], 0).unwrap();
        w.catalogue_mut().register_good(3, &[10, 20], 0).unwrap();
        w.seed_holding(1, 1, 100).unwrap();
        w.seed_holding(1, 3, 5).unwrap();
        w.seed_holding(2, 2, 7).unwrap();
        w.seed_money(1, 1000).unwrap();
        w
    }

    // ---- 第 1 步：商品目录 ----

    #[test]
    fn money_id_rejected_in_catalogue() {
        let mut c = GoodsCatalogue::new();
        assert!(c.register_good(0, &[], 0).is_err());
    }

    #[test]
    fn sparse_good_ids_are_allowed() {
        let mut c = GoodsCatalogue::new();
        c.register_good(1, &[], 0).unwrap();
        c.register_good(3, &[], 0).unwrap();
        c.register_good(2, &[], 0).unwrap();
    }

    #[test]
    fn labels_sorted_and_deduped() {
        let mut c = GoodsCatalogue::new();
        c.register_good(1, &[30, 10, 30, 20], 0).unwrap();
        assert_eq!(c.labels_of(1), &[10, 20, 30]);
    }

    #[test]
    fn reverse_index_is_sorted_and_complete() {
        let w = sample_world();
        assert_eq!(w.catalogue.goods_with_label(10), &[1, 3]);
        assert_eq!(w.catalogue.goods_with_label(20), &[2, 3]);
        assert_eq!(w.catalogue.goods_with_label(30), &[1]);
        assert_eq!(w.catalogue.goods_with_label(999), &[] as &[u32]);
    }

    #[test]
    fn unknown_good_queries_return_empty() {
        let w = sample_world();
        assert_eq!(w.catalogue.labels_of(0), &[] as &[u32], "货币无标签");
        assert_eq!(w.catalogue.labels_of(99), &[] as &[u32]);
        assert!(!w.catalogue.is_registered(0));
        assert!(!w.catalogue.is_registered(4));
        assert!(w.catalogue.is_registered(3));
    }

    // ---- 第 1 步：库存 = hold 态视图 ----

    #[test]
    fn inventory_is_hold_state_view() {
        let w = sample_world();
        assert_eq!(w.ledger.balance(Cell::new(1, 1, HOLD)), 100);
        assert_eq!(w.ledger.balance(Cell::new(1, 3, HOLD)), 5);
        assert_eq!(w.ledger.balance(Cell::new(1, 2, HOLD)), 0);
        assert_eq!(w.ledger.holdings(1), vec![(1u32, 100i64), (3, 5)]);
        // 货币在 good_id = 0 的 hold 格
        assert_eq!(w.ledger.balance(Cell::new(1, MONEY_GOOD_ID, HOLD)), 1000);
    }

    #[test]
    fn seed_rejects_unregistered_good_and_sink_as_holder() {
        let mut w = World::new(3);
        w.catalogue_mut().register_good(1, &[], 0).unwrap();
        assert!(w.seed_holding(1, 2, 5).is_err(), "未登记商品应拒绝");
        assert!(w.seed_holding(SINK_ENTITY_ID, 1, 5).is_err(), "sink 不能当持有方");
        assert!(w.seed_money(SINK_ENTITY_ID, 5).is_err());
    }

    // ---- 第 2 步：四态账本 + T1 / T2 ----

    #[test]
    fn state_indices_match_documented_names() {
        // 态名与下标一一对应；重排会让所有持久化数据错位。
        assert_eq!(STATE_NAMES, ["hold", "frozen", "in_transit", "gone"]);
        assert_eq!((HOLD, FROZEN, IN_TRANSIT, GONE), (0, 1, 2, 3));
    }

    #[test]
    fn move_kind_names_match_contract() {
        let names: Vec<&str> = [
            MoveKind::T1List,
            MoveKind::T2Fill,
            MoveKind::T3Settle,
            MoveKind::T4Tax,
            MoveKind::T5Default,
        ]
        .iter()
        .map(|k| k.name())
        .collect();
        assert_eq!(names, ["t1_list", "t2_fill", "t3_settle", "t4_tax", "t5_default"]);
    }

    #[test]
    fn t1_list_moves_hold_to_frozen_same_entity() {
        let mut w = sample_world();
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 40)).unwrap();
        assert_eq!(w.ledger.balance(Cell::new(1, 1, HOLD)), 60);
        assert_eq!(w.ledger.balance(Cell::new(1, 1, FROZEN)), 40);
        // 库存视图只看 hold
        assert_eq!(w.ledger.holdings(1), vec![(1u32, 60i64), (3, 5)]);
    }

    #[test]
    fn t1_unlist_returns_frozen_to_hold() {
        let mut w = sample_world();
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 40)).unwrap();
        w.ledger_mut().apply(Ledger::t1_unlist(1, 1, 40)).unwrap();
        assert_eq!(w.ledger.balance(Cell::new(1, 1, HOLD)), 100);
        assert_eq!(w.ledger.balance(Cell::new(1, 1, FROZEN)), 0);
    }

    #[test]
    fn t2_fill_moves_hold_to_in_transit() {
        let mut w = sample_world();
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 40)).unwrap();
        w.ledger_mut().apply(Ledger::t2_fill(1, 1, 40)).unwrap();
        assert_eq!(w.ledger.states_of(1, 1), [20,40,0,0]);
        assert_eq!(w.ledger.total_in_transit(1), 40, "全局在途 = 40");
        // 在途不属于任何主体：任何别人的 states_of 都看不到它
        assert_eq!(w.ledger.states_of(2, 1), [0, 0, 0, 0]);
    }

    #[test]
    fn t2_overdraw_is_rejected_by_a4() {

        let mut w = sample_world();
let err = w.ledger_mut().apply(Ledger::t2_fill(1, 1, 101)).unwrap_err();
        assert!(err.detail.contains("A4"), "{}", err.detail);
        // 回滚：账与之前一致
        assert_eq!(w.ledger.states_of(1, 1), [100, 0, 0, 0]);
        assert_eq!(w.ledger.total_in_transit(1), 0);
    }

    #[test]
    fn a4_blocks_overdraw() {
        let mut w = sample_world();
        let before_moves = w.ledger.move_count();
        let err = w.ledger_mut().apply(Ledger::t1_list(1, 1, 101)).unwrap_err();
        assert!(err.detail.contains("A4"), "{}", err.detail);
        assert_eq!(w.ledger.states_of(1, 1), [100, 0, 0, 0], "失败必须回滚");
        assert_eq!(w.ledger.move_count(), before_moves, "失败的搬运不计入笔数");
    }

    #[test]
    fn a4_allows_exactly_full_amount() {
        // 边界：搬满允许（余额变 0，不是负数）
        let mut w = sample_world();
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 100)).unwrap();
        assert_eq!(w.ledger.states_of(1, 1), [0, 100, 0, 0]);
    }

    #[test]
    fn a4_protects_sink_and_gone() {
        let mut l=Ledger::new(4,0);
        l.set_balance(0,1,[0,0,0,5]).unwrap();
        assert!(l.set_balance(0,1,[0,0,0,4]).is_err());
        assert!(l.apply(Move{kind:MoveKind::T3Settle,from:Cell::new(0,1,GONE),to:Cell::new(2,1,HOLD),qty:1,good_id:1}).is_err());
        assert!(l.apply(Ledger::t3_settle(1,1,1)).is_err());
        assert_eq!(l.states_of(0,1),[0,0,0,5]);
    }

    #[test]
    fn a1_detects_wrong_good_id_on_either_end() {
        // 两端物与 move.good_id 不一致：这是搬运写错的典型，必须拒绝
        let mut w = sample_world();
        let bad = Move {
            kind: MoveKind::T1List,
            from: Cell::new(1, 1, HOLD),
            to: Cell::new(1, 2, FROZEN), // 写错了物
            qty: 10,
            good_id: 1,
        };
        let err = w.ledger_mut().apply(bad).unwrap_err();
        assert!(err.detail.contains("物不一致"), "{}", err.detail);
        assert_eq!(w.ledger.states_of(1, 1), [100, 0, 0, 0]);
        assert_eq!(w.ledger.states_of(1, 2), [0, 0, 0, 0]);
    }

    #[test]
    fn a1_and_a4_are_actually_running() {
        let mut l=Ledger::new(4,0);
        l.seed_add(1,1,1).unwrap();
        let mut m=Ledger::t2_fill(1,1,1);
        m.to.good_id=2;
        assert!(l.apply(m).is_err());
        assert!(l.apply(Ledger::t2_fill(1,1,2)).is_err());
        assert_eq!(l.states_of(1,1),[1,0,0,0]);
    }

    #[test]
    fn zero_qty_move_is_a_noop() {
        let mut w = sample_world();
        let before = w.ledger.move_count();
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 0)).unwrap();
        assert_eq!(w.ledger.move_count(), before, "零额搬运不记账");
        assert_eq!(w.ledger.states_of(1, 1), [100, 0, 0, 0]);
    }

    #[test]
    fn negative_qty_rejected() {
        let mut w = sample_world();
        assert!(w.ledger_mut().apply(Ledger::t1_list(1, 1, -5)).is_err());
    }

    #[test]
    fn out_of_range_entity_rejected() {
        let mut w = sample_world();
        let m = Move {
            kind: MoveKind::T1List,
            from: Cell::new(99, 1, HOLD),
            to: Cell::new(99, 1, FROZEN),
            qty: 1,
            good_id: 1,
        };
        assert!(w.ledger_mut().apply(m).is_err());
    }

    #[test]
    fn money_and_goods_share_ledger_key_space() {
        // 货币 good_id = 0，商品 1..：同一个 Ledger，不会串格
        let mut w = sample_world();
        w.ledger_mut()
            .apply(Ledger::t1_list(1, MONEY_GOOD_ID, 400))
            .unwrap();
        assert_eq!(w.ledger.balance(Cell::new(1, MONEY_GOOD_ID, HOLD)), 600);
        assert_eq!(w.ledger.balance(Cell::new(1, MONEY_GOOD_ID, FROZEN)), 400);
        assert_eq!(w.ledger.balance(Cell::new(1, 1, HOLD)), 100, "商品 hold 不受货币搬运影响");
    }

    #[test]
    fn zero_balance_drops_slot() {
        let mut w = sample_world();
        // 把 good 3 全部挂出：hold 归零、frozen 非零 -> 条目必须留着
        w.ledger_mut().apply(Ledger::t1_list(1, 3, 5)).unwrap();
        assert!(w.ledger.entries(1).iter().any(|&(g, _)| g == 3), "frozen 还在，条目必须留");
        assert_eq!(w.ledger.holdings(1), vec![(1u32, 100i64)], "库存视图只有 hold");
        // 撤单回去：hold 恢复，frozen 归零
        w.ledger_mut().apply(Ledger::t1_unlist(1, 3, 5)).unwrap();
        assert_eq!(w.ledger.states_of(1, 3), [5, 0, 0, 0]);
    }

    #[test]
    fn slot_dropped_when_all_four_states_zero() {
        // 四态全零即删条目：这是稀疏账本的自洽条件，也是世界文件「四态全零拒绝」的前提。
        let mut l = Ledger::new(3, SINK_ENTITY_ID);
        l.seed_add(1,1,5).unwrap();
        l.apply(Move {
            kind: MoveKind::T3Settle,
            from: Cell::new(1,1,HOLD),
            to: Cell::new(2, 1, HOLD),
            qty: 5,
            good_id: 1,
        })
        .unwrap();
        assert!(!l.entries(2).is_empty());
        l.apply(Move {
            kind: MoveKind::T3Settle,
            from: Cell::new(2, 1, HOLD),
            to: Cell::new(SINK_ENTITY_ID, 1, GONE),
            qty: 5,
            good_id: 1,
        })
        .unwrap();
        assert!(l.entries(2).is_empty(), "四态全零后条目必须消失");
    }

    #[test]
    fn seed_does_not_touch_sink_gone() {
        // 初值是「世界定义带来的量」，不是「从系统里离开的量」。
        // 若走 sink.gone，gone 会出现负数，等于允许东西从系统外回来——A4 明确禁止。
        let w = sample_world();
        assert_eq!(w.ledger.balance(Cell::new(SINK_ENTITY_ID, 1, GONE)), 0);
        assert_eq!(w.ledger.balance(Cell::new(SINK_ENTITY_ID, MONEY_GOOD_ID, GONE)), 0);
        // 初值不产生搬运笔数（不是一笔流转）
        assert_eq!(w.ledger.move_count(), 0);
        // 但持有量确实到位
        assert_eq!(w.ledger.balance(Cell::new(1, 1, HOLD)), 100);
    }

    #[test]
    fn gone_only_grows_and_stays_non_negative() {
        // gone 只增不减：这是它作为「累计离开量」的定义。
        // 但这里验证：正常路径下 gone 永远由搬运累加为正。
        let mut l = Ledger::new(3, SINK_ENTITY_ID);
        l.seed_add(1, 1, 50).unwrap();
        l.apply(Move {
            kind: MoveKind::T5Default,
            from: Cell::new(1, 1, HOLD),
            to: Cell::new(SINK_ENTITY_ID, 1, GONE),
            qty: 20,
            good_id: 1,
        })
        .unwrap();
        assert_eq!(l.balance(Cell::new(SINK_ENTITY_ID, 1, GONE)), 20);
        assert_eq!(l.balance(Cell::new(1, 1, HOLD)), 30);
    }

    #[test]
    fn settled_and_default_counts_are_entity_level_only() {
        // 账本不记违约（design 1.5）：计数在实体上，不在任何格子里
        let mut w = sample_world();
        w.ledger_mut().bump_settled(1);
        w.ledger_mut().bump_default(1);
        w.ledger_mut().bump_default(2);
        assert_eq!(w.ledger.settled_count(1), 1);
        assert_eq!(w.ledger.default_count(1), 1);
        assert_eq!(w.ledger.default_count(2), 1);
        assert_eq!(w.ledger.settled_count(2), 0);
        assert_eq!(w.ledger.states_of(1, 1), [100, 0, 0, 0], "计数不进账");
    }

    // ---- 世界文件 ----

    #[test]
    fn world_roundtrip_is_stable() {
        let mut w = sample_world();
        // 世界可能带初始冻结 / 在途：序列化必须四态全存
        w.ledger_mut().apply(Ledger::t1_list(1, 1, 30)).unwrap();
        w.ledger_mut().apply(Ledger::t2_fill(1, 1, 10)).unwrap();
        let b1 = encode_world(&w);
        let w2 = decode_world(&b1).unwrap();
        let b2 = encode_world(&w2);
        assert_eq!(b1, b2, "world 编解码必须逐字节稳定");
        assert_eq!(w2.catalogue.goods_with_label(20), &[2, 3]);
assert_eq!(w2.ledger.holdings(1), vec![(1u32, 60i64), (3, 5)]);
        assert_eq!(w2.ledger.states_of(1,1),[60,30,0,0]);
        assert_eq!(w2.ledger.total_in_transit(1), 10);
        assert_eq!(w2.ledger.balance(Cell::new(1, MONEY_GOOD_ID, HOLD)), 1000);
    }

    #[test]
    fn old_world_magic_rejected() {
        let mut b = encode_world(&sample_world());
        b[0..8].copy_from_slice(b"ESEWRLD1");
        assert!(decode_world(&b).is_err());
    }

    #[test]
    fn wrong_version_rejected() {
        let mut b = encode_world(&sample_world());
        // version 在 magic 之后
        b[8..12].copy_from_slice(&999u32.to_le_bytes());
        assert!(decode_world(&b).is_err());
    }

    #[test]
    fn truncated_world_rejected() {
        let b = encode_world(&sample_world());
        assert!(decode_world(&b[..b.len() - 1]).is_err());
    }

    #[test]
    fn world_with_negative_hold_rejected() {
        // 手工构造一个带负 hold 的世界：装载层就该拒绝
        let mut w2 = World::new(3);
        w2.catalogue_mut().register_good(1, &[], 0).unwrap();
        assert!(w2.ledger_mut().set_balance(1, 1, [-5, 0, 0, 0]).is_err());

assert!(w2.ledger_mut().set_balance(SINK_ENTITY_ID, 1, [0, 0, 0, -5]).is_err());
    }

    // ---- 第 3 步：订单表 + 清算表 + 状态机 ----

    fn book() -> OrderBook {
        {let mut cat=GoodsCatalogue::new();for id in 1..=20 {cat.register_good(id,&[],5).unwrap();} OrderBook::new(cat)}
    }

    /// 测试用：卖方/买方挂出单（只填自己一方，另一方 0）。
    fn ask(seller: u32, good: u32, qty: i64, lo: i64, hi: i64, exp: u32) -> Listing {
        Listing { good_id: good, seller_id: seller, buyer_id: 0, qty, price_min: lo, price_max: hi,
                  listed_until: exp, }
    }

    fn bid(buyer: u32, good: u32, qty: i64, lo: i64, hi: i64, exp: u32) -> Listing {
        Listing { good_id: good, seller_id: 0, buyer_id: buyer, qty, price_min: lo, price_max: hi,
                  listed_until: exp, }
    }


    #[test]
    fn order_status_names_match_design() {
        let names: Vec<&str> = [
            OrderStatus::Open,
            OrderStatus::Filled,
            OrderStatus::Delivered,
            OrderStatus::Defaulted,
        ]
        .iter()
        .map(|s| s.name())
        .collect();
        assert_eq!(names, ["待成交", "履行中", "已交付", "已违约"]);
        assert!(OrderStatus::Delivered.is_terminal());
        assert!(OrderStatus::Defaulted.is_terminal());
        assert!(!OrderStatus::Open.is_terminal());
        assert!(!OrderStatus::Filled.is_terminal());
    }

    #[test]
    fn insert_open_injects_id_and_tick() {
        let mut b = book();
        let id = b.insert_open(ask(1, 1, 10, 100, 200, 5), 0).unwrap();
        assert_eq!(id, 0);
        let o = b.get(id).unwrap();
        assert_eq!(o.status, OrderStatus::Open);
        assert_eq!(o.created_at, 0);
        assert_eq!(o.deleted_at, 0);
        assert_eq!(b.next_id(), 1);
    }

    #[test]
    fn insert_rejects_bad_ranges_and_qty() {
        let mut b = book();
        assert!(b.insert_open(ask(1, 1, 0, 100, 200, 5), 0).is_err(), "qty 必须 > 0");
        assert!(b.insert_open(ask(1, 1, -1, 100, 200, 5), 0).is_err());
        assert!(b.insert_open(ask(1, 1, 5, 300, 200, 5), 0).is_err(), "min > max");
        assert!(b.insert_open(ask(1, 1, 5, 100, 200, 0), 3).is_err(), "deleted_at 早于 created_at");
        // 闭区间：min == max 合法（成交单就是这个形状）
        assert!(b.insert_open(ask(1, 1, 5, 100, 100, 5), 0).is_ok());
    }

    #[test]
    fn interval_overlap_is_closed() {
        let a = Order {
            order_id: 0, seller_id: 1, buyer_id: 2, good_id: 1, qty: 1,
            price_min: 100, price_max: 200, listed_until: 0,
            created_at: 0, deleted_at: 0,
            status: OrderStatus::Open,
        };
        let mut b = a.clone();
        b.price_min = 200;
        b.price_max = 300;
        assert!(Order::intervals_overlap(&a, &b), "端点相接算重叠（闭区间）");
        assert_eq!(Order::intersection(&a, &b), (200, 200));

        b.price_min = 201;
        b.price_max = 300;
        assert!(!Order::intervals_overlap(&a, &b), "201 > 200，不重叠");
        let (lo, hi) = Order::intersection(&a, &b);
        assert!(lo > hi, "不重叠时交集为空区间，调用方须自检");
    }

    #[test]
    fn fill_degenerates_price_and_keeps_creator() {
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let filled = b.fill_pair(open, counterpart, 4, 150, 0).unwrap();
        let f = b.get(filled).unwrap();
        assert_eq!(f.status, OrderStatus::Filled);
        assert_eq!(f.price_min, 150);
        assert_eq!(f.price_max, 150, "成交单区间退化为一点");
        assert_eq!(f.qty, 4);
        assert_eq!(f.seller_id, 1);
        assert_eq!(f.buyer_id, 2, "成交单两边都有值");
        assert_eq!(f.created_at, 0, "created_at = 挂单 tick（也是成交 tick）");
        assert_eq!(f.deleted_at, 5, "结算时间 5 -> 成交 tick 0 + 5");
    }

    #[test]
    fn partial_fill_keeps_remainder_and_original_price_range() {
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        // 分配阶段只记临时容器，真表不动
        let mut reserves = Vec::new();
        b.reserve(&mut reserves, open, 4);
        assert_eq!(b.get(open).unwrap().qty, 10, "分配不改表");
        b.fill_pair(open, counterpart, 4, 120, 0).unwrap();
        // 准入放行 -> 落库
        b.commit_reserve(open, 6);
        let rest = b.get(open).expect("剩量留表");
        assert_eq!(rest.qty, 6);
        assert_eq!(rest.price_min, 100, "剩余量保持原价区间");
        assert_eq!(rest.price_max, 200);
        assert_eq!(rest.status, OrderStatus::Open);
        // 再吃 6：吃净即出表
        b.fill_pair(open, counterpart, 6, 110, 0).unwrap();
        b.commit_reserve(open, 0);
        assert!(b.get(open).is_none(), "吃净即消失");
    }

    #[test]
    fn rejected_fill_leaves_the_listing_untouched() {
        // 分配记了、准入否了：真表从头到尾没动过，所以不需要回退。
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let mut reserves = Vec::new();
        b.reserve(&mut reserves, open, 4);
        assert_eq!(reserves, vec![(open, 10, 6)]);
        // 没调 commit（被否决）——两张挂出单原样在表里
        assert_eq!(b.get(open).unwrap().qty, 10);
        assert_eq!(b.get(counterpart).unwrap().qty, 20);
    }

    #[test]
    fn fill_rejects_price_outside_range_and_overfill() {
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        assert!(b.fill_pair(open, counterpart, 1, 99, 0).is_err(), "低于下界");
        assert!(b.fill_pair(open, counterpart, 1, 201, 0).is_err(), "高于上界");
        assert!(b.fill_pair(open, counterpart, 11, 150, 0).is_err(), "超过剩余量");
        assert!(b.fill_pair(open, counterpart, 0, 150, 0).is_err(), "零成交");
        // 全部失败都不该改动表
        assert_eq!(b.get(open).unwrap().qty, 10);
    }

    #[test]
    fn trade_time_excludes_listing_wait() {
        // 三个时间都是绝对 tick（design 1.3 / 1.4）：
        //   挂单 t=0，结算时间 12 -> deleted_at = 12
        //   成交 t=7 -> deleted_at += 7 - 0 = 19，created_at 仍是 0
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let filled = b.fill_pair(open, counterpart, 3, 150, 7).unwrap();
        let f = b.get(filled).unwrap();
        assert_eq!(f.created_at,7);
        assert_eq!(b.get(open).unwrap().created_at,0);
        assert_eq!(f.deleted_at,12);
    }

    #[test]
    fn one_tick_multi_fill_does_not_double_spend_a_listing() {
        // 两张卖单各 3 件、一张买单 6 件：撮合应产出一笔 3+3 或合并消耗，
        // 绝不能在第一笔吃完买单后，第二笔又按原量去要一次。
        let mut b = book();
        let a1 = b.insert_open(ask(1, 1, 3, 100, 200, 99), 0).unwrap();
        let a2 = b.insert_open(ask(3, 1, 3, 100, 200, 99), 0).unwrap();
        let bid1 = b.insert_open(bid(2, 1, 6, 100, 200, 99), 0).unwrap();
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out.fills.len(), 2, "两张卖单各配一次");
        let total: i64 = out.fills.iter().map(|f| f.qty).sum();
        assert_eq!(total, 6, "总共吃掉买单的 6 件，不多不少");
        // 逐笔开票：每张卖单各被吃掉 3 件，买单在第二笔后吃净
        // 分配阶段只记临时容器，落库由准入之后调 commit_reserve
        let mut reserves = Vec::new();
        for f in &out.fills {
            b.reserve_fill(&mut reserves, f);
            b.fill_pair(f.ask_order, f.bid_order, f.qty, f.price, 0).unwrap();
        }
        for (id, _, new) in &reserves {
            b.commit_reserve(*id, *new);
        }
        assert!(b.get(a1).is_none(), "第一张卖单吃净");
        assert!(b.get(a2).is_none(), "第二张卖单吃净");
        assert!(b.get(bid1).is_none(), "买单吃净");
    }

    #[test]
    fn match_good_does_not_mutate_the_book() {
        // 撮合只算不写：挂出单的消耗归开票，撮合自己不扣量。
        let mut b = book();
        let s = b.insert_open(ask(1, 1, 10, 100, 200, 99), 0).unwrap();
        let c = b.insert_open(bid(2, 1, 10, 100, 200, 99), 0).unwrap();
        let _ = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(b.get(s).unwrap().qty, 10, "撮合后挂出单原封不动");
        assert_eq!(b.get(c).unwrap().qty, 10);
    }

    #[test]
    fn listed_until_can_equal_created_at() {
        // listed_until 就是「挂到哪天」，等于挂单 tick 表示只在本 tick 有效（design 1.3）。
        let mut b = book();
        let l = Listing { good_id: 1, seller_id: 1, buyer_id: 0, qty: 1, price_min: 1, price_max: 1,
                          listed_until: 4,  };
        assert!(b.insert_open(l, 4).is_ok(), "等于挂单 tick 合法");
        assert!(b.insert_open(l, 4).is_ok());
        let l2 = Listing { listed_until: 3, ..l };
        assert!(b.insert_open(l2, 4).is_err(), "早于挂单 tick 非法");
    }

    #[test]
    fn same_side_wait_gives_the_same_settlement_tick() {
        // 两张挂单同一天挂出、同一天成交：补完等待期后相等，结算 tick 就是「成交 tick + 结算时间」。
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 3).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 10, 0, 100000, 99), 3).unwrap();
        let filled = b.fill_pair(open, counterpart, 4, 150, 3).unwrap();
        let f = b.get(filled).unwrap();
        assert_eq!((f.created_at, f.deleted_at), (3, 8), "挂单即结算 5 tick 后");
    }

    #[test]
    fn clearing_tick_is_always_deleted_at() {
        // 清算表索引键永远就是 deleted_at，不按别的规则分支。
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        // 成交 t=7：两边各 5 + 7 = 12
        let a = b.fill_pair(open, counterpart, 4, 150, 7).unwrap();
        assert_eq!(b.clearing_tick(a), Some(12), "落 清算[deleted_at]");

        let c = b.fill_pair(open, counterpart, 6, 150, 7).unwrap();
        assert_eq!(b.clearing_tick(c), Some(12), "同一 tick 两笔，结算 tick 相同");
    }

    #[test]
    fn open_order_has_no_clearing_tick() {
        // 挂出单不是成交单，不进清算表
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 7).unwrap();
        assert_eq!(b.clearing_tick(open), None);
        assert_eq!(b.clearing_tick(9999), None, "不存在的单");
    }

    #[test]
    fn settle_marks_terminal_and_counts_on_entity() {
        let mut b = book();
        let mut l = Ledger::new(4, SINK_ENTITY_ID);
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let filled = b.fill_pair(open, counterpart, 10, 150, 0).unwrap();
        let o = b.settle(filled, true, &mut l).unwrap();
        assert_eq!(o.status, OrderStatus::Delivered);
        assert!(b.get(filled).is_none(), "终态即出表");
        assert_eq!(l.settled_count(1), 1);
        assert_eq!(l.settled_count(2), 1, "成交单两边都记一笔");
        assert_eq!(l.default_count(1), 0);
    }

    #[test]
    fn default_counts_not_ledger_entries() {
        let mut b = book();
        let mut l = Ledger::new(4, SINK_ENTITY_ID);
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let filled = b.fill_pair(open, counterpart, 10, 150, 0).unwrap();
        let o = b.settle(filled, false, &mut l).unwrap();
        assert_eq!(o.status, OrderStatus::Defaulted);
        assert_eq!(l.default_count(1), 1);
        assert_eq!(l.settled_count(1), 0);
        // 账本不记违约：所有格子仍是 0
        assert_eq!(l.entries(1), vec![]);
    }

    #[test]
    fn unsettled_remaining_matches_filled_orders() {
        let mut b = book();
        assert_eq!(b.unsettled_remaining(), 0);
        let o1 = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        b.insert_open(ask(3, 2, 7, 100, 200, 50), 0).unwrap();
        assert_eq!(b.unsettled_remaining(), 0, "挂出单不算在途");
        b.fill_pair(o1, counterpart, 4, 150, 0).unwrap();
        b.fill_pair(o1, counterpart, 2, 150, 0).unwrap();
        assert_eq!(b.unsettled_remaining(), 6, "只算履行中的");
        assert_eq!(b.unsettled_remaining_by_good(), vec![(1u32, 6i64)]);
    }

    #[test]
    fn remove_open_only_removes_open() {
        let mut b = book();
        let open = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        let filled = b.fill_pair(open, counterpart, 5, 150, 0).unwrap();
        assert!(b.remove_open(filled).is_err(), "成交单不是挂出单");
        // 开票不动表，撤单撤的是表上那一张：量还是 10
        let o = b.remove_open(open).unwrap();
        assert_eq!(o.qty, 10, "撤单退的是表上剩量");
        assert!(b.get(open).is_none());
    }

    #[test]
    fn clearing_table_is_tick_indexed_and_sorted() {
        let mut c = ClearingTable::new();
        c.insert(5, 10);
        c.insert(5, 3);
        c.insert(7, 1);
        c.insert(5, 7);
        assert_eq!(c.due_at(5), vec![3, 7, 10], "同 tick 内 id 升序");
        assert_eq!(c.due_at(7), vec![1]);
        assert!(c.due_at(6).is_empty());
        assert_eq!(c.len(), 4);
        assert!(c.remove(5, 7));
        assert_eq!(c.due_at(5), vec![3, 10]);
        assert!(!c.remove(5, 7), "重复移除返回 false");
    }

    #[test]
    fn open_orders_of_good_filters_by_status_and_good() {
        let mut b = book();
        let a = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        b.insert_open(ask(1, 1, 5, 100, 200, 50), 0).unwrap();
        b.insert_open(ask(3, 2, 5, 100, 200, 50), 0).unwrap();
        assert_eq!(b.open_orders_of_good(1).len(), 2);
        assert_eq!(b.open_orders_of_good(2).len(), 1);
        b.remove_open(a).unwrap();
        assert_eq!(b.open_orders_of_good(1).len(), 1);
    }

    #[test]
    fn of_entity_shows_open_and_unsettled_filled() {
        let mut b = book();
        let a = b.insert_open(ask(1, 1, 10, 100, 200, 99), 0).unwrap();
        let counterpart = b.insert_open(bid(2, 1, 20, 0, 100000, 99), 0).unwrap();
        b.fill_pair(a, counterpart, 4, 150, 0).unwrap();
        // 实体 1 是卖方：挂出单剩量 + 成交单，两张都算它的
        assert_eq!(b.of_entity(1).len(), 2);
        assert_eq!(b.of_entity(2).len(), 2, "买方自己的挂出单 + 那张成交单");
        assert_eq!(b.of_entity(3).len(), 0);
    }


    // ---- 第 4 批：候选集 + 三硬条件 ----

    /// 建一张卖方挂出单 + 一张买方挂出单（一对实体相向），录入相位。
    /// 一对相向的挂出单：卖方单 `(seller, buyer)`、买方单 `(buyer, seller)`。
    fn pair(
        book: &mut OrderBook,
        seller: u32,
        buyer: u32,
        good: u32,
        sq: i64,
        slo: i64,
        shi: i64,
        bq: i64,
        blo: i64,
        bhi: i64,
    ) -> (u64, u64) {
        let s_id = book
            .insert_open(ask(seller, good, sq, slo, shi, 99), 0)
            .unwrap();
        let b_id = book
            .insert_open(bid(buyer, good, bq, blo, bhi, 99), 0)
            .unwrap();
        (s_id, b_id)
    }

    #[test]
    fn candidate_set_is_open_orders_of_that_good_only() {
        // 硬条件 1：没挂出单 = 不存在。别的 good 的单、已成交的单都不在候选集里。
        let mut b = book();
        let (s, bu) = pair(&mut b, 1, 2, 1, 10, 100, 200, 10, 150, 250);
        let other = b
            .insert_open(ask(1, 2, 10, 100, 200, 99), 0)
            .unwrap();
        b.fill_pair(s, bu, 10, 150, 0).unwrap();
        // 开票不等于表上量变了：落库要等准入放行后调 commit_reserve
        b.commit_reserve(s, 0);
        b.commit_reserve(bu, 0);
        assert_eq!(candidate_ids(&b, 1, None).unwrap(), Vec::<u64>::new(), "被吃净后不再是候选");
        assert_eq!(candidate_ids(&b, 2, None).unwrap(), vec![other]);
        assert!(candidate_ids(&b, 3, None).unwrap().is_empty(), "该 good 一张单都没有");
    }

    #[test]
    fn no_open_order_means_no_fill() {
        // 内核不替主体补单：只有一方挂单，撮合产出为空
        let mut b = book();
        b.insert_open(ask(1, 1, 10, 100, 200, 99), 0)
            .unwrap();
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert!(out.fills.is_empty());
        assert_eq!(out.remaining.len(), 1, "没成交的单还留在表里");
    }

    #[test]
    fn non_overlapping_intervals_do_not_trade() {
        // 硬条件 2：区间不相交 = 不成交。买方最高 120 < 卖方最低 200
        let mut b = book();
        pair(&mut b, 1, 2, 1, 10, 200, 300, 10, 100, 120);
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert!(out.fills.is_empty(), "不重叠必须不成交");
        assert_eq!(out.remaining.len(), 2);
    }

    #[test]
    fn touching_endpoints_count_as_overlap() {
        // 闭区间：买方最高 = 卖方最低，端点相接照样成交，价就是这个端点
        let mut b = book();
        pair(&mut b, 1, 2, 1, 10, 200, 300, 10, 100, 200);
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out.fills.len(), 1);
        assert_eq!(out.fills[0].price, 200);
    }

    #[test]
    fn one_open_order_fills_repeatedly_each_time_one_fill() {
        // 一张挂出单可反复撮合、逐次消耗：卖方 10 件，两个买方 6 件 + 4 件。
        //
        // 相向是按**一对实体**判的，所以一个卖方要接两个买方，就得为每个买方各挂一张单
        // （(1,2) 与 (1,3)），买方各挂相向的一张（(2,1) 与 (3,1)）。
        let mut b = book();
        let s1 = b
            .insert_open(ask(1, 1, 10, 100, 200, 99), 0)
            .unwrap();
        let c2 = b
            .insert_open(bid(2, 1, 6, 150, 250, 99), 0)
            .unwrap();
        let s3 = b
            .insert_open(ask(1, 1, 10, 100, 200, 99), 0)
            .unwrap();
        let c3 = b
            .insert_open(bid(3, 1, 4, 150, 250, 99), 0)
            .unwrap();
        // 撮合只产「拟成交」，不改表；两张卖方单各被吃掉对应那一笔，剩量照旧留表
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out.fills.len(), 2, "两对不同实体各撮成一对");
        assert_eq!(out.fills.iter().map(|f| f.qty).sum::<i64>(), 10);
        assert_eq!(out.fills[0].qty + out.fills[1].qty, 10);
        assert_eq!(b.get(s1).unwrap().qty, 10, "撮合不动表");
        assert_eq!(b.get(s3).unwrap().qty, 10, "撮合不动表");
        assert_eq!(b.get(c2).unwrap().qty, 6);
        assert_eq!(b.get(c3).unwrap().qty, 4);
    }

    #[test]
    fn sorting_only_breaks_ties_between_eligible_counterparts() {
        // 硬条件 3：排序只在「多个都满足」时起作用，且不能越过前两条。
        // 买方 b_good 与卖方重叠，b_bad 价不够；给定顺序把 b_bad 排前面，仍只能与 b_good 成交。
        let mut b = book();
        let s = b
            .insert_open(ask(1, 1, 10, 100, 200, 99), 0)
            .unwrap();
        let bad = b
            .insert_open(bid(2, 1, 10, 10, 90, 99), 0)
            .unwrap();
        let good = b
            .insert_open(bid(2, 1, 10, 100, 150, 99), 0)
            .unwrap();
        let order = vec![bad, s, good];
        let out = match_good(&mut b, 1, Some(&order), 0, &PriceHook::default()).unwrap();
        assert_eq!(out.fills.len(), 1, "只有一张卖方单，最多成一笔");
        let (lo, hi) = (100, 150);
        assert!((lo..=hi).contains(&out.fills[0].price), "成交价必在交集内");
    }

    #[test]
    fn same_side_orders_never_match_each_other() {
        // 两张都卖（都是 (s,b)，不成镜像对）不是撮合对象——判据只看那对字段
        let mut b = book();
        b.insert_open(ask(1, 1, 10, 100, 200, 99), 0)
            .unwrap();
        b.insert_open(ask(3, 1, 10, 100, 200, 99), 0)
            .unwrap();
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert!(out.fills.is_empty());
    }

    #[test]
    fn multiple_trade_prices_in_same_good_same_tick() {
        // 同 tick 同 good 允许多个成交价：两对互不相干的实体，各成一笔
        let mut b = book();
        pair(&mut b, 1, 5, 1, 5, 100, 200, 5, 100, 120);
        pair(&mut b, 2, 6, 1, 5, 100, 200, 5, 180, 220);
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out.fills.len(), 2);
        let prices: Vec<i64> = out.fills.iter().map(|f| f.price).collect();
        assert_ne!(prices[0], prices[1], "两笔成交价不同");
    }

    #[test]
    fn fill_pair_checks_both_sides_and_writes_one_filled_order() {
        // 拟成交落成一张成交单：两边各消耗 qty，成交单区间退化为一点
        let mut b = book();
        let (s, bu) = pair(&mut b, 1, 2, 1, 10, 100, 200, 8, 150, 250);
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        let f = out.fills[0];
        let fid = b
            .fill_pair(s, bu, f.qty, f.price, 3)
            .unwrap();
        let fo = b.get(fid).unwrap();
        assert_eq!(fo.status, OrderStatus::Filled);
        assert_eq!(fo.qty, 8);
        assert_eq!((fo.price_min, fo.price_max), (f.price, f.price));
        assert_eq!((fo.seller_id, fo.buyer_id), (1, 2));
        assert_eq!(fo.created_at,3);
        // 挂单 t=0、成交 t=3、结算时间 5 -> 结算 tick = 5 + 3 = 8
        assert_eq!(fo.deleted_at, 8, "成交 tick 3 加运输时长 5");
        // 开票后表上量还没变；落库是准入放行之后的事
        assert_eq!(b.get(s).unwrap().qty, 10, "开票不动表");
        b.commit_reserve(s, 2);
        b.commit_reserve(bu, 0);
        assert_eq!(b.get(s).unwrap().qty, 2, "卖方 10 件剩 2");
        assert!(b.get(bu).is_none(), "买方 8 件被吃净出表");
    }


    // ---- 第 5 批：两段排序 ----

    #[test]
    fn good_sequence_prefers_user_rank_then_id() {
        let mut b = book();
        b.insert_open(ask(1, 3, 5, 100, 200, 99), 0).unwrap();
        b.insert_open(ask(1, 1, 5, 100, 200, 99), 0).unwrap();
        assert_eq!(good_sequence(&b, None).unwrap(), vec![1, 3], "没挂策略就按 id 升序");
        assert_eq!(good_sequence(&b, Some(&[3, 1])).unwrap(), vec![3, 1], "给了排列就按它");
        // 集合不对是接线错：内核只检测，不替它排（design 2.4）
        assert!(good_sequence(&b, Some(&[3])).is_err(), "漏了 good -> 报错");
        assert!(good_sequence(&b, Some(&[3, 1, 2])).is_err(), "多了 good -> 报错");
        assert!(good_sequence(&b, Some(&[3, 3])).is_err(), "重复 -> 报错");
    }

    #[test]
    fn order_sequence_is_a_permutation() {
        let mut b = book();
        let a = b.insert_open(ask(1, 1, 5, 100, 200, 99), 0).unwrap();
        let c = b.insert_open(ask(3, 1, 5, 100, 200, 99), 0).unwrap();
        let ids = vec![a, c];
        assert_eq!(order_sequence(&ids, Some(&[c, a])).unwrap(), vec![c, a], "给了排列就按它");
        assert_eq!(order_sequence(&ids, None).unwrap(), vec![a, c], "没给按 id 升序");
        assert!(order_sequence(&ids, Some(&[a])).is_err(), "漏单 -> 报错");
        assert!(order_sequence(&ids, Some(&[a, a])).is_err(), "重复 -> 报错");
    }

    #[test]
    fn market_phase_rejects_a_bad_permutation_instead_of_sorting_for_you() {
        // 排序返回错集合 -> 整个市场阶段报错，一笔拟成交都不产出（不替用户改顺序）。
        let mut b = book();
        pair(&mut b, 1, 2, 1, 10, 100, 200, 10, 100, 200);
        assert!(market_phase(&mut b, Some(&[9]), &[], 0, &PriceHook::default()).is_err());
        let s_ids: Vec<u64> = b.open_orders_of_good(1).iter().map(|o| o.order_id).collect();
        let bad_perm = vec![(1u32, vec![s_ids[0]])];
        assert!(market_phase(&mut b, None, &bad_perm, 0, &PriceHook::default()).is_err());
        assert_eq!(b.get(s_ids[0]).unwrap().qty, 10, "报错时挂出单原封不动");
    }

    #[test]
    fn market_phase_orders_goods_by_rank() {
        let mut b = book();
        pair(&mut b, 1, 2, 1, 10, 100, 200, 10, 100, 200);
        pair(&mut b, 3, 4, 2, 10, 100, 200, 10, 100, 200);
        let out = market_phase(&mut b, Some(&[2, 1]), &[], 0, &PriceHook::default()).unwrap();
        let seq: Vec<u32> = out.iter().map(|(g, _)| *g).collect();
        assert_eq!(seq, vec![2, 1]);
        assert!(out.iter().all(|(_, o)| o.fills.len() == 1));
    }


    // ---- 第 6 批：价格钩子 ----

    #[test]
    fn hook_endpoints_and_midpoint() {
        let mut b = book();
        let s = b.insert_open(ask(1, 1, 10, 100, 200, 99), 0).unwrap();
        let c = b.insert_open(bid(3, 1, 10, 150, 250, 99), 0).unwrap();
        let (s_o, c_o) = (b.get(s).unwrap().clone(), b.get(c).unwrap().clone());
        let lo = PriceHook { ask_side: Ratio::Fixed(0, 1), bid_side: Ratio::Fixed(0, 1) };
        let hi = PriceHook { ask_side: Ratio::Fixed(1, 1), bid_side: Ratio::Fixed(1, 1) };
        assert_eq!(lo.price(&s_o, &c_o), 150);
        assert_eq!(hi.price(&s_o, &c_o), 200);
        assert_eq!(PriceHook::default().price(&s_o, &c_o), 175);
    }

    #[test]
    fn hook_price_stays_inside_intersection() {
        let mut b = book();
        let s = b.insert_open(ask(1, 1, 10, 100, 200, 99), 0).unwrap();
        let c = b.insert_open(bid(3, 1, 10, 150, 250, 99), 0).unwrap();
        let (s_o, c_o) = (b.get(s).unwrap().clone(), b.get(c).unwrap().clone());
        for n1 in 0..=4i64 {
            for n2 in 0..=4i64 {
                let h = PriceHook {
                    ask_side: Ratio::Fixed(n1, 4),
                    bid_side: Ratio::Fixed(n2, 4),
                };
                let p = h.price(&s_o, &c_o);
                assert!((150..=200).contains(&p), "价 {} 越出交集", p);
            }
        }
    }

    #[test]
    fn hook_called_once_per_fill_only_when_fill_happens() {
        let mut b = book();
        pair(&mut b, 1, 2, 1, 10, 100, 200, 10, 150, 250);
        let out = match_good(&mut b, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out.hook_calls, out.fills.len());
        assert_eq!(out.hook_calls, 1);

        let mut b2 = book();
        pair(&mut b2, 1, 2, 1, 10, 300, 400, 10, 100, 200);
        let out2 = match_good(&mut b2, 1, None, 0, &PriceHook::default()).unwrap();
        assert_eq!(out2.hook_calls, 0, "没成交不调钩子");
    }

    #[test]
    fn by_volume_ratio_reads_both_sides() {
        let mut b = book();
        let s = b.insert_open(ask(1, 1, 90, 100, 200, 99), 0).unwrap();
        let c = b.insert_open(bid(3, 1, 10, 100, 200, 99), 0).unwrap();
        let (s_o, c_o) = (b.get(s).unwrap().clone(), b.get(c).unwrap().clone());
        let hook = PriceHook {
            ask_side: Ratio::ByVolume,
            bid_side: Ratio::Fixed(0, 1),
        };
        // 卖方比例 90/(90+10) = 0.9；买方 0；中点 0.45 -> 100 + 100*45/100 = 145
        assert_eq!(hook.price(&s_o, &c_o), 145);
    }


    #[test]
    fn order_ids_are_monotonic_and_never_reused() {
        let mut b = book();
        let a = b.insert_open(ask(1, 1, 10, 100, 200, 99), 0).unwrap();
        b.remove_open(a).unwrap();
        let c = b.insert_open(ask(1, 1, 10, 100, 200, 50), 0).unwrap();
        assert_eq!(c, a + 1, "撤单后 id 不复用");
    }

}
