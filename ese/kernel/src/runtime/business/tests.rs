use super::*;
use crate::runtime::{tests::Bank, TickQueues};
use crate::world::EntityKind;

#[test]
fn two_versions_share_unchanged_records() {
    let mut original = pages::Pages::default();
    for id in 0u32..=5000 {
        original.insert(id, id);
    }
    let mut updated = original.clone();
    *updated.get_mut(&1).unwrap() = 45;
    assert_eq!(original[&1], 1);
    assert_eq!(updated[&1], 45);
    for id in 2..=5000 {
        assert!(std::ptr::eq(&original[&id], &updated[&id]));
    }
}

fn fixture(households: u32, workers: i64, payday: u32, cash: impl Fn(u32) -> i64) -> State {
    let mut w = crate::World::new(11 + households);
    w.catalogue_mut().register_good(2, &[], 0).unwrap();
    let mut d = crate::tests::definition();
    d.initial_mi.insert(2, 1);
    d.pay_period = payday;
    d.household_count = households;
    d.recipes.insert(7, (Map::new(), Map::from([(2, 2)]), 1, 2));
    d.recipes.insert(8, (Map::new(), Map::from([(2, 1)]), 1, 0));
    d.recipes.insert(9, (Map::new(), Map::from([(2, 1)]), 1, 3));
    for e in 3..11 {
        d.entity_kinds.push(EntityKind::Enterprise);
        d.enterprises.insert(e, (vec![2], 1));
    }
    for h in 11..11 + households {
        d.entity_kinds.push(EntityKind::Household);
        d.households.insert(h, (workers, 0));
    }
    w.configure(d).unwrap();
    for e in 3..11 {
        w.seed_money(e, cash(e)).unwrap();
    }
    State::new(&w, 42, "1".into(), &Bank::default()).unwrap()
}

#[test]
fn selected_subject_skips_unrequested_indexes_and_allocations() {
    use crate::runtime::allocations::measure;
    let mut s = fixture(1, 4, 4, |_| 10);
    let fields = SubjectFields::new(Some(&["entity_id", "ledger"]));
    let (_, baseline, bytes) = measure(|| s.selected_subject(3, fields));
    s.business.debt(5, 3, 2, 4, false).unwrap();
    s.business.hire(1, 11, 3, 2).unwrap();
    let mut queues = TickQueues::default();
    queues.production.push((3, 7, 1));
    s.produce(&mut queues).unwrap();
    s.book
        .insert_open(
            Listing {
                seller_id: 0,
                buyer_id: 3,
                good_id: 2,
                qty: 1,
                price_min: 1,
                price_max: 1,
                deleted_at: 3,
                duration: None,
            },
            1,
        )
        .unwrap();

    let (selected, count, size) = measure(|| s.selected_subject(3, fields));
    assert_eq!((count, size), (baseline, bytes));
    assert_eq!(selected.entity, 3);
    assert_eq!(selected.rows[&0][HOLD as usize], 10);
    assert!(selected.orders.is_empty());
    let b = &selected.business;
    assert!(b.debts.is_empty() && b.production.is_empty() && b.enterprise.is_none());
    assert!(b.payroll.is_empty() && b.employment.is_empty());
    let (_, ids, _) = measure(|| s.selected_subject(3, SubjectFields::new(Some(&["entity_id"]))));
    assert_eq!(ids, 0);
    let employment = s.selected_subject(3, SubjectFields::new(Some(&["employment"])));
    assert_eq!(employment.business.employment, [(3, 11, 2)]);
    assert!(employment.business.payroll.is_empty());

    let (full, all, total) = measure(|| s.quote_subject(3));
    assert_eq!(full.rows, selected.rows);
    assert_eq!(full.orders.len(), 1);
    assert_eq!(full.business.debts.len(), 1);
    assert_eq!(full.business.production.len(), 1);
    assert_eq!(full.business.payroll.len(), 1);
    assert!(full.business.enterprise.is_some());
    assert!(all > count && total > size);
    println!("subject allocations: id={ids}, id+ledger={count}/{size} B, full={all}/{total} B");
}

