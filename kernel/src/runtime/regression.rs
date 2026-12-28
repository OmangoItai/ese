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
    state.schedule.queues_mut(1).goods = vec![Proposal::custom(3, 4, 2, 1, 10); n as usize];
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
    let mut base = Schedule::default();
    base.queues_mut(2).production = (1..=rows).rev().map(|e| (e, 8, 1)).collect();
    timed("各域查询自身计划", || {
        for e in 1..=rows {
            let p = Plan::new(&base, Authority::Subjects(vec![e].into()), 1);
            let found = p.rows(Queue::Production, 2).unwrap();
            assert!(
                matches!(found.as_slice(),[Instruction::Production{entity_id,..}] if *entity_id==e)
            );
        }
    });
    let first = Plan::new(&base, Authority::Subjects(vec![1].into()), 1);
    base.take(2);
    let second = Plan::new(&base, Authority::Subjects(vec![1].into()), 1);
    assert_eq!(first.ticks(Queue::Production).unwrap(), [2]);
    assert!(second.ticks(Queue::Production).unwrap().is_empty());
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
