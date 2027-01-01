"""场景 2、4。决策按作用域到期，指令和其他入口按各自阶段执行。"""
from collections import Counter
from ese_fixtures.market_fixture import sample_market
import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.worlds import world
from driver.tick_runner import Fill, Listing, RegulateDecl, TickRunner


def forbidden(*args):
    pytest.fail("allocate 模式不应走 market 路径")


def policies(allocate_mode, submit):
    if allocate_mode:
        return dict(allocate=lambda: submit(kernel.plan)[1], market=forbidden,
                    pricing=forbidden, lending=forbidden)

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        assert tuple(subjects) == (3, 6, 7)
        return submit(plan)

    return dict(market=sample_market, decide=group)


def model():
    return world({3: [1], 6: [1], 7: [1]})


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("restore", [False, True])
def test_day_one_schedules_two_and_three_next_call_at_31(allocate_mode, restore, tmp_path):
    calls, government, bank, admitted, market = [], [], [], [], []

    def submit(plan):
        calls.append(kernel.tick)
        assert bank[-1] == kernel.tick
        if allocate_mode:
            assert government[-1] == kernel.tick
            assert not hasattr(plan, "subjects") and not hasattr(plan, "ledger")
            assert not (kernel.orders.goods or kernel.orders.loans or kernel.orders.labor)
        if kernel.tick == 1:
            plan.goods[2].append(Fill(6, 3, 71, 1, 5))
            plan.production[3].append(entity_id=7, recipe=8, batches=2)
        else:
            assert not plan.goods.ticks() and not plan.production.ticks()
        return plan, 30

    def regulate():
        government.append(kernel.tick)
        return RegulateDecl((0, 1), {"phase": kernel.tick})

    def observe():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        market.append(kernel.tick)
        assert not (goods or loans or labor)
        return [], [], []

    p = policies(allocate_mode, submit)
    if not allocate_mode:
        p["market"] = observe
    p.update(regulate=regulate,
             declare_bankruptcy=lambda states: bank.append(kernel.tick) or [],
             admit=lambda f: admitted.append(kernel.tick) or True)
    r = TickRunner(model(), p, mode="allocate" if allocate_mode else "market", runtime="hot", reports=True)
    reports = r.run(2)
    assert not r.ledger_of(7)
    if restore:
        saved = r.save(2, tmp_path / "between")
        r = TickRunner.load(saved, p, reports=True)
        assert r.save(2, tmp_path / "again").read_bytes() == saved.read_bytes()
        assert calls == [1] and admitted == [2]
    reports.append(r.step())
    assert r.ledger_of(7)[71]["hold"] == 2
    reports.extend(r.run(27))
    assert calls == [1] and admitted == [2]
    assert [report["tick"] for report in reports if report["accepted"]] == [2]
    assert r.ledger_of(3)[71]["hold"] == 1
    assert r.ledger_of(7)[71]["hold"] == 2
    r.step()
    assert calls == [1, 31]
    assert government == bank == list(range(1, 32))
    assert market == ([] if allocate_mode else government)


