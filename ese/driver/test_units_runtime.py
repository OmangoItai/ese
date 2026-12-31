"""U1e, g, h. One source per strategy, same-version storage bytes across runtimes."""
from fractions import Fraction
from hashlib import sha256
from inspect import getsource
import json

import pytest

from ese.units import UnitError, Units, snapshot
from ese_driver import decide, experiment, interrupt, kernel, run
from failure_fixture import assert_failed
from test_interchange import (HASHES, MARKET_CHECKPOINT, MARKET_END, OPTIONS, admit, allocate,
                              market, market_world, schedule, small)
from test_native import build_debug_native, execute
from test_native_logs import kind
from tick_runner import TickRunner, build_world


def actual_allocate():
    if kernel.tick == 1:
        kernel.plan.goods[1].add(seller_id=6, buyer_id=3, good_id=2, qty=1, price=2.5)
    return 30


@decide(labels=[7], mode="once")
def actual_schedule(subjects, plan):
    plan.loans[1].add(seller_id=3, buyer_id=5, good_id=0, qty=5, price=0.01, duration=3)
    plan.employment[1].add(seller_id=3, buyer_id=5, good_id=1, qty=3, price=2)
    plan.production[1].add(entity_id=5, recipe=0, batches=1)
    plan.goods_orders[1].add(seller_id=6, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=7)
    plan.goods_orders[2].add(buyer_id=4, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=7)
    plan.layoffs[4].add(entity_id=5, count=1)
    plan.goods[4].add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=2.5)
    plan.employment[5].add(seller_id=4, buyer_id=5, good_id=1, qty=1, price=2)
    plan.production[6].add(entity_id=5, recipe=0, batches=1)
    return plan, 30


def actual_market():
    if kernel.tick == 2:
        ask, bid = kernel.orders.goods
        for row in (ask, bid):
            if (row["min_price"], row["max_price"]) != (2, 3) or row["quantity"] not in [1, 2]:
                return None
        if kernel.pricing(bid, ask) != 2.5 or ask["quantity"] != 1 or bid["quantity"] != 1:
            return None
        if kernel.mi.loans.rate_avg * 100 != 1 or kernel.mi.loans.volume != 5:
            return None
        if kernel.mi.labor.wage_avg != 2 or kernel.mi.labor.volume != 3:
            return None
        if kernel.gi.debts[0].outstanding * 100 != 515 or kernel.gi.entities[3].cash != 55:
            return None
        if kernel.gi.recipes[0].outputs[2] != 12 or kernel.gi.enterprises[5].wage != 2:
            return None
        if kernel.gi.total("cash") != 270 or kernel.gi.total("inventory", good_id=2) != 12:
            return None
    return [], [], []


def actual_admit(fill):
    if fill["good_id"] == 0:
        return fill["qty"] == 5 and fill["price"] * 100 == 1 and fill["duration"] == 3
    if fill["good_id"] == 1:
        return fill["qty"] in [1, 3] and fill["price"] == 2
    return fill["qty"] == 1 and fill["price"] == 2.5


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return tmp_path_factory.mktemp("u1-native")


def compile_strategies(project, strategies, extra=""):
    source = "from driver.ese_driver import kernel, decide, interrupt, Fill, WriteOff, TransferAsset\n" + extra
    for name, fn in strategies.items():
        entry = fn.__name__ if name == "decide" else name
        source += "\n" + getsource(fn).replace("def " + fn.__name__ + "(", "def " + entry + "(")
    return build_debug_native(source, project, filename="units_policy.py")


def market_strategies(actual):
    if actual:
        return dict(decide=actual_schedule, market=actual_market, admit=actual_admit)
    return dict(decide=schedule, market=market, admit=admit)


def hot(world, strategies, mode="market", units="actual", **kw):
    return TickRunner(world, strategies, mode=mode, seed=42, runtime="hot", units=units, **kw)


