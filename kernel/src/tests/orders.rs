use super::{ask, bid, book};
use crate::{match_good, ClearingTable, Ledger, Order, OrderStatus, PriceHook, SINK_ENTITY_ID};

#[test]
fn order_status_names_match_design() {
    let names: Vec<&str> = [
        OrderStatus::Open,
        OrderStatus::Filled,
        OrderStatus::Delivered,
    ]
    .iter()
    .map(|s| s.name())
    .collect();
    assert_eq!(names, ["挂单", "成交", "结束"]);
    assert_eq!(OrderStatus::from_name("挂单"), Some(OrderStatus::Open));
    assert_eq!(OrderStatus::from_name("成交"), Some(OrderStatus::Filled));
    assert_eq!(OrderStatus::from_name("结束"), Some(OrderStatus::Delivered));
    assert!(OrderStatus::from_name("待成交").is_none());
    assert!(OrderStatus::Delivered.is_terminal());

    assert!(!OrderStatus::Open.is_terminal());
    assert!(!OrderStatus::Filled.is_terminal());
}

#[test]
fn insert_open_injects_id_and_tick() {
    let mut b = book();
    let id = b.insert_open(ask(1, 11, 10, 100, 200, 5), 0).unwrap();
    assert_eq!(id, 0);
    let o = b.get(id).unwrap();
    assert_eq!(o.status, OrderStatus::Open);
    assert_eq!(o.created_at, 0);
    assert_eq!(o.deleted_at, 5);
    assert_eq!(b.next_id(), 1);
}

#[test]
fn labor_listing_ignores_duration() {
    let mut b = book();
    let mut listing = bid(2, 1, 1, 5, 8, 5);
    listing.duration = Some(37);
    let id = b.insert_open(listing, 0).unwrap();
    assert_eq!(b.get(id).unwrap().duration, 0);
}

#[test]
fn insert_rejects_bad_ranges_and_qty() {
    let mut b = book();
    assert!(
        b.insert_open(ask(1, 11, 0, 100, 200, 5), 0).is_err(),
        "qty 必须 > 0"
    );
    assert!(b.insert_open(ask(1, 11, -1, 100, 200, 5), 0).is_err());
    assert!(
        b.insert_open(ask(1, 11, 5, 300, 200, 5), 0).is_err(),
        "min > max"
    );
    assert!(
        b.insert_open(ask(1, 11, 5, 100, 200, 0), 3).is_err(),
        "deleted_at 早于 created_at"
    );
    // 闭区间：min == max 合法（成交单就是这个形状）
    assert!(b.insert_open(ask(1, 11, 5, 100, 100, 5), 0).is_ok());
}

#[test]
fn interval_overlap_is_closed() {
    let a = Order {
        order_id: 0,
        seller_id: 1,
        buyer_id: 2,
        good_id: 11,
        qty: 1,
        price_min: 100,
        price_max: 200,
        duration: 0,
        created_at: 0,
        deleted_at: 0,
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
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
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
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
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
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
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
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    assert!(
        b.fill_pair(open, counterpart, 1, 99, 0).is_err(),
        "低于下界"
    );
    assert!(
        b.fill_pair(open, counterpart, 1, 201, 0).is_err(),
        "高于上界"
    );
    assert!(
        b.fill_pair(open, counterpart, 11, 150, 0).is_err(),
        "超过剩余量"
    );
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
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    let filled = b.fill_pair(open, counterpart, 3, 150, 7).unwrap();
    let f = b.get(filled).unwrap();
    assert_eq!(f.created_at, 7);
    assert_eq!(b.get(open).unwrap().created_at, 0);
    assert_eq!(f.deleted_at, 12);
}

#[test]
fn one_tick_multi_fill_does_not_double_spend_a_listing() {
    // 两张卖单各 3 件、一张买单 6 件：撮合应产出一笔 3+3 或合并消耗，
    // 绝不能在第一笔吃完买单后，第二笔又按原量去要一次。
    let mut b = book();
    let a1 = b.insert_open(ask(1, 11, 3, 100, 200, 99), 0).unwrap();
    let a2 = b.insert_open(ask(3, 11, 3, 100, 200, 99), 0).unwrap();
    let bid1 = b.insert_open(bid(2, 11, 6, 100, 200, 99), 0).unwrap();
    let out = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert_eq!(out.fills.len(), 2, "两张卖单各配一次");
    let total: i64 = out.fills.iter().map(|f| f.qty).sum();
    assert_eq!(total, 6, "总共吃掉买单的 6 件，不多不少");
    // 逐笔开票：每张卖单各被吃掉 3 件，买单在第二笔后吃净
    // 分配阶段只记临时容器，落库由准入之后调 commit_reserve
    let mut reserves = Vec::new();
    for f in &out.fills {
        b.reserve_fill(&mut reserves, f);
        b.fill_pair(f.ask_order, f.bid_order, f.qty, f.price, 0)
            .unwrap();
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
    let s = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let c = b.insert_open(bid(2, 11, 10, 100, 200, 99), 0).unwrap();
    let _ = match_good(&b, 11, None, 0, &PriceHook::default()).unwrap();
    assert_eq!(b.get(s).unwrap().qty, 10, "撮合后挂出单原封不动");
    assert_eq!(b.get(c).unwrap().qty, 10);
}

#[test]
fn expired_listings_cannot_enter_or_fill() {
    let mut b = book();
    assert!(b.insert_open(ask(1, 11, 1, 1, 1, 4), 4).is_err());
    let id = b.insert_open(ask(1, 11, 1, 1, 1, 5), 4).unwrap();
    assert!(b.check_fill(id, 1, 1, 5).is_err());
}

#[test]
fn same_side_wait_gives_the_same_settlement_tick() {
    // 两张挂单同一天挂出、同一天成交：补完等待期后相等，结算 tick 就是「成交 tick + 结算时间」。
    let mut b = book();
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 3).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 10, 0, 100000, 99), 3).unwrap();
    let filled = b.fill_pair(open, counterpart, 4, 150, 3).unwrap();
    let f = b.get(filled).unwrap();
    assert_eq!((f.created_at, f.deleted_at), (3, 8), "挂单即结算 5 tick 后");
}