@pytest.mark.parametrize("mode", ["market", "allocate"])
@pytest.mark.parametrize("restore", [False, True])
def test_each_and_once_keep_independent_due_dates_after_member_exit(mode, restore, tmp_path):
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
                   dict(market=sample_market, allocate=lambda: 30, decide=[group, each], priority={1: 1, 2: 1},
                        declare_bankruptcy=lambda states: [6] if kernel.tick == 2 else []), mode=mode, runtime="hot")
    r.run(2)
    if restore:
        saved = r.save(2, tmp_path / "scopes")
        policy = dict(r.policy.functions, decide=[each, group])
        r = TickRunner.load(saved, policy)
        assert r.engine.snapshot().encode() == saved.read_bytes()
        subset = TickRunner.load(saved, dict(policy, decide=each))
        assert subset.tick == r.tick
    r.run(3)
    assert Counter(calls) == Counter([(1, 3), (1, 4), (1, (6, 7)), (3, 3), (4, 4), (4, (7,)), (5, 3)])


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "1", None, 2**32, 2**32 - 2])
def test_invalid_interval_aborts_then_replays_from_prior_tick(allocate_mode, bad, tmp_path):
    attempts = []

    def submit(plan):
        attempts.append(kernel.tick)
        if kernel.tick == 1:
            plan.production[3].append(entity_id=7, recipe=8, batches=1)
            return plan, 1
        assert plan.production[3].query()[0]["batches"] == 1
        plan.production[3].replace({"batches": 2})
        return plan, bad if len(attempts) == 2 else 2**32 - 3

    r = TickRunner(model(), policies(allocate_mode, submit), mode="allocate" if allocate_mode else "market", runtime="hot")
    r.step()
    checkpoint = r.save(1, tmp_path / "prior")
    with pytest.raises(ValueError, match="next_tick"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(checkpoint, r.policy.functions)
    r.run(3)
    assert attempts == [1, 2, 2] and r.ledger_of(7)[71]["hold"] == 2


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("wrong", [lambda p: p, lambda p: (p,), lambda p: (None, 1),
                                    lambda p: [p, 1], lambda p: (p, 1, 2), lambda p: []])
def test_missing_or_foreign_plan_rejected_even_for_empty_update(allocate_mode, wrong):
    policy = dict(allocate=lambda: wrong(kernel.plan)) if allocate_mode else policies(False, wrong)
    r = TickRunner(model(), policy, mode="allocate" if allocate_mode else "market", runtime="hot")
    with pytest.raises(ValueError, match="next_tick" if allocate_mode else "plan"):
        r.step()
    assert_failed(r)


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("restore", [False, True])
def test_late_failure_restores_next_call_and_consumed_commands(allocate_mode, restore, tmp_path):
    calls, seen = [], []

    def submit(plan):
        calls.append(kernel.tick)
        if kernel.tick == 1:
            plan.goods[3].append(Fill(6, 3, 71, 1, 5))
            plan.production[4].append(entity_id=7, recipe=8, batches=1)
            return plan, 2
        assert plan.goods[3].query()[0]["qty"] == 1
        plan.goods[3].replace({"qty": 2})
        assert plan.production[4].replace({"batches": 3}, batches=1) == 1
        return plan, 30

    def admit(f):
        seen.append(f["qty"])
        if len(seen) == 1:
            raise RuntimeError("准入失败")
        return True

    r = TickRunner(model(), dict(policies(allocate_mode, submit), admit=admit), mode="allocate" if allocate_mode else "market", runtime="hot")
    r.run(2)
    before = r.engine.snapshot()
    saved = r.save(2, tmp_path / "before-admit")
    if restore:
        r = TickRunner.load(saved, r.policy.functions)
    with pytest.raises(RuntimeError, match="准入失败"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(saved, r.policy.functions)
    assert r.engine.snapshot() == before
    r.run(2)
    assert calls == [1, 3, 3] and seen == [2, 2]
    assert r.ledger_of(3)[71]["hold"] == 2
    assert r.ledger_of(7)[71]["hold"] == 3


@pytest.mark.parametrize("queue", ["goods_orders", "loan_orders", "labor_orders", "cancels"])
def test_allocate_cannot_edit_orders_and_handles_expire(queue):
    saved = []

    def allocate(plan):
        saved.append(plan)
        plan.production[1].append(entity_id=7, recipe=8, batches=1)
        getattr(plan, queue)[2].clear()
        return plan, 30

    r = TickRunner(model(), policies(True, allocate), mode="allocate", runtime="hot")
    with pytest.raises(ValueError, match="allocate"):
        r.step()
    with pytest.raises(RuntimeError, match="失效"):
        saved[0].production.ticks()
    assert_failed(r)


def test_pending_listings_match_between_decisions():
    calls = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        calls.append(kernel.tick)
        plan.goods_orders[2].append(Listing(71, 1, 5, 5, 6, seller_id=6))
        plan.goods_orders[3].append(Listing(71, 1, 5, 5, 6, buyer_id=3))
        return plan, 30

    r = TickRunner(model(), dict(market=sample_market, decide=group, admit=lambda f: True), mode="market", runtime="hot", reports=True)
    assert [row["proposed"] for row in r.run(4)] == [0, 0, 1, 0]
    assert calls == [1] and r.ledger_of(3)[71]["hold"] == 1


def test_decide_and_allocate_have_independent_clocks():
    events = []

    @decide(entity_id=6)
    def seller(me, plan):
        events.append(("decide", kernel.tick))
        for t in ([1, 2] if kernel.tick == 1 else [kernel.tick]):
            plan.goods_orders[t].add(Listing(71, 100, 0, 5, 20, seller_id=6))
        return plan, 3

    def allocate():
        created = [o["created_at"] for o in kernel.orders.goods]
        events.append(("allocate", kernel.tick, created))
        return 5

    policy = dict(decide=seller, allocate=allocate, market=forbidden)
    r = TickRunner(model(), policy, mode="allocate", runtime="hot", reports=True)
    assert all(not row["proposed"] for row in r.run(16))
    assert events == [
        ("decide", 1), ("allocate", 1, [1]), ("decide", 4), ("allocate", 6, [1, 2, 4]),
        ("decide", 7), ("decide", 10), ("allocate", 11, [1, 2, 4, 7, 10]),
        ("decide", 13), ("decide", 16), ("allocate", 16, [1, 2, 4, 7, 10, 13, 16]),
    ]


@pytest.mark.parametrize("allocate_mode", [False, True])
def test_empty_submission_reschedules_from_current_tick_and_rejects_past(allocate_mode, tmp_path):
    calls = []

    def submit(plan):
        calls.append(kernel.tick)
        if len(calls) == 2:
            plan.production[2].append(entity_id=7, recipe=8, batches=1)
        return plan, 2 if kernel.tick == 1 else 3

    r = TickRunner(model(), policies(allocate_mode, submit), mode="allocate" if allocate_mode else "market", runtime="hot")
    r.run(2)
    checkpoint = r.save(2, tmp_path / "prior")
    with pytest.raises(ValueError, match="早于"):
        r.step()
    assert_failed(r)
    r = TickRunner.load(checkpoint, r.policy.functions)
    r.run(4)
    assert calls == [1, 3, 3, 6] and not r.ledger_of(7)


@pytest.mark.parametrize("mode", ["each", "once", "context"])
def test_single_argument_cannot_omit_interval(mode):
    def legacy(subject):
        return {}

    fn = legacy if mode == "context" else decide(labels=[1], mode=mode)(legacy)
    r = TickRunner(model(), dict(market=sample_market, decide=fn), mode="market", runtime="hot")
    with pytest.raises(TypeError):
        r.step()
    assert_failed(r)


def test_failed_last_scope_does_not_advance_prior_scope_or_duplicate_its_plan():
    calls = []

    @decide(labels=[1])
    def each(me, plan=None):
        entity = me["entity_id"]
        calls.append((kernel.tick, entity))
        if entity == 6:
            plan.production[2].append(entity_id=6, recipe=8, batches=1)
        return plan, 0 if entity == 7 and calls.count((1, 7)) == 1 else 30

    r = TickRunner(world({6: [1], 7: [1]}), dict(market=sample_market, decide=each), mode="market", runtime="hot")
    with pytest.raises(ValueError, match="next_tick"):
        r.step()
    assert_failed(r)
    r = TickRunner(world({6: [1], 7: [1]}), r.policy.functions, mode="market", runtime="hot")
    r.run(3)
    assert sorted(calls[:2]) == sorted(calls[2:]) == [(1, 6), (1, 7)]
    assert r.ledger_of(6)[71]["hold"] == 5