@pytest.mark.parametrize("mode", ["allocate", "market"])
def test_interchange_every_tick_and_cross_resume(mode, project, tmp_path):
    initial = tmp_path / "world"
    if mode == "allocate":
        small().export(initial)
        config, ticks = OPTIONS, 2
        params = ["--mi-period", 2, "--mi-noise", "0.05", "--gi-noise", "0.05"]
        policies = (dict(allocate=allocate, admit=admit), dict(allocate=actual_allocate, admit=actual_admit))
    else:
        build_world(market_world()).write(str(initial))
        config, ticks = dict(mode=mode, seed=42), 10
        params = []
        policies = market_strategies(False), market_strategies(True)
    world = {"path": initial}
    policies = [dict(p, kind=kind) for p in policies]
    flags = dict(hashes=True, reports=True)
    ref_log = tmp_path / "reference.jsonl"
    reference = run(world=world, strategies=policies[0], ticks=ticks, runtime="hot", log=ref_log,
                    **config, **flags)
    assert reference["replay_match"] is True
    moves = [json.loads(row) for row in ref_log.read_bytes().splitlines()]
    assert moves
    # The two hot paths save independent copies. Each binary can resume either file.
    first = []
    states = []
    for units, strategies in zip(("storage", "actual"), policies):
        runner = TickRunner(world, strategies, runtime="hot", units=units, **config, **flags)
        for tick in range(1, ticks + 1):
            runner.step()
            raw = runner.engine.snapshot().encode()
            if tick == 1:
                first.append(runner.save(1, tmp_path / f"{units}-t1"))
            if units == "storage":
                states.append(raw)
            assert raw == states[tick - 1]
        assert runner.state_hash == reference["state_hash"]
        assert runner.fingerprint == reference["fingerprint"]
        log = tmp_path / f"hot-{units}.jsonl"
        assert run(world=world, strategies=strategies, ticks=ticks, runtime="hot", log=log,
                   units=units, **config, **flags) == reference
        assert log.read_bytes() == ref_log.read_bytes()
    if mode == "allocate":
        assert reference["state_hash"] == HASHES
    else:
        assert first[1].read_bytes() == MARKET_CHECKPOINT.read_bytes()
        assert sha256(states[-1]).hexdigest() == MARKET_END
        assert snapshot(first[1])["business"]["debts"]["0"]["outstanding"] == Fraction(103, 20)
        report = Units.from_world(world).result(reference)["reports"][0]
        loan, job = report["accepted"]
        assert loan["qty"] == 5 and loan["price"] == Fraction(1, 100)
        assert job["qty"] == 3 and job["price"] == 2
        assert report["moves"][0][4] == 5
    for units, strategies in zip(("storage", "actual"), policies):
        binary = compile_strategies(project, strategies)
        log = tmp_path / f"native-{units}.jsonl"
        native = run(world=world, strategies=binary, ticks=ticks, runtime="compiled", log=log,
                     units=units, **config, **flags)
        for field in ("reports", "state_hash", "fingerprint", "defaults", "ticks", "replay_match"):
            assert native[field] == reference[field]
        raw = log.read_bytes()
        assert [json.loads(row) for row in raw.splitlines()] == moves
        for row, source in zip(Units.from_world(world).lines(log, kind="move"), moves, strict=True):
            assert row["qty"] == Fraction(source["qty"], 100)
            assert row["kind"] == source["kind"]
        assert log.read_bytes() == raw
        out = tmp_path / "native"
        options = ["--units", units, "--reports", "on", "--hashes", "on", "--save", out]
        for tick, raw in enumerate(states, 1):
            execute(binary, "--world", initial, "--mode", mode, "--seed", 42,
                    "--ticks", tick, *params, *options)
            assert out.read_bytes() == raw
        for path in first:
            resumed = TickRunner.resume(path, ticks, strategies, units=units, **flags)
            assert resumed.engine.snapshot().encode() == states[-1]
            report = execute(binary, "--load", path, "--ticks", ticks - 1, *options)
            assert report["reports"] == reference["reports"][1:]
            assert report["state_hash"] == reference["state_hash"][1:]
            assert out.read_bytes() == states[-1]


