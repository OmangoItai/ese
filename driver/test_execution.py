"""场景 2、3、5。来源决定准入，资源由执行时状态决定。"""
import warnings

import pytest

from ese_driver import decide, kernel
from market_fixture import sample_market
from test_business import ask, bid, state, world
from tick_runner import Fill, TickRunner


def test_sources_and_fifo_with_old_schedule_direct_and_market():
    seen = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods[2].append(Fill(3, 4, 2, 1, 3))
        elif kernel.tick == 2:
            plan.loans[2].append(Fill(3, 4, 0, 10, 0, 4))
            plan.employment[2].append(Fill(6, 4, 1, 1, 5))
            plan.goods[2].append(Fill(3, 4, 2, 1, 4))
            for queue, good, price in [(plan.loan_orders, 0, 0), (plan.labor_orders, 1, 5),
                                       (plan.goods_orders, 2, 5)]:
                queue[2].append(ask(6 if good == 1 else 3, good, 1, price))
                queue[2].append(bid(4, good, 1, price))
        return plan, 1

    def admit(f):
        seen.append((f["good_id"], f["price"], "ask_order" in f))
        return True

    w = world(labels={e: [1] for e in (3, 4, 6)}, holdings=[(3, 0, 12), (3, 2, 3), (4, 0, 2)])
    r = TickRunner(w, dict(decide=group, market=sample_market, admit=admit), mode="market", runtime="hot")
    r.step()
    report = r.step()
    assert len(report["accepted"]) == report["proposed"] == 7
    assert [s for s in seen if s[0] == 2] == [(2, 3, False), (2, 4, False), (2, 5, True)]
    assert sorted(s for s in seen if s[0] < 2) == [(0, 0, True), (1, 5, True)]
    assert state(r)["business"]["employment"] == {"4": {"6": 2}}
    assert not state(r)["book"]["orders"]


def test_direct_exemptions_still_check_cash_and_population():
    def allocate():
        plan = kernel.plan
        plan.loans[1].append(Fill(3, 4, 0, 5, 0, 1))
        plan.employment[1].append(Fill(6, 4, 1, 3, 5))
        return 10

    r = TickRunner(world(holdings=[(3, 0, 4)]), dict(allocate=allocate), mode="central", runtime="hot")
    report = r.step()
    assert report["proposed"] == 2 and report["accepted"] == []
    assert not state(r)["business"]["employment"] and not state(r)["business"]["debts"]


def test_excess_layoffs_record_actual_without_log_or_carryover(tmp_path):
    def allocate():
        plan = kernel.plan
        for h in [6, 7]:
            plan.employment[1].append(Fill(h, 4, 1, 50, 5))
        plan.production[1].append(entity_id=4, recipe=8, batches=1)
        for n in (100, 7, 0):
            plan.layoffs[2].append(entity_id=4, count=n)
        return 30

    w = world(households={6: (50, 0), 7: (50, 0)}, pay_period=20,
              recipes={8: ({}, {3: 1}, 40, 3)})
    outcomes = []
    for i in range(2):
        path = tmp_path / str(i)
        r = TickRunner(w, dict(allocate=allocate, kind=str), seed=42, log=path, mode="central", runtime="hot")
        r.step()
        before = path.read_bytes()
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert r.step()["layoffs"] == [dict(entity_id=4, requested=n, actual=a)
                                           for n, a in [(100, 60), (7, 0), (0, 0)]]
        assert path.read_bytes() == before
        assert sum(state(r)["business"]["employment"]["4"].values()) == 40
        assert state(r)["business"]["tasks"][0]["workers"] == 40
        assert all(not row["layoffs"] for row in r.run(2))
        assert sum(state(r)["business"]["employment"]["4"].values()) == 40
        outcomes.append(r.engine.snapshot())
    assert outcomes[0] == outcomes[1]


def test_layoff_and_random_draw_revert_on_late_failure():
    def allocate():
        plan = kernel.plan
        plan.employment[1].append(Fill(6, 4, 1, 2, 5))
        plan.layoffs[2].append(entity_id=4, count=5)
        plan.goods[2].append(Fill(3, 4, 2, 1, 1))
        return 30

    def admit(f):
        if not attempts:
            attempts.append(f)
            raise RuntimeError("后续失败")
        return False

    attempts = []
    r = TickRunner(world(), dict(allocate=allocate, admit=admit), mode="central", runtime="hot")
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(RuntimeError, match="后续失败"):
        r.step()
    assert r.engine.snapshot() == before
    assert r.step()["layoffs"] == [dict(entity_id=4, requested=5, actual=2)]


def test_bankruptcy_purges_due_and_future_rows_before_decisions():
    seen = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].append(ask(4, 2, 1, 4))
            return plan, 1
        if kernel.tick == 2:
            for t in (3, 5):
                plan.goods[t].append(Fill(4, 3, 2, 1, 5))
                plan.goods[t].append(Fill(3, 5, 2, 1, 6))
                plan.loans[t].append(Fill(3, 4, 0, 1, 0, 5))
                plan.employment[t].append(Fill(6, 4, 1, 1, 5))
                plan.layoffs[t].append(entity_id=4, count=1)
                plan.production[t].append(entity_id=4, recipe=8, batches=1)
                plan.goods_orders[t].append(ask(4, 2, 1, 4))
                plan.loan_orders[t].append(ask(4, 0, 1, 1))
                plan.labor_orders[t].append(bid(4, 1, 1, 5))
                plan.cancels[t].append(entity_id=4, order_id=0)
            return plan, 1
        assert 4 not in subjects
        for queue in (plan.loans, plan.employment, plan.production, plan.layoffs,
                      plan.goods_orders, plan.loan_orders, plan.labor_orders, plan.cancels):
            assert not queue.ticks()
        for t in (3, 5):
            assert [f["price"] for f in plan.goods[t]] == [6]
        return plan, 30

    def market():
        groups = (kernel.orders.goods, kernel.orders.loans, kernel.orders.labor)
        if kernel.tick >= 3:
            assert not any(groups)
        return [], [], []

    w = world(labels={e: [1] for e in (3, 4, 5, 6)}, holdings=[(3, 2, 2), (5, 0, 12)])
    r = TickRunner(w, dict(decide=group, market=market,
                           declare_bankruptcy=lambda _: [4] if kernel.tick == 3 else [],
                           admit=lambda f: seen.append(f["price"]) or True), mode="market", runtime="hot")
    reports = r.run(5)
    assert [r["proposed"] for r in reports] == [0, 0, 1, 0, 1]
    assert not any(r["layoffs"] for r in reports)
    assert seen == [6, 6] and not state(r)["book"]["orders"]
    assert r.ledger_of(5)[2]["hold"] == 2
