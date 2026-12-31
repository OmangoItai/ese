use crate::{GoodsCatalogue, Ledger};
// ---------- 订单表 + 清算表 + 状态机（design 1.3 / 1.4 / 2.3） ----------
//
// 订单是唯一带生命周期的东西。两种形态用同一个字段集，靠 status 区分：
//
//   挂出单  挂单  主体挂出，带价区间；可被反复撮合、逐次消耗，订单剩余量留表
//   成交单  成交  撮合产出（发票），区间退化为一点；此时不动标的，只开票
//
// created_at 由内核在挂单或成交时写入。
// deleted_at 是挂单过期时间，成交单则为交付时间。
//
// 两种形态靠 status 区分，字段集完全一样；因此 Order 只有一个结构体，
// 不拆成 enum 两个变体——拆了就要在每个读字段处 match，而状态机本来就只在
// 三个动作点上区分（建单 / 成交 / 交付）。

/// 订单状态（design 1.3 当前集合）。名字是文档定的；新增必须先改 design。
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum OrderStatus {
    /// 已挂出，尚未成交或被部分消耗，订单剩余量留表。
    Open,
    /// 已成交（成交单已开），等 deleted_at 那一刻结算。
    Filled,
    /// 终态，履约完成。落账即出表。
    Delivered,
}

impl OrderStatus {
    /// 挂单、成交留表，结束只作交付回执。
    pub fn name(self) -> &'static str {
        match self {
            OrderStatus::Open => "挂单",
            OrderStatus::Filled => "成交",
            OrderStatus::Delivered => "结束",
        }
    }

    pub fn from_name(s: &str) -> Option<Self> {
        match s {
            "挂单" => Some(OrderStatus::Open),
            "成交" => Some(OrderStatus::Filled),
            "结束" => Some(OrderStatus::Delivered),

            _ => None,
        }
    }

    /// 终态：落账即出内存（design 1.3）。
    pub fn is_terminal(self) -> bool {
        matches!(self, OrderStatus::Delivered)
    }
}

/// 订单记录（design 1.3 已定字段集，不增不减）。
#[derive(Clone, Debug, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Order {
    pub order_id: u64,
    pub seller_id: u32,
    pub buyer_id: u32,
    pub good_id: u32,
    /// 订单剩余量。挂出单被部分消耗后此值递减；成交单开出时即成交量的定点值。
    pub qty: i64,
    pub price_min: i64,
    pub price_max: i64,
    /// 记录建立 tick：挂出单记挂单 tick，新成交单记成交 tick（design §1.3）。
    pub created_at: u32,
    pub duration: u32,
    /// 挂单过期或成交单交付的绝对 tick。
    pub deleted_at: u32,
    pub status: OrderStatus,
}

// 业务视图仅借用订单，公共字段由绑定按原名投影。
macro_rules! order_view {
    ($name:ident, $qty:ident, $lo:ident, $hi:ident) => {
        pub(crate) struct $name<'a>(pub &'a Order);
        impl $name<'_> {
            pub fn $qty(&self) -> i64 {
                self.0.qty
            }
            pub fn $lo(&self) -> i64 {
                self.0.price_min
            }
            pub fn $hi(&self) -> i64 {
                self.0.price_max
            }
        }
    };
}
order_view!(GoodsOrderView, quantity, min_price, max_price);
order_view!(LaborOrderView, headcount, min_wage, max_wage);
order_view!(CashOrderView, principal, min_rate, max_rate);
impl CashOrderView<'_> {
    pub fn duration(&self) -> u32 {
        self.0.duration
    }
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

#[path = "orders/storage.rs"]
mod storage;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
pub(crate) use storage::OpenOrders;

type Owners = BTreeMap<u32, BTreeSet<u64>>;

#[derive(Clone, Debug, Default)]
pub struct OrderBook {
    catalogue: Arc<GoodsCatalogue>,
    orders: storage::Slab,
    next_id: u64,
    expiry: BTreeMap<u32, Vec<u64>>,
    open: Owners,
    filled: Owners,
    view: OpenOrders,
    sizes: BTreeMap<u32, [i128; 2]>,
}

