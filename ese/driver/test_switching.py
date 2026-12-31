"""场景 4。切换信号仅走内核测试入口，热替换使用现有 mount。"""
import pytest
from failure_fixture import assert_failed

from ese_driver import decide, kernel
from market_fixture import sample_market, switch_engine
from test_business import ask, bid, state, world
from tick_runner import Fill, TickRunner


def model():
    return world(labels={e: [1] for e in (3, 4, 5, 6)},
                 holdings=[(3, 0, 100), (3, 2, 10), (4, 0, 100)], pay_period=20)


def append_all(plan, tick):
    plan.goods[tick].append(Fill(3, 4, 2, 1, 3))
    plan.loans[tick].append(Fill(3, 4, 0, 3, 0, 10))
    plan.employment[tick].append(Fill(6, 4, 1, 1, 5))
    plan.layoffs[tick].append(entity_id=4, count=1)
    plan.production[tick].append(entity_id=4, recipe=8, batches=1)


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("clear", [False, True])
def test_both_directions_immediate_activation_and_schedule(allocate_mode, clear):
    calls, approvals = [], []

    def submit(plan, is_allocate):
        calls.append((kernel.tick, is_allocate))
        if kernel.tick == 1:
            append_all(plan, 2)
        if kernel.tick == 2:
            for q in (plan.loans, plan.goods, plan.employment, plan.layoffs, plan.production):
                assert q.ticks() == (() if clear else (2,))
            plan.goods[2].append(Fill(3, 4, 2, 1, 4))
        return plan, 30 if kernel.tick == 1 else 2

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        return submit(plan, False)

    def allocate():
        return submit(kernel.plan, True)[1]

    market = dict(market=sample_market, decide=group)
    allocate_policy = dict(allocate=allocate)
    r = TickRunner(model(), market if allocate_mode else allocate_policy,
                   mode="market" if allocate_mode else "allocate", runtime="hot", reports=True)
    r.step()
    target = dict(allocate_policy if allocate_mode else market, admit=lambda f: approvals.append(f["price"]) or True)
    switch_engine(r, target, "2", allocate_mode=allocate_mode, clear=clear)
    report = r.step()
    assert approvals == ([4] if clear else [3, 4])
    assert report["proposed"] == (1 if clear else 4)
    assert len(report["layoffs"]) == (0 if clear else 1)
    r.run(2)
    assert calls == [(1, not allocate_mode), (2, allocate_mode), (4, allocate_mode)]


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("clear", [False, True])
def test_restore_after_switch_keeps_processed_schedule_once(allocate_mode, clear, tmp_path):
    calls, approvals = [], []

    def submit(plan, active):
        calls.append((kernel.tick, active))
        if kernel.tick == 1:
            append_all(plan, 4)
            if not active:
                plan.goods_orders[1].append(ask(3, 2, 1, 1))
                plan.goods_orders[4].append(ask(3, 2, 2, 1))
        elif kernel.tick == 2:
            plan.goods[4].append(Fill(3, 4, 2, 2, 4))
        else:
            assert all(not q.ticks() for q in (plan.goods, plan.loans, plan.employment,
                                               plan.layoffs, plan.production))
        return plan, 3

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        return submit(plan, False)

    def admit(f):
        assert "ask_order" not in f and "bid_order" not in f
        approvals.append(f["price"])
        return True

    market = dict(market=sample_market, decide=group, admit=admit)
    allocate_policy = dict(allocate=lambda: submit(kernel.plan, True)[1], admit=admit)
    target = allocate_policy if allocate_mode else market
    r = TickRunner(model(), market if allocate_mode else allocate_policy,
                   mode="market" if allocate_mode else "allocate", runtime="hot")
    r.step()
    switch_engine(r, target, "2", allocate_mode=allocate_mode, clear=clear)
    r.step()
    saved = r.save(2, tmp_path / "switched")
    r = TickRunner.load(saved, target, version="2", reports=True)
    assert r.engine.snapshot().encode() == saved.read_bytes()
    assert r.policy.allocate_mode == allocate_mode and not state(r)["book"]["orders"]
    assert state(r)["schedule"]["requests"] == {}
    assert not r.step()["proposed"]
    report = r.step()
    assert calls == [(1, not allocate_mode), (2, allocate_mode)]
    assert approvals == ([4] if clear else [3, 4])
    assert report["proposed"] == len(report["accepted"]) == (1 if clear else 4)
    assert len(report["layoffs"]) == (0 if clear else 1)
    b = state(r)["business"]
    assert len(b["debts"]) == len(b["tasks"]) == len(b["employment"]) == int(not clear)
    assert not r.step()["proposed"]
    assert calls[-1] == (5, allocate_mode) and len(calls) == 3