def test_storage_run_never_invokes_a_unit_operation(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("conversion on integer path")

    for method in ("__init__", "_scalar", "_view", "_store"):
        monkeypatch.setattr(Units, method, forbidden)
    runner = hot(market_world(), market_strategies(False), units="storage")
    runner.run(10)
    assert sha256(runner.engine.snapshot().encode()).hexdigest() == MARKET_END


@pytest.mark.parametrize("units,expected", [("storage", 250), ("actual", Fraction(5, 2))])
def test_default_quote_returns_selected_unit_without_consuming_orders(units, expected):
    seen = []
    def trial():
        if kernel.tick == 2:
            ask, bid = kernel.orders.goods
            seen.append(kernel.pricing(bid, ask))
            assert kernel.orders.goods[0] is ask
        return [], [], []

    def unexpected_plan(handle):
        pytest.fail("主体决策和默认试算不应创建全局 kernel.plan")

    runner = hot(market_world(), dict(market_strategies(units == "actual"), market=trial), units=units)
    runner.policy._plan_type = unexpected_plan
    runner.run(2)
    assert seen == [expected]
    assert [o["qty"] for o in json.loads(runner.engine.snapshot())["book"]["orders"]] == [100, 100]


def test_quote_hook_sees_actual_subjects():
    calls = []
    def pricing(buyer, seller):
        assert buyer["ledger"][0]["hold"] == 60 and seller["ledger"][2]["hold"] == 12
        calls.append(kernel.tick)
        return Fraction(1, 2)
    runner = hot(market_world(), dict(market_strategies(True), pricing=pricing))
    runner.run(2)
    assert calls == [2]
    assert [o["qty"] for o in json.loads(runner.engine.snapshot())["book"]["orders"]] == [100, 100]
    assert runner.ledger_of(6)[2]["hold"] == 12


@pytest.mark.parametrize("bad, stage, completed", [("copy", "P3.2", 1), ("gi", "P2.1", 0)])
def test_invalid_access_never_publishes_the_failed_tick(tmp_path, bad, stage, completed):
    @decide(labels=[7], mode="once")
    def illegal(subjects, plan):
        return plan, kernel.gi.total("cash")
    def copied():
        if kernel.tick == 2:
            ask, bid = kernel.orders.goods
            assert ask["min_price"] == 2
            kernel.pricing(bid, dict(ask))
        return [], [], []
    path = tmp_path / "reports"
    runner = hot(market_world(), dict(market_strategies(True), market=copied,
                                     decide=illegal if bad == "gi" else actual_schedule),
                 report_log=path, hashes=True)
    with pytest.raises(PermissionError, match=rf"tick={completed + 1} {stage}"):
        runner.run(2)
    assert_failed(runner)
    assert runner.completed == completed and len(runner.state_hash) == completed + 1
    assert (len(path.read_bytes().splitlines()) if path.exists() else 0) == completed


def test_quiet_and_stream_have_same_economy_and_no_retained_reports(tmp_path):
    path = tmp_path / "reports"
    for log in (None, path):
        runner = hot(market_world(), market_strategies(True), reports=log is not None,
                     report_log=log, hashes=False)
        assert runner.run(10) == [] and runner.defaults == [] and runner.state_hash == []
        assert sha256(runner.engine.snapshot().encode()).hexdigest() == MARKET_END
        if not log:
            assert not path.exists()
    units = Units.from_world(market_world())
    rows = units.lines(path)
    assert next(rows)["accepted"][0]["qty"] == 5
    assert [row["tick"] for row in rows] == list(range(2, 11))


def test_rebinding_and_nested_world_have_independent_precisions():
    outer_contexts = []
    def inner():
        assert kernel.units.read("mi.price", 500) == Fraction(1, 20)
        return [], [], []
    def outer():
        u = kernel.units
        assert u.read("mi.price", 500) == 5
        hot(dict(market_world(), precision=4), dict(market=inner)).step()
        assert kernel.units is u
        outer_contexts.append(u)
        return [], [], []
    runner = hot(market_world(), dict(market=outer))
    runner.step()
    runner.mount(dict(market=outer), version="other", pending="keep")
    runner.step()
    assert len(outer_contexts) == 2
    with pytest.raises(UnitError, match="units"):
        hot(market_world(), dict(market=outer), units="unknown")


def test_switch_and_experiment_keep_strategy_units():
    @interrupt(when=lambda: kernel.tick == 1)
    def switch():
        kernel.switch("allocate", pending="keep")
        kernel.run()

    policy = dict(market=market, allocate=actual_allocate, admit=actual_admit)
    runner = hot(market_world(), policy, macros=[switch], reports=True)
    receipt, = runner.step()["accepted"]
    assert runner.mode == "allocate" and receipt["price"] == 250 and receipt["qty"] == 100
    options = dict(world=market_world(), ticks=2, runtime="hot", mode="allocate",
                   seeds=[42, 73], entry="admit")
    actual = experiment(strategies=policy, alternatives={"all": actual_admit}, units="actual", **options)
    storage = experiment(strategies=dict(policy, allocate=allocate),
                         alternatives={"all": admit}, **options)
    assert actual == storage