// v9 只编码有序明细和过期索引。槽号与各派生索引不影响快照或摘要。
impl serde::Serialize for OrderBook {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        use serde::ser::SerializeStruct;
        struct Rows<'a>(&'a storage::Slab);
        impl serde::Serialize for Rows<'_> {
            fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
                s.collect_seq(self.0.iter())
            }
        }
        let mut state = serializer.serialize_struct("OrderBook", 4)?;
        state.serialize_field("catalogue", &self.catalogue)?;
        state.serialize_field("orders", &Rows(&self.orders))?;
        state.serialize_field("next_id", &self.next_id)?;
        state.serialize_field("expiry", &self.expiry_records())?;
        state.end()
    }
}

impl<'de> serde::Deserialize<'de> for OrderBook {
    fn deserialize<D: serde::Deserializer<'de>>(decoder: D) -> Result<Self, D::Error> {
        use serde::de::Error;
        #[derive(serde::Deserialize)]
        struct Wire {
            catalogue: Arc<GoodsCatalogue>,
            orders: Vec<Order>,
            next_id: u64,
            expiry: Vec<(u32, u64)>,
        }
        let Wire {
            catalogue,
            orders,
            next_id,
            expiry,
        } = Wire::deserialize(decoder)?;
        let mut book = Self {
            catalogue,
            next_id,
            ..Default::default()
        };
        let mut last = None;
        for row in orders {
            if row.order_id >= next_id {
                return Err(D::Error::custom(format!(
                    "book.next_id={next_id} 订单编号水位冲突 order_id={}", row.order_id
                )));
            }
            if last.is_some_and(|id| id >= row.order_id)
                || row.status.is_terminal()
                || row.qty <= 0
                || (row.status == OrderStatus::Open && (row.buyer_id == 0) == (row.seller_id == 0))
                || (row.status == OrderStatus::Filled && (row.seller_id == 0 || row.buyer_id == 0))
            {
                return Err(D::Error::custom("存档订单 ID、数量或状态无效"));
            }
            last = Some(row.order_id);
            book.insert(row);
        }
        // 较早的 v9 用小顶堆，允许已退出的旧 ID。只恢复仍活跃且唯一的挂单。
        let mut seen = BTreeSet::new();
        for (i, &(until, id)) in expiry.iter().enumerate() {
            if id >= next_id || (i > 0 && expiry[(i - 1) / 2] > (until, id)) || !seen.insert(id) {
                return Err(D::Error::custom("存档过期索引无序或重复"));
            }
            if let Some(o) = book.get(id) {
                if o.status != OrderStatus::Open || o.deleted_at != until {
                    return Err(D::Error::custom("存档挂单过期索引无效"));
                }
            }
        }
        if book.expiry.values().flatten().any(|id| !seen.contains(id)) {
            return Err(D::Error::custom("存档缺少挂单过期索引"));
        }
        Ok(book)
    }
}

fn unlink(owners: &mut Owners, e: u32, id: u64) {
    let ids = owners.get_mut(&e).unwrap();
    ids.remove(&id);
    if ids.is_empty() {
        owners.remove(&e);
    }
}

impl OrderBook {
    pub fn new(catalogue: GoodsCatalogue) -> Self {
        Self {
            catalogue: catalogue.into(),
            ..Default::default()
        }
    }

    pub(crate) fn catalogue(&self) -> &Arc<GoodsCatalogue> {
        &self.catalogue
    }

    pub(crate) fn snapshot_open(&self) -> OpenOrders {
        self.view.clone()
    }

    pub(crate) fn sizes(&self) -> &BTreeMap<u32, [i128; 2]> {
        &self.sizes
    }

    fn change_size(&mut self, o: &Order, delta: i128) {
        let pair = self.sizes.entry(o.good_id).or_default();
        // 至多 u64::MAX 笔，每笔正 i64，按方向汇总不会超过 i128::MAX。
        pair[usize::from(o.buyer_id == 0)] += delta;
        if *pair == [0, 0] {
            self.sizes.remove(&o.good_id);
        }
    }

