use super::views::state_index;
use crate::ordering::is_permutation;
use crate::{
    decode_world, good_sequence, market_phase, match_good, order_sequence, Cell, ClearingTable,
    GoodsCatalogue, Ledger, Listing, Order, OrderBook, OrderStatus, PriceHook, SINK_ENTITY_ID,
    STATE_NAMES,
};
use pyo3::exceptions::{PyIOError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use std::fs;

type MarketResult<'py> = (Vec<(u32, Vec<&'py PyDict>)>, usize);

// ---------- PyO3：订单表 / 清算表操作面（design 1.3 / 1.4 / 2.3） ----------
//
// 与 LedgerView 同性质：施工期验证接口，不是用户可见面。
// 第 4 步撮合接上后，Python 通过策略与 ctx 间接驱动订单；这个类退成调试工具。
#[pyclass(name = "OrderBookView")]
pub struct OrderBookView {
    book: OrderBook,
    clearing: ClearingTable,
    ledger: Ledger,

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
            catalogue
                .register_good(good_id, &labels, delivery_duration)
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
        if bank_id >= self.ledger.n_entities()
            || government_id >= self.ledger.n_entities()
            || self.bank_id != 0
        {
            return Err(PyValueError::new_err("机构越界或重复登记"));
        }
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
        self.book
            .all()
            .iter()
            .map(|o| order_to_dict(py, o))
            .collect()
    }

    /// 某状态的订单 id 列表。
    fn ids_by_status(&self, status: &str) -> PyResult<Vec<u64>> {
        let st = OrderStatus::from_name(status)
            .ok_or_else(|| PyValueError::new_err(format!("未知状态 {:?}", status)))?;
        Ok(self.book.by_status(st).iter().map(|o| o.order_id).collect())
    }

    /// 某实体的挂出单 + 本方未到期成交单（`self.*` 的订单清单）。
    fn of_entity(&self, entity_id: u32) -> Vec<u64> {
        self.book
            .of_entity(entity_id)
            .iter()
            .map(|o| o.order_id)
            .collect()
    }

    /// 挂一张挂出单：只填自己一方，另一方留 `0`（design 1.3）。
    ///
    /// 卖方只给 `seller_id`、买方只给 `buyer_id`；`side` 参数只用来决定填哪一栏。
    /// 挂单不需要事先认识对手——对手是撮合配出来的。
    #[pyo3(signature = (id, side, good_id, qty, price_min, price_max, tick, deleted_at, duration=None))]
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
        deleted_at: u32,
        duration: Option<u32>,
    ) -> PyResult<u64> {
        if id == 0 || id >= self.ledger.n_entities() {
            return Err(PyValueError::new_err("挂单实体无效"));
        }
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
            duration,
            good_id,
            seller_id,
            buyer_id,
            qty,
            price_min,
            price_max,
            deleted_at,
        };
        self.book
            .insert_open(listing, tick)
            .map_err(PyValueError::new_err)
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
            .map_err(PyValueError::new_err)?;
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
        .map_err(PyValueError::new_err)?;
        let mut fills: Vec<&'py PyDict> = Vec::new();
        for f in &out.fills {
            let d = PyDict::new(py);
            d.set_item("seller_id", f.seller_id)?;
            d.set_item("buyer_id", f.buyer_id)?;
            d.set_item("good_id", good_id)?;
            d.set_item("qty", f.qty)?;
            d.set_item("price", f.price)?;
            if let Some(n) = f.duration {
                d.set_item("duration", n)?;
            }
            fills.push(d);
        }
        Ok((fills, out.remaining))
    }

    /// 市场阶段：两段排序 + 逐 good 撮合。
    ///
    /// 排序只接收 ID 排列，调试时可显式传入一次定价比例。
    #[pyo3(signature = (good_rank=None, order_perm=None, tick=0, ratio=None))]
    fn market_phase<'py>(
        &self,
        py: Python<'py>,
        good_rank: Option<Vec<u32>>,
        order_perm: Option<Vec<(u32, Vec<u64>)>>,
        tick: u32,
        ratio: Option<(i64, i64)>,
    ) -> PyResult<MarketResult<'py>> {
        let ks = order_perm.unwrap_or_default();
        let hook = PriceHook::new(ratio.unwrap_or((1, 2))).map_err(PyValueError::new_err)?;
        let out = market_phase(&self.book, good_rank.as_deref(), &ks, tick, &hook)
            .map_err(PyValueError::new_err)?;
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
                if let Some(n) = f.duration {
                    d.set_item("duration", n)?;
                }
                fills.push(d);
            }
            res.push((g, fills));
        }
        Ok((res, calls))
    }

    /// 单独问一次「这两张单按此钩子会以什么价成交」——**纯函数，不改表、不动账本**。
    /// 只给验收与调试用；撮合路径上它永远不会被单独调用。
    fn quote(&self, a_id: u64, b_id: u64, ratio: Option<(i64, i64)>) -> PyResult<i64> {
        let a = self
            .book
            .get(a_id)
            .ok_or_else(|| PyValueError::new_err(format!("订单 {} 不存在", a_id)))?;
        let b = self
            .book
            .get(b_id)
            .ok_or_else(|| PyValueError::new_err(format!("订单 {} 不存在", b_id)))?;
        if a.good_id < 2 || OrderBook::pair_of(a, b).is_none() || !Order::intervals_overlap(a, b) {
            return Err(PyValueError::new_err("两张单区间不重叠，谈不上成交价"));
        }
        let hook = PriceHook::new(ratio.unwrap_or((1, 2))).map_err(PyValueError::new_err)?;
        Ok(hook.price(a, b))
    }

    /// 产业顺序（只看这一段的先后，不撮合）：给 good 顺序，返回定好的处理序列。
    #[pyo3(signature = (ranked=None))]
    fn good_sequence(&self, ranked: Option<Vec<u32>>) -> PyResult<Vec<u32>> {
        good_sequence(&self.book, ranked.as_deref()).map_err(PyValueError::new_err)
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
            if !is_permutation(p, &ids) {
                return Err(PyValueError::new_err(
                    "排序结果必须是入参数组的一个排列（不能漏、不能多、不能重复）",
                ));
            }
        }
        order_sequence(&ids, perm.as_deref()).map_err(PyValueError::new_err)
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
        let goods =
            good_sequence(&self.book, good_rank.as_deref()).map_err(PyValueError::new_err)?;
        let perms = order_perm.unwrap_or_default();
        let out = PyList::empty(py);
        for g in goods {
            let ids: Vec<u64> = self
                .book
                .open_orders_of_good(g)
                .iter()
                .map(|o| o.order_id)
                .collect();
            let perm = perms
                .iter()
                .find(|(gg, _)| *gg == g)
                .map(|(_, p)| p.as_slice());
            let seq = order_sequence(&ids, perm).map_err(PyValueError::new_err)?;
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
    fn unsettled_remaining(&self) -> i128 {
        self.book.unsettled_remaining()
    }

    fn unsettled_remaining_by_good(&self) -> Vec<(u32, i128)> {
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

    fn settle(&mut self, order_id: u64, ok: bool) -> PyResult<String> {
        let o = self
            .book
            .settle(order_id, ok, &mut self.ledger)
            .map_err(PyValueError::new_err)?;
        Ok(o.status.name().to_string())
    }

    /// 落库：把一张挂出单的量改成 `new_qty`（0 即出表）。
    ///
    /// 分配阶段不改表；准入放行之后由 `bank_phase` 内部调它。
    /// 这里也开放给测试与手工脚本，用来模拟「准入已放行」。
    fn commit_reserve(&mut self, order_id: u64, new_qty: i64) {
        self.book.commit_reserve(order_id, new_qty);
    }

    fn cancel(&mut self, order_id: u64) -> PyResult<i64> {
        let o = self
            .book
            .remove_open(order_id)
            .map_err(PyValueError::new_err)?;
        Ok(o.qty)
    }

    fn settled_count(&self, entity_id: u32) -> u64 {
        self.ledger.settled_count(entity_id)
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
        if good_id != 0 && !self.book.catalogue().is_registered(good_id) {
            return Err(PyValueError::new_err("初始商品未登记"));
        }
        self.ledger
            .seed_add(entity_id, good_id, qty)
            .map_err(PyValueError::new_err)
    }

    /// T2 成交：hold -> 在途。
    fn t2_fill(&mut self, entity_id: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t2_fill(entity_id, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    fn t3_settle(&mut self, to_entity: u32, good_id: u32, qty: i64) -> PyResult<()> {
        self.ledger
            .apply(Ledger::t3_settle(to_entity, good_id, qty))
            .map_err(|e| PyValueError::new_err(e.to_string()))
    }

    /// 单格余额。
    fn balance(&self, entity_id: u32, good_id: u32, state: &str) -> PyResult<i64> {
        let idx = state_index(state)?;
        Ok(self.ledger.balance(Cell::new(entity_id, good_id, idx)))
    }

    /// 三态。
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

    /// 全局在途量。
    fn total_in_transit(&self, good_id: u32) -> i64 {
        self.ledger.total_in_transit(good_id)
    }
}
pub(super) fn order_to_dict<'py>(py: Python<'py>, o: &Order) -> PyResult<&'py PyDict> {
    project_order(py, o, false)
}

pub(super) fn project_order<'py>(
    py: Python<'py>,
    o: &Order,
    business: bool,
) -> PyResult<&'py PyDict> {
    use crate::orders::{CashOrderView, GoodsOrderView, LaborOrderView};
    let d = PyDict::new(py);
    d.set_item("order_id", o.order_id)?;
    d.set_item("seller_id", o.seller_id)?;
    d.set_item("buyer_id", o.buyer_id)?;
    d.set_item("good_id", o.good_id)?;
    match (business, o.good_id) {
        (false, _) => {
            d.set_item("duration", o.duration)?;
            d.set_item("qty", o.qty)?;
            d.set_item("price_min", o.price_min)?;
            d.set_item("price_max", o.price_max)?;
        }
        (true, 0) => {
            let v = CashOrderView(o);
            d.set_item("duration", v.duration())?;
            d.set_item("principal", v.principal())?;
            d.set_item("min_rate", v.min_rate())?;
            d.set_item("max_rate", v.max_rate())?;
        }
        (true, 1) => {
            let v = LaborOrderView(o);
            d.set_item("headcount", v.headcount())?;
            d.set_item("min_wage", v.min_wage())?;
            d.set_item("max_wage", v.max_wage())?;
        }
        (true, _) => {
            let v = GoodsOrderView(o);
            d.set_item("quantity", v.quantity())?;
            d.set_item("min_price", v.min_price())?;
            d.set_item("max_price", v.max_price())?;
        }
    }
    d.set_item("created_at", o.created_at)?;
    d.set_item("deleted_at", o.deleted_at)?;
    d.set_item("status", o.status.name())?;
    Ok(d)
}
