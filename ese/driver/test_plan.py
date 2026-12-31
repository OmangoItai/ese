"""场景 2。只通过策略接口检查已有排程、增量、提交与执行。"""
from market_fixture import sample_market
import json

import pytest
from failure_fixture import assert_failed

from ese_driver import decide, kernel
from tick_runner import Fill, Listing, TickRunner
from test_scopes import world


def state(runner):
    return json.loads(runner.engine.snapshot())


def group_world():
    return world({e: [1] for e in (3, 4, 6, 7)})


def test_read_own_writes_and_edit_committed_production():
    kept = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick > 3:
            assert not plan.production.ticks()
            return plan, 1
        batch = plan.production[3]
        if kernel.tick == 1:
            for entity, n in [(6, 1), (7, 2), (6, 3)]:
                batch.append(entity_id=entity, recipe=8, batches=n)
            assert [row["batches"] for row in batch.query(entity_id=6)] == [1, 3]
            snapshot = batch.query()
            with pytest.raises(TypeError):
                snapshot[0]["batches"] = 20
            assert batch.replace({"batches": 4}, entity_id=6, recipe=8) == 2
            assert [row["batches"] for row in batch] == [4, 2, 4]
            assert snapshot[0]["batches"] == 1
            kept.append(batch)
        if kernel.tick == 2:
            assert plan.production.ticks() == (3,)
            assert [row["batches"] for row in batch] == [4, 2, 4]
            batch.append(entity_id=7, recipe=8, batches=8)
            assert batch.clear(entity_id=6, recipe=8) == 2
            assert [row["batches"] for row in batch] == [2, 8]
            batch.append(entity_id=6, recipe=8, batches=1)
        if kernel.tick == 3:
            assert [row["batches"] for row in batch] == [2, 8, 1]
            assert batch.replace({"batches": 3}, batches=8) == 1
            assert batch.clear(entity_id=7, recipe=99) == 0
        return plan, 1

    r = TickRunner(group_world(), dict(market=sample_market, decide=group), mode="market", runtime="hot")
    r.step()
    with pytest.raises(RuntimeError, match="失效"):
        kept[0].clear()
    r.run(3)
    assert r.ledger_of(7)[71]["hold"] == 5
    assert r.ledger_of(6)[71]["hold"] == 5
    assert state(r)["business"]["outputs"] == {"71": 6}


def test_each_only_sees_own_queue_and_keeps_other_scopes_fifo():
    @decide(labels=[1])
    def each(me, plan):
        e = me["entity_id"]
        batch = plan.production[2]
        if kernel.tick == 1:
            assert not batch and not plan.production.ticks()
            batch.append(entity_id=e, recipe=8, batches=1)
        else:
            assert [row["entity_id"] for row in batch] == [e]
            if e == 6:
                batch.clear()
                batch.append(entity_id=e, recipe=8, batches=2)
            else:
                batch.replace({"batches": 3}, recipe=8)
        return plan, 1

    w = world({6: [1], 7: [1]})
    w["recipes"] = {8: ({}, {71: 1}, 0, 1)}
    r = TickRunner(w, dict(market=sample_market, decide=each), mode="market", runtime="hot")
    r.run(2)
    assert [(v["enterprise"], v["batches"]) for v in state(r)["business"]["tasks"]] == [(7, 3), (6, 2)]


def test_all_five_queues_use_resources_at_execution_time():
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.loans[2].append(Fill(3, 7, 0, 10, 0, 2))
            plan.goods[2].append(Fill(6, 7, 71, 2, 5))
            plan.employment[2].append(Fill(4, 7, 1, 1, 5))
            plan.production[2].append(entity_id=7, recipe=8, batches=1)
            plan.layoffs[3].append(entity_id=7, count=1)
        elif kernel.tick == 2:
            assert not subjects[7]["ledger"] and not subjects[7]["employment"]
            assert plan.loans[2].query(buyer_id=7)[0]["duration"] == 2
            assert plan.goods[2].query(seller_id=6)[0]["qty"] == 2
            assert plan.employment[2].query()[0]["price"] == 5
            assert plan.layoffs[3].query()[0]["count"] == 1
        else:
            assert not plan.goods.ticks() and not plan.production.ticks()
        return plan, 1

    w = group_world()
    w["recipes"] = {8: ({71: 2}, {71: 3}, 1, 0)}
    r = TickRunner(w, dict(market=sample_market, decide=group, admit=lambda f: True), mode="market", runtime="hot", reports=True)
    assert r.step()["proposed"] == 0
    assert len(r.step()["accepted"]) == 3
    b = state(r)["business"]
    assert b["debts"]["0"]["due"] == 4
    assert b["employment"] == {"7": {"4": 1}}
    assert r.ledger_of(7)[71]["hold"] == 3
    r.step()
    assert not state(r)["business"]["employment"]