@pytest.mark.parametrize("clear", [False, True])
def test_enter_allocate_discards_open_remainder_and_all_listing_requests(clear):
    def strategy(c, plan):
        if kernel.tick == 1:
            if c.self_["entity_id"] == 3:
                plan.goods_orders[1].append(ask(3, 2, 3, 1))
                plan.goods_orders[4].append(ask(3, 2, 1, 1))
            if c.self_["entity_id"] == 4:
                plan.goods_orders[1].append(bid(4, 2, 1, 1))
        if kernel.tick == 2 and c.self_["entity_id"] == 3:
            plan.cancels[5].append(entity_id=3, order_id=0)
        if kernel.tick >= 4:
            assert not plan.goods_orders.ticks() and not plan.cancels.ticks()
        return plan, 1

    policy = dict(decide=strategy, market=sample_market, admit=lambda _: True)
    r = TickRunner(model(), policy, mode="market", runtime="hot")
    r.run(2)
    assert state(r)["book"]["orders"][0]["qty"] == 2
    switch_engine(r, dict(allocate=lambda: 30), "2", allocate_mode=True, clear=clear)
    assert not state(r)["book"]["orders"]
    r.step()
    switch_engine(r, policy, "3", allocate_mode=False)
    r.run(2)
    assert not state(r)["book"]["orders"]


@pytest.mark.parametrize("schedule", ["inherit", "clear"])
@pytest.mark.parametrize("interval", [1, 30])
def test_hot_replacement_is_local_and_reordering_slots_does_not_reset_others(schedule, interval):
    calls = []

    @decide(entity_id=3)
    def old(me, plan):
        calls.append(("old", kernel.tick))
        plan.goods_orders[1].append(ask(3, 2, 1, 1))
        plan.goods_orders[4].append(ask(3, 2, 2, 1))
        return plan, interval

    @decide(entity_id=4)
    def other(me, plan):
        calls.append(("other", kernel.tick))
        if kernel.tick == 1:
            plan.production[5].append(entity_id=4, recipe=8, batches=1)
        else:
            assert plan.production.ticks() == (5,)
        return plan, 3

    @decide(entity_id=3)
    def new(me, plan):
        calls.append(("new", kernel.tick))
        assert me["orders"][0]["quantity"] == 1
        assert plan.goods_orders.ticks() == ((4,) if schedule == "inherit" else ())
        return plan, 2

    r = TickRunner(model(), dict(decide=[old, other], market=sample_market), mode="market", runtime="hot")
    r.step()
    changed = dict(decide=[other, new], market=sample_market)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="清空或继承"):
        r.mount(changed, "bad")
    assert r.engine.snapshot() == before
    r.mount(changed, "2", schedule=schedule)
    r.run(3)
    assert sorted(calls[:2]) == [("old", 1), ("other", 1)]
    assert calls[2] == ("new", 2)
    assert sorted(calls[3:]) == [("new", 4), ("other", 4)]
    assert len(state(r)["book"]["orders"]) == (2 if schedule == "inherit" else 1)


