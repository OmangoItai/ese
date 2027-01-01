"""14a，场景 2、6。用公开主体接口核对作用域、排程修改、执行和恢复。"""
from threading import Barrier, Event

import pytest
from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.worlds import group_world, world
from ese_fixtures.business import state
from driver.tick_runner import Fill, Listing, RegulateDecl, TickRunner


def test_allocate_government_as_subject_and_same_mode_switch():
    calls = []

    @decide(labels=[1], mode="once")
    def declare(subjects, plan):
        calls.append(("decide", kernel.tick))
        assert kernel.subjects == (2, 3, 6)
        if kernel.tick == 1:
            for queue, listing in (
                (plan.goods_orders, Listing(71, 1, 0, 1, 5, buyer_id=2)),
                (plan.loan_orders, Listing(0, 1, 0, 0, 5, seller_id=6, duration=2)),
                (plan.labor_orders, Listing(1, 1, 5, 5, 5, seller_id=3)),
            ):
                batch = queue[1]
                batch.add(listing)
                assert batch.update({"qty": 2}) == 1
                batch.add(listing)
                assert batch.delete(qty=1) == 1
                assert len(batch.find(qty=2)) == 1
            return plan, 1
        order, = subjects[2]["orders"]
        assert order["quantity"] == 2
        plan.cancels[3].add(entity_id=2, order_id=order["order_id"])
        assert plan.cancels[3].find(entity_id=2)[0]["order_id"] == order["order_id"]
        plan.goods_orders[3].add(Listing(71, 4, 0, 0, 5, buyer_id=2))
        return plan, 30

    def regulate():
        if kernel.tick == 2:
            with pytest.raises(ValueError, match="全局计划"):
                kernel.plan.goods_orders[3].add(Listing(71, 4, 0, 0, 5, buyer_id=2))
            kernel.switch("allocate", pending="cancel")
        return RegulateDecl()

    def allocate():
        calls.append(("allocate", kernel.tick))
        return 30

    policy = dict(decide=declare, allocate=allocate, regulate=regulate)
    runner = TickRunner(world({2: [1], 3: [1], 6: [1]}), policy, mode="allocate", runtime="hot", check=True)
    runner.run(3)
    assert calls == [("decide", 1), ("allocate", 1), ("decide", 2)]
    saved = state(runner)
    assert saved["next_decision"] == [32] and saved["next_allocation"] == 31
    assert [(o["order_id"], o["qty"]) for o in saved["book"]["orders"]] == [(1, 2), (2, 2), (3, 4)]


@pytest.mark.parametrize("owner,reason", [(2, "作用域"), (3, "只能撤自己的挂单")])
def test_allocate_rejects_cancel_of_another_subjects_request(owner, reason):
    @decide(entity_id=2)
    def government(me, plan):
        plan.goods_orders[1].add(Listing(71, 1, 0, 0, 5, buyer_id=2))
        return plan, 30

    @decide(entity_id=3)
    def other(me, plan):
        if kernel.tick == 2:
            plan.cancels[2].add(entity_id=owner, order_id=0)
        return plan, 1

    policy = dict(decide=[government, other], allocate=lambda: 30)
    runner = TickRunner(world(), policy, mode="allocate", runtime="hot")
    runner.step()
    with pytest.raises(ValueError, match=reason):
        runner.step()
    assert_failed(runner)


@pytest.mark.parametrize("queue,fields", [
    ("goods", Fill(6, 3, 71, 1, 1)),
    ("loans", Fill(3, 6, 0, 5, 0, 2)),
    ("employment", Fill(3, 6, 1, 1, 5)),
    ("layoffs", dict(entity_id=6, count=1)),
    ("production", dict(entity_id=6, recipe=8, batches=1)),
])
@pytest.mark.parametrize("method", ["add", "update", "delete"])
def test_allocate_subject_may_read_but_not_edit_inherited_instructions(queue, fields, method):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        batch = getattr(plan, queue)[3]
        if kernel.mode == "market":
            batch.add(**fields)
        else:
            assert len(batch.find()) == 1
            empty = getattr(plan, queue)[4]
            assert not empty.find()
            with pytest.raises(PermissionError, match="allocate"):
                empty.update(fields)
            with pytest.raises(PermissionError, match="allocate"):
                empty.delete()
            if method == "add":
                batch.add(**fields)
            elif method == "update":
                batch.update(fields)
            else:
                batch.delete()
        return plan, 30

    def market():
        kernel.switch("allocate", pending="keep")
        return [], [], []

    policy = dict(market=market, allocate=lambda: 30, decide=group)
    runner = TickRunner(group_world(), policy, mode="market", runtime="hot")
    runner.step()
    with pytest.raises(PermissionError, match="allocate"):
        runner.step()
    assert_failed(runner)