#[test]
fn layoffs_follow_seed_42_draws_and_use_total_headcount() {
    let mut s = fixture(3, 4, 4, |_| 0);
    for (h, n) in [(13, 2), (11, 2), (12, 4)] {
        assert!(s.business.hire(1, h, 3, n).unwrap());
    }
    let mut queues = TickQueues::default();
    queues.production.push((3, 7, 5));
    s.produce(&mut queues).unwrap();
    let mut draws = Vec::new();
    // 第 1 轮的三个随机数分别对 8、7、6 取余，得到 7、6、2。
    for (request, actual, [a, b, c]) in [
        (1, 1, [2, 4, 1]),
        (1, 1, [2, 4, 0]),
        (2, 1, [2, 3, 0]),
        (1, 0, [2, 3, 0]),
    ] {
        let rows = s
            .business
            .execute_layoffs(vec![(3, request)], s.tick, || {
                let x = crate::runtime::random::draw(s.seed, s.tick, &mut s.seq)?;
                draws.push(x);
                Ok(x)
            })
            .unwrap();
        assert_eq!(rows[0].actual, actual);
        let mut expected = vec![(3, 11, a), (3, 12, b), (3, 13, c)];
        expected.retain(|&(_, _, n)| n > 0);
        assert_eq!(s.business.own(3).employment, expected);
        assert_eq!(s.business.assigned(3), 5);
    }
    assert_eq!(s.seq, 3);
    assert_eq!(
        draws,
        [0x53ba6cfdfcdb2127, 0xfdd21d9420ff9139, 0xe22cac8b8fe60f5c]
    );
}

#[test]
fn employment_rehire_wage_ids_and_resume() {
    let mut s = fixture(1, 4, 4, |e| if e == 3 { 1 } else { 6 });
    let bank = Bank::default();
    let q = s.schedule.queues_mut(1);
    for e in [3, 4, 4, 5, 5] {
        q.employment.push(Proposal::direct(11, e, 1, 1, 1));
    }
    s.schedule.queues_mut(2).layoffs.push((3, 1));
    s.schedule
        .queues_mut(3)
        .employment
        .push(Proposal::direct(11, 3, 1, 1, 1));
    let (s, _) = s.advance(&bank).unwrap();
    assert_eq!(s.business.employed(11).unwrap(), 4);
    assert_eq!(
        s.business.own(11).employment,
        vec![(3, 11, 1), (4, 11, 2), (5, 11, 1)]
    );
    let (s, _) = s.advance(&bank).unwrap();
    assert_eq!(s.business.labor.links[&3][&11].earned, 1);
    assert_eq!(s.business.own(11).employment, vec![(4, 11, 2), (5, 11, 1)]);
    let checkpoint = s.snapshot().unwrap();
    let restored = State::restore(&checkpoint, "1", &bank).unwrap();
    assert_eq!(restored.snapshot().unwrap(), checkpoint);
    let run = |s: State| {
        let (s, _) = s.advance(&bank).unwrap();
        let (s, _) = s.advance(&bank).unwrap();
        assert_eq!(s.business.next_debt, 3);
        assert_eq!(s.business.debts.len(), 1);
        assert_eq!(s.business.debts[&0].outstanding, 1);
        assert_eq!(s.business.income[&11], 10);
        assert_eq!(s.business.index.overdue, Set::from([0]));
        assert_eq!(
            s.business.own(11).debts.keys().copied().collect::<Vec<_>>(),
            [0]
        );
        s.snapshot().unwrap()
    };
    assert_eq!(run(s), run(restored));
}

