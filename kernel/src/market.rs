use crate::ordering::is_permutation;
use crate::{Order, OrderBook};
/// 调试订单表传入单个比例，运行时由 Python 钩子逐笔返回。
pub struct PriceHook(i64, i64);
impl Default for PriceHook {
    fn default() -> Self {
        Self(1, 2)
    }
}
impl PriceHook {
    pub(crate) fn new((n, d): (i64, i64)) -> Result<Self, String> {
        if n < 0 || d <= 0 || n > d {
            return Err("价格比例超出范围".into());
        }
        Ok(Self(n, d))
    }
    pub(crate) fn price(&self, a: &Order, b: &Order) -> i64 {
        let (lo, hi) = Order::intersection(a, b);
        (lo as i128 + (hi as i128 - lo as i128) * self.0 as i128 / self.1 as i128) as i64
    }
}

/// 一次撮合的产物：两个挂单人 + 量 + 成交价。
///
/// 它还不是成交单（id 没注入、清算表没挂、区间没退化）——只是「拟成交」。
/// 银行准入在这一步否决，就不会产生任何单；通过后由 `OrderBook::fill_pair` 开票。
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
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
///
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
    match_priced(book, good_id, order, tick, reserves, None, |a, b| {
        Ok(hook.price(a, b))
    })
}

pub(crate) fn match_priced(
    book: &OrderBook,
    good_id: u32,
    order: Option<&[u64]>,
    tick: u32,
    reserves: &mut Vec<(u64, i64, i64)>,
    wage: Option<i64>,
    mut price_for: impl FnMut(&Order, &Order) -> Result<i64, String>,
) -> Result<MatchOutcome, String> {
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
            for (j, &(b_id, b_qty)) in qty_left.iter().enumerate().skip(i + 1) {
                if b_qty <= 0 {
                    continue;
                }
                let Some(b) = book.get(b_id) else { continue };
                // 一卖一买才算一对：一方 seller_id != 0、另一方 buyer_id != 0，同一 good。
                let Some((seller_id, buyer_id, _)) = OrderBook::pair_of(a, b) else {
                    continue;
                };
                let price = match good_id {
                    0 => 0,
                    1 => {
                        let w = wage.ok_or("未提供固定工资")?;
                        let (lo, hi) = Order::intersection(a, b);
                        if w < lo || w > hi {
                            continue;
                        }
                        w
                    }
                    _ => {
                        if !Order::intervals_overlap(a, b) {
                            continue;
                        }
                        hook_calls += 1;
                        price_for(a, b)?
                    }
                };
                found = Some((i, j, a_qty.min(b_qty), price, seller_id, buyer_id));
                break 'scan;
            }
        }
        let Some((i, j, qty, price, seller_id, buyer_id)) = found else {
            break;
        };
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
        Some(seq) if is_permutation(seq, ids) => Ok(seq.to_vec()),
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

// 保留旧 Rust 调用路径。订单簿只需要逐单记录数量。
impl OrderBook {
    /// 把一笔拟成交的两张单记进临时容器（卖方单、买方单各一条）。
    pub fn reserve_fill(&self, reserves: &mut Vec<(u64, i64, i64)>, fill: &Fill) {
        self.reserve(reserves, fill.ask_order, fill.qty);
        self.reserve(reserves, fill.bid_order, fill.qty);
    }
}