@pytest.mark.parametrize("queue,fields", [
    ("goods_orders", dict(good_id=71, seller_id=6)),
    ("loan_orders", dict(good_id=0, buyer_id=6, duration=3)),
    ("labor_orders", dict(good_id=1, seller_id=3)),
])
@pytest.mark.parametrize("prices", [{}, {"price_min": 0}, {"price_max": 0}, {"price_min": None, "price_max": None}])
def test_allocate_declarations_require_both_quote_endpoints(queue, fields, prices):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        getattr(plan, queue)[1].add(qty=1, deleted_at=4, **fields, **prices)
        return plan, 30

    runner = TickRunner(group_world(), dict(decide=group, allocate=lambda: 30), mode="allocate", runtime="hot")
    with pytest.raises((TypeError, ValueError), match="price_"):
        runner.step()
    assert_failed(runner)


def test_labor_bid_uses_employer_wage_without_user_price():
    @decide(entity_id=6)
    def employer(me, plan):
        batch = plan.labor_orders[1]
        batch.add(good_id=1, buyer_id=6, seller_id=0, qty=1, deleted_at=3)
        bid, = batch.find(seller_id=0, buyer_id=6)
        assert bid["price_min"] == bid["price_max"] == 0
        return plan, 30

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        bid, = labor
        assert bid["min_wage"] == bid["max_wage"] == 5
        return [], [], []

    TickRunner(world(), dict(decide=employer, market=market), mode="market", runtime="hot").step()


@pytest.mark.parametrize("mode", ["each", "once"])
@pytest.mark.parametrize("override", [False, True])
def test_subjects_follow_live_scope_after_clearing(mode, override):
    calls = []

    @decide(labels=[1, 2], mode=mode)
    def common(view, plan):
        ids = tuple(kernel.subjects)
        calls.append(ids)
        with pytest.raises(TypeError):
            kernel.subjects[0] = 6
        if mode == "each":
            assert ids == (view["entity_id"],)
        else:
            assert tuple(view) == ids
            assert [view[e]["entity_id"] for e in kernel.subjects] == list(ids)
            with pytest.raises(KeyError):
                _ = view[6]
            if override:
                with pytest.raises(KeyError):
                    _ = view[4]
        me = view if mode == "each" else view[ids[0]]
        with pytest.raises(TypeError):
            me["ledger"][0]["hold"] = 0
        with pytest.raises(ValueError, match="作用域"):
            plan.production[1].find(entity_id=6)
        return plan, 1

    @decide(entity_id=4)
    def special(me, plan):
        assert tuple(kernel.subjects) == (me["entity_id"],) == (4,)
        calls.append(("special",))
        return plan, 1

    @decide(labels=[3])
    def lower(me, plan):
        pytest.fail("低优先级函数不应胜出")

    w = world({6: [1], 5: [1], 4: [1], 3: [1, 2, 3]})
    rules = [common, lower] + ([special] if override else [])
    policy = dict(market=sample_market, decide=rules, priority={1: 2, 2: 2, 3: 1},
                  declare_bankruptcy=lambda cases: [6])
    with pytest.raises(ValueError, match="并列"):
        TickRunner(w, dict(policy, priority={1: 2, 2: 2, 3: 2}), mode="market", runtime="hot")
    with pytest.raises(ValueError, match="主体标签"):
        TickRunner(w, dict(policy, decide=decide(labels=["未知"])(common)), mode="market", runtime="hot")
    TickRunner(w, policy, mode="market", runtime="hot").step()
    if override:
        calls.remove(("special",))
    active = (3, 5) if override else (3, 4, 5)
    assert sorted(calls) == ([(e,) for e in active] if mode == "each" else [active])
    with pytest.raises(RuntimeError):
        _ = kernel.subjects


def test_nested_decisions_restore_subjects_and_isolate_drafts():
    @decide(entity_id=7)
    def inner(me, plan):
        assert tuple(kernel.subjects) == (7,)
        assert not plan.production.ticks()
        with pytest.raises(PermissionError):
            outer_batch.find()
        return plan, 1

    @decide(entity_id=6)
    def outer(me, plan):
        nonlocal outer_batch
        assert tuple(kernel.subjects) == (6,)
        assert me["production_goods"] == (71,) and me["wage_per_tick"] == 5
        outer_batch = plan.production[1]
        outer_batch.add(entity_id=6, recipe=8, batches=2)
        TickRunner(world(), dict(market=sample_market, decide=inner), mode="market", runtime="hot").step()
        assert tuple(kernel.subjects) == (6,)
        assert outer_batch.find()[0]["batches"] == 2
        return plan, 1

    outer_batch = None
    TickRunner(world(), dict(market=sample_market, decide=outer), mode="market", runtime="hot").step()
    with pytest.raises(RuntimeError, match="失效"):
        outer_batch.find()