@pytest.mark.parametrize("schedule", ["clear", "inherit"])
def test_allocate_hot_replacement_and_market_hook_changes(schedule):
    calls = []

    def old():
        plan = kernel.plan
        calls.append(kernel.tick)
        append_all(plan, 4)
        return 30

    def new():
        plan = kernel.plan
        calls.append(kernel.tick)
        assert plan.goods.ticks() == ((4,) if schedule == "inherit" else ())
        return 2

    r = TickRunner(model(), dict(allocate=old), mode="allocate", runtime="hot")
    r.step()
    r.mount(dict(allocate=old, market=sample_market), "2")
    r.step()
    with pytest.raises(ValueError, match="allocate"):
        r.mount(dict(market=sample_market), "bad", schedule=schedule)
    r.mount(dict(allocate=new), "3", schedule=schedule)
    r.step()
    assert calls == [1, 3] and state(r)["mode"] == "allocate"


@pytest.mark.parametrize("pending", ["cancel", "keep"])
@pytest.mark.parametrize("replace_allocate", [False, True])
def test_allocate_mount_restarts_only_the_changed_entry(pending, replace_allocate):
    calls = []

    @decide(entity_id=3)
    def old(me, plan):
        calls.append(("old", kernel.tick))
        plan.goods_orders[1].add(ask(3, 2, 1, 1))
        plan.goods_orders[5].add(ask(3, 2, 2, 1))
        return plan, 30

    @decide(entity_id=4)
    def other(me, plan):
        calls.append(("other", kernel.tick))
        if kernel.tick == 1:
            plan.goods_orders[5].add(bid(4, 2, 3, 1))
        return plan, 3

    @decide(entity_id=3)
    def changed(me, plan):
        calls.append(("changed", kernel.tick))
        assert me["orders"][0]["quantity"] == 1
        return plan, 30

    def allocate():
        calls.append(("allocate", kernel.tick))
        kernel.plan.goods[5].add(Fill(3, 4, 2, 1, 1))
        return 30

    def new():
        calls.append(("new", kernel.tick))
        assert kernel.orders.goods[0]["quantity"] == 1
        return 30

    r = TickRunner(model(), dict(decide=[old, other], allocate=allocate), mode="allocate", runtime="hot")
    r.step()
    r.mount(dict(decide=[other, old if replace_allocate else changed], allocate=new if replace_allocate else allocate),
            "2", pending=pending)
    r.run(3)
    assert calls[2:] == [("allocate", 1), ("new" if replace_allocate else "changed", 2), ("other", 4)]
    schedule = state(r)["schedule"]
    amounts = [o["qty"] for o in schedule["requests"]["5"]["listings"]]
    assert amounts == ([2, 3] if replace_allocate or pending == "keep" else [3])
    assert bool(schedule["queues"]) == (not replace_allocate or pending == "keep")


def test_mounting_inactive_allocate_does_not_switch_or_reset_market():
    events = []

    def decide_one(c, plan):
        events.append(kernel.tick)
        return plan, 30

    policy = dict(decide=dict(entities={3: decide_one}), market=sample_market)
    r = TickRunner(model(), policy, mode="market", runtime="hot")
    r.step()
    r.mount(dict(policy, allocate=lambda: pytest.fail("未切换")), "2")
    r.step()
    r.mount(policy, "3")
    r.step()
    assert events == [1] and state(r)["mode"] == "market"