#[test]
fn loan_precedes_wages_and_transferred_claim_leaves_both_indexes_on_loss() {
    let mut s = fixture(1, 3, 2, |_| 2);
    s.business.debt(5, 3, 2, 4, false).unwrap();
    s.business.hire(1, 11, 3, 1).unwrap();
    s.tick = 2;
    let defaults = s.service(&Bank::default()).unwrap();
    assert_eq!((defaults.len(), defaults[0].default_amount), (1, 2));
    assert_eq!(s.business.index.overdue, Set::from([0, 1]));
    assert!(s.business.income.is_empty());
    s.business.assign_claim(0, 4);
    assert!(s.business.own(5).debts.is_empty());
    assert_eq!(s.business.own(4).debts[&0].outstanding, 2);
    s.tick = 3;
    assert!(s.service(&Bank::default()).unwrap().is_empty());
    s.business.debts.get_mut(&0).unwrap().outstanding = 0;
    s.business.change_debt(0);
    assert!(s.business.own(4).debts.is_empty());
    assert_eq!(s.business.index.overdue, Set::from([1]));
}

#[test]
fn debt_batch_uses_current_claims_overdue_wages_and_new_payroll() {
    let mut s = fixture(1, 4, 1, |_| 10);
    s.business.debt(5, 3, 3, 7, false).unwrap();
    s.business.debt(6, 3, 4, 8, false).unwrap();
    s.business.hire(1, 11, 3, 2).unwrap();
    s.tick = 2;
    s.service(&Bank {
        payments: Some(|ds| {
            assert_eq!((ds.len(), ds[0].id, ds[0].outstanding), (1, 2, 2));
            vec![(2, 1)]
        }),
        ..Bank::default()
    })
    .unwrap();
    s.business.assign_claim(0, 4);
    s.tick = 3;
    s.service(&Bank {
        payments: Some(|ds| {
            let rows: Vec<_> = ds
                .iter()
                .map(|d| {
                    (
                        d.id,
                        d.debtor_id,
                        d.creditor_id,
                        d.due_tick,
                        d.is_wage,
                        d.outstanding,
                        d.cash,
                    )
                })
                .collect();
            assert_eq!(
                rows,
                [
                    (0, 3, 4, 3, false, 7, 9),
                    (2, 3, 11, 2, true, 1, 9),
                    (3, 3, 11, 3, true, 2, 9)
                ]
            );
            vec![(0, 7), (2, 1), (3, 1)]
        }),
        ..Bank::default()
    })
    .unwrap();
    assert_eq!(s.business.index.overdue, Set::from([3]));
}

#[test]
fn incoming_payment_funds_next_debt_without_changing_input_cash() {
    let mut s = fixture(0, 0, 1, |e| if e == 3 { 10 } else { 0 });
    s.business.debt(5, 4, 1, 8, false).unwrap();
    s.business.debt(4, 3, 1, 9, false).unwrap();
    s.service(&Bank {
        payments: Some(|ds| {
            assert_eq!((ds[0].cash, ds[1].cash), (0, 10));
            vec![(1, 9), (0, 8)]
        }),
        ..Bank::default()
    })
    .unwrap();
    assert_eq!((s.hold(3, 0), s.hold(4, 0), s.hold(5, 0)), (1, 1, 8));
}

#[test]
fn independent_completion_batches_and_noise_reuse() {
    let mut s = fixture(1, 4, 9, |_| 0);
    let bank = Bank::default();
    s.schedule
        .queues_mut(1)
        .employment
        .push(Proposal::direct(11, 3, 1, 4, 1));
    s.schedule
        .queues_mut(1)
        .production
        .extend([(3, 8, 3), (3, 7, 1), (3, 9, 1), (3, 7, 1)]);
    let initial = s.global_info();
    let (s, _) = s.advance(&bank).unwrap();
    let previous = s.global_info();
    assert_eq!(initial.enterprises[&3].employed, 0);
    assert_eq!(s.business.assigned(3), 3);
    assert_eq!(s.hold(3, 2), 3);
    let jobs = &s.business.work.tasks;
    assert!(Arc::ptr_eq(
        jobs[&0].started.as_ref().unwrap(),
        jobs[&2].started.as_ref().unwrap()
    ));
    let (s, _) = s.advance(&bank).unwrap();
    assert!(Arc::ptr_eq(
        &previous.enterprises,
        &s.global_info().enterprises
    ));
    let (s, _) = s.advance(&bank).unwrap();
    assert_eq!(s.hold(3, 2), 7);
    assert_eq!(s.business.assigned(3), 1);
    assert_eq!(previous.enterprises[&3].occupied, 3);
    assert_eq!(s.business.own(3).production.len(), 1);
    let checkpoint = s.snapshot().unwrap();
    let restored = State::restore(&checkpoint, "1", &bank).unwrap();
    let (restored, _) = restored.advance(&bank).unwrap();
    let (s, _) = s.advance(&bank).unwrap();
    assert_eq!(s.hold(3, 2), 8);
    assert_eq!(s.business.assigned(3), 0);
    assert_eq!(s.snapshot().unwrap(), restored.snapshot().unwrap());
}