@pytest.mark.parametrize("restore", [False, True])
def test_before_listing_delete_request_after_partial_trade_cancel_only_remainder(restore, tmp_path):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        t = kernel.tick
        if t == 1:
            plan.goods_orders[2].append(Listing(71, 4, 5, 5, 10, seller_id=6))
            plan.goods_orders[2].append(Listing(71, 2, 5, 5, 10, buyer_id=3))
            plan.goods_orders[2].append(Listing(71, 2, 5, 5, 10, buyer_id=4))
        if t == 2:
            assert not subjects[6]["orders"]
            assert "order_id" not in plan.goods_orders[2].query()[0]
            plan.goods_orders[2].clear(buyer_id=4)
        if t == 3:
            order = next(o for o in subjects[6]["orders"] if not o["buyer_id"])
            assert order["quantity"] == 2
            plan.cancels[4].append(entity_id=6, order_id=order["order_id"])
        if t == 4:
            assert plan.cancels[4].query(entity_id=6)[0]["order_id"] == 0
        return plan, 1

    w = group_world()
    w["goods"] = [(71, [], 3)]
    r = TickRunner(w, dict(market=sample_market, decide=group, admit=lambda f: True), mode="market", runtime="hot", reports=True)
    r.step()
    assert state(r)["book"]["next_id"] == 0
    assert r.step()["accepted"][0]["order_id"] == 2
    r.step()
    if restore:
        r = TickRunner.load(r.save(3, tmp_path / "cancel"), r.policy.functions, reports=True)
    r.step()
    assert [o["order_id"] for o in state(r)["book"]["orders"]] == [2]
    assert r.step()["cleared_past"] == [2]
    assert r.ledger_of(3)[71]["hold"] == 2
    assert r.ledger_of(6)[71]["hold"] == 2


@pytest.mark.parametrize("restore", [False, True])
def test_three_listing_types_remain_separate_and_keep_submission_order(restore, tmp_path):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.loan_orders[2].append(Listing(0, 4, 0, 0, 9, seller_id=3, duration=2))
            plan.goods_orders[2].append(Listing(71, 1, 5, 5, 10, seller_id=6))
            plan.labor_orders[2].append(Listing(1, 1, 5, 5, 7, seller_id=4))
        else:
            plan.goods_orders[2].replace({"qty": 2}, seller_id=6)
            assert plan.loan_orders[2].query()[0]["duration"] == 2
            assert plan.labor_orders[2].query()[0]["qty"] == 1
        return plan, 1

    r = TickRunner(group_world(), dict(market=sample_market, decide=group), mode="market", runtime="hot")
    r.step()
    if restore:
        saved = r.save(1, tmp_path / "listings")
        r = TickRunner.load(saved, r.policy.functions)
        assert r.engine.snapshot().encode() == saved.read_bytes()
        assert state(r)["book"]["next_id"] == 0
    r.step()
    assert [(o["good_id"], o["qty"]) for o in state(r)["book"]["orders"]] == [(0, 4), (71, 2), (1, 1)]


@pytest.mark.parametrize("invalid", [
    lambda p: p.loans[3].append(Fill(3, 6, 0, 3, 0)),
    lambda p: p.loans[3].append(Fill(3, 6, 0, 3, 0, 0)),
    lambda p: p.loans[2**32 - 1].append(Fill(3, 6, 0, 3, 0, 2)),
    lambda p: p.goods[3].append(Fill(6, 5, 71, 1, 3)),
    lambda p: p.goods[3].append(Fill(6, 3, 0, 1, 3, 1)),
    lambda p: p.goods[3].append(Fill(6, 3, 72, 1, 3)),
    lambda p: p.employment[3].append(Fill(6, 3, 1, 1, 0)),
    lambda p: p.goods_orders[4].append(Listing(71, 1, 5, 5, 4, seller_id=6)),
    lambda p: p.labor_orders[4].append(Listing(1, 1, 5, 5, 9, seller_id=6)),
    lambda p: p.cancels[4].append(entity_id=6, order_id=0),
    lambda p: p.layoffs[3].append(entity_id=6, count=-1),
    lambda p: p.layoffs[3].append(entity_id=6, count=True),
    lambda p: p.production[3].append(entity_id=6, recipe=8, batches=-1),
    lambda p: p.production[3].append(entity_id=6, recipe=99, batches=1),
    lambda p: p.production[3].append(entity_id=3, recipe=8, batches=1),
    lambda p: p.production[3].replace({"entity_id": 8}, recipe=8),
    lambda p: p.production[3].query(entity_id=8),
    lambda p: p.production[3].clear(enterprise=6),
    lambda p: p.production[1].clear(),
    lambda p: p.production[2**32].query(),
    lambda p: p.production[True].query(),
])
def test_invalid_last_edit_stops_before_admission(invalid, tmp_path):
    fail = True
    seen = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.production[3].append(entity_id=6, recipe=8, batches=1)
            plan.goods[2].append(Fill(6, 3, 71, 1, 5))
        if kernel.tick == 2:
            assert plan.production[3].query()[0]["batches"] == 1
            plan.production[3].replace({"batches": 2}, entity_id=6)
            if fail:
                invalid(plan)
        return plan, 1

    r = TickRunner(group_world(), dict(market=sample_market, decide=group, admit=lambda f: seen.append(f["qty"]) or True), mode="market", runtime="hot")
    r.step()
    saved = r.save(1, tmp_path / "start")
    with pytest.raises(ValueError):
        r.step()
    assert not seen
    assert_failed(r)
    fail = False
    r = TickRunner.load(saved, r.policy.functions)
    r.run(2)
    assert seen == [1] and r.ledger_of(6)[71]["hold"] == 5


