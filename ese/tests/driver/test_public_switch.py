"""14d。只经公开入口发出切换、替换策略和恢复，不直接调用 Engine 的切换方法。"""
import json

import pytest
from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import ControlError, decide, interrupt, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.business import ask, bid, model, state
from ese_fixtures.worlds import world
from driver.tick_runner import Fill, RegulateDecl, TickRunner


def new(policy, *, mode="market", definition=None, **kwargs):
    return TickRunner(model() if definition is None else definition, policy,
                      runtime="hot", mode=mode, reports=True, **kwargs)


def all_queues(plan, tick):
    plan.goods[tick].add(Fill(3, 4, 2, 1, 3))
    plan.loans[tick].add(Fill(3, 4, 0, 3, 0, 10))
    plan.employment[tick].add(Fill(6, 4, 1, 1, 5))
    plan.layoffs[tick].add(entity_id=4, count=1)
    plan.production[tick].add(entity_id=4, recipe=8, batches=1)


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_mode_is_explicit_even_with_both_entries(mode):
    events = []

    def record():
        events.append((kernel.mode, kernel.tick))
        with pytest.raises(AttributeError, match=r"kernel\.mode.*只读"):
            kernel.mode = mode
        with pytest.raises(AttributeError, match=r"kernel\.tick.*只读"):
            del kernel.tick

    def market():
        record()
        return [], [], []

    def allocate():
        record()
        return 30

    policy = dict(market=market, allocate=allocate)
    r = new(policy, mode=mode)
    for field in ("mode", "tick", "state", "fingerprint"):
        with pytest.raises(AttributeError, match=field + ".*只读"):
            setattr(r, field, None)
    assert r.mode == state(r)["mode"] == mode
    r.step()
    assert events == [(mode, 1)]
    with pytest.raises(TypeError):
        TickRunner(model(), policy, runtime="hot")
    with pytest.raises(ValueError):
        new(policy, mode="auto")
    del policy[mode]
    with pytest.raises(ValueError, match=mode):
        new(policy, mode=mode)


def test_only_macro_entries_switch_and_both_arguments_are_required():
    @decide(entity_id=3)
    def one(me, plan):
        with pytest.raises(PermissionError):
            kernel.switch("allocate", pending="keep")
        return plan, 30

    def market():
        with pytest.raises(TypeError):
            kernel.switch("allocate")
        with pytest.raises(TypeError):
            kernel.switch(pending="keep")
        for mode, pending in [("other", "keep"), ("allocate", "clear")]:
            with pytest.raises(ValueError):
                kernel.switch(mode, pending=pending)
        return [], [], []

    r = new(dict(decide=one, market=market, allocate=lambda: 30))
    r.run(2)
    assert r.mode == "market" and state(r).get("pending_switch") is None