fn observe<T>(label: &str, f: impl FnOnce() -> T) -> T {
    let start = std::time::Instant::now();
    let (result, allocations, bytes) = crate::runtime::allocations::measure(f);
    println!(
        "{label} elapsed={:?} allocations={allocations} bytes={bytes}",
        start.elapsed()
    );
    result
}

#[test]
#[ignore = "R4.1 Release 单项负载。串行运行并限制进程树内存"]
fn r4_wages_and_employment() {
    let mut s = fixture(100_000, 8, 2, |e| if e == 10 { 90_000 } else { 100_000 });
    s.set_output(false, false);
    observe("hire 800000", || {
        for e in 3..11 {
            for h in 11..100_011 {
                assert!(s.business.hire(1, h, e, 1).unwrap());
            }
        }
    });
    observe("own 100000 households with 8 links each", || {
        for h in 11..100_011 {
            let v = s.business.own(h);
            assert_eq!(v.employment.len(), 8);
            assert_eq!(v.payroll.len(), 8);
        }
    });
    observe("publish 800000 employment changes", || {
        s.publish_global().unwrap()
    });
    let snapshot = s.global_info();
    s.tick = 2;
    observe("publish unchanged", || s.publish_global().unwrap());
    assert!(Arc::ptr_eq(
        &snapshot.households,
        &s.global_info().households
    ));
    assert!(Arc::ptr_eq(
        &snapshot.enterprises,
        &s.global_info().enterprises
    ));
    let defaults = observe("pay 790000 of 800000 wages", || {
        s.service(&Bank::default()).unwrap()
    });
    assert!(defaults.is_empty());
    assert_eq!(s.business.next_debt, 800_000);
    assert_eq!(s.business.debts.len(), 10_000);
    assert_eq!(s.business.index.overdue.len(), 10_000);
    assert_eq!(s.business.debts.first_key_value().unwrap().0, &790_000);
    assert_eq!(s.business.income.values().sum::<i128>(), 790_000);
    assert_eq!(s.business.index.changed.len(), 10_000);
    assert!(s.business.own(3).debts.is_empty());
    assert_eq!(s.business.own(10).debts.len(), 10_000);
}

#[test]
#[ignore = "R4.1 Release 单项负载。串行运行并限制进程树内存"]
fn r4_unmatured_loans() {
    let mut s = fixture(1, 1, 10, |_| 0);
    s.set_output(false, false);
    for _ in 0..1_000_000 {
        s.business.debt(3, 4, 100, 1, false).unwrap();
    }
    s.business.debt(5, 6, 1, 10, false).unwrap();
    let defaults = observe("1 due among 1000001 loans", || {
        s.service(&Bank::default()).unwrap()
    });
    assert_eq!(defaults.len(), 1);
    assert_eq!(defaults[0].debt_id, 1_000_000);
    s.tick = 2;
    assert!(observe("1 overdue and 1000000 unmatured", || s
        .service(&Bank::default())
        .unwrap())
    .is_empty());
    assert_eq!(s.business.index.due[&100].len(), 1_000_000);
    assert_eq!(s.business.index.overdue, Set::from([1_000_000]));
    assert!(s.bankrupt_outstanding().is_empty());
}