    fn insert(&mut self, row: Order) {
        let o = Arc::new(row);
        let id = o.order_id;
        let pos = if o.status == OrderStatus::Open {
            self.change_size(&o, i128::from(o.qty));
            self.open
                .entry(o.seller_id.max(o.buyer_id))
                .or_default()
                .insert(id);
            self.view.put(o.clone());
            let batch = self.expiry.entry(o.deleted_at).or_default();
            batch.push(id);
            batch.len() - 1
        } else {
            self.filled.entry(o.seller_id).or_default().insert(id);
            self.filled.entry(o.buyer_id).or_default().insert(id);
            0
        };
        self.orders.insert(o, pos);
    }

    fn remove(&mut self, id: u64) -> Arc<Order> {
        let (o, pos) = self.orders.remove(id);
        if o.status == OrderStatus::Open {
            self.change_size(&o, -i128::from(o.qty));
            unlink(&mut self.open, o.seller_id.max(o.buyer_id), id);
            self.view.remove(&o);
            let batch = self.expiry.get_mut(&o.deleted_at).unwrap();
            let dropped = batch.swap_remove(pos);
            debug_assert_eq!(dropped, id);
            if let Some(&moved) = batch.get(pos) {
                self.orders.set_expiry_pos(moved, pos);
            }
            if batch.is_empty() {
                self.expiry.remove(&o.deleted_at);
            }
        } else {
            unlink(&mut self.filled, o.seller_id, id);
            if o.buyer_id != o.seller_id {
                unlink(&mut self.filled, o.buyer_id, id);
            }
        }
        o
    }

    pub(crate) fn discard_open(&mut self) {
        if self.open.is_empty() {
            return;
        }
        // 切换模式或由 allocate 清空挂单时，均移除全部挂单。每张挂单只属于一个主体。
        // 直接释放挂单专用索引，避免逐笔改写仍由旧快照共享的视图。
        for ids in self.open.values() {
            for &id in ids {
                let (order, _) = self.orders.remove(id);
                debug_assert_eq!(order.status, OrderStatus::Open);
            }
        }
        self.open.clear();
        self.expiry.clear();
        self.sizes.clear();
        self.view = OpenOrders::default();
    }

    pub(crate) fn discard_open_of(&mut self, e: u32) {
        while let Some(&id) = self.open.get(&e).and_then(BTreeSet::first) {
            self.remove(id);
        }
    }

    pub fn next_id(&self) -> u64 {
        self.next_id
    }

    pub fn len(&self) -> usize {
        self.orders.len()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }

    pub fn get(&self, order_id: u64) -> Option<&Order> {
        self.orders.get(order_id)
    }

    pub fn all(&self) -> Vec<&Order> {
        self.orders.iter().collect()
    }

    #[cfg(test)]
    pub(crate) fn allocated_pages(&self) -> usize {
        self.orders.pages()
    }

    pub fn by_status(&self, status: OrderStatus) -> Vec<&Order> {
        self.orders.iter().filter(|o| o.status == status).collect()
    }

    pub(crate) fn has_filled_of(&self, e: u32) -> bool {
        self.filled.contains_key(&e)
    }

    pub fn of_entity(&self, entity_id: u32) -> Vec<&Order> {
        let empty = BTreeSet::new();
        let open = self.open.get(&entity_id).unwrap_or(&empty);
        let filled = self.filled.get(&entity_id).unwrap_or(&empty);
        open.union(filled)
            .map(|&id| self.get(id).unwrap())
            .collect()
    }

    pub fn open_orders(&self) -> Vec<&Order> {
        self.by_status(OrderStatus::Open)
    }

    pub fn open_orders_of_good(&self, good_id: u32) -> Vec<&Order> {
        self.view
            .group(crate::market::category(good_id))
            .filter(|o| o.good_id == good_id)
            .collect()
    }