def test_production_filters_preserve_order_and_delete_only_this_queue_tick_and_scope():
    @decide(entity_id=8)
    def other(me, plan):
        plan.production[2].add(entity_id=8, recipe=8, batches=1)
        return plan, 30

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            for e, recipe, n in [(6, 8, 1), (7, 8, 2), (6, 9, 3)]:
                plan.production[3].add(entity_id=e, recipe=recipe, batches=n)
            plan.production[2].add(entity_id=7, recipe=8, batches=4)
            plan.layoffs[2].add(entity_id=7, count=1)
        elif kernel.tick == 2:
            assert plan.production.ticks() == (2, 3)
            assert plan.production[2].delete() == 1
            assert plan.production.ticks() == (3,) and kernel.tick == 2
            assert plan.layoffs.ticks() == (2,)
            batch = plan.production[3]
            batch.add(entity_id=6, recipe=8, batches=5)
            selected = batch.find(entity_id=6, recipe=8)
            assert [row["batches"] for row in selected] == [1, 5]
            with pytest.raises(TypeError):
                selected[0]["batches"] = 99
            assert batch.update({"batches": 4}, entity_id=6, recipe=8) == 2
            assert [(r["entity_id"], r["recipe"], r["batches"]) for r in batch.find()] == [
                (6, 8, 4), (7, 8, 2), (6, 9, 3), (6, 8, 4)]
            assert batch.delete(entity_id=6, recipe=8) == 2
            assert not batch.find(entity_id=6, recipe=8)
            assert batch.update({"batches": 9}, entity_id=6, recipe=8) == 0
        elif kernel.tick == 4:
            assert not plan.production.ticks()
            assert plan.production[4].delete() == 0
            with pytest.raises(ValueError, match="早于"):
                plan.production[3].delete()
            with pytest.raises(TypeError):
                subjects[6]["production"][0]["batches"] = 0
        return plan, 1

    w = group_world()
    w["recipes"][9] = ({}, {71: 1}, 0, 2)
    r = TickRunner(w, dict(market=sample_market, decide=[group, other]), mode="market", runtime="hot")
    r.run(5)
    assert [r.ledger_of(e)[71]["hold"] for e in (6, 7, 8)] == [7, 2, 1]


def test_restore_due_plan_then_replay_failed_edit_in_original_order(tmp_path):
    calls, bank, government, prices = [], [], [], []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        calls.append(kernel.tick)
        if kernel.tick == 1:
            plan.production[2].add(entity_id=7, recipe=8, batches=2)
            plan.production[3].add(entity_id=7, recipe=8, batches=3)
            for price in (2, 1):
                plan.goods[31].add(**Fill(6, 3, 71, 1, price))
            plan.production[32].add(entity_id=7, recipe=8, batches=1)
        elif kernel.tick == 31:
            assert [row["price"] for row in plan.goods[31].find()] == [2, 1]
            assert plan.production[32].find()[0]["batches"] == 1
            assert plan.production[32].update({"batches": 4}) == 1
            assert plan.goods[31].update({"price": 3}, price=1) == 1
        return plan, 30

    def regulate():
        government.append(kernel.tick)
        return RegulateDecl()

    def admit(fill):
        prices.append(fill["price"])
        if len(prices) == 2:
            raise RuntimeError("准入失败")
        return True

    policy = dict(market=sample_market, decide=group, regulate=regulate, admit=admit,
                  declare_bankruptcy=lambda cases: bank.append(kernel.tick) or [])
    r = TickRunner(group_world(), policy, mode="market", runtime="hot")
    r.run(2)
    assert r.ledger_of(7)[71]["hold"] == 2
    r = TickRunner.load(r.save(2, tmp_path / "day2"), policy)
    assert calls == [1] and government == bank == [1, 2]
    r.run(28)
    assert calls == [1] and government == bank == list(range(1, 31))
    assert r.ledger_of(7)[71]["hold"] == 5
    saved = r.save(30, tmp_path / "day30")
    with pytest.raises(RuntimeError, match="准入失败"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(saved, policy)
    r.run(2)
    assert calls == [1, 31, 31] and prices == [2, 3, 2, 3]
    assert r.ledger_of(7)[71]["hold"] == 9
    assert r.ledger_of(3)[71]["hold"] == 2


@pytest.mark.parametrize("invalid", [
    lambda p: p.production[3].update({"entity_id": 8}),
    lambda p: p.loans[3].add(seller_id=3, buyer_id=6, good_id=0, qty=2, price=1),
    lambda p: p.goods_orders[3].add(**Listing(71, 1, 5, 5, 9, buyer_id=3), order_id=8),
    lambda p: p.production[3].find(source=0),
    lambda p: p.production[3].update({"tick": 4}),
    lambda p: p.production[3].delete(enterprise=7),
    lambda p: p.cancels[3].add(entity_id=7, order_id=0),
])
def test_invalid_final_edit_stops_before_admission(invalid):
    seen = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].add(**Listing(71, 1, 5, 5, 9, seller_id=6))
            plan.production[3].add(entity_id=7, recipe=8, batches=1)
            plan.goods[2].add(**Fill(6, 3, 71, 1, 5))
            return plan, 1
        assert plan.production[3].update({"batches": 2}) == 1
        invalid(plan)
        return plan, 30

    r = TickRunner(group_world(), dict(decide=group, market=sample_market,
                                       admit=lambda f: seen.append(f) or True), mode="market", runtime="hot")
    r.step()
    with pytest.raises(ValueError):
        r.step()
    assert not seen
    assert_failed(r)


