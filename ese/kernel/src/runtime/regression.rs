//! 固定种子的正常小例与同路径 Release 分项负载。耗时不作断言。
use super::{allocations::measure, tests::Bank, *};
use std::time::Instant;

fn trading(n: i64, delay: u32) -> State {
    let mut w = crate::World::new(5);
    w.catalogue_mut().register_good(2, &[], delay).unwrap();
    let mut d = crate::tests::trading_definition(&w);
    d.tax_ratio = (1, 10);
    w.configure(d).unwrap();
    w.seed_holding(3, 2, n).unwrap();
    w.seed_money(4, n * 10).unwrap();
    let mut state = State::new(&w, 42, "1".into(), &Bank::default()).unwrap();
    state.set_output(false, false);
    state
}

fn timed<T>(name: &str, f: impl FnOnce() -> T) -> T {
    let start = Instant::now();
    let (result, calls, bytes) = measure(f);
    eprintln!(
        "{name}: {:?}, allocations={calls}, bytes={bytes}",
        start.elapsed()
    );
    result
}

fn delivery(n: i64, delay: u32) {
    let mut state = trading(n, delay);
    let bank = Bank::default();
    state.schedule.queues_mut(1).goods = vec![Proposal::direct(3, 4, 2, 1, 10); n as usize];
    let (mut state, report) = timed("交易与当轮交付", || state.advance(&bank).unwrap());
    assert!(report.accepted.is_empty() && report.moves.is_empty());
    assert_eq!(state.hold(2, 0), n);
    if delay != 0 {
        assert_eq!(state.ledger.total_in_transit(2), n);
        assert_eq!(state.ledger.total_in_transit(0), 9 * n);
        assert_eq!(state.clearing.len(), n as usize);
        state.verify().unwrap();
        state = timed("旧单交付", || state.advance(&bank).unwrap().0);
    }
    assert_eq!(state.hold(3, 0), 9 * n);
    assert_eq!(state.hold(4, 2), n);
    assert_eq!(state.hold(2, 0), n);
    assert_eq!(state.ledger.total_in_transit(2), 0);
    assert_eq!(state.ledger.total_in_transit(0), 0);
    assert!(state.clearing.is_empty() && state.pending.is_empty());
    state.verify().unwrap();
}

fn calendar(count: usize, rows: u32) {
    let mut state = trading(1, 1);
    // 只构造调度表，零到期绝不能解引用这些槽位或创建决策输入。
    state.scopes = (0..count)
        .map(|slot| DecisionScope {
            slot,
            members: vec![slot as u32 + 1],
        })
        .collect();
    state.next_decision = vec![31; count].into();
    state.index_decisions();
    let (rules, n, bytes) = measure(|| state.decisions(&Bank::default()).unwrap());
    assert_eq!((n, bytes), (0, 0));
    assert_eq!(rules.tax_ratio, (0, 1));
    assert_eq!(state.decision_due[&31].len(), count);
    // CP1a：第 2 轮decide 和 allocate 均未到期，仍须处理预约申报与直接交易。
    let bank = Bank {
        allocate_mode: true,
        ..Bank::default()
    };
    state.mode = Mode::Allocate;
    state.next_allocation = Some(1);
    let (mut state, _) = state.advance(&bank).unwrap();
    assert_eq!(state.next_allocation, Some(31));
    {
        // 在副本上单独测量空批次，完整轮次仍只执行一次政府决策。
        let mut probe = state.clone();
        let start = Instant::now();
        let (_, calls, bytes) = measure(|| {
            probe.decisions(&bank).unwrap();
            probe.run_allocate(&bank).unwrap();
            std::hint::black_box(probe.macro_orders());
        });
        assert_eq!((calls, bytes), (0, 0));
        eprintln!(
            "CP1a scopes={count} tick=2 allocations={calls} elapsed={:?}",
            start.elapsed()
        );
    }
    state
        .schedule
        .queues_mut(2)
        .goods
        .push(Proposal::direct(3, 4, 2, 1, 10));
    state
        .schedule
        .apply(
            Edit {
                tick: 2,
                kind: Queue::GoodsOrders,
                position: None,
                value: Some(Instruction::Order(crate::Listing {
                    seller_id: 3,
                    buyer_id: 0,
                    good_id: 2,
                    qty: 100,
                    price_min: 0,
                    price_max: 10,
                    deleted_at: 4,
                    duration: None,
                })),
            },
            &Authority::AllocateSubjects(vec![3].into()),
            &mut Default::default(),
        )
        .unwrap();
    let (state, _) = state.advance(&bank).unwrap();
    assert_eq!(state.decision_due[&31].len(), count);
    assert_eq!(state.next_allocation, Some(31));
    assert_eq!(state.macro_orders().get(0).unwrap().qty, 100);
    assert_eq!(state.ledger.total_in_transit(2), 1);
    drop(state);
    let mut base = Schedule::default();
    base.queues_mut(2).production = (1..=rows).rev().map(|e| (e, 8, 1)).collect();
    timed("各域查询自身计划", || {
        for e in 1..=rows {
            let p = Plan::new(&base, Authority::MarketSubjects(vec![e].into()), 1);
            let found = p.rows(Queue::Production, 2).unwrap();
            assert!(
                matches!(found.as_slice(),[Instruction::Production{entity_id,..}] if *entity_id==e)
            );
        }
    });
    let first = Plan::new(&base, Authority::MarketSubjects(vec![1].into()), 1);
    base.take(2);
    let second = Plan::new(&base, Authority::MarketSubjects(vec![1].into()), 1);
    assert_eq!(first.ticks(Queue::Production).unwrap(), [2]);
    assert!(second.ticks(Queue::Production).unwrap().is_empty());
}