    /// 未结算成交单的剩余量之和（A3 右侧）。这是 A3 唯一的对账口径。
    pub fn unsettled_remaining(&self) -> i128 {
        self.orders
            .iter()
            .filter(|o| o.status == OrderStatus::Filled)
            .map(|o| o.qty as i128)
            .sum()
    }

    /// 未结算成交单按 good 分组的剩余量（A3 逐物对账用）。
    pub fn unsettled_remaining_by_good(&self) -> Vec<(u32, i128)> {
        let mut v: Vec<(u32, i128)> = self
            .orders
            .iter()
            .filter(|o| o.status == OrderStatus::Filled)
            .map(|o| (o.good_id, o.qty as i128))
            .collect();
        v.sort_unstable_by_key(|&(g, _)| g);
        let mut out: Vec<(u32, i128)> = Vec::new();
        for (g, q) in v {
            match out.last_mut() {
                Some(last) if last.0 == g => last.1 += q,
                _ => out.push((g, q)),
            }
        }
        out
    }

    /// 按预定登记轮次校验挂单，不占用订单 ID。
    pub(crate) fn listing_duration(
        &self,
        listing: &Listing,
        created_at: u32,
    ) -> Result<u32, String> {
        let duration = match (listing.good_id, listing.duration) {
            (0, Some(n)) if n > 0 => n,
            (0, _) => return Err("现金订单必须指定正 duration".into()),
            (1, _) => 0,
            (_, Some(_)) => return Err("一般商品订单不可指定 duration".into()),
            (g, None) => self.catalogue.delivery_duration(g)?,
        };
        if listing.good_id >= 2 {
            if listing.price_min < 0 {
                return Err("价格不能为负".into());
            }
        }
        if listing.qty <= 0 {
            return Err(format!("qty 必须 > 0，收到 {}", listing.qty));
        }
        if listing.price_min > listing.price_max {
            return Err(format!(
                "价区间下界 > 上界：{} > {}（价区间是闭区间，允许相等）",
                listing.price_min, listing.price_max
            ));
        }
        if listing.deleted_at <= created_at {
            return Err(format!(
                "deleted_at {} 必须晚于挂单 tick {}",
                listing.deleted_at, created_at
            ));
        }
        // 挂出单只填自己一方：两个都非零（成交单形状）或都为零（既不是买也不是卖）都不对。
        if (listing.seller_id == 0) == (listing.buyer_id == 0) {
            return Err(format!(
                "挂出单必须且只能填一方：seller_id={}, buyer_id={}（另一方留 0）",
                listing.seller_id, listing.buyer_id
            ));
        }
        Ok(duration)
    }

    /// 仅在实际登记时分配 ID。
    pub fn insert_open(&mut self, listing: Listing, created_at: u32) -> Result<u64, String> {
        let duration = self.listing_duration(&listing, created_at)?;
        let order_id = self.next_id;
        self.next_id = self.next_id.checked_add(1).ok_or("订单 ID 溢出")?;
        let o = Order {
            order_id,
            seller_id: listing.seller_id,
            buyer_id: listing.buyer_id,
            good_id: listing.good_id,
            qty: listing.qty,
            price_min: listing.price_min,
            price_max: listing.price_max,
            created_at,
            duration,
            deleted_at: listing.deleted_at,
            status: OrderStatus::Open,
        };
        self.insert(o);
        Ok(order_id)
    }

    fn expiry_records(&self) -> Vec<(u32, u64)> {
        let mut records = Vec::with_capacity(self.expiry_len());
        for (&tick, batch) in &self.expiry {
            let first = records.len();
            records.extend(batch.iter().map(|&id| (tick, id)));
            records[first..].sort_unstable();
        }
        records
    }

    pub(crate) fn expiry_due(&self, tick: u32) -> bool {
        self.expiry
            .first_key_value()
            .is_some_and(|(&until, _)| until <= tick)
    }

