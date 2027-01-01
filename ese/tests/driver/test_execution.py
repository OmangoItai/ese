"""场景 2、3、5。来源决定准入，资源由执行时状态决定。"""
import warnings

import pytest

if __name__ == "__main__":
    import sys
    from pathlib import Path

    # 直接计时时只有当前脚本目录在搜索路径上。
    here = Path(__file__).resolve()
    sys.path[:0] = [str(here.parents[1]), str(here.parents[3])]

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.business import ask, bid, state
from tools.fixtures.business import world
from driver.tick_runner import Fill, TickRunner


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
    r = TickRunner(w, dict(decide=group, market=sample_market, admit=admit), mode="market", runtime="hot", reports=True)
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

    r = TickRunner(world(holdings=[(3, 0, 4)]), dict(allocate=allocate), mode="allocate", runtime="hot", reports=True)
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
        r = TickRunner(w, dict(allocate=allocate, kind=str), seed=42, log=path, mode="allocate", runtime="hot", reports=True)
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


def test_layoff_and_random_draw_replay_after_late_failure(tmp_path):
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
    r = TickRunner(world(), dict(allocate=allocate, admit=admit), mode="allocate", runtime="hot", reports=True)
    r.step()
    checkpoint = r.save(1, tmp_path / "before-layoff")
    with pytest.raises(RuntimeError, match="后续失败"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(checkpoint, r.policy.functions, reports=True)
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
                           admit=lambda f: seen.append(f["price"]) or True), mode="market", runtime="hot", reports=True)
    reports = r.run(5)
    assert [r["proposed"] for r in reports] == [0, 0, 1, 0, 1]
    assert not any(r["layoffs"] for r in reports)
    assert seen == [6, 6] and not state(r)["book"]["orders"]
    assert r.ledger_of(5)[2]["hold"] == 2


def _exercise_admission(count):
    """和原生 approvals 使用同一组数量及准入规则，只计第二轮执行耗时。"""
    from time import perf_counter

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        batch = plan.goods[2]
        for qty in range(1, count + 1):
            batch.add(Fill(3, 4, 71, qty, 5))
        return plan, 30

    calls = 0

    def admit(fill):
        nonlocal calls
        calls += 1
        assert fill["qty"] == calls
        if calls == 1 or calls == count:
            assert fill == Fill(3, 4, 71, calls, 5)
            with pytest.raises(TypeError):
                fill["qty"] = 0
        return calls % 2 == 1

    def unexpected_plan(handle):
        pytest.fail("未查询 kernel.plan 时不应构造全局计划视图")

    w = world(labels={3: [1], 4: [1]}, goods=[(71, [], 0)], initial_mi={71: 1},
              recipes={}, enterprises={4: ([], 0), 5: ([], 0)},
              holdings=[(3, 71, 4), (4, 0, 20)])
    r = TickRunner(w, dict(decide=group, market=lambda: ([], [], []), admit=admit),
                   seed=42, mode="market", runtime="hot", reports=False, hashes=False)
    r.step()
    assert calls == 0
    r.policy._plan_type = unexpected_plan
    start = perf_counter()
    r.step()
    elapsed = perf_counter() - start
    # 第 2 笔被拒，第 1、3 笔合计成交 4 件。后续仍须逐笔送审，即使资源已用尽。
    assert calls == count
    assert r.engine.settled_count(3) == r.engine.settled_count(4) == 2
    assert r.ledger_of(3)[0]["hold"] == 20
    assert r.ledger_of(4)[71]["hold"] == 4
    r.engine.verify()
    return elapsed


def test_admission_order_and_readonly_arguments():
    _exercise_admission(5)


if __name__ == "__main__":
    import ese_kernel

    if ese_kernel.DEBUG_BUILD:
        raise SystemExit("送审计时须使用 Release 构建")
    print(f"admit calls=100000 elapsed={_exercise_admission(100_000):.6f}s")