#[test]
fn clearing_tick_is_always_deleted_at() {
    // 清算表索引键永远就是 deleted_at，不按别的规则分支。
    let mut b = book();
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    // 成交 t=7：两边各 5 + 7 = 12
    let a = b.fill_pair(open, counterpart, 4, 150, 7).unwrap();
    assert_eq!(b.clearing_tick(a), Some(12), "落 清算[deleted_at]");

    let c = b.fill_pair(open, counterpart, 6, 150, 7).unwrap();
    assert_eq!(
        b.clearing_tick(c),
        Some(12),
        "同一 tick 两笔，结算 tick 相同"
    );
}

#[test]
fn open_order_has_no_clearing_tick() {
    // 挂出单不是成交单，不进清算表
    let mut b = book();
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 7).unwrap();
    assert_eq!(b.clearing_tick(open), None);
    assert_eq!(b.clearing_tick(9999), None, "不存在的单");
}

#[test]
fn settle_marks_terminal_and_counts_on_entity() {
    let mut b = book();
    let mut l = Ledger::new(4, SINK_ENTITY_ID);
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    let filled = b.fill_pair(open, counterpart, 10, 150, 0).unwrap();
    let o = b.settle(filled, true, &mut l).unwrap();
    assert_eq!(o.status, OrderStatus::Delivered);
    assert!(b.get(filled).is_none(), "终态即出表");
    assert_eq!(l.settled_count(1), 1);
    assert_eq!(l.settled_count(2), 1, "成交单两边都记一笔");
}

#[test]
fn unsettled_remaining_matches_filled_orders() {
    let mut b = book();
    assert_eq!(b.unsettled_remaining(), 0);
    let o1 = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    b.insert_open(ask(3, 2, 7, 100, 200, 50), 0).unwrap();
    assert_eq!(b.unsettled_remaining(), 0, "挂出单不算在途");
    b.fill_pair(o1, counterpart, 4, 150, 0).unwrap();
    b.fill_pair(o1, counterpart, 2, 150, 0).unwrap();
    assert_eq!(b.unsettled_remaining(), 6, "只算成交单");
    assert_eq!(b.unsettled_remaining_by_good(), vec![(11u32, 6i128)]);
}

#[test]
fn remove_open_only_removes_open() {
    let mut b = book();
    let open = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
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
    let a = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    b.insert_open(ask(1, 11, 5, 100, 200, 50), 0).unwrap();
    b.insert_open(ask(3, 2, 5, 100, 200, 50), 0).unwrap();
    assert_eq!(b.open_orders_of_good(11).len(), 2);
    assert_eq!(b.open_orders_of_good(2).len(), 1);
    b.remove_open(a).unwrap();
    assert_eq!(b.open_orders_of_good(11).len(), 1);
}

#[test]
fn of_entity_shows_open_and_unsettled_filled() {
    let mut b = book();
    let a = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    let counterpart = b.insert_open(bid(2, 11, 20, 0, 100000, 99), 0).unwrap();
    b.fill_pair(a, counterpart, 4, 150, 0).unwrap();
    // 实体 1 是卖方：挂出单剩量 + 成交单，两张都算它的
    assert_eq!(b.of_entity(1).len(), 2);
    assert_eq!(b.of_entity(2).len(), 2, "买方自己的挂出单 + 那张成交单");
    assert_eq!(b.of_entity(3).len(), 0);
}
#[test]
fn order_ids_are_monotonic_and_never_reused() {
    let mut b = book();
    let a = b.insert_open(ask(1, 11, 10, 100, 200, 99), 0).unwrap();
    b.remove_open(a).unwrap();
    let c = b.insert_open(ask(1, 11, 10, 100, 200, 50), 0).unwrap();
    assert_eq!(c, a + 1, "撤单后 id 不复用");
}

#[test]
fn selective_cancellation_preserves_invoices_and_other_expirations() {
    let mut b = book();
    let a = b.insert_open(ask(1, 11, 5, 10, 10, 2), 0).unwrap();
    let c = b.insert_open(bid(2, 11, 5, 10, 10, 3), 0).unwrap();
    let filled = b.fill_pair(a, c, 1, 10, 0).unwrap();
    assert!(b.take_filled(a).is_err());
    b.discard_open_of(1);
    assert!(b.get(a).is_none());
    assert!(b.take_expired(2).is_empty());
    assert_eq!(b.take_expired(3)[0].order_id, c);
    b.insert_open(ask(1, 11, 1, 10, 10, 12), 4).unwrap();
    b.discard_open();
    assert_eq!(b.expiry_len(), 0);
    assert_eq!(b.take_filled(filled).unwrap().qty, 1);
    assert!(b.take_filled(filled).is_err());
    assert!(b.is_empty());
}