#[test]
#[ignore = "R4.1 Release 单项负载。串行运行并限制进程树内存"]
fn r4_start_and_finish_jobs() {
    let mut s = fixture(1, 1_000_000, 8, |_| 0);
    s.set_output(false, false);
    for e in 3..=4 {
        assert!(s.business.hire(1, 11, e, 500_000).unwrap());
    }
    for batch in 0..10 {
        let mut q = TickQueues::default();
        q.production
            .extend((0..100_000).map(|n| (3 + n % 2, if batch == 0 && n < 5 { 7 } else { 9 }, 1)));
        observe(
            &format!("start 100000 at {} active", batch * 100_000),
            || s.produce(&mut q).unwrap(),
        );
    }
    assert_eq!(s.business.work.recipes.len(), 2);
    assert_eq!(Arc::strong_count(&s.business.work.recipes[&9]), 999_996);
    assert_eq!(s.business.work.tasks.len(), 1_000_000);
    observe("publish 1000000 new jobs", || s.publish_global().unwrap());
    s.business.bankrupt.insert(3);
    s.business.changes.bankrupt.insert(3);
    for (tick, n) in [(2, 0), (3, 5), (4, 999_995)] {
        s.tick = tick;
        let before = s.business.work.tasks.len();
        observe(&format!("complete {n}"), || s.complete().unwrap());
        assert_eq!(before - s.business.work.tasks.len(), n);
        assert_eq!(s.business.employed(3).unwrap(), s.business.assigned(3));
        assert_eq!(s.business.employed(4).unwrap(), 500_000);
        assert_eq!(
            s.business.assigned(3) + s.business.assigned(4),
            (before - n) as i64
        );
        observe(&format!("publish {n} completions"), || {
            s.publish_global().unwrap()
        });
        s.moves.clear();
    }
    assert_eq!(s.seq, 500_000);
    assert!(s.business.work.tasks.is_empty());
    assert!(s.business.work.completion.is_empty());
    assert!(s.business.work.by_firm.is_empty());
    assert_eq!(s.hold(3, 2), 500_003);
    assert_eq!(s.hold(4, 2), 500_002);
}

#[test]
fn global_full_recomputation_cancellation_and_restart() {
    use crate::runtime::noise::Noise;
    use crate::{Cell, Move, HOLD};
    for amplitude in [0, 50_000] {
        let mut s = fixture(512, 1_000, 100, |_| 1_000_000);
        s.gi_noise = amplitude;
        s.initialize_global().unwrap();
        let bank = Bank::default();
        let mut prior_cash: Vec<_> = (1..523).map(|e| s.hold(e, 0)).collect();
        let mut reference: Vec<_> = (1..523)
            .map(|e| s.global_info().entities[&e].cash)
            .collect();
        for tick in 1..=6 {
            let old = s.global_info();
            let mut remit = |from, to, qty| {
                s.transfer(Move {
                    kind: "cash",
                    from: Cell::new(from, 0, HOLD),
                    to: Cell::new(to, 0, HOLD),
                    good_id: 0,
                    qty,
                })
                .unwrap();
            };
            match tick {
                2 => remit(3, 11, 10_000),
                3 => {
                    remit(3, 11, 1_000);
                    remit(11, 3, 1_000);
                }
                4 => {
                    for e in (11..523).rev() {
                        remit(4, e, 500);
                    }
                }
                5 => {
                    for e in (11..523).step_by(2) {
                        remit(e, 5, 500);
                    }
                }
                _ => (),
            }
            (s, _) = s.advance(&bank).unwrap();
            let next = s.global_info();
            assert_eq!(old.tick, tick - 1);
            let noise = Noise::new(42, tick, crate::runtime::noise::GLOBAL, 0, amplitude);
            let mut seq = 0;
            let mut copied = 0;
            // 参考实现逐户复算。只有净额变化的行按 ID 升序再次取样。
            for e in 1..523 {
                let i = (e - 1) as usize;
                let balance = s.hold(e, 0);
                let changed = prior_cash[i] != balance;
                assert_eq!(old.entities[&e].cash, reference[i]);
                if changed {
                    reference[i] = noise.value(balance, &mut seq).unwrap();
                    prior_cash[i] = balance;
                    copied += 1;
                }
                assert_eq!(next.entities[&e].cash, reference[i]);
                assert_eq!(
                    std::ptr::eq(&old.entities[&e], &next.entities[&e]),
                    !changed
                );
            }
            assert_eq!(copied, [0, 2, 0, 513, 257, 0][tick as usize - 1]);
            if copied == 0 {
                assert!(Arc::ptr_eq(&old.entities, &next.entities));
            }
            if tick == 4 {
                let checkpoint = s.snapshot().unwrap();
                s = State::restore(&checkpoint, "1", &bank).unwrap();
                assert_eq!(s.snapshot().unwrap(), checkpoint);
            }
        }
    }
}

