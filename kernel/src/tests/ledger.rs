use super::sample_world;
use crate::{Cell, Ledger, Move, World, GONE, HOLD, IN_TRANSIT, MONEY_GOOD_ID, SINK_ENTITY_ID};
// ---- 第 1 步：库存 = hold 态视图 ----

#[test]
fn inventory_is_hold_state_view() {
    let w = sample_world();
    assert_eq!(w.ledger.balance(Cell::new(1, 11, HOLD)), 100);
    assert_eq!(w.ledger.balance(Cell::new(1, 3, HOLD)), 5);
    assert_eq!(w.ledger.balance(Cell::new(1, 2, HOLD)), 0);
    assert_eq!(w.ledger.holdings(1), vec![(3, 5), (11u32, 100i64)]);
    // 货币在 good_id = 0 的 hold 格
    assert_eq!(w.ledger.balance(Cell::new(1, MONEY_GOOD_ID, HOLD)), 1000);
}

#[test]
fn seed_rejects_unregistered_good_and_sink_as_holder() {
    let mut w = World::new(3);
    w.catalogue_mut().register_good(11, &[], 0).unwrap();
    assert!(w.seed_holding(1, 2, 5).is_err(), "未登记商品应拒绝");
    assert!(
        w.seed_holding(SINK_ENTITY_ID, 11, 5).is_err(),
        "sink 不能当持有方"
    );
    assert!(w.seed_money(SINK_ENTITY_ID, 5).is_err());
}

#[test]
fn t2_fill_moves_hold_to_in_transit() {
    let mut w = sample_world();

    w.ledger_mut().apply(Ledger::t2_fill(1, 11, 40)).unwrap();
    assert_eq!(w.ledger.states_of(1, 11), [60, 0, 0]);
    assert_eq!(w.ledger.total_in_transit(11), 40, "全局在途 = 40");
    // 在途不属于任何主体：任何别人的 states_of 都看不到它
    assert_eq!(w.ledger.states_of(2, 11), [0, 0, 0]);
}

#[test]
fn t2_overdraw_is_rejected_by_a4() {
    let mut w = sample_world();
    let err = w
        .ledger_mut()
        .apply(Ledger::t2_fill(1, 11, 101))
        .unwrap_err();
    assert!(err.detail.contains("A4"), "{}", err.detail);
    // 回滚：账与之前一致
    assert_eq!(w.ledger.states_of(1, 11), [100, 0, 0]);
    assert_eq!(w.ledger.total_in_transit(11), 0);
}

#[test]
fn a1_detects_wrong_good_id_on_either_end() {
    // 两端物与 move.good_id 不一致：这是搬运写错的典型，必须拒绝
    let mut w = sample_world();
    let bad = Move {
        kind: "t2_fill",
        from: Cell::new(1, 11, HOLD),
        to: Cell::new(0, 2, IN_TRANSIT), // 写错了物
        qty: 10,
        good_id: 11,
    };
    let err = w.ledger_mut().apply(bad).unwrap_err();
    assert!(err.detail.contains("物不一致"), "{}", err.detail);
    assert_eq!(w.ledger.states_of(1, 11), [100, 0, 0]);
    assert_eq!(w.ledger.states_of(1, 2), [0, 0, 0]);
}

#[test]
fn a1_and_a4_are_actually_running() {
    let mut l = Ledger::new(4, 0);
    l.seed_add(1, 11, 1).unwrap();
    let mut m = Ledger::t2_fill(1, 11, 1);
    m.to.good_id = 2;
    assert!(l.apply(m).is_err());
    assert!(l.apply(Ledger::t2_fill(1, 11, 2)).is_err());
    assert_eq!(l.states_of(1, 11), [1, 0, 0]);
}

#[test]
fn zero_qty_move_is_a_noop() {
    let mut w = sample_world();
    let before = w.ledger.move_count();
    w.ledger_mut().apply(Ledger::t2_fill(1, 11, 0)).unwrap();
    assert_eq!(w.ledger.move_count(), before, "零额搬运不记账");
    assert_eq!(w.ledger.states_of(1, 11), [100, 0, 0]);
}