@pytest.mark.parametrize("cancel", [(), (3,), (4,), (3, 4)])
@pytest.mark.parametrize("via_allocate", [False, True])
@pytest.mark.parametrize("restore", [False, True])
def test_inherited_cross_scope_cancel_is_idempotent_and_does_not_shift_rows(cancel, via_allocate, restore, tmp_path):
    seen = []

    def seed(plan):
        for price in [1, 2, 3]:
            plan.goods[3].append(Fill(3, 4, 2, 1, price))
        return plan, 30

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        return seed(plan)

    @decide(labels=[1])
    def separate(me, plan):
        e = me["entity_id"]
        batch = plan.goods[3]
        if e not in (3, 4):
            assert not batch.query()
            return plan, 30
        assert [v["price"] for v in batch] == [1, 2, 3]
        with pytest.raises(ValueError):
            batch.replace({"seller_id": e, "buyer_id": e}, price=1)
        if e in cancel:
            assert batch.clear(seller_id=3, buyer_id=4, price=1) == 1
            assert not batch.clear(price=1)
        if e == 4:
            assert batch.clear(price=2) == 1
        return plan, 30

    initial = dict(allocate=lambda: seed(kernel.plan)[1]) if via_allocate else dict(decide=group, market=sample_market)
    r = TickRunner(model(), initial, mode="allocate" if via_allocate else "market", runtime="hot")
    r.step()
    target = dict(decide=separate, market=sample_market, admit=lambda f: seen.append(f["price"]) or True)
    if via_allocate:
        switch_engine(r, target, "2", allocate_mode=False)
    else:
        r.mount(target, "2", schedule="inherit")
    if restore:
        saved = r.save(1, tmp_path / "inherited")
        r = TickRunner.load(saved, target, version="2")
        assert r.engine.snapshot().encode() == saved.read_bytes()
    r.run(2)
    assert seen == ([3] if cancel else [1, 3])
    assert r.ledger_of(4)[2]["hold"] == len(seen)


def test_invalid_switch_leaves_market_and_future_calls_unchanged():
    class MissingAllocate:
        allocate_mode = True

    calls = []

    @decide(entity_id=3)
    def old(me, plan):
        calls.append(kernel.tick)
        plan.goods_orders[1].append(ask(3, 2, 1, 1))
        plan.goods_orders[2].append(ask(3, 2, 2, 1))
        return plan, 30

    r = TickRunner(model(), dict(decide=old, market=sample_market), mode="market", runtime="hot")
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="allocate"):
        r.engine._switch(MissingAllocate(), "bad", True)
    assert r.engine.snapshot() == before
    r.step()
    assert calls == [1] and [o["qty"] for o in state(r)["book"]["orders"]] == [1, 2]


def test_market_with_inactive_allocate_restores_in_saved_mode(tmp_path):
    r = TickRunner(model(), dict(market=sample_market), mode="market", runtime="hot")
    policy = dict(market=sample_market, allocate=lambda: pytest.fail("恢复不得切换"))
    r.mount(policy, "2")
    r.step()
    loaded = TickRunner.load(r.save(1, tmp_path / "state"), policy, version="2")
    loaded.step()
    assert state(loaded)["mode"] == "market"


def test_saved_tick_replays_both_cancellations_and_retains_third_row(tmp_path):
    calls, attempts = [], []

    def seed(plan):
        for price in [1, 2, 3]:
            plan.goods[2].append(Fill(3, 4, 2, 1, price))
        return plan, 30

    @decide(labels=[1])
    def separate(me, plan):
        if me["entity_id"] in (3, 4):
            calls.append(me["entity_id"])
            assert plan.goods[2].clear(price=1) == 1
        return plan, 30

    def admit(f):
        attempts.append(f["price"])
        if len(attempts) == 1:
            raise RuntimeError("准入异常")
        return True

    r = TickRunner(model(), dict(allocate=lambda: seed(kernel.plan)[1]), mode="allocate", runtime="hot")
    r.step()
    switch_engine(r, dict(decide=separate, market=sample_market, admit=admit), "2", allocate_mode=False)
    saved = r.save(1, tmp_path / "switched")
    with pytest.raises(RuntimeError, match="准入异常"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(saved, r.policy.functions, version="2")
    r.step()
    assert sorted(calls[:2]) == sorted(calls[2:]) == [3, 4]
    assert attempts == [2, 2, 3]