#[test]
fn edited_labor_and_net_zero_hire_preserve_sampling_order() {
    let mut s = fixture(1, 1_000, 10, |_| 0);
    s.gi_noise = 50_000;
    s.initialize_global().unwrap();
    let bank = Bank::default();
    s.schedule
        .queues_mut(1)
        .employment
        .push(Proposal::direct(11, 3, 1, 300, 1));
    let (mut s, _) = s.advance(&bank).unwrap();
    let previous = s.global_info();
    let q = s.schedule.queues_mut(2);
    q.layoffs.push((3, 30));
    q.employment.push(Proposal::direct(11, 3, 1, 30, 1));
    let (s, _) = s.advance(&bank).unwrap();
    assert!(Arc::ptr_eq(
        &previous.households,
        &s.global_info().households
    ));
    assert!(Arc::ptr_eq(
        &previous.enterprises,
        &s.global_info().enterprises
    ));
    let mut data: serde_json::Value = serde_json::from_str(&s.snapshot().unwrap()).unwrap();
    data["business"]["employment"]["3"]["11"] = 500.into();
    let edited = State::edited(&data.to_string(), &bank).unwrap();
    assert_eq!(edited.business.employed(11).unwrap(), 500);
    assert_eq!(edited.business.employed(3).unwrap(), 500);
    assert_eq!(edited.business.own(11).employment, [(3, 11, 500)]);
    let loaded = State::restore_control(&edited.snapshot().unwrap(), "1", &bank).unwrap();
    let (edited, _) = edited.advance(&bank).unwrap();
    let (loaded, _) = loaded.advance(&bank).unwrap();
    assert_eq!(edited.snapshot().unwrap(), loaded.snapshot().unwrap());
    let current = edited.global_info();
    assert_eq!(
        current.enterprises[&3].employed,
        current.households[&11].employed
    );
    assert!((475..=525).contains(&current.households[&11].employed));
    data["business"]["employment"]["3"]["11"] = 1_001.into();
    assert!(State::edited(&data.to_string(), &bank).is_err());
}

#[test]
fn legacy_zero_payroll_cursor_does_not_delay_closure() {
    use crate::runtime::Liquidation;
    let bank = Bank::default();
    let mut s = fixture(1, 1, 2, |e| i64::from(e == 3));
    s.business.bankrupt.insert(3);
    s.business.changes.bankrupt.insert(3);
    s.business.review(3);
    let (s, _) = s.advance(&bank).unwrap();
    let (s, _) = s.advance(&bank).unwrap();
    // v9 旧档在第 2 轮发薪后解除雇佣，企业尚有现金待处置。
    let prior = s.snapshot().unwrap().replace(
        r#""payroll":[]"#,
        r#""payroll":[{"enterprise":3,"household":11,"last":2,"earned":0}]"#,
    );
    let mut s = State::restore(&prior, "1", &bank).unwrap();
    assert_eq!(s.snapshot().unwrap(), prior);
    assert_eq!(s.business.own(11).payroll.len(), 1);
    s.liquidate(vec![Liquidation::TransferAsset {
        e: 3,
        recipient_id: 2,
        good_id: 0,
        qty: 1,
    }])
    .unwrap();
    let (s, report) = s.advance(&bank).unwrap();
    assert_eq!(report.tick, 3);
    assert!(s.business.closed.contains(&3));
    assert!(s.business.labor.links.is_empty());
    assert!(s.business.labor.employers.is_empty());
    assert_eq!(s.business.next_debt, 0);
    let end = s.snapshot().unwrap();
    assert_eq!(
        State::restore(&end, "1", &bank)
            .unwrap()
            .snapshot()
            .unwrap(),
        end
    );
}