#[test]
fn negative_qty_rejected() {
    let mut w = sample_world();
    assert!(w.ledger_mut().apply(Ledger::t2_fill(1, 11, -5)).is_err());
}

#[test]
fn out_of_range_entity_rejected() {
    let mut w = sample_world();
    let m = Move {
        kind: "t2_fill",
        from: Cell::new(99, 11, HOLD),
        to: Cell::new(99, 11, IN_TRANSIT),
        qty: 1,
        good_id: 11,
    };
    assert!(w.ledger_mut().apply(m).is_err());
}

#[test]
fn slot_dropped_when_all_three_states_zero() {
    // 三态全零即删条目：这是稀疏账本的自洽条件，也是世界文件「三态全零拒绝」的前提。
    let mut l = Ledger::new(3, SINK_ENTITY_ID);
    l.seed_add(1, 11, 5).unwrap();
    l.apply(Move {
        kind: "t3_settle",
        from: Cell::new(1, 11, HOLD),
        to: Cell::new(2, 11, HOLD),
        qty: 5,
        good_id: 11,
    })
    .unwrap();
    assert!(!l.entries(2).is_empty());
    l.apply(Move {
        kind: "t3_settle",
        from: Cell::new(2, 11, HOLD),
        to: Cell::new(SINK_ENTITY_ID, 11, GONE),
        qty: 5,
        good_id: 11,
    })
    .unwrap();
    assert!(l.entries(2).is_empty(), "三态全零后条目必须消失");
}

#[test]
fn seed_does_not_touch_sink_gone() {
    // 初值是「世界定义带来的量」，不是「从系统里离开的量」。
    // 若走 sink.gone，gone 会出现负数，等于允许东西从系统外回来——A4 明确禁止。
    let w = sample_world();
    assert_eq!(w.ledger.balance(Cell::new(SINK_ENTITY_ID, 11, GONE)), 0);
    assert_eq!(
        w.ledger
            .balance(Cell::new(SINK_ENTITY_ID, MONEY_GOOD_ID, GONE)),
        0
    );
    // 初值不产生搬运笔数（不是一笔流转）
    assert_eq!(w.ledger.move_count(), 0);
    // 但持有量确实到位
    assert_eq!(w.ledger.balance(Cell::new(1, 11, HOLD)), 100);
}

#[test]
fn gone_only_grows_and_stays_non_negative() {
    // gone 只增不减：这是它作为「累计离开量」的定义。
    // 但这里验证：正常路径下 gone 永远由搬运累加为正。
    let mut l = Ledger::new(3, SINK_ENTITY_ID);
    l.seed_add(1, 11, 50).unwrap();
    l.apply(Move {
        kind: "t3_settle",
        from: Cell::new(1, 11, HOLD),
        to: Cell::new(SINK_ENTITY_ID, 11, GONE),
        qty: 20,
        good_id: 11,
    })
    .unwrap();
    assert_eq!(l.balance(Cell::new(SINK_ENTITY_ID, 11, GONE)), 20);
    assert_eq!(l.balance(Cell::new(1, 11, HOLD)), 30);
    assert!(l.set_balance(0, 11, [0, 0, 19]).is_err());
}

#[test]
fn overflow_never_debits_source() {
    let mut l = Ledger::new(3, 0);
    l.seed_add(1, 2, i64::MAX).unwrap();
    l.seed_add(2, 2, 1).unwrap();
    l.apply(Ledger::t2_fill(1, 2, i64::MAX)).unwrap();
    assert!(l.apply(Ledger::t2_fill(2, 2, 1)).is_err());
    assert_eq!(l.states_of(2, 2)[HOLD as usize], 1);
    assert_eq!(l.total_in_transit(2), i64::MAX);
}

#[test]
fn inventory_delta_rejects_overflow_and_overdraw_before_writing() {
    let mut l = Ledger::new(3, SINK_ENTITY_ID);
    l.change_inventory(1, 2, i64::MAX).unwrap();
    assert!(l.change_inventory(1, 2, 1).is_err());
    assert!(l.change_inventory(1, 2, i64::MIN).is_err());
    assert_eq!(l.holdings(1), vec![(2, i64::MAX)]);
    l.change_inventory(1, 2, -i64::MAX).unwrap();
    assert_eq!(l.slots().count(), 0);
}
