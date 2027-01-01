"""14b。宏观入口只读时点、权限及回调结束时的失效。"""
import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.worlds import group_world
from driver.tick_runner import TickRunner, RegulateDecl


def test_seven_entries_use_stage_snapshots_and_call_local_handles():
    calls, saved = [], []

    def check(name):
        assert kernel.subjects == ()
        assert kernel.good.getIdByLabel(1) == [71]
        assert kernel.gov["tax_ratio"] == (0, 1)
        orders = kernel.orders
        assert orders.loans == orders.labor == ()
        with pytest.raises(AttributeError):
            orders.goods = ()
        if orders.goods:
            with pytest.raises(TypeError):
                orders.goods[0]["quantity"] = 0
        assert kernel.gi.tick == kernel.tick - 1
        plan = kernel.plan
        saved.append(plan)
        if name != "allocate":
            with pytest.raises(PermissionError):
                orders.clear()
            with pytest.raises(PermissionError):
                plan.production[5].add(entity_id=6, recipe=8, batches=1)
            with pytest.raises(PermissionError):
                plan.production[5].update({"batches": 2}, entity_id=7)
            with pytest.raises(PermissionError):
                plan.production[5].delete()
        calls.append((name, tuple(row["quantity"] for row in orders.goods),
                      plan.production.ticks(), len(plan.goods[kernel.tick].find())))

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        for name in ("orders", "plan", "gi"):
            with pytest.raises(PermissionError):
                getattr(kernel, name)
        batch = plan.goods_orders[1]
        for owner in ({"seller_id": 6}, {"buyer_id": 3}):
            batch.add(good_id=71, qty=2, price_min=3, price_max=3, deleted_at=4, **owner)
        if kernel.mode == "market":
            plan.production[5].add(entity_id=6, recipe=8, batches=1)
        return plan, 30

    def regulate():
        check("regulate")
        return RegulateDecl()

    def market():
        check("market")
        return sample_market()

    def allocate():
        check("allocate")
        if kernel.orders.goods:
            ask, bid = kernel.orders.goods
            with pytest.raises(PermissionError):
                kernel.pricing(bid, ask)
            kernel.orders.clear()
            assert tuple(kernel.orders.goods) == (ask, bid)
            kernel.plan.goods[1].add(seller_id=6, buyer_id=3, good_id=71, qty=1, price=3)
        kernel.plan.production[5].add(entity_id=6, recipe=8, batches=1)
        assert kernel.plan.production.ticks() == (5,)
        return 30

    bank = dict(order_due=lambda orders: check("due") or [o.order_id for o in orders],
                order_debts=lambda debts: check("debts") or [],
                declare_bankruptcy=lambda cases: check("bankruptcy") or [],
                admit=lambda fill: check("admit") or True)
    TickRunner(group_world(), dict(decide=group, market=market, regulate=regulate, **bank), mode="market", runtime="hot").step()
    assert calls == [(name, (), (), 0) for name in ("due", "debts", "bankruptcy", "regulate")] + [
        ("market", (2, 2), (5,), 0), ("admit", (2, 2), (5,), 1), ("due", (2, 2), (5,), 1)]
    calls.clear()
    TickRunner(group_world(), dict(allocate=allocate, regulate=regulate, **bank), mode="allocate", runtime="hot").step()
    assert calls[-2:] == [("allocate", (), (), 0), ("due", (), (5,), 0)]
    calls.clear()
    policy = dict(decide=group, allocate=allocate, regulate=regulate, **bank)
    TickRunner(group_world(), policy, mode="allocate", runtime="hot").step()
    assert calls == [(name, (), (), 0) for name in ("due", "debts", "bankruptcy", "regulate")] + [
        ("allocate", (2, 2), (), 0), ("admit", (), (5,), 1), ("due", (), (5,), 1)]
    for handle in saved:
        with pytest.raises((PermissionError, RuntimeError)):
            handle.goods.ticks()


@pytest.mark.parametrize("bad", [lambda: (kernel.plan, 1), lambda: True, lambda: 0, lambda: None])
def test_invalid_global_submission_does_not_commit(bad):
    def allocate():
        kernel.plan.production[1].add(entity_id=6, recipe=8, batches=1)
        return bad()
    r = TickRunner(group_world(), dict(allocate=allocate), mode="allocate", runtime="hot")
    with pytest.raises(ValueError, match="next_tick"):
        r.step()
    assert_failed(r)


def test_old_signatures_are_not_retried():
    for policy in (dict(market=lambda goods, loans, labor: ([], [], [])),
                   dict(allocate=lambda plan: (plan, 1))):
        r = TickRunner(group_world(), policy, mode="allocate" if "allocate" in policy else "market", runtime="hot")
        with pytest.raises(TypeError):
            r.step()
        assert_failed(r)
