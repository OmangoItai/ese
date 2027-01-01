"""策略入口的公开视图随回调绑定，正常退出或失败后撤销。"""
from ese_fixtures.market_fixture import sample_market
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import kernel
from driver.tick_runner import RegulateDecl, TickRunner, build_world
from ese_fixtures.worlds import definition


def outside():
    for name in ("tick", "mi", "gov", "gi", "good"):
        with pytest.raises(RuntimeError):
            getattr(kernel, name)


@pytest.mark.parametrize("allocate_mode", [False, True])
@pytest.mark.parametrize("file_world", [False, True])
def test_public_channels_across_ticks_and_restore(allocate_mode, file_world, tmp_path):
    world = dict(definition(), goods=[(71, [8, 2, 8], 0), (5, [8], 1)], initial_mi={71: 10, 5: 3})
    saved = []
    if file_world:
        path = str(tmp_path / "world.bin")
        build_world(world).write(path)
        world = dict(path=path)
    seen = []

    def observe():
        good = kernel.good
        saved.append(good.getIdByLabel)
        good.getLabelById(71).clear()
        assert good.getLabelById(71) == [2, 8]
        assert good.getLabelById(72) == []
        assert good.getIdByLabel(8) == [5, 71]
        assert good.getIdByLabel(9) == []  # 主体 3 的标签
        assert not hasattr(good, "n_goods")
        assert kernel.mi is kernel.mi
        assert kernel.gov is kernel.gov
        for field in ("tick", "mi", "gov", "gi", "good"):
            with pytest.raises(AttributeError):
                setattr(kernel, field, None)
        with pytest.raises(TypeError):
            kernel.mi[71] = 99
        with pytest.raises(TypeError):
            kernel.gov["tax_ratio"] = (1, 1)
        seen.append((kernel.tick, dict(kernel.mi), dict(kernel.gov)))

    def allocate():
        observe()
        assert kernel.gi.tick == kernel.tick - 1
        return 1

    def decide(c, plan):
        assert c.mi is kernel.mi and c.gov is kernel.gov and c.t == kernel.tick
        with pytest.raises(PermissionError):
            _ = kernel.gi
        if c.self_["entity_id"] == 3:
            observe()
        return plan, 1

    def regulate():
        assert kernel.gov["tax_ratio"] == ((1, 5) if kernel.tick == 1 else (1, 4))
        assert kernel.gi.tick == kernel.tick - 1
        return RegulateDecl((1, 4), {"limit": 12})

    def market():
        groups = (kernel.orders.goods, kernel.orders.loans, kernel.orders.labor)
        assert kernel.good.getIdByLabel(8) == saved[-1](8) == [5, 71]
        return sample_market(*groups)

    strategies = dict(allocate=allocate) if allocate_mode else dict(market=market, decide=decide)
    strategies["regulate"] = regulate
    outside()
    runner = TickRunner(world, strategies, mode="allocate" if allocate_mode else "market", runtime="hot")
    runner.step()
    outside()
    with pytest.raises(RuntimeError):
        saved[-1](8)
    loaded = TickRunner.load(runner.save(1, tmp_path / "checkpoint"), strategies)
    loaded.step()
    assert seen == [(1, {71: 10, 5: 3}, {"tax_ratio": (1, 5)}),
                    (2, {}, {"limit": 12, "tax_ratio": (1, 4)})]
    assert json.loads(loaded.engine.snapshot())["seq"] == 0
    outside()


def test_market_helpers_cannot_expand_permissions_and_bank_sees_active_rules(make):
    seen = []

    def rules():
        return kernel.gov

    def market():
        assert kernel.tick == 1 and kernel.mi == {71: 1}
        assert rules()["tax_ratio"] == (0, 1)
        assert kernel.gi.tick == kernel.tick - 1
        with pytest.raises(AttributeError):
            _ = kernel.self

    def observe():
        groups = (kernel.orders.goods, kernel.orders.loans, kernel.orders.labor)
        market()
        return sample_market(*groups)

    def bank(name, value):
        def call(*args):
            seen.append((name, kernel.tick, rules()["tax_ratio"]))
            assert kernel.gi.tick == kernel.tick - 1
            return [o.order_id for o in args[0]] if name == "due" else value
        return call

    r = make(0, market=observe, regulate=lambda: RegulateDecl((1, 2)),
             order_due=bank("due", None), order_debts=bank("debts", []),
             declare_bankruptcy=bank("bankruptcy", []), admit=bank("admit", True))
    r.step()
    assert seen == [(name, 1, (0, 1)) for name in ("due", "debts", "bankruptcy", "admit", "due")]
    outside()


def test_nested_failure_restores_outer_permissions(make):
    def fail(c, plan):
        assert kernel.tick == 1 and kernel.mi == {71: 10}
        with pytest.raises(PermissionError):
            _ = kernel.gi
        raise ValueError("inner")

    inner = TickRunner(definition(), dict(market=sample_market, decide=fail), mode="market", runtime="hot")

    def allocate():
        if kernel.tick == 2:
            mi = kernel.mi
            with pytest.raises(ValueError, match="inner"):
                inner.step()
            assert kernel.tick == 2 and kernel.mi is mi and not mi
            assert kernel.gi.tick == kernel.tick - 1
            raise RuntimeError("outer")
        return 1

    outer = make(allocate=allocate)
    outer.step()
    with pytest.raises(RuntimeError, match="outer"):
        outer.step()
    assert_failed(inner)
    assert_failed(outer)
    outside()


def test_overlapping_worlds_do_not_share_channels():
    barrier = Barrier(2, timeout=10)

    def simulate(price):
        def allocate():
            barrier.wait()
            assert kernel.good.getLabelById(71) == [price]
            assert kernel.mi == {71: price}
            assert kernel.gov["tax_ratio"] == (1, price)
            barrier.wait()
            return 1

        outside()
        w = dict(definition(), goods=[(71, [price], 0)], initial_mi={71: price}, tax_ratio=(1, price))
        TickRunner(w, dict(allocate=allocate), mode="allocate", runtime="hot").step()
        outside()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(simulate, [11, 22]))


def test_clear_requires_this_world_and_this_allocation(make):
    kept = []

    def nested():
        with pytest.raises(PermissionError):
            kept[-1].clear()
        assert kernel.orders.clear() is None
        return 1

    inner = make(allocate=nested)

    def allocate():
        if kept:
            with pytest.raises((PermissionError, RuntimeError)):
                kept[0].clear()
        kept.append(kernel.orders)
        inner.step()
        assert kernel.orders.clear() is None
        return 1

    make(allocate=allocate).run(2)
    assert len(kept) == 2
    with pytest.raises(RuntimeError):
        kept[-1].clear()