fn clear_reports(count: usize) {
    let mut state = trading(1, 1);
    let bank = Bank {
        allocate_mode: true,
        clear_orders: true,
        ..Default::default()
    };
    state.mode = Mode::Allocate;
    state.next_allocation = Some(1);
    let (mut state, _) = state.advance(&bank).unwrap();
    // 插入报价后只计 P3.2 的开销。三个索引共享的旧快照必须保持可读。
    state.next_allocation = Some(2);
    for i in 0..count {
        let good = (i % 3) as u32;
        state
            .book
            .insert_open(
                crate::Listing {
                    seller_id: 0,
                    buyer_id: 3,
                    good_id: good,
                    qty: 100,
                    price_min: 0,
                    price_max: 0,
                    deleted_at: 3 + (i % 4) as u32,
                    duration: (good == 0).then_some(10),
                },
                1,
            )
            .unwrap();
    }
    let before = state.macro_orders();
    let watermark = state.book.next_id();
    timed(&format!("CP1e clear={count}"), || {
        state.run_allocate(&bank).unwrap()
    });
    assert_eq!((0..3).map(|g| before.len(g)).sum::<usize>(), count);
    assert_eq!(state.next_allocation, Some(32));
    assert_eq!(state.book.next_id(), watermark);
    assert_eq!(state.book.allocated_pages(), 0);
    assert_eq!(state.book.expire_count(6), 0);
    assert!(state.book.sizes().is_empty());
    assert!(state.book.of_entity(3).is_empty());
    assert!((0..3).all(|g| state.macro_orders().len(g) == 0));
    state.verify().unwrap();
}

#[test]
fn cp1_clear_reports_with_and_without_orders() {
    clear_reports(0);
    clear_reports(513);
}

#[test]
#[ignore = "CP1 大量申报清空，单进程 Release 下运行"]
fn cp1_clear_100k() {
    clear_reports(100_000);
}

#[test]
fn indexed_delivery_and_calendar() {
    for delay in [0, 1] {
        delivery(7, delay);
    }
    calendar(3, 3);
}

#[test]
#[ignore = "R4.1 Release 专项"]
fn r4_delivery_and_calendar() {
    calendar(1_000_000, 100_000);
    for delay in [0, 1] {
        delivery(100_000, delay);
    }
}