def test_missing_market_stops_run_and_saved_plan_can_resume(tmp_path):
    def allocate():
        kernel.plan.goods[3].add(Fill(3, 4, 2, 1, 4))
        return 30

    def regulate():
        if kernel.tick == 2:
            kernel.switch("market", pending="keep")
        return RegulateDecl()

    strategy = dict(allocate=allocate, regulate=regulate, admit=lambda f: True)
    r = new(strategy, mode="allocate")
    r.step()
    saved = r.save(1, tmp_path / "before-switch")
    with pytest.raises(ValueError, match="market"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(saved, strategy, reports=True)
    assert r.mode == "allocate" and r.engine.snapshot().encode() == saved.read_bytes()
    r.mount(dict(strategy, market=sample_market), "2")
    assert r.step()["tick"] == 2 and r.mode == "allocate"
    assert [row["price"] for row in r.step()["accepted"]] == [4]
    assert r.mode == "market"


@pytest.mark.parametrize("manual", [False, True])
def test_p0_switch_is_visible_immediately_and_executes_only_the_new_mode(manual):
    events = []

    def activate():
        assert kernel.mode == "market"
        kernel.switch("allocate", pending="cancel")
        assert kernel.mode == "allocate"
        kernel.switch("allocate", pending="cancel")
        events.append(("p0", kernel.tick))

    @interrupt(when=lambda: kernel.tick == 1)
    def macro():
        activate()
        kernel.run()

    def allocate():
        events.append((kernel.mode, kernel.tick))
        return 30

    r = new(dict(market=lambda: pytest.fail("market 已停用"), allocate=allocate),
            macros=[] if manual else [macro])
    if manual:
        r.interrupt()
        assert r.step() is None and r.paused
        activate()
        assert r.mode == "allocate"
    assert [report["tick"] for report in r.run(2)] == [1, 2]
    assert events == [("p0", 1), ("allocate", 1)]


@pytest.mark.parametrize("initial,target", [("market", "allocate"), ("allocate", "market")])
@pytest.mark.parametrize("pending", ["keep", "cancel"])
@pytest.mark.parametrize("manual", [False, True], ids=["14d", "RC1d"])
def test_round_end_signal_and_after_activation_snapshots(initial, target, pending, manual, tmp_path):
    decisions, subjects_called, approvals = [], [], []
    keep = pending == "keep"

    def submit(plan):
        decisions.append((kernel.mode, kernel.tick))
        if kernel.tick == 1:
            all_queues(plan, 4)
        elif kernel.tick == 2:
            for q in (plan.loans, plan.goods, plan.employment, plan.layoffs, plan.production):
                assert q.ticks() == ((4,) if keep else ())
            plan.goods[4].add(Fill(3, 4, 2, 1, 4))
        return 3

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        subjects_called.append((kernel.mode, kernel.tick))
        if kernel.tick == 1:
            plan.goods_orders[1].add(ask(3, 2, 8, 11))
            plan.goods_orders[3].add(ask(3, 2, 9, 11))
        elif kernel.tick == 2:
            assert not subjects[3]["orders"] and not plan.goods_orders.ticks()
            plan.goods_orders[2].add(ask(3, 2, 10, 12))
        if kernel.mode == "allocate":
            return plan, 3
        return plan, submit(plan)

    def allocate():
        assert subjects_called[-1] == (kernel.mode, kernel.tick)
        assert [o["quantity"] for o in kernel.orders.goods] == [8 if kernel.tick == 1 else 10]
        return submit(kernel.plan)

    def regulate():
        if kernel.tick == 1 and not manual:
            assert kernel.mode == initial
            kernel.switch(target, pending=pending)
            kernel.switch(target, pending=pending)
            assert kernel.mode == initial
        return RegulateDecl()

    def admit(fill):
        assert "ask_order" not in fill
        approvals.append(fill["price"])
        return True

    policy = dict(decide=group, market=sample_market, allocate=allocate, regulate=regulate, admit=admit)
    r = new(policy, mode=initial)
    r.step()
    assert r.mode == initial and decisions == [(initial, 1)]
    first = r.save(1, tmp_path / "pending")
    assert json.loads(first.read_bytes()).get("pending_switch") == (
        None if manual else [target == "allocate", not keep])
    restored = TickRunner.load(first, policy, runtime="hot")
    assert restored.mode == initial and restored.engine.snapshot().encode() == first.read_bytes()
    if manual:
        @interrupt(when=lambda: kernel.tick == 2)
        def observe():
            assert kernel.gov["limit"] == 8 and kernel.mode == target
            kernel.run()

        restored.mount(macros=[observe])
        restored.interrupt()
        control = restored.run(1, interactive=True)
        assert control.wait()["completed_tick"] == 1
        control.set(["gov", "limit"], 8)
        with pytest.raises(ControlError, match="INVALID_COMMAND"):
            control.switch(target)
        control.switch(target, pending=pending)
        control.switch(target, pending=pending)
        control.resume()
        assert control.wait()["ticks"] == 1
    else:
        restored.step()
    assert restored.mode == target and decisions == [(initial, 1), (target, 2)]
    assert [o["qty"] for o in state(restored)["book"]["orders"]] == [10]
    second = restored.save(2, tmp_path / "applied")
    assert json.loads(second.read_bytes()).get("pending_switch") is None
    r = TickRunner.load(second, policy, reports=True)
    assert r.mode == target and r.engine.snapshot().encode() == second.read_bytes()
    assert r.step()["proposed"] == 0
    report = r.step()
    assert approvals == ([3, 4] if keep else [4])
    assert report["proposed"] == len(report["accepted"]) == (4 if keep else 1)
    assert len(report["layoffs"]) == int(keep)
    business = state(r)["business"]
    for name in ("debts", "employment", "tasks"):
        assert len(business[name]) == int(keep)
    assert not r.step()["proposed"]
    assert decisions == [(initial, 1), (target, 2), (target, 5)]
    assert subjects_called == decisions


@pytest.mark.parametrize("pending", ["cancel", "keep"])
def test_market_remainder_and_requests_do_not_return_but_existing_business_survives(pending):
    definition = model()
    definition["holdings"].append((3, 3, 1))

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            all_queues(plan, 1)
            plan.goods[1].add(Fill(3, 4, 3, 1, 2))  # 第五轮交付。
            plan.goods_orders[1].add(ask(3, 2, 3, 1))
            plan.goods_orders[1].add(bid(4, 2, 1, 1))
            plan.goods_orders[4].add(ask(3, 2, 1, 1))
        elif kernel.tick == 2:
            plan.cancels[5].add(entity_id=3, order_id=0)
        else:
            assert not plan.goods_orders.ticks() and not plan.cancels.ticks()
        return plan, 1

    def regulate():
        if kernel.tick == 2:
            kernel.switch("allocate", pending=pending)
        return RegulateDecl()

    def allocate():
        assert not kernel.orders.goods
        kernel.switch("market", pending=pending)
        return 30

    r = new(dict(market=sample_market, decide=group, allocate=allocate,
                 regulate=regulate, admit=lambda _: True), definition=definition)
    r.run(2)
    earlier = state(r)
    assert [o["qty"] for o in earlier["book"]["orders"] if o["order_id"] == 0] == [2]
    assert set(earlier["schedule"]["requests"]) == {"4", "5"}
    due = r.due_at(5)
    assert len(due) == 1
    r.step()
    now = state(r)
    assert r.mode == "allocate" and now["schedule"]["requests"] == {}
    assert [o["order_id"] for o in now["book"]["orders"]] == due
    for field in ("debts", "employment", "tasks"):
        assert earlier["business"][field] == now["business"][field]
        assert now["business"][field]
    r.step()
    assert r.mode == "market" and r.ledger_of(4)[3]["hold"] == 3
    assert r.step()["cleared_past"] == due
    assert not state(r)["book"]["orders"] and r.ledger_of(4)[3]["hold"] == 4


@pytest.mark.parametrize("first,second", [("keep", "cancel"), ("cancel", "keep")])
@pytest.mark.parametrize("catch", [False, True])
def test_conflict_between_regulate_and_admit_cannot_publish_state_or_logs(first, second, catch, tmp_path):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.mode == "allocate":
            return plan, 30
        plan.employment[1].add(Fill(6, 4, 1, 2, 5))
        plan.layoffs[2].add(entity_id=4, count=1)
        plan.goods[2].add(Fill(3, 4, 2, 1, 1))
        return plan, 30

    def regulate():
        if kernel.tick == 2:
            kernel.switch("allocate", pending=first)
        return RegulateDecl()

    def admit(fill):
        if conflict:
            if catch:
                with pytest.raises(ValueError, match="冲突"):
                    kernel.switch("allocate", pending=second)
            else:
                kernel.switch("allocate", pending=second)
        return True

    conflict = True
    path = tmp_path / "moves"
    r = new(dict(decide=group, market=sample_market, regulate=regulate, kind=str,
                 allocate=lambda: 30, admit=admit), log=path, seed=42)
    r.step()
    saved = r.save(1, tmp_path / "before-conflict")
    before = saved.read_bytes()
    raw = path.read_bytes()
    with pytest.raises(ValueError, match="冲突"):
        r.step()
    assert_failed(r)
    assert saved.read_bytes() == before and path.read_bytes() == raw
    conflict = False
    r = TickRunner.load(saved, r.policy.functions, log=path, reports=True)
    assert r.mode == "market" and state(r).get("pending_switch") is None
    assert len(r.step()["accepted"]) == 1
    assert state(r)["seq"] > json.loads(before)["seq"]
    assert path.read_bytes() != raw and r.mode == "market"
    r.step()
    assert r.mode == "allocate"


def test_current_mode_cancel_is_a_noop_but_conflicts_with_another_request():
    calls = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        calls.append(kernel.tick)
        plan.goods[2].add(Fill(3, 4, 2, 1, 1))
        return plan, 30

    def market():
        if kernel.tick == 1:
            kernel.switch("market", pending="cancel")
            if conflict:
                kernel.switch("allocate", pending="cancel")
        return [], [], []

    conflict = True
    policy = dict(decide=group, market=market, admit=lambda _: True, allocate=lambda: 30)
    r = new(policy)
    with pytest.raises(ValueError, match="冲突"):
        r.step()
    assert_failed(r)
    conflict = False
    r = new(policy)
    assert not r.step()["accepted"] and len(r.step()["accepted"]) == 1
    assert r.mode == "market" and calls == [1, 1]


@pytest.mark.parametrize("reason", ["conflict", "production"])
def test_p0_failure_replays_last_saved_pending_switch_once(reason, tmp_path):
    events = []
    bad = True

    def market():
        assert kernel.tick == 1
        kernel.switch("allocate", pending="keep")
        return [], [], []

    @interrupt(when=lambda: kernel.tick == 2)
    def activate():
        assert kernel.mode == "allocate"
        kernel.switch("allocate", pending="cancel" if bad and reason == "conflict" else "keep")
        kernel.run()

    def allocate():
        assert kernel.mode == "allocate"
        events.append(kernel.tick)
        n = 2**63 - 1 if bad else 2
        kernel.plan.production[2].add(entity_id=6, recipe=8, batches=n)
        return 30

    definition = dict(world(), recipes={8: ({}, {71: 3}, 0, 0)})
    r = new(dict(market=market, allocate=allocate), definition=definition, macros=[activate])
    r.step()
    saved = r.save(1, tmp_path / "pending")
    assert state(r)["pending_switch"] == [True, False]
    with pytest.raises(ValueError, match="冲突" if reason == "conflict" else "溢出"):
        r.step()
    assert_failed(r)
    assert not r.paused
    bad = False
    r = TickRunner.load(saved, r.policy.functions, macros=[activate])
    assert r.mode == "market" and r.tick == 2
    r.run(2)
    assert r.mode == "allocate" and state(r).get("pending_switch") is None
    assert events == ([2] if reason == "conflict" else [2, 2])
    assert r.ledger_of(6)[71]["hold"] == 10


def test_pending_switch_precedes_manual_pause_then_macro_then_first_decision():
    events = []

    def market():
        if kernel.tick == 10:
            kernel.switch("allocate", pending="keep")
            runner.interrupt()
        return [], [], []

    @interrupt(when=lambda: kernel.tick == 11)
    def pause():
        events.append(("macro", kernel.tick, kernel.mode))

    def allocate():
        events.append(("allocate", kernel.tick, kernel.mode))
        return 30

    runner = new(dict(market=market, allocate=allocate), macros=[pause])
    assert len(runner.run(12)) == 10
    assert runner.tick == 11 and runner.paused and runner.mode == "allocate"
    assert kernel.mode == "allocate" and not events
    assert runner.step() is None and runner.paused
    assert events == [("macro", 11, "allocate")]
    assert runner.step()["tick"] == 11 and not runner.paused
    assert events == [("macro", 11, "allocate"), ("allocate", 11, "allocate")]


@pytest.mark.parametrize("pending", ["keep", "cancel"])
@pytest.mark.parametrize("first_interval", [1, 30])
def test_public_mount_only_restarts_the_changed_scope(pending, first_interval):
    calls = []

    @decide(entity_id=3)
    def old(me, plan):
        plan.goods_orders[1].add(ask(3, 2, 1, 1))
        plan.goods_orders[4].add(ask(3, 2, 2, 1))
        return plan, first_interval

    @decide(entity_id=4)
    def unchanged(me, plan):
        calls.append(("other", kernel.tick))
        if kernel.tick == 1:
            plan.production[5].add(entity_id=4, recipe=8, batches=1)
        assert plan.production.ticks() == (5,)
        return plan, 3

    @decide(entity_id=3)
    def changed(me, plan):
        calls.append(("new", kernel.tick))
        assert kernel.mode == "market"
        assert me["orders"][0]["quantity"] == 1
        assert plan.goods_orders.ticks() == ((4,) if pending == "keep" else ())
        return plan, 2

    r = new(dict(market=sample_market, decide=[old, unchanged]))
    r.step()
    update = dict(market=sample_market, decide=[unchanged, changed], allocate=lambda: 30)
    before = r.engine.snapshot()
    with pytest.raises(ValueError):
        r.mount(update, "2")
    assert r.engine.snapshot() == before
    r.mount(update, "2", pending=pending)
    r.run(3)
    assert r.mode == "market"
    assert sorted(calls) == [("new", 2), ("new", 4), ("other", 1), ("other", 4)]
    assert len(state(r)["book"]["orders"]) == (2 if pending == "keep" else 1)


@pytest.mark.parametrize("cancel", [(), (3,), (4,), (3, 4)])
def test_inherited_cross_domain_cancellation_never_cancels_an_executed_trade(cancel):
    seen = []
    definition = model()
    definition["holdings"].append((3, 3, 1))

    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 3, 1, 2))
        for price in (1, 2):
            kernel.plan.goods[3].add(Fill(3, 4, 2, 1, price))
        kernel.switch("market", pending="keep")
        return 30

    @decide(labels=[1], mode="each")
    def separate(me, plan):
        if kernel.mode == "allocate":
            return plan, 30
        e = me["entity_id"]
        batch = plan.goods[3]
        if e in (3, 4):
            assert [f["price"] for f in batch.find()] == [1, 2]
            with pytest.raises(ValueError):
                batch.update({"seller_id": e, "buyer_id": e}, price=1)
            with pytest.raises(ValueError):
                plan.goods[1].delete()
            if e in cancel:
                assert batch.delete(price=1) == 1
        else:
            assert not batch.find()
        return plan, 30

    def admit(fill):
        assert "ask_order" not in fill
        seen.append((kernel.tick, fill["price"]))
        return True

    r = new(dict(market=sample_market, decide=separate, admit=admit, allocate=allocate),
            mode="allocate", definition=definition)
    r.run(4)
    assert seen == [(1, 2)] + ([(3, 2)] if cancel else [(3, 1), (3, 2)])
    assert r.ledger_of(4)[2]["hold"] == (1 if cancel else 2)
    assert len(r.step()["cleared_past"]) == 1
    assert r.ledger_of(4)[3]["hold"] == 1
