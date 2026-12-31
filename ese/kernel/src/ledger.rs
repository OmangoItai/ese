use crate::{MONEY_GOOD_ID, SINK_ENTITY_ID, USER_GOOD_ID_START};
// ---------- 账本：三态 + 五个搬运模板（design 1.5） ----------
//
// 账本只回答「某样东西现在在谁手里、处于什么状态」。
// 全系统只有一种写操作：把同一笔量从一个格子搬到另一个格子。没有别的写入路径。
//
// 内部布局（实现层自由，design 0.4）：
//   Vec<Row>，下标 = entity_id；Row 内是按 good_id 升序的 (good_id -> [i64; 3]) 映射，
//   三元组下标即 State。稀疏，零余额不留条目（与 1.2「库存 = hold 态视图」口径一致）。
//   排序/索引结构不进文档，这里用二分查找的有序数组：查询 O(log n)，插入成本可控。
//
// 货币用 good_id = 0，与用户商品共用同一 key 空间。

/// 态下标。design 1.4 定下的三个名字，顺序即此处的排列顺序，不新增、不重排。
pub const HOLD: u8 = 0;

pub const IN_TRANSIT: u8 = 1;
pub const GONE: u8 = 2;

/// 态名（对外暴露用；内核内部只认下标）。
pub const STATE_NAMES: [&str; 3] = ["hold", "in_transit", "gone"];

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
    pub state: u8,
}

impl Cell {
    pub fn new(entity_id: u32, good_id: u32, state: u8) -> Self {
        Cell {
            entity_id,
            good_id,
            state,
        }
    }
}

/// 同物搬运两端，生产投入和入库单独核算。
#[derive(Clone, Copy, Debug)]
pub struct Move {
    pub kind: &'static str,
    pub from: Cell,
    pub to: Cell,
    pub qty: i64,
    pub good_id: u32,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
struct Slot {
    good_id: u32,
    bal: [i64; 3],
}

impl Slot {
    fn is_empty(&self) -> bool {
        self.bal.iter().all(|&b| b == 0)
    }
}

/// 账本：实体 -> 物 -> 三态。
#[derive(Clone, Debug, Default)]
pub struct Ledger {
    // 汇点按商品 ID 独立索引。rows 中保留空占位，线格式仍是单一升序行。
    transit: std::collections::BTreeMap<u32, [i64; 3]>,
    /// 下标 = entity_id；每行是按 good_id 升序的 Slot。
    rows: Vec<Vec<Slot>>,

    settled_count: Vec<u64>,

    /// sink 实体 id（gone 只增不减）。
    sink: u32,
    /// 累计搬运笔数（供报告 / 调试；不参与结果）。
    move_count: u64,
}

#[derive(serde::Deserialize)]
struct LedgerWire {
    rows: Vec<Vec<Slot>>,
    settled_count: Vec<u64>,
    sink: u32,
    move_count: u64,
}
impl<'de> serde::Deserialize<'de> for Ledger {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        let LedgerWire {
            mut rows,
            settled_count,
            sink,
            move_count,
        } = LedgerWire::deserialize(d)?;
        let row = rows
            .get_mut(sink as usize)
            .ok_or_else(|| serde::de::Error::custom("汇点主体越界"))?;
        if row.windows(2).any(|p| p[0].good_id >= p[1].good_id) || row.iter().any(Slot::is_empty) {
            return Err(serde::de::Error::custom("存档账本行无效"));
        }
        let transit = std::mem::take(row)
            .into_iter()
            .map(|s| (s.good_id, s.bal))
            .collect();
        Ok(Self {
            rows,
            settled_count,
            sink,
            move_count,
            transit,
        })
    }
}
// 完整快照和 P0 局部读取共用同一行格式。汇点逐格输出，无须复制整个索引。
struct WireRow<'a>(&'a Ledger, usize);
impl serde::Serialize for WireRow<'_> {
    fn serialize<S: serde::Serializer>(&self, out: S) -> Result<S::Ok, S::Error> {
        if self.1 == self.0.sink as usize {
            out.collect_seq(
                self.0
                    .transit
                    .iter()
                    .map(|(&good_id, &bal)| Slot { good_id, bal }),
            )
        } else {
            out.collect_seq(&self.0.rows[self.1])
        }
    }
}
impl serde::Serialize for Ledger {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeStruct;
        struct Rows<'a>(&'a Ledger);
        impl serde::Serialize for Rows<'_> {
            fn serialize<T: serde::Serializer>(&self, s: T) -> Result<T::Ok, T::Error> {
                s.collect_seq((0..self.0.rows.len()).map(|i| WireRow(self.0, i)))
            }
        }
        let mut w = s.serialize_struct("Ledger", 4)?;
        w.serialize_field("rows", &Rows(self))?;
        w.serialize_field("settled_count", &self.settled_count)?;
        w.serialize_field("sink", &self.sink)?;
        w.serialize_field("move_count", &self.move_count)?;
        w.end()
    }
}
impl Ledger {
    pub fn new(n_entities: u32, sink: u32) -> Self {
        Ledger {
            transit: Default::default(),
            rows: vec![Vec::new(); n_entities as usize],
            settled_count: vec![0; n_entities as usize],

            sink,
            move_count: 0,
        }
    }

