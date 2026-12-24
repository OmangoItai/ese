"""策略入口的公开视图随回调绑定，退出或回滚后撤销。"""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from ese_driver import kernel
from tick_runner import RegulateDecl, TickRunner, build_world
from test_world import definition


def outside():
    for name in ("tick", "mi", "gov", "gi"):
        with pytest.raises(RuntimeError):
            getattr(kernel, name)


@pytest.mark.parametrize("custom", [False, True])
@pytest.mark.parametrize("file_world", [False, True])
def test_public_channels_across_ticks_and_restore(custom, file_world, tmp_path):
    world = definition()
    if file_world:
        path = str(tmp_path / "world.bin")
        build_world(world).write(path)
        world = dict(path=path)
    seen = []

    def observe():
        assert kernel.mi is kernel.mi
        assert kernel.gov is kernel.gov
        for field in ("tick", "mi", "gov", "gi"):
            with pytest.raises(AttributeError):
                setattr(kernel, field, None)
        with pytest.raises(TypeError):
            kernel.mi[71] = 99
        with pytest.raises(TypeError):
            kernel.gov["tax_ratio"] = (1, 1)
        seen.append((kernel.tick, dict(kernel.mi), dict(kernel.gov)))

    def allocate(plan):
        observe()
        with pytest.raises(NotImplementedError):
            _ = kernel.gi
        return plan, 1

    def decide(c):
        assert c.mi is kernel.mi and c.gov is kernel.gov and c.t == kernel.tick
        with pytest.raises(PermissionError):
            _ = kernel.gi
        if c.self_["entity_id"] == 3:
            observe()
        return {}

    def regulate():
        assert kernel.gov["tax_ratio"] == ((1, 5) if kernel.tick == 1 else (1, 4))
        with pytest.raises(PermissionError):
            _ = kernel.gi
        return RegulateDecl((1, 4), {"limit": 12})

    strategies = dict(allocate=allocate) if custom else dict(decide=decide)
    strategies["regulate"] = regulate
    outside()
    runner = TickRunner(world, strategies)
    runner.step()
    outside()
    loaded = TickRunner.load(runner.save(1, tmp_path / "checkpoint"), strategies)
    loaded.step()
    assert seen == [(1, {71: 10}, {"tax_ratio": (1, 5)}),
                    (2, {}, {"limit": 12, "tax_ratio": (1, 4)})]
    assert json.loads(loaded.engine.snapshot())["seq"] == 0
    outside()


def test_market_helpers_cannot_expand_permissions_and_bank_sees_active_rules(make):
    seen = []

    def rules():
        return kernel.gov

    def market():
        assert kernel.tick == 1 and not kernel.mi
        with pytest.raises(PermissionError):
            rules()
        with pytest.raises(PermissionError):
            _ = kernel.gi
        with pytest.raises(AttributeError):
            _ = kernel.self

    def rank(ids, goods):
        market()
        return [], [], ids

    def pricing(a, b):
        market()
        return 1, 2

    def bank(name, value):
        def call(*args):
            seen.append((name, kernel.tick, rules()["tax_ratio"]))
            with pytest.raises(PermissionError):
                _ = kernel.gi
            return args[0] if name == "due" else value
        return call

    r = make(0, rank_orders=rank, pricing=pricing, regulate=lambda: RegulateDecl((1, 2)),
             order_due=bank("due", None), order_debts=bank("debts", []),
             declare_bankruptcy=bank("bankruptcy", []), admit=bank("admit", True))
    r.step()
    assert seen == [(name, 1, (0, 1)) for name in ("due", "debts", "bankruptcy", "admit", "due")]
    outside()


def test_nested_failure_restores_outer_permissions(make):
    def fail(c):
        assert kernel.tick == 1 and kernel.mi == {71: 10}
        with pytest.raises(PermissionError):
            _ = kernel.gi
        raise ValueError("inner")

    inner = TickRunner(definition(), dict(decide=fail))
    before = inner.engine.snapshot()

    def allocate(plan):
        if kernel.tick == 2:
            mi = kernel.mi
            with pytest.raises(ValueError, match="inner"):
                inner.step()
            assert kernel.tick == 2 and kernel.mi is mi and not mi
            with pytest.raises(NotImplementedError):
                _ = kernel.gi
            raise RuntimeError("outer")
        return plan, 1

    outer = make(allocate=allocate)
    outer.step()
    with pytest.raises(RuntimeError, match="outer"):
        outer.step()
    assert outer.tick == 2 and inner.engine.snapshot() == before
    outside()


def test_overlapping_worlds_do_not_share_channels():
    barrier = Barrier(2, timeout=10)

    def simulate(price):
        def allocate(plan):
            barrier.wait()
            assert kernel.mi == {71: price}
            assert kernel.gov["tax_ratio"] == (1, price)
            barrier.wait()
            return plan, 1

        outside()
        w = dict(definition(), initial_mi={71: price}, tax_ratio=(1, price))
        TickRunner(w, dict(allocate=allocate)).step()
        outside()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(simulate, [11, 22]))