#[test]
fn liquidation_waits_for_payroll_claim_and_delivery() {
    use crate::runtime::Liquidation;
    let mut w = crate::World::new(12);
    w.catalogue_mut().register_good(2, &[], 3).unwrap();
    let def = fixture(1, 1, 3, |_| 0).business.definition;
    w.configure((*def).clone()).unwrap();
    w.seed_holding(3, 2, 1).unwrap();
    let bank = Bank::default();
    let mut s = State::new(&w, 42, "1".into(), &bank).unwrap();
    s.business.debt(3, 5, 100, 1, false).unwrap();
    let q = s.schedule.queues_mut(1);
    q.goods.push(Proposal::direct(3, 4, 2, 1, 0));
    q.employment.push(Proposal::direct(11, 3, 1, 1, 1));
    let (mut s, _) = s.advance(&bank).unwrap();
    assert!(s.book.has_filled_of(3));
    s.business.bankrupt.insert(3);
    s.business.changes.bankrupt.insert(3);
    s.business.review(3);
    s.release_surplus(3).unwrap();
    let (mut s, _) = s.advance(&bank).unwrap();
    assert!(!s.business.closed.contains(&3));
    assert_eq!(s.business.own(3).payroll[0].earned, 1);
    s.liquidate(vec![Liquidation::AssignClaim {
        e: 3,
        recipient_id: 4,
        debt_id: 0,
    }])
    .unwrap();
    let (mut s, _) = s.advance(&bank).unwrap();
    assert!(s.business.own(3).payroll.is_empty());
    assert!(!s.business.closed.contains(&3));
    assert_eq!(s.business.debts[&1].outstanding, 1);
    s.liquidate(vec![Liquidation::WriteOff {
        e: 3,
        debt_id: 1,
        amount: 1,
    }])
    .unwrap();
    s.close_liquidations().unwrap();
    assert!(!s.business.closed.contains(&3));
    assert!(s.business.index.overdue.is_empty());
    let (mut s, _) = s.advance(&bank).unwrap();
    assert_eq!(s.hold(4, 2), 1);
    assert!(s.business.closed.contains(&3));
    assert!(s.business.changes.review.is_empty());
    s.close_liquidations().unwrap();
    let checkpoint = s.snapshot().unwrap();
    let s = State::restore(&checkpoint, "1", &bank).unwrap();
    assert!(s.business.closed.contains(&3));
    assert!(s.business.changes.review.is_empty());
}

#[test]
#[ignore = "R4.1 Release 单项负载。串行运行并限制进程树内存"]
fn r4_close_and_idle() {
    let mut w = crate::World::new(100_003);
    w.configure(crate::tests::trading_definition(&w)).unwrap();
    let mut s = State::new(&w, 42, "1".into(), &Bank::default()).unwrap();
    s.set_output(false, false);
    for e in 3..100_003 {
        s.business.bankrupt.insert(e);
        s.business.review(e);
    }
    observe("close 100000 firms", || s.close_liquidations().unwrap());
    assert_eq!(s.business.closed.len(), 100_000);
    assert!(s.business.changes.review.is_empty());
    let (_, allocations, bytes) = crate::runtime::allocations::measure(|| {
        for _ in 0..1000 {
            s.close_liquidations().unwrap();
        }
    });
    assert_eq!((allocations, bytes), (0, 0));
}
