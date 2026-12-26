use crate::{GoodsCatalogue, Ledger};
// ---------- 订单表 + 清算表 + 状态机（design 1.3 / 1.4 / 2.3） ----------
//
// 订单是唯一带生命周期的东西。两种形态用同一个字段集，靠 status 区分：
//
//   挂出单  挂单  主体挂出，带价区间；可被反复撮合、逐次消耗，剩余量留表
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
    /// 已挂出，尚未成交或被部分消耗，剩余量留表。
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
    /// 剩余量。挂出单被部分消耗后此值递减；成交单开出时即成交量的定点值。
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

/// 订单表 + 清算表。
///
/// 订单只存在内存里，且只有两种形态活着；终态一落账就删，不留。
/// 因此「未结算成交单剩余量」就是 `orders` 里所有 status == Filled 的订单，
/// A3 要的索引不需要另建一份。
#[derive(Clone, Debug, Default, serde::Serialize, serde::Deserialize)]
pub struct OrderBook {
    /// 构造时取得的只读商品目录，成交时间只从这里取。
    catalogue: std::sync::Arc<GoodsCatalogue>,
    /// 全部活着的订单（挂出单 + 成交单），按 order_id 升序插入。
    orders: Vec<Order>,
    /// order_id 水位。单调递增，不回收——回收会让旧日志/存档的 id 冲突。
    next_id: u64,
    /// 挂单截止的小顶堆：`(deleted_at, order_id)`，按 (tick, id) 升序。
    ///
    /// 订单池是长期容器，不能每 tick 扫一遍找到期单。挂单截止是固定时刻，
    /// 所以入池时压一条，每 tick 只需看堆顶：到点就弹、出池。
    /// 弹出来发现那张单已经被吃掉（不在表里）就跳过——堆里允许留陈旧条目。
    expiry: Vec<(u32, u64)>,
}

impl OrderBook {
    pub fn new(catalogue: GoodsCatalogue) -> Self {
        OrderBook {
            catalogue: catalogue.into(),
            orders: Vec::new(),
            next_id: 0,
            expiry: Vec::new(),
        }
    }

    pub(crate) fn catalogue(&self) -> &std::sync::Arc<GoodsCatalogue> {
        &self.catalogue
    }

    pub(crate) fn discard_open(&mut self) {
        self.expiry.clear();
        self.orders.retain(|o| o.status != OrderStatus::Open);
    }

    // 单个主体撤单沿用过期堆的惰性清理，不能清除其他主体的索引。
    pub(crate) fn discard_open_of(&mut self, e: u32) {
        self.orders
            .retain(|o| o.status != OrderStatus::Open || o.seller_id.max(o.buyer_id) != e);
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
                OrderStatus::Filled => o.seller_id == entity_id || o.buyer_id == entity_id,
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
        self.expiry_push(o.deleted_at, order_id);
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

    pub(crate) fn expiry_due(&self, tick: u32) -> bool {
        self.expiry.first().is_some_and(|&(until, _)| until <= tick)
    }

    /// 取 `tick` 之前（含）所有到期的挂出单 id，并把这些单从池里**移除**。
    ///
    /// 只返回仍然活着的挂出单：堆里的陈年条目（单已被吃净或已撤）直接丢掉。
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

    // 允许已撤销或耗尽的单留在堆中，活跃挂单必须有唯一且匹配的索引。
    pub(crate) fn validate_snapshot(&self, tick: u32) -> Result<(), String> {
        self.catalogue.validate()?;
        if self
            .orders
            .windows(2)
            .any(|p| p[0].order_id >= p[1].order_id)
            || self.orders.iter().any(|o| {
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
            })
        {
            return Err("存档订单 ID、日期或价格无效".into());
        }
        let mut active = std::collections::BTreeSet::new();
        for (i, &(until, id)) in self.expiry.iter().enumerate() {
            if id >= self.next_id || (i > 0 && self.expiry[(i - 1) / 2] > (until, id)) {
                return Err("存档过期堆无序".into());
            }
            if let Some(o) = self.get(id) {
                if o.status != OrderStatus::Open
                    || until != o.deleted_at
                    || until <= o.created_at
                    || until < tick
                    || !active.insert(id)
                {
                    return Err("存档挂单过期索引无效".into());
                }
            }
        }
        if active.len() != self.open_orders().len() {
            return Err("存档缺少挂单过期索引".into());
        }
        Ok(())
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
        self.orders.push(Order {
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

    fn filled_position(&self, order_id: u64) -> Result<usize, String> {
        let p = self
            .pos(order_id)
            .ok_or_else(|| format!("成交单 {} 不存在", order_id))?;
        let o = &self.orders[p];
        if o.status != OrderStatus::Filled {
            return Err(format!(
                "订单 {} 状态是 {}，不是成交，不能交付",
                order_id,
                o.status.name()
            ));
        }
        Ok(p)
    }

    pub(crate) fn take_filled(&mut self, order_id: u64) -> Result<Order, String> {
        let pos = self.filled_position(order_id)?;
        Ok(self.orders.remove(pos))
    }

    /// 到点交付：把成交单标成终态并从内存移除（design 1.3：落完账即出表）。
    ///
    /// 本函数**只做状态机那一半**：校验状态、记计数、出表。
    pub fn settle(
        &mut self,
        order_id: u64,
        ok: bool,
        ledger: &mut Ledger,
    ) -> Result<Order, String> {
        let p = self.filled_position(order_id)?;
        if !ok {
            return Err("普通商品不支持违约".into());
        }
        let o = &self.orders[p];
        ledger.record_delivery(o.seller_id, o.buyer_id)?;
        let mut o = self.orders.remove(p);
        o.status = OrderStatus::Delivered;
        Ok(o)
    }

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
