"""场景 2、4。决策按作用域到期，指令和其他入口按各自阶段执行。"""
import pytest

from ese_driver import decide, kernel
from test_scopes import world
from tick_runner import Fill, Listing, RegulateDecl, TickRunner


def forbidden(*args):
    pytest.fail("中央计划不应进入主体决策或市场路径")


def policies(central, submit):
    if central:
        return dict(allocate=submit, decide=forbidden, rank_orders=forbidden,
                    pricing=forbidden, lending=forbidden)

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        assert tuple(subjects) == (3, 6, 7)
        return submit(plan)

    return dict(decide=group)


def model():
    return world({3: [1], 6: [1], 7: [1]})


@pytest.mark.parametrize("central", [False, True])
def test_day_one_schedules_two_and_three_next_call_at_31(central):
    calls, government, bank, admitted, market = [], [], [], [], []

    def submit(plan):
        calls.append(kernel.tick)
        assert bank[-1] == kernel.tick
        if central:
            assert government[-1] == kernel.tick
            assert not hasattr(plan, "subjects") and not hasattr(plan, "ledger")
        if kernel.tick == 1:
            plan.goods[2].append(Fill(6, 3, 71, 1, 5))
            plan.production[3].append(entity_id=7, recipe=8, batches=2)
        else:
            assert not plan.goods.ticks() and not plan.production.ticks()
        return plan, 30

    def regulate():
        government.append(kernel.tick)
        return RegulateDecl((0, 1), {"phase": kernel.tick})

    def rank(ids, goods):
        market.append(kernel.tick)
        return [], [], ids

    p = policies(central, submit)
    if not central:
        p["rank_orders"] = rank
    p.update(regulate=regulate,
             declare_bankruptcy=lambda states: bank.append(kernel.tick) or [],
             admit=lambda f: admitted.append(kernel.tick) or True)
    r = TickRunner(model(), p)
    reports = r.run(30)
    assert calls == [1] and admitted == [2]
    assert [report["tick"] for report in reports if report["accepted"]] == [2]
    assert r.ledger_of(3)[71]["hold"] == 1
    assert r.ledger_of(7)[71]["hold"] == 2
    r.step()
    assert calls == [1, 31]
    assert government == bank == list(range(1, 32))
    assert market == ([] if central else government)


def test_each_and_once_keep_independent_due_dates_after_member_exit():
    calls = []

    @decide(labels=[1], mode="each")
    def each(me, plan):
        e = me["entity_id"]
        calls.append((kernel.tick, e))
        return plan, {3: 2, 4: 3}[e]

    @decide(labels=[2], mode="once")
    def group(subjects, plan):
        calls.append((kernel.tick, tuple(subjects)))
        return plan, 3

    r = TickRunner(world({3: [1], 4: [1], 6: [2], 7: [2]}),
                   dict(decide=[group, each], priority={1: 1, 2: 1},
                        declare_bankruptcy=lambda states: [6] if kernel.tick == 2 else []))
    r.run(5)
    assert calls == [(1, 3), (1, 4), (1, (6, 7)), (3, 3), (4, 4), (4, (7,)), (5, 3)]


@pytest.mark.parametrize("central", [False, True])
@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1", None, 2**32, 2**32 - 2])
def test_invalid_interval_rolls_back_and_retries_at_same_tick(central, bad):
    attempts = []

    def submit(plan):
        attempts.append(kernel.tick)
        if kernel.tick == 1:
            plan.production[3].append(entity_id=7, recipe=8, batches=1)
            return plan, 1
        assert plan.production[3].query()[0]["batches"] == 1
        plan.production[3].replace({"batches": 2})
        return plan, bad if len(attempts) == 2 else 2**32 - 3

    r = TickRunner(model(), policies(central, submit))
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="next_tick"):
        r.step()
    assert r.tick == 2 and before == r.engine.snapshot()
    r.run(3)
    assert attempts == [1, 2, 2] and r.ledger_of(7)[71]["hold"] == 2


@pytest.mark.parametrize("central", [False, True])
@pytest.mark.parametrize("wrong", [lambda p: p, lambda p: (p,), lambda p: (None, 1),
                                    lambda p: [p, 1], lambda p: (p, 1, 2), lambda p: []])
def test_missing_or_foreign_plan_rejected_even_for_empty_update(central, wrong):
    r = TickRunner(model(), policies(central, wrong))
    with pytest.raises(ValueError, match="plan"):
        r.step()
    assert r.tick == 1


@pytest.mark.parametrize("central", [False, True])
def test_late_failure_restores_next_call_and_consumed_commands(central):
    calls, seen = [], []

    def submit(plan):
        calls.append(kernel.tick)
        if kernel.tick == 1:
            plan.goods[3].append(Fill(6, 3, 71, 1, 5))
            return plan, 2
        assert plan.goods[3].query()[0]["qty"] == 1
        plan.goods[3].replace({"qty": 2})
        return plan, 30

    def admit(f):
        seen.append(f["qty"])
        if len(seen) == 1:
            raise RuntimeError("准入失败")
        return True

    r = TickRunner(model(), dict(policies(central, submit), admit=admit))
    r.run(2)
    with pytest.raises(RuntimeError, match="准入失败"):
        r.step()
    r.run(2)
    assert calls == [1, 3, 3] and seen == [2, 2]
    assert r.ledger_of(3)[71]["hold"] == 2


@pytest.mark.parametrize("queue", ["goods_orders", "loan_orders", "labor_orders", "cancels"])
def test_central_market_queues_forbidden_and_handles_expire(queue):
    saved = []

    def allocate(plan):
        saved.append(plan)
        plan.production[1].append(entity_id=7, recipe=8, batches=1)
        getattr(plan, queue)[2].clear()
        return plan, 30

    r = TickRunner(model(), policies(True, allocate))
    with pytest.raises(ValueError, match="中央计划"):
        r.step()
    with pytest.raises(RuntimeError, match="失效"):
        saved[0].production.ticks()
    assert r.tick == 1 and not r.ledger_of(7)


def test_pending_listings_match_between_decisions():
    calls = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        calls.append(kernel.tick)
        plan.goods_orders[2].append(Listing(71, 1, 5, 5, 6, seller_id=6))
        plan.goods_orders[3].append(Listing(71, 1, 5, 5, 6, buyer_id=3))
        return plan, 30

    r = TickRunner(model(), dict(decide=group, admit=lambda f: True))
    assert [row["proposed"] for row in r.run(4)] == [0, 0, 1, 0]
    assert calls == [1] and r.ledger_of(3)[71]["hold"] == 1