def test_delete_requests_before_registration_then_cancel_only_unfilled_quantity():
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[2].add(**Listing(71, 1, 5, 5, 9, buyer_id=4))
            plan.loan_orders[2].add(**Listing(0, 1, 0, 0, 9, seller_id=3, duration=2))
            plan.labor_orders[2].add(**Listing(1, 1, 5, 5, 9, seller_id=4))
        elif kernel.tick == 2:
            for queue in (plan.goods_orders, plan.loan_orders, plan.labor_orders):
                assert "order_id" not in queue[2].find()[0]
                assert queue[2].delete() == 1 and not queue.ticks()
            assert not plan.cancels.ticks()
            plan.goods_orders[2].add(**Listing(71, 4, 5, 5, 9, seller_id=6))
            plan.goods_orders[2].add(**Listing(71, 2, 5, 5, 9, buyer_id=3))
        elif kernel.tick == 3:
            remaining = next(o for o in subjects[6]["orders"] if not o["buyer_id"])
            assert remaining["order_id"] == 0 and remaining["quantity"] == 2
            plan.cancels[3].add(entity_id=6, order_id=remaining["order_id"])
        return plan, 1

    w = dict(group_world(), goods=[(71, [], 3)])
    r = TickRunner(w, dict(decide=group, market=sample_market, admit=lambda f: True), mode="market", runtime="hot", reports=True)
    r.step()
    assert state(r)["book"]["next_id"] == 0
    assert r.step()["accepted"][0]["order_id"] == 2
    r.step()
    assert [o["order_id"] for o in state(r)["book"]["orders"]] == [2]
    r.run(2)
    assert r.ledger_of(3)[71]["hold"] == r.ledger_of(6)[71]["hold"] == 2


def test_old_then_scope_then_market_fifo_ignores_completion_and_mount_order():
    def run(first):
        both = Barrier(2, timeout=10)
        done = Event()
        prices = []

        def group(subjects, plan):
            buyer, seller = kernel.subjects
            if kernel.tick == 1:
                if buyer == 4:
                    plan.goods[2].add(**Fill(seller, buyer, 71, 1, 1))
                return plan, 1
            assert [f["price"] for f in plan.goods[2].find()] == ([1] if buyer == 4 else [])
            for price in ([3, 2] if buyer == 3 else [4]):
                plan.goods[2].add(**Fill(seller, buyer, 71, 1, price))
            side = {"seller_id": seller} if buyer == 3 else {"buyer_id": buyer}
            for price in (5, 6):
                plan.goods_orders[2].add(**Listing(71, 1, price, price, 9, **side))
            both.wait()
            if buyer != first:
                assert done.wait(10)
            done.set()
            return plan, 30

        def market():
            goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
            fills, _, _ = sample_market(goods, loans, labor)
            return fills[::-1], [], []

        w = world({6: [1], 3: [1], 7: [2], 4: [2]})
        w["holdings"].append((7, 71, 2))
        labels = (1, 2) if first == 3 else (2, 1)
        rules = [decide(labels=[n], mode="once")(group) for n in labels]
        r = TickRunner(w, dict(decide=rules, market=market, priority={1: 1, 2: 9},
                               admit=lambda f: prices.append(f["price"]) or True), mode="market", runtime="hot")
        r.run(2)
        assert prices == [1, 3, 2, 4, 6, 5]
        return r.engine.snapshot()

    assert run(3) == run(4)