    fn expire(&mut self, tick: u32, mut emit: impl FnMut(Arc<Order>)) -> usize {
        let mut count = 0;
        while let Some((&until, batch)) = self.expiry.first_key_value() {
            if until > tick {
                break;
            }
            count += batch.len();
            for _ in 0..batch.len() {
                let id = *self.expiry[&until].last().unwrap();
                let o = self.get(id).expect("过期索引指向存活订单");
                assert!(o.deleted_at == until && o.status == OrderStatus::Open);
                emit(self.remove(id));
            }
        }
        count
    }

    pub(crate) fn expire_count(&mut self, tick: u32) -> usize {
        self.expire(tick, drop)
    }

    /// 调试入口允许跳过轮次，补取先前到期批并按截止轮次、ID 返回明细。
    pub fn take_expired(&mut self, tick: u32) -> Vec<Order> {
        let mut out = Vec::new();
        self.expire(tick, |row| out.push(Arc::unwrap_or_clone(row)));
        out.sort_unstable_by_key(|o| (o.deleted_at, o.order_id));
        out
    }

    pub(crate) fn validate_snapshot(&self, tick: u32) -> Result<(), String> {
        self.catalogue.validate()?;
        if self.orders.iter().any(|o| {
            o.order_id >= self.next_id
                || o.created_at >= tick
                || o.deleted_at < tick
                || match o.good_id {
                    0 => o.duration == 0,
                    1 => o.duration != 0,
                    g => self.catalogue.delivery_duration(g) != Ok(o.duration),
                }
                || (o.status == OrderStatus::Filled
                    && (o.good_id < 2
                        || o.created_at.checked_add(o.duration) != Some(o.deleted_at)))
                || o.price_min > o.price_max
                || (o.good_id >= 2 && o.price_min < 0)
        }) {
            return Err("存档订单 ID、日期或价格无效".into());
        }
        Ok(())
    }

    pub fn expiry_len(&self) -> usize {
        (0..3).map(|i| self.view.len(i)).sum()
    }