def test_failed_admission_replays_pending_and_consumed_rows_from_save(tmp_path):
    attempts = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods[2].append(Fill(6, 3, 71, 1, 6))
            plan.production[3].append(entity_id=7, recipe=8, batches=1)
        if kernel.tick == 2:
            assert len(plan.goods[2]) == 1
            assert plan.production[3].query()[0]["batches"] == 1
            plan.production[3].clear()
            plan.goods[3].append(Fill(6, 4, 71, 1, 7))
        return plan, 1

    def admit(f):
        attempts.append(f["buyer_id"])
        if len(attempts) == 1:
            raise RuntimeError("银行回调失败")
        return True

    r = TickRunner(group_world(), dict(market=sample_market, decide=group, admit=admit), mode="market", runtime="hot")
    r.step()
    saved = r.save(1, tmp_path / "start")
    with pytest.raises(RuntimeError, match="银行"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(saved, r.policy.functions)
    r.run(3)
    assert attempts == [3, 3, 4] and not r.ledger_of(7)
    assert r.ledger_of(6)[71]["hold"] == 2


def test_plan_cannot_touch_in_progress_or_completed_tasks():
    @decide(entity_id=6)
    def company(me, plan):
        if kernel.tick == 1:
            plan.production[1].append(entity_id=6, recipe=8, batches=2)
        else:
            assert not plan.production.ticks()
            assert plan.production[kernel.tick].clear(entity_id=6) == 0
            with pytest.raises(ValueError, match="早于"):
                plan.production[1].clear()
            if kernel.tick == 2:
                with pytest.raises(TypeError):
                    me["production"][0]["batches"] = 0
        return plan, 1

    w = world()
    w["recipes"] = {8: ({}, {71: 1}, 0, 2)}
    r = TickRunner(w, dict(market=sample_market, decide=company), mode="market", runtime="hot")
    r.run(4)
    assert r.ledger_of(6)[71]["hold"] == 6


def test_nested_world_cannot_use_outer_handle_and_failure_expires_it():
    handles = []

    @decide(entity_id=6)
    def inner(me, plan):
        with pytest.raises(PermissionError):
            handles[0].query()
        assert not plan.production.ticks()
        return plan, 1

    @decide(entity_id=6)
    def outer(me, plan):
        batch = plan.production[2]
        batch.append(entity_id=6, recipe=8, batches=1)
        handles.append(batch)
        TickRunner(world(), dict(market=sample_market, decide=inner), mode="market", runtime="hot").step()
        assert len(batch) == 1
        raise RuntimeError("退出回调")

    with pytest.raises(RuntimeError, match="退出回调"):
        TickRunner(world(), dict(market=sample_market, decide=outer), mode="market", runtime="hot").step()
    with pytest.raises(RuntimeError, match="失效"):
        handles[0].query()


@pytest.mark.parametrize("wrong", [None, {}, []])
def test_plan_handler_must_return_its_own_plan(wrong):
    @decide(entity_id=6)
    def bad(me, plan):
        plan.production[1].append(entity_id=6, recipe=8, batches=1)
        return wrong

    r = TickRunner(world(), dict(market=sample_market, decide=bad), mode="market", runtime="hot")
    with pytest.raises(ValueError, match="plan"):
        r.step()
    assert_failed(r)


def test_order_filled_before_scheduled_cancellation():
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].append(Listing(71, 1, 5, 5, 10, seller_id=6))
        if kernel.tick == 2:
            plan.cancels[3].append(entity_id=6, order_id=0)
            plan.goods_orders[2].append(Listing(71, 1, 5, 5, 10, buyer_id=3))
        return plan, 1

    r = TickRunner(group_world(), dict(market=sample_market, decide=group, admit=lambda f: True), mode="market", runtime="hot")
    r.run(3)
    assert not state(r)["book"]["orders"] and r.ledger_of(3)[71]["hold"] == 1
