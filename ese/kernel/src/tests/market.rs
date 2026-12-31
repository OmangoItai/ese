use super::{ask, bid, book};
use crate::ordering::is_permutation;
use crate::{
    candidate_ids, good_sequence, market_phase, match_good, order_sequence, OrderBook, OrderStatus,
    PriceHook,
};

// ---- 第 4 批：候选集 + 三硬条件 ----

/// 建一张卖方挂出单 + 一张买方挂出单（一对实体相向），录入相位。
/// 一对相向的挂出单：卖方单 `(seller, buyer)`、买方单 `(buyer, seller)`。
fn pair(
    book: &mut OrderBook,
    seller: u32,
    buyer: u32,
    good: u32,
    (sq, slo, shi): (i64, i64, i64),
    (bq, blo, bhi): (i64, i64, i64),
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
    let (s, bu) = pair(&mut b, 1, 2, 11, (10, 100, 200), (10, 150, 250));
    let other = b.insert_open(ask(1, 2, 10, 100, 200, 99), 0).unwrap();
    b.fill_pair(s, bu, 10, 150, 0).unwrap();
    // 开票不等于表上量变了：落库要等准入放行后调 commit_reserve
    b.commit_reserve(s, 0);
    b.commit_reserve(bu, 0);
    assert_eq!(
        candidate_ids(&b, 11, None).unwrap(),
        Vec::<u64>::new(),
        "被吃净后不再是候选"
    );
    assert_eq!(candidate_ids(&b, 2, None).unwrap(), vec![other]);
    assert!(
        candidate_ids(&b, 3, None).unwrap().is_empty(),
        "该 good 一张单都没有"
    );
}

#[test]
fn no_open_order_means_no_fill() {
    // 内核不替主体补单：只有一方挂单，撮合产出为空
    let mut b = book();
    b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert!(out.fills.is_empty());
    assert_eq!(out.remaining.len(), 1, "没成交的单还留在表里");
}

#[test]
fn non_overlapping_intervals_do_not_trade() {
    // 硬条件 2：区间不相交 = 不成交。买方最高 120 < 卖方最低 200
    let mut b = book();
    pair(&mut b, 1, 2, 11, (10, 200, 300), (10, 100, 120));
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert!(out.fills.is_empty(), "不重叠必须不成交");
    assert_eq!(out.remaining.len(), 2);
}

#[test]
fn touching_endpoints_count_as_overlap() {
    // 闭区间：买方最高 = 卖方最低，端点相接照样成交，价就是这个端点
    let mut b = book();
    pair(&mut b, 1, 2, 11, (10, 200, 300), (10, 100, 200));
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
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
    let s1 = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let c2 = b.insert_open(bid(2, 11, 6, 150, 250, 99), 0).unwrap();
    let s3 = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let c3 = b.insert_open(bid(3, 11, 4, 150, 250, 99), 0).unwrap();
    // 撮合只产「拟成交」，不改表；两张卖方单各被吃掉对应那一笔，剩量照旧留表
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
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
    let s = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let bad = b.insert_open(bid(2, 11, 10, 10, 90, 99), 0).unwrap();
    let good = b.insert_open(bid(2, 11, 10, 100, 150, 99), 0).unwrap();
    let order = vec![bad, s, good];
    let out = match_good(&b, 11, Some(&order), 0, &PriceHook::default()).unwrap();
    assert_eq!(out.fills.len(), 1, "只有一张卖方单，最多成一笔");
    let (lo, hi) = (100, 150);
    assert!((lo..=hi).contains(&out.fills[0].price), "成交价必在交集内");
}

#[test]
fn same_side_orders_never_match_each_other() {
    // 两张都卖（都是 (s,b)，不成镜像对）不是撮合对象——判据只看那对字段
    let mut b = book();
    b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    b.insert_open(ask(3, 11, 10, 100, 200, 99), 0).unwrap();
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert!(out.fills.is_empty());
}

#[test]
fn multiple_trade_prices_in_same_good_same_tick() {
    // 同 tick 同 good 允许多个成交价：两对互不相干的实体，各成一笔
    let mut b = book();
    pair(&mut b, 1, 5, 11, (5, 100, 200), (5, 100, 120));
    pair(&mut b, 2, 6, 11, (5, 100, 200), (5, 180, 220));
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert_eq!(out.fills.len(), 2);
    let prices: Vec<i64> = out.fills.iter().map(|f| f.price).collect();
    assert_ne!(prices[0], prices[1], "两笔成交价不同");
}

#[test]
fn fill_pair_checks_both_sides_and_writes_one_filled_order() {
    // 拟成交落成一张成交单：两边各消耗 qty，成交单区间退化为一点
    let mut b = book();
    let (s, bu) = pair(&mut b, 1, 2, 11, (10, 100, 200), (8, 150, 250));
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    let f = out.fills[0];
    let fid = b.fill_pair(s, bu, f.qty, f.price, 3).unwrap();
    let fo = b.get(fid).unwrap();
    assert_eq!(fo.status, OrderStatus::Filled);
    assert_eq!(fo.qty, 8);
    assert_eq!((fo.price_min, fo.price_max), (f.price, f.price));
    assert_eq!((fo.seller_id, fo.buyer_id), (1, 2));
    assert_eq!(fo.created_at, 3);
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
    b.insert_open(ask(1, 11, 5, 100, 200, 99), 0).unwrap();
    assert_eq!(
        good_sequence(&b, None).unwrap(),
        vec![3, 11],
        "没挂策略就按 id 升序"
    );
    assert_eq!(
        good_sequence(&b, Some(&[3, 11])).unwrap(),
        vec![3, 11],
        "给了排列就按它"
    );
    // 集合不对是接线错：内核只检测，不替它排（design 2.4）
    assert!(good_sequence(&b, Some(&[3])).is_err(), "漏了 good -> 报错");
    assert!(
        good_sequence(&b, Some(&[3, 11, 2])).is_err(),
        "多了 good -> 报错"
    );
    assert!(good_sequence(&b, Some(&[3, 3])).is_err(), "重复 -> 报错");
}