    /// 成交开票的前置校验（design 1.4）：问「这一笔能不能成交」，**不改表**。
    ///
    /// 成交 tick 不能早于挂单 tick；开票时另按商品交付时长计算结算 tick。
    ///
    /// 下列动作不在这里做，留给调用方：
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
    /// 匹配剩余量等于订单剩余量减去已分配的 `reserved`，原单暂不扣量。
    pub fn check_fill_with(
        &self,
        open_id: u64,
        fill_qty: i64,
        trade_price: i64,
        tick: u32,
        reserved: i64,
    ) -> Result<(), String> {
        let o = self
            .get(open_id)
            .ok_or_else(|| format!("挂出单 {} 不存在", open_id))?;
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
                "成交量 {} 超过匹配剩余量 {}（订单剩余量 {}，已配 {}）",
                fill_qty, left, o.qty, reserved
            ));
        }
        if trade_price < o.price_min || trade_price > o.price_max {
            return Err(format!(
                "成交价 {} 不在挂出单 {} 的区间 [{}, {}] 内",
                trade_price, open_id, o.price_min, o.price_max
            ));
        }
        if tick >= o.deleted_at {
            return Err(format!("挂出单 {} 已过期", open_id));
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
        self.next_id = self.next_id.checked_add(1).ok_or("订单 ID 溢出")?;
        self.insert(Order {
            order_id,
            seller_id,
            buyer_id,
            good_id,
            qty,
            price_min: trade_price,
            price_max: trade_price, // 区间退化到一点
            created_at,
            duration: deleted_at - created_at,
            deleted_at,
            status: OrderStatus::Filled,
        });
        Ok(order_id)
    }

    /// 两张挂出单对撞成交：产出**一张**成交单（开票）。
    ///
    /// 这里只按订单剩余量校验并开票。调用方在该笔实际成交后
    /// 用 `commit_reserve` 扣减两张原单的订单剩余量。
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
        if good_id < 2 {
            return Err("仅一般商品可开票".into());
        }
        let due = tick.checked_add(a.duration).ok_or("结算 tick 溢出")?;
        self.spawn_filled(seller_id, buyer_id, good_id, qty, price, tick, due)
    }

    pub(crate) fn issue_delivery(
        &mut self,
        seller_id: u32,
        buyer_id: u32,
        good_id: u32,
        qty: i64,
        price: i64,
        tick: u32,
    ) -> Result<u64, String> {
        let delivery_duration = self.catalogue.delivery_duration(good_id)?;
        let deleted_at = tick.checked_add(delivery_duration).ok_or_else(|| {
            format!(
                "结算 tick 溢出：成交 tick {} + 商品 {} 的 delivery_duration {}",
                tick, good_id, delivery_duration
            )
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

    /// 逐笔记录匹配剩余量 (order_id, 扣减前, 扣减后)，不写入原单。
    /// 同一张单首次取订单剩余量，以后取上一次扣减后的匹配剩余量。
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

    /// 实际成交后写入订单剩余量，为零则移除原单。不能直接提交匹配剩余量。
    pub fn commit_reserve(&mut self, order_id: u64, new_qty: i64) {
        let Some(order) = self.get(order_id) else {
            return;
        };
        if order.status != OrderStatus::Open || order.qty == new_qty {
            return;
        }
        if new_qty == 0 {
            self.remove(order_id);
            return;
        }
        assert!((1..order.qty).contains(&new_qty), "订单剩余量必须递减");
        let mut row = order.clone();
        self.change_size(&row, i128::from(new_qty) - i128::from(row.qty));
        row.qty = new_qty;
        let row = Arc::new(row);
        self.view.put(row.clone());
        self.orders.replace(row);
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

    fn filled_order(&self, order_id: u64) -> Result<&Order, String> {
        let o = self
            .get(order_id)
            .ok_or_else(|| format!("成交单 {} 不存在", order_id))?;
        if o.status != OrderStatus::Filled {
            return Err(format!(
                "订单 {} 状态是 {}，不是成交，不能交付",
                order_id,
                o.status.name()
            ));
        }
        Ok(o)
    }

    pub(crate) fn take_filled(&mut self, order_id: u64) -> Result<Order, String> {
        self.filled_order(order_id)?;
        Ok(Arc::unwrap_or_clone(self.remove(order_id)))
    }

    pub fn settle(
        &mut self,
        order_id: u64,
        ok: bool,
        ledger: &mut Ledger,
    ) -> Result<Order, String> {
        let o = self.filled_order(order_id)?;
        if !ok {
            return Err("普通商品不支持违约".into());
        }
        ledger.record_delivery(o.seller_id, o.buyer_id)?;
        let mut o = Arc::unwrap_or_clone(self.remove(order_id));
        o.status = OrderStatus::Delivered;
        Ok(o)
    }

    pub fn remove_open(&mut self, order_id: u64) -> Result<Order, String> {
        let o = self
            .get(order_id)
            .ok_or_else(|| format!("挂出单 {} 不存在", order_id))?;
        if o.status != OrderStatus::Open {
            return Err(format!(
                "订单 {} 状态是 {}，不是挂出单",
                order_id,
                o.status.name()
            ));
        }
        Ok(Arc::unwrap_or_clone(self.remove(order_id)))
    }
}

/// 一张挂出单的成交意向（构造参数，不是订单字段）。
///
/// 挂在表里时只填自己一方，另一方留 `0`（design 1.3 的两侧字段填法）。
/// 主体只给 `deleted_at`；挂单创建时间由内核注入。
/// 交付时长属于商品目录，声明不能指定或覆盖成交时间。
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Listing {
    pub duration: Option<u32>,
    /// 处置的商品 id。
    pub good_id: u32,
    /// 卖方；`0` 表示这张是买方单（挂出单只填自己一方，design 1.3）。
    pub seller_id: u32,
    /// 买方；`0` 表示这张是卖方单。
    pub buyer_id: u32,
    pub qty: i64,
    pub price_min: i64,
    pub price_max: i64,
    /// 挂单截止 tick：在该 tick 的 P1.1 移除挂单。
    pub deleted_at: u32,
}