    pub fn n_entities(&self) -> u32 {
        self.rows.len() as u32
    }

    #[allow(dead_code)] // Python 绑定按主体直接定位 v9 账本行
    pub(crate) fn wire_row(&self, index: usize) -> Option<impl serde::Serialize + '_> {
        self.rows.get(index).map(|_| WireRow(self, index))
    }

    pub(crate) fn validate_layout(&self) -> Result<(), String> {
        if self.sink != crate::SINK_ENTITY_ID
            || self.settled_count.len() != self.rows.len()
            || self.rows.iter().any(|row| {
                row.iter().any(Slot::is_empty)
                    || row
                        .windows(2)
                        .any(|pair| pair[0].good_id >= pair[1].good_id)
            })
        {
            return Err("存档账本行或交付计数无效".into());
        }
        Ok(())
    }

    pub fn move_count(&self) -> u64 {
        self.move_count
    }

    pub fn settled_count(&self, entity_id: u32) -> u64 {
        self.settled_count
            .get(entity_id as usize)
            .copied()
            .unwrap_or(0)
    }

    fn next_settled(&self, id: u32) -> Result<u64, String> {
        self.settled_count
            .get(id as usize)
            .ok_or("结算主体越界")?
            .checked_add(1)
            .ok_or_else(|| "交付计数溢出".into())
    }

    pub fn bump_settled(&mut self, entity_id: u32) -> Result<(), String> {
        self.settled_count[entity_id as usize] = self.next_settled(entity_id)?;
        Ok(())
    }

    pub(crate) fn record_delivery(&mut self, seller: u32, buyer: u32) -> Result<(), String> {
        let a = self.next_settled(seller)?;
        let b = self.next_settled(buyer)?;
        self.settled_count[seller as usize] = a;
        self.settled_count[buyer as usize] = b;
        Ok(())
    }

    // ---- 读 ----

    /// 单格余额。不存在即 0。
    pub fn balance(&self, cell: Cell) -> i64 {
        self.states_of(cell.entity_id, cell.good_id)[cell.state as usize]
    }
    pub fn states_of(&self, entity_id: u32, good_id: u32) -> [i64; 3] {
        if entity_id == self.sink {
            return self.transit.get(&good_id).copied().unwrap_or_default();
        }
        let Some(row) = self.rows.get(entity_id as usize) else {
            return [0; 3];
        };
        match row.binary_search_by_key(&good_id, |s| s.good_id) {
            Ok(pos) => row[pos].bal,
            Err(_) => [0; 3],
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
            .filter(|s| s.good_id != MONEY_GOOD_ID && s.bal[HOLD as usize] != 0)
            .map(|s| (s.good_id, s.bal[HOLD as usize]))
            .collect()
    }

    /// 全局在途总量（A3 用，按物）。design 1.6：在途 = Σ(所有实体, g, in_transit)。
    pub fn total_in_transit(&self, good_id: u32) -> i64 {
        self.states_of(self.sink, good_id)[IN_TRANSIT as usize]
    }

    /// 成本 O(实体数)，本步只在验收里用；A2 全表检查在第 6 步接。
    pub fn total_in_circulation(&self, good_id: u32) -> i128 {
        i128::from(self.total_in_transit(good_id))
            + self
                .rows
                .iter()
                .map(
                    |row| match row.binary_search_by_key(&good_id, |s| s.good_id) {
                        Ok(pos) => {
                            row[pos].bal[HOLD as usize] as i128
                                + row[pos].bal[IN_TRANSIT as usize] as i128
                        }
                        Err(_) => 0,
                    },
                )
                .sum::<i128>()
    }

    /// 已出现的 good_id 全集（升序、去重）。A2 / A3 需要遍历「所有物」。
    pub fn good_ids(&self) -> Vec<u32> {
        let mut out: Vec<u32> = self
            .rows
            .iter()
            .flat_map(|r| r.iter().map(|s| s.good_id))
            .collect();
        out.extend(self.transit.keys().copied());
        out.sort_unstable();
        out.dedup();
        out
    }

    /// 用于世界文件序列化与调试。
    pub fn entries(&self, entity_id: u32) -> Vec<(u32, [i64; 3])> {
        if entity_id == self.sink {
            return self.transit.iter().map(|(&g, &b)| (g, b)).collect();
        }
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
        if good_id == 1 || entity_id == self.sink {
            return Err("非法资产或持有者".into());
        }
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
        self.balance_raw(Cell::new(entity_id, good_id, HOLD))
            .checked_add(qty)
            .ok_or("初值溢出")?;
        self.write_raw(Cell::new(entity_id, good_id, HOLD), qty);
        {
            self.check_non_negative(Cell::new(entity_id, good_id, HOLD))?;
        }
        Ok(())
    }

    /// 装载期直接设一个格子的三态。**只给世界文件解码用**，运行期写必须走 `apply`。
    /// 这里仍做 A4 检查：世界文件不能带出负余额（含 gone 与 sink）。
    #[doc(hidden)]
    pub fn set_balance(
        &mut self,
        entity_id: u32,
        good_id: u32,
        bal: [i64; 3],
    ) -> Result<(), String> {
        if good_id == 1
            || (entity_id == self.sink && bal[HOLD as usize] != 0)
            || (entity_id != self.sink
                && (bal[IN_TRANSIT as usize] != 0 || bal[GONE as usize] != 0))
        {
            return Err("非法账格".into());
        }
        if entity_id as usize >= self.rows.len() {
            return Err(format!("entity_id {} 越界", entity_id));
        }
        for (state, &v) in bal.iter().enumerate() {
            if v < 0
                || (state == GONE as usize
                    && v < self.balance_raw(Cell::new(entity_id, good_id, GONE)))
            {
                return Err(format!(
                    "世界装载拒绝负余额：entity {} good {} state {} = {}",
                    entity_id, good_id, STATE_NAMES[state], v
                ));
            }
        }
        if entity_id == self.sink {
            if bal == [0; 3] {
                self.transit.remove(&good_id);
            } else {
                self.transit.insert(good_id, bal);
            }
            return Ok(());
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

    /// 每次写入检查 A4，debug 另核对搬运前后的两格之和（A1）。
    ///
    /// A1 的精确口径（design 1.6）：搬运前后 `Σ(出方格) + Σ(入方格)` 相等。
    /// 出方格减 qty、入方格加 qty，所以搬完两边之和天然不变——除非搬错格子或搬错量。
    /// 因此 A1 实现成「先算出两格的旧值，搬完再核对两格新值之和 == 旧值之和」，
    /// 比较的是**实际落盘的值**，不是我当时想写的值：任何漏写、写错位置都会被它抓住。
    pub fn apply(&mut self, m: Move) -> Result<(), MoveError> {
        if m.good_id == 1
            || [m.from, m.to]
                .iter()
                .any(|c| (c.entity_id == self.sink) == (c.state == HOLD))
        {
            return Err(MoveError {
                kind: m.kind,
                detail: "非法账格".into(),
            });
        }
        if m.qty < 0 {
            return Err(MoveError {
                kind: m.kind,
                detail: format!("qty 必须 >= 0，收到 {}", m.qty),
            });
        }
        if m.from.good_id != m.good_id || m.to.good_id != m.good_id {
            return Err(MoveError {
                kind: m.kind,
                detail: format!(
                    "搬运两端物不一致：move.good {} / from {} / to {}",
                    m.good_id, m.from.good_id, m.to.good_id
                ),
            });
        }
        let n = self.rows.len() as u32;
        if m.from.entity_id >= n || m.to.entity_id >= n {
            return Err(MoveError {
                kind: m.kind,
                detail: format!(
                    "实体越界：from {} / to {} / n_entities {}",
                    m.from.entity_id,
                    m.to.entity_id,
                    self.rows.len()
                ),
            });
        }
        if m.from.state > GONE || m.to.state > GONE {
            return Err(MoveError {
                kind: m.kind,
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
        if m.from.state == GONE
            || (m.to.state == GONE && m.to.entity_id != self.sink)
            || before_to.checked_add(m.qty).is_none()
            || before_from < m.qty
        {
            return Err(MoveError {
                kind: m.kind,
                detail: format!(
                    "A4 非负或累计约束失败 entity {} good {} 余额 {} qty {}",
                    m.from.entity_id, m.good_id, before_from, m.qty
                ),
            });
        }
        let move_count = self.move_count.checked_add(1).ok_or_else(|| MoveError {
            kind: m.kind,
            detail: "搬运计数溢出".into(),
        })?;
        // ---- 写两格 ----
        self.write_raw(m.from, -m.qty);
        self.write_raw(m.to, m.qty);

        // ---- A1 后值：实际落盘的两格之和必须与之前相等 ----
        #[cfg(debug_assertions)]
        self.check_move_sum(m, before_from, before_to)?;

        // ---- A4：每次写后两格都非负，包括 gone 与 sink ----
        {
            for cell in [m.from, m.to] {
                if let Err(detail) = self.check_non_negative(cell) {
                    // 回滚到搬运前。
                    self.write_raw(m.from, m.qty);
                    self.write_raw(m.to, -m.qty);
                    return Err(MoveError {
                        kind: m.kind,
                        detail,
                    });
                }
            }
        }

        self.move_count = move_count;
        Ok(())
    }

    #[cfg(debug_assertions)]
    fn check_move_sum(
        &mut self,
        m: Move,
        before_from: i64,
        before_to: i64,
    ) -> Result<(), MoveError> {
        let after_from = self.balance_raw(m.from);
        let after_to = self.balance_raw(m.to);
        let before_sum = before_from as i128 + before_to as i128;
        let after_sum = after_from as i128 + after_to as i128;
        if before_sum == after_sum {
            return Ok(());
        }
        // 漏写或错量时，反向搬运原定数量无法恢复实际的两格余额。
        self.write_raw(m.from, before_from - after_from);
        if m.from != m.to {
            self.write_raw(m.to, before_to - after_to);
        }
        Err(MoveError {
            kind: m.kind,
            detail: format!(
                "A1 搬运不变量失败：{before_from} + {before_to} = {before_sum} 变为 {after_from} + {after_to} = {after_sum}（good {}, qty {}）",
                m.good_id, m.qty
            ),
        })
    }

    /// A4 检查每个账格，包括 sink。
    /// 例外是**列举的**，不是范围的（design 1.6）。
    fn check_non_negative(&self, cell: Cell) -> Result<(), String> {
        let v = self.balance_raw(cell);
        if v < 0 {
            return Err(format!(
                "A4 非负失败：entity {} good {} state {} 余额 {} < 0",
                cell.entity_id, cell.good_id, STATE_NAMES[cell.state as usize], v
            ));
        }
        Ok(())
    }

    fn balance_raw(&self, cell: Cell) -> i64 {
        self.balance(cell)
    }

    pub(crate) fn slots(&self) -> impl Iterator<Item = (u32, u32, &[i64; 3])> {
        self.transit.iter().map(|(&g, b)| (self.sink, g, b)).chain(
            self.rows.iter().enumerate().flat_map(|(e, row)| {
                row.iter()
                    .map(move |slot| (e as u32, slot.good_id, &slot.bal))
            }),
        )
    }

    // 生产只改变一个主体的持有量，不是同物搬运。
    pub(crate) fn change_inventory(
        &mut self,
        entity: u32,
        good: u32,
        delta: i64,
    ) -> Result<(), String> {
        let cell = Cell::new(entity, good, HOLD);
        if entity == self.sink || entity >= self.n_entities() || good < USER_GOOD_ID_START {
            return Err("生产账格无效".into());
        }
        self.balance(cell)
            .checked_add(delta)
            .filter(|&v| v >= 0)
            .ok_or("生产库存不足或溢出，须给出可执行批量")?;
        self.write_raw(cell, delta);
        Ok(())
    }

    fn write_raw(&mut self, cell: Cell, delta: i64) {
        if cell.entity_id == self.sink {
            let bal = self.transit.entry(cell.good_id).or_default();
            bal[cell.state as usize] += delta;
            if *bal == [0; 3] {
                self.transit.remove(&cell.good_id);
            }
            return;
        }
        let row = &mut self.rows[cell.entity_id as usize];
        let pos = match row.binary_search_by_key(&cell.good_id, |s| s.good_id) {
            Ok(pos) => pos,
            Err(pos) => {
                row.insert(
                    pos,
                    Slot {
                        good_id: cell.good_id,
                        bal: [0; 3],
                    },
                );
                pos
            }
        };
        row[pos].bal[cell.state as usize] += delta;
        if row[pos].is_empty() {
            row.remove(pos);
        }
    }

    // ---- 五类搬运模板的具名构造 ----
    //
    // 只造 Move，不直接写格子；写只走 apply()。
    // 每一条都严格照 design 1.5 的两端。

    /// T2 成交：(实体, 物, hold) -> (·, 物, in_transit)。
    /// 「·」不是实体：在途是账上一个不挂在任何实体头上的态，落点由账本的三态本身承载
    /// （design 1.5），这里写的是 sink 的实体 id 只是因为格子必须带 entity_id——
    /// 任何主体读自己的 in_transit 都是 0。
    pub fn t2_fill(entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: "t2_fill",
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
            kind: "t4_tax",
            from: Cell::new(SINK_ENTITY_ID, MONEY_GOOD_ID, IN_TRANSIT),
            to: Cell::new(government_id, MONEY_GOOD_ID, HOLD),
            qty,
            good_id: MONEY_GOOD_ID,
        }
    }

    /// T3 清算交付：(·, 物, 在途) -> (对手, 物, hold)。
    pub fn t3_settle(to_entity: u32, good_id: u32, qty: i64) -> Move {
        Move {
            kind: "t3_settle",
            from: Cell::new(SINK_ENTITY_ID, good_id, IN_TRANSIT),
            to: Cell::new(to_entity, good_id, HOLD),
            qty,
            good_id,
        }
    }
}

#[cfg(all(test, debug_assertions))]
#[test]
fn a1_detects_partial_credit_and_restores_both_cells() {
    let mut ledger = Ledger::new(2, SINK_ENTITY_ID);
    ledger.seed_add(1, 2, 10).unwrap();
    let m = Ledger::t2_fill(1, 2, 10);
    ledger.write_raw(m.from, -10);
    ledger.write_raw(m.to, 9);
    let error = ledger.check_move_sum(m, 10, 0).unwrap_err();
    assert!(error.detail.starts_with("A1"));
    assert_eq!((ledger.balance(m.from), ledger.balance(m.to)), (10, 0));
}