#[test]
fn order_sequence_is_a_permutation() {
    let mut b = book();
    let a = b.insert_open(ask(1, 11, 5, 100, 200, 99), 0).unwrap();
    let c = b.insert_open(ask(3, 11, 5, 100, 200, 99), 0).unwrap();
    let ids = vec![a, c];
    assert_eq!(
        order_sequence(&ids, Some(&[c, a])).unwrap(),
        vec![c, a],
        "给了排列就按它"
    );
    assert_eq!(
        order_sequence(&ids, None).unwrap(),
        vec![a, c],
        "没给按 id 升序"
    );
    assert!(order_sequence(&ids, Some(&[a])).is_err(), "漏单 -> 报错");
    assert!(order_sequence(&ids, Some(&[a, a])).is_err(), "重复 -> 报错");
}

#[test]
fn market_phase_rejects_a_bad_permutation_instead_of_sorting_for_you() {
    // 排序返回错集合 -> 整个市场阶段报错，一笔拟成交都不产出（不替用户改顺序）。
    let mut b = book();
    pair(&mut b, 1, 2, 11, (10, 100, 200), (10, 100, 200));
    assert!(market_phase(&b, Some(&[9]), &[], 0, &PriceHook::default()).is_err());
    let s_ids: Vec<u64> = b
        .open_orders_of_good(11)
        .iter()
        .map(|o| o.order_id)
        .collect();
    let bad_perm = vec![(11u32, vec![s_ids[0]])];
    assert!(market_phase(&b, None, &bad_perm, 0, &PriceHook::default()).is_err());
    assert_eq!(b.get(s_ids[0]).unwrap().qty, 10, "报错时挂出单原封不动");
}

#[test]
fn market_phase_orders_goods_by_rank() {
    let mut b = book();
    pair(&mut b, 1, 2, 11, (10, 100, 200), (10, 100, 200));
    pair(&mut b, 3, 4, 2, (10, 100, 200), (10, 100, 200));
    let out = market_phase(&b, Some(&[2, 11]), &[], 0, &PriceHook::default()).unwrap();
    let seq: Vec<u32> = out.iter().map(|(g, _)| *g).collect();
    assert_eq!(seq, vec![2, 11]);
    assert!(out.iter().all(|(_, o)| o.fills.len() == 1));
}

// ---- 第 6 批：价格钩子 ----

#[test]
fn hook_endpoints_and_midpoint() {
    let mut b = book();
    let s = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let c = b.insert_open(bid(3, 11, 10, 150, 250, 99), 0).unwrap();
    let (s_o, c_o) = (b.get(s).unwrap().clone(), b.get(c).unwrap().clone());
    let lo = PriceHook::new((0, 1)).unwrap();
    let hi = PriceHook::new((1, 1)).unwrap();
    assert_eq!(lo.price(&s_o, &c_o), 150);
    assert_eq!(hi.price(&s_o, &c_o), 200);
    assert_eq!(PriceHook::default().price(&s_o, &c_o), 175);
}

#[test]
fn hook_price_stays_inside_intersection() {
    let mut b = book();
    let s = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let c = b.insert_open(bid(3, 11, 10, 150, 250, 99), 0).unwrap();
    let (s_o, c_o) = (b.get(s).unwrap().clone(), b.get(c).unwrap().clone());
    for n in 0..=4 {
        assert!((150..=200).contains(&PriceHook::new((n, 4)).unwrap().price(&s_o, &c_o)));
    }
}

#[test]
fn hook_called_once_per_fill_only_when_fill_happens() {
    let mut b = book();
    pair(&mut b, 1, 2, 11, (10, 100, 200), (10, 150, 250));
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert_eq!(out.hook_calls, out.fills.len());
    assert_eq!(out.hook_calls, 1);

    let mut b2 = book();
    pair(&mut b2, 1, 2, 11, (10, 300, 400), (10, 100, 200));
    let out2 = match_good(&b2, 11, None, 0, &PriceHook::default()).unwrap();
    assert_eq!(out2.hook_calls, 0, "没成交不调钩子");
}

#[test]
fn price_ratio_uses_wide_intermediates() {
    assert!(PriceHook::new((1, 0)).is_err());
    let mut b = book();
    let id = b.insert_open(ask(1, 11, 1, 0, i64::MAX, 8), 0).unwrap();
    let a = b.get(id).unwrap();
    assert_eq!(
        PriceHook::new((i64::MAX, i64::MAX)).unwrap().price(a, a),
        i64::MAX
    );
}

#[test]
fn permutation_respects_multiplicity() {
    assert!(is_permutation(&[1, 2, 1], &[1, 1, 2]));
    assert!(!is_permutation(&[1, 2, 2], &[1, 1, 2]));
    assert!(!is_permutation(&[2, 2, 1], &[1, 1, 2]));
}
