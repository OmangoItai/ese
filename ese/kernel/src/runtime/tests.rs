//! 场景 4、6。同步点就在被测任务两端，超时只用于中止死锁。
use super::*;
use crate::Listing;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

type Point = (&'static str, bool);

#[derive(Default)]
pub(super) struct Bank {
    pub(super) fail_delivery: bool,
    pub(super) trace: Option<Trace>,
    pub(super) allocate_mode: bool,
    pub(super) clear_orders: bool,
    // 启用 3 号主体时，分别指定decide 和 allocate 的调用间隔。
    pub(super) intervals: Option<(u32, u32)>,
    pub(super) serial: bool,
    pub(super) invalid_delivery: Option<u64>,
    pub(super) insolvent: Option<u32>,
    pub(super) payments: Option<fn(&[DueDebt]) -> Vec<(u64, i64)>>,
}

impl Policy for Bank {
    type Error = String;

    fn checkpoint(&self, name: &'static str, start: bool) {
        if let Some(trace) = &self.trace {
            if name == "layoffs" || name == "employment" {
                assert_eq!(std::thread::current().id() == trace.owner, self.serial);
            }
            trace.record((name, start));
        }
    }
    fn serial_execution(&self) -> bool {
        self.serial
    }
    fn is_allocate(&self) -> Result<bool, String> {
        Ok(self.allocate_mode)
    }
    fn same_decision(&self, _: &Self, _: Option<usize>, _: Option<usize>) -> Result<bool, String> {
        Ok(true)
    }
    fn decision_scopes(
        &self,
        _: u32,
        _: &Map<u32, Vec<u32>>,
    ) -> Result<Vec<DecisionScope>, String> {
        Ok(self
            .intervals
            .map(|_| DecisionScope {
                slot: 0,
                members: vec![3],
            })
            .into_iter()
            .collect())
    }
    fn decide(
        &self,
        _: usize,
        subjects: Vec<Decision<'_>>,
        plan: Plan,
    ) -> Result<Submission, String> {
        assert_eq!(subjects[0].entity, 3);
        assert_eq!(
            plan.check_write(Queue::Production).is_err(),
            self.allocate_mode
        );
        let (edits, clear_orders) = plan.finish();
        Ok(Submission {
            edits,
            clear_orders,
            interval: self.intervals.unwrap().0,
        })
    }
    fn regulate(&self, _: u32, _: u32, _: u32) -> Result<Declarations, String> {
        Ok(Declarations {
            tax_ratio: (0, 1),
            ..Default::default()
        })
    }
    fn order_due(&self, orders: &[&crate::Order]) -> Result<Vec<u64>, String> {
        assert!(orders
            .iter()
            .all(|o| o.status == crate::OrderStatus::Filled));
        let ids: Vec<_> = orders.iter().map(|o| o.order_id).collect();
        assert!(ids.windows(2).all(|w| w[0] < w[1]));
        if self.invalid_delivery.is_some_and(|id| ids.contains(&id)) {
            return Ok(vec![]);
        }
        if self.fail_delivery && !ids.is_empty() {
            return Err("交付失败".into());
        }
        Ok(ids)
    }
    fn has_order_debts(&self) -> bool {
        self.payments.is_some()
    }
    fn has_declare_bankruptcy(&self) -> bool {
        self.insolvent.is_some()
    }
    fn order_debts(&self, debts: &[DueDebt]) -> Result<Option<Vec<(u64, i64)>>, String> {
        Ok(self.payments.map(|pay| pay(debts)))
    }
    fn declare_bankruptcy(
        &self,
        states: Map<u32, EnterpriseView<'_>>,
    ) -> Result<(Vec<u32>, Vec<Liquidation>), String> {
        let ids = self
            .insolvent
            .into_iter()
            .filter(|id| {
                states
                    .get(id)
                    .is_some_and(|s| !s.bankrupt && !s.debts.is_empty() && s.cash == 0)
            })
            .collect();
        Ok((ids, vec![]))
    }
    fn market(&self, _: &Arc<State>) -> Result<crate::market::Groups<crate::Fill>, String> {
        Ok(Default::default())
    }
    fn allocate(&self, mut plan: Plan) -> Result<Submission, String> {
        assert!(self.allocate_mode);
        if self.clear_orders {
            plan.clear_orders()?;
        }
        let (edits, clear_orders) = plan.finish();
        Ok(Submission {
            edits,
            interval: self.intervals.map_or(30, |(_, interval)| interval),
            clear_orders,
        })
    }
    fn admit(&self, _: &Proposal) -> Result<bool, String> {
        Ok(true)
    }
}

pub(super) struct Trace {
    owner: std::thread::ThreadId,
    events: Mutex<Vec<Point>>,
    changed: Condvar,
    // 进入左侧任务后，等到右侧同步点才继续。
    waits: Vec<(&'static str, Point)>,
}

fn start(name: &'static str) -> Point {
    (name, true)
}
fn end(name: &'static str) -> Point {
    (name, false)
}

impl Trace {
    fn new(waits: Vec<(&'static str, Point)>) -> Self {
        Self {
            owner: std::thread::current().id(),
            events: Mutex::default(),
            changed: Condvar::new(),
            waits,
        }
    }

    fn record(&self, point: Point) {
        let mut events = self.events.lock().unwrap();
        events.push(point);
        self.changed.notify_all();
        if let Some((_, target)) = self.waits.iter().find(|(name, _)| start(name) == point) {
            let (events, _) = self
                .changed
                .wait_timeout_while(events, Duration::from_secs(10), |events| {
                    !events.contains(target)
                })
                .unwrap();
            assert!(
                events.contains(target),
                "{point:?} 等待 {target:?} 超时 {events:?}"
            );
        }
    }

    fn check(&self, parallel_prepare: bool) {
        let events = self.events.lock().unwrap();
        let index = |point| events.iter().position(|&e| e == point).unwrap();
        for &(name, point) in &self.waits {
            assert!(index(point) < index(end(name)), "{events:?}");
        }
        if parallel_prepare {
            for name in ["expiry", "completion"] {
                assert!(index(end(name)) < index(start("clearing")), "{events:?}");
            }
        }
        for (before, after) in [
            ("loans", "goods"),
            ("loans", "employment"),
            ("layoffs", "employment"),
            ("goods", "delivery"),
            ("delivery", "production"),
            ("employment", "production"),
        ] {
            assert!(index(end(before)) < index(start(after)), "{events:?}");
        }
    }
}

fn scheduled_world() -> State {
    let mut world = crate::World::new(6);
    for id in [2, 3] {
        world.catalogue_mut().register_good(id, &[], 0).unwrap();
    }
    let mut def = crate::tests::trading_definition(&world);
    def.enterprises.remove(&5);
    def.entity_kinds[5] = crate::world::EntityKind::Household;
    def.household_count = 1;
    def.households.insert(5, (1, 0));
    def.enterprises
        .extend([(3, (vec![2], 1)), (4, (vec![3], 1))]);
    def.recipes
        .insert(7, (Map::new(), Map::from([(2, 2)]), 1, 1));
    def.recipes
        .insert(8, (Map::from([(2, 2)]), Map::from([(3, 3)]), 1, 0));
    def.pay_period = 10;
    world.configure(def).unwrap();
    world.seed_money(3, 2).unwrap();
    let bank = Bank::default();
    let mut state = State::new(&world, 42, "1".into(), &bank).unwrap();
    let first = state.schedule.queues_mut(1);
    first.employment.push(Proposal::direct(5, 3, 1, 1, 1));
    first.production.push((3, 7, 1));
    let (mut state, _) = state.advance(&bank).unwrap();
    state
        .book
        .insert_open(
            Listing {
                seller_id: 3,
                buyer_id: 0,
                good_id: 2,
                qty: 1,
                price_min: 2,
                price_max: 2,
                deleted_at: 2,
                duration: None,
            },
            1,
        )
        .unwrap();
    let second = state.schedule.queues_mut(2);
    let mut loan = Proposal::direct(3, 4, 0, 2, 0);
    loan.duration = Some(2);
    second.loans.push(loan);
    second.layoffs.push((3, 1));
    second.goods.push(Proposal::direct(3, 4, 2, 2, 1));
    second.employment.push(Proposal::direct(5, 4, 1, 1, 1));
    second.production.push((4, 8, 1));
    state
}

#[test]
fn parallel_paths_wait_only_for_direct_predecessors() {
    let initial = scheduled_world();
    let mut baseline = None;
    for waits in [
        vec![
            ("expiry", end("completion")),
            ("completion", start("expiry")),
            ("loans", start("layoffs")),
            ("layoffs", end("delivery")),
        ],
        vec![
            ("completion", end("expiry")),
            ("expiry", start("completion")),
            ("layoffs", start("loans")),
            ("loans", end("layoffs")),
            ("goods", start("employment")),
            ("employment", end("delivery")),
        ],
        vec![("goods", end("employment")), ("employment", start("goods"))],
    ] {
        let bank = Bank {
            trace: Some(Trace::new(waits)),
            ..Default::default()
        };
        let (state, report) = initial.clone().advance(&bank).unwrap();
        bank.trace.unwrap().check(true);
        state.verify().unwrap();
        assert_eq!(report.expired, 1);
        assert_eq!(report.layoffs[0].actual, 1);
        assert_eq!(report.accepted.len(), 3);
        assert_eq!(report.cleared_now, [1]);
        assert_eq!(state.hold(4, 3), 3);
        assert_eq!(state.seq, 1);
        let result = (state.snapshot().unwrap(), report);
        if let Some(expected) = &baseline {
            assert_eq!(&result, expected);
        } else {
            baseline = Some(result);
        }
    }
}

// 从已提交的排程出发，隔离两种模式共用的五队列调度。主体提交和撮合由驱动联调覆盖。
fn hundred_tick_world(bank: &Bank) -> State {
    let mut world = crate::World::new(7);
    world.catalogue_mut().register_good(2, &[], 0).unwrap();
    world.catalogue_mut().register_good(3, &[], 4).unwrap();
    let mut def = crate::tests::trading_definition(&world);
    def.enterprises.remove(&5);
    def.entity_kinds[5] = crate::world::EntityKind::Household;
    def.household_count = 1;
    def.households.insert(5, (3, 0));
    def.enterprises
        .extend([(4, (vec![3], 1)), (6, (vec![3], 1))]);
    def.recipes
        .insert(8, (Map::from([(2, 1)]), Map::from([(3, 2)]), 1, 3));
    def.pay_period = 10;
    world.configure(def).unwrap();
    world.seed_money(3, 10).unwrap();
    world.seed_money(4, 1000).unwrap();
    world.seed_holding(3, 2, 101).unwrap();
    world.seed_holding(3, 3, 100).unwrap();
    let mut state = State::new(&world, 42, "1".into(), bank).unwrap();
    for t in 1..=100 {
        let q = state.schedule.queues_mut(t);
        q.goods.push(Proposal::direct(3, 4, 2, 1, 1));
        q.goods.push(Proposal::direct(3, 4, 3, 1, 2));
        if t == 1 {
            let mut loan = Proposal::direct(3, 6, 0, 2, 0);
            loan.duration = Some(1);
            q.loans.push(loan);
            q.goods.push(Proposal::direct(3, 6, 2, 1, 2));
        } else {
            q.layoffs.push((4, 1));
        }
        q.employment
            .push(Proposal::direct(5, 4, 1, if t == 1 { 2 } else { 1 }, 1));
        if t % 3 == 0 {
            q.production.push((4, 8, 1));
        }
    }
    state
}

fn hundred_ticks(mut bank: Bank, resume: bool) -> Vec<(String, TickReport)> {
    let mut state = hundred_tick_world(&bank);
    let trace = bank.trace.as_ref().unwrap();
    let mut results = vec![];
    for t in 1..=100 {
        if resume && t == 31 {
            // P1 的旧单应正常交付，P3 故意漏掉新单。失败后从第 30 轮末档恢复。
            let before = state.snapshot().unwrap();
            bank.invalid_delivery = Some(state.book.next_id());
            let error = state.advance(&bank).err().unwrap();
            assert!(error.contains("order_due"));
            state = State::restore(&before, "1", &bank).unwrap();
            assert_eq!(state.snapshot().unwrap(), before);
            bank.invalid_delivery = None;
            trace.events.lock().unwrap().clear();
        }
        let prior_seq = state.seq;
        let (next, report) = state.advance(&bank).unwrap();
        state = next;
        state.verify().unwrap();
        trace.check(false);
        trace.events.lock().unwrap().clear();
        if t >= 5 {
            assert_eq!(
                (report.cleared_past.len(), report.cleared_now.len()),
                (1, 1)
            );
        }
        assert_eq!(state.seq, prior_seq + u64::from(t > 1));
        let bytes = state.snapshot().unwrap();
        if t == 30 {
            assert!(state.business.bankrupt.contains(&6));
            assert_eq!(state.pending.len(), 4);
            assert_eq!(state.business.own(4).production.len(), 1);
            assert_eq!(state.business.own(6).debts.len(), 1);
            if resume {
                state = State::restore(&bytes, "1", &bank).unwrap();
                assert_eq!(state.snapshot().unwrap(), bytes);
            }
        }
        results.push((bytes, report));
    }
    results
}

#[test]
fn corrupt_in_transit_net_precedes_production_total_mismatch() {
    let bank = Bank::default();
    let (mut state, _) = hundred_tick_world(&bank).advance(&bank).unwrap();
    state.verify().unwrap();
    state.business.outputs.insert(3, 1);
    for expected in ["A2", "A3"] {
        if expected == "A3" {
            state.pending.values_mut().next().unwrap().net -= 1;
        }
        assert!(state.verify().unwrap_err().starts_with(expected));
        if cfg!(debug_assertions) {
            assert!(state.check_tick().unwrap_err().starts_with(expected));
        } else {
            state.check_tick().unwrap();
        }
        let saved = state.snapshot().unwrap();
        assert!(State::restore(&saved, "1", &bank).is_err());
    }
}

#[test]
fn hundred_ticks_match_across_execution_orders_and_restore() {
    for allocate_mode in [false, true] {
        let mut expected: Option<Vec<(String, TickReport)>> = None;
        for (serial, waits) in [
            (true, vec![]),
            (false, vec![("employment", end("delivery"))]),
            (false, vec![("goods", end("employment"))]),
        ] {
            for resume in [false, true] {
                let bank = Bank {
                    allocate_mode,
                    serial,
                    insolvent: Some(6),
                    trace: Some(Trace::new(waits.clone())),
                    ..Bank::default()
                };
                let actual = hundred_ticks(bank, resume);
                if let Some(baseline) = &expected {
                    assert_eq!(actual.len(), baseline.len());
                    for (i, row) in actual.iter().enumerate() {
                        assert_eq!(
                            row,
                            &baseline[i],
                            "tick {} allocate_mode={allocate_mode} serial={serial} \
                             resume={resume} waits={waits:?}",
                            i + 1
                        );
                    }
                } else {
                    expected = Some(actual);
                }
            }
        }
    }
}
