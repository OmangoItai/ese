"""U1a–d, f–g. No second world and no ambient precision."""
from decimal import Decimal
from fractions import Fraction
import json
from random import Random

import pytest

from ese.loader import World, industry_inputs, solve_industry
from ese.units import UnitError, Units, snapshot, world
from tools.fixtures.interchange import MARKET_CHECKPOINT, market_world
from ese_fixtures.interchange import small
from driver.tick_runner import build_world


@pytest.mark.parametrize("good,qty,price,stored", [
    (0, 100, "0.0001", (10000, 100)), (1, 3, 2.5, (3, 250)), (2, 3, 2.5, (300, 250))
])
def test_units_follow_the_record_and_good(good, qty, price, stored):
    u = Units(2, 6)
    for name, x, n in [("Fill.qty", qty, stored[0]), ("Fill.price", price, stored[1]),
                       ("Listing.price_min", price, stored[1]), ("Order.price_max", price, stored[1])]:
        assert u.encode(name, x, good_id=good) == n
        assert u.read(name, n, good_id=good) == Fraction(x)
        assert u.encode(name, 0, good_id=good) == 0
    assert type(u.read("Fill.qty", stored[0], good_id=good)) is (int if good == 1 else Fraction)
    for field, raw in [("Fill.duration", 10), ("mi.loans.duration_avg", (3, 2)),
                       ("World.tax_ratio", (1, 4)), ("Move.kind", 7), ("gov.price", 83)]:
        assert u.read(field, raw) == raw
        assert u.encode(field, raw) == raw
    assert u.read("mi.loans.rate_avg", None) is None
    assert u.encode("mi.goods.price_avg", None) is None
    assert Units().read("mi.loans.rate_high", None) is None
    with pytest.raises(UnitError, match="整数"):
        u.encode("Fill.qty", 1.5, good_id=1)


@pytest.mark.parametrize("value,stored", [
    ("1.245", 124), (Decimal("1.255"), 126), (Fraction(-249, 200), -124),
    ("-1.255", -126), ("+1245e-3", 124), (2.675, 267), ("2.675", 268),
    (1, 100), (1.0, 100), (5e-324, 0), (Decimal("-0e-99999999"), 0), ("0e+9999999999", 0),
])
def test_one_round_from_the_supplied_value(value, stored):
    assert Units(2).encode("Fill.price", value, good_id=2) == stored


def test_scales_extremes_and_checked_narrowing():
    u = Units(2, 6)
    assert [u.encode("Fill.price", x, good_id=0) for x in ("0.0001245", "0.0001255")] == [124, 126]
    boundary = Units(0, 38)
    assert boundary.encode("Fill.price", 1, good_id=2) == 1
    assert boundary.encode("Fill.price", "1e-38", good_id=0) == 1
    assert Units(rate_precision=6).read("Order.min_rate", 1) == Fraction(1, 10**6)
    for invalid in (39, -1, 1.0, True):
        with pytest.raises(UnitError, match="precision"):
            Units(invalid, 6)
        with pytest.raises(UnitError, match="rate_precision"):
            Units(2, invalid)
    for n in (2**53 + 1, 2**63 - 1, -2**63):
        assert u.encode("mi.price", u.read("mi.price", n)) == n
    total = u.read("gi.total.cash", 2**63)
    assert total == Decimal("92233720368547758.08")
    assert u.encode("gi.total.cash", total) == 2**63
    with pytest.raises(UnitError, match="i64") as fail:
        u.encode("gi.entities.cash", total)
    assert fail.value.field_path == "gi.entities.cash"
    with pytest.raises(UnitError, match="整数范围"):
        u.encode("gi.total.inventory", 2**127)
    with pytest.raises(UnitError):
        u.read("gi.total.cash", 2**127)
    with pytest.raises(UnitError):
        u.encode("Fill.duration", 2**32)
    with pytest.raises(UnitError):
        u.encode("Order.order_id", 2**64)
    with pytest.raises(UnitError):
        u.read("mi.price", 2.5)


def test_integer_roundtrip_and_binary_rounding_across_all_precisions():
    rng = Random(219)
    for d in range(39):
        u = Units(d)
        for unused in range(20):
            n = rng.randrange(-2**63, 2**63)
            assert u.encode("mi.price", u.read("mi.price", n)) == n
            x = rng.uniform(-1e16, 1e16) / (10**d)
            assert u.encode("mi.price", x) == round(Fraction(x) * 10**d)


@pytest.mark.parametrize("bad", [None, True, "", ".", " 1.2", "1e", "0e-", "1.2.3", "1e9999999",
                                 float("nan"), float("-inf"), Decimal("NaN"), Decimal("1e-9999999")])
def test_invalid_value_identifies_destination(bad):
    with pytest.raises(UnitError, match="Fill.price"):
        Units(2).encode("Fill.price", bad, good_id=2)


def test_built_loaded_and_file_world_share_units_without_sampling_again(tmp_path, monkeypatch):
    draft = small()
    built = draft.build()
    path = draft.export(tmp_path / "world")
    raw = path.read_bytes()
    loaded = World.load(path)
    before = built.fingerprint
    assert before == "fnv1a64:59399cc6c4d21910"
    assert dict(built.world.holdings(6))[2] == 1200

    def no_expansion(*args, **kwargs):
        raise AssertionError("unexpected expansion")

    monkeypatch.setattr("ese.loader._native.expand", no_expansion)
    for view in (built.actual, world(built), world(built.world), world(draft), world(loaded),
                 world(path), world({"path": path})):
        assert view.holding(6, 2) == 12
        assert view.holding(6, 0) == 60 and view.holding(5, 2) == 0
        assert view.deposit(3) == 60 and view.wage(5) == 2
        assert view.price(2) == Fraction(5, 2)
        assert view.input(1, 2) == 12 and view.output(1, 3) == 6
    assert built.world.fingerprint == before == draft.build().fingerprint
    assert path.read_bytes() == raw
    with pytest.raises(UnitError, match="冲突"):
        Units(3).world(built)


def test_dictionary_is_explicit_and_legacy_loader_interprets_decimal_literals(tmp_path):
    original = market_world()
    actual = world(original)
    assert actual["holdings"][3][2] == 12
    assert actual["households"][3][0] == 3 and actual["households"][3][1] == 60
    assert actual["enterprises"][5][1] == 2
    assert actual["recipes"][1][0][2] == 12
    assert actual["initial_mi"][2] == Fraction(5, 2)
    assert actual["recipes"][1][2] == 3
    with pytest.raises(TypeError):
        actual["labels"][3][0] = 100
    with pytest.raises(TypeError):
        actual["goods"][0][1][0] = 100
    raw = Units().encode_world(actual)
    assert raw == original
    assert build_world(raw).write(str(tmp_path / "copy")) == "fnv1a64:aa1a1d3a3a5972d2"
    assert original == market_world()

    draft = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"wheat": 2.675})
    draft.bank(money=0, stock={})
    draft.government(money=0, stock={})
    draft.good("wheat", delivery=1)
    assert Units.from_world(draft).encode("mi.price", 2.675) == 267
    assert draft.build().world.initial_mi[2] == 268


def test_period_solution_preserves_rational_stock_and_demand():
    draft = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"A": 1, "B": 1})
    draft.bank(money=0, stock={})
    draft.government(money=0, stock={})
    draft.good("A", delivery=0)
    draft.good("B", delivery=0)
    draft.recipe({"B": "0.01"}, {"A": "0.02"}, workers=1, duration=1)
    draft.recipe({"A": "0.01"}, {"B": "0.04"}, workers=1, duration=1)
    def model(q):
        return industry_inputs(draft, period=(1, 2), opening={2: q, 3: 0},
                               closing_on_hand={2: q, 3: 0}, population=2, units="actual")

    data = model(0)
    assert data.recipes[0].inputs[3] == 1
    assert data.actual.recipes[0].inputs[3] == Fraction(1, 100)
    raw = solve_industry(data, final_demand={2: 4, 3: 2})
    result = solve_industry(data, final_demand={2: "0.04", 3: "0.02"}, units="actual")
    assert raw.output == result.output == {2: Fraction(36, 7), 3: Fraction(32, 7)}
    assert result.actual.output == {2: Fraction(9, 175), 3: Fraction(8, 175)}
    assert result.actual.consumption == {2: Fraction(2, 175), 3: Fraction(9, 350)}
    assert result.actual.multiples == raw.multiples
    extra = solve_industry(data, final_demand={2: "0.045", 3: "0.02"}, units="actual")
    assert extra.final_demand == {2: Fraction(9, 2), 3: 2}
    assert extra.output == {2: Fraction(40, 7), 3: Fraction(34, 7)}
    stock = model("0.005")
    assert stock.opening[2] == Fraction(1, 2)
    assert stock.actual.closing_on_hand[2] == Fraction(1, 200)
    other = solve_industry(stock, per_capita={2: "0.0225", 3: "0.01"}, units="actual")
    assert other.output == extra.output and other.actual.model.opening[2] == Fraction(1, 200)
    with pytest.raises(UnitError, match="冲突"):
        Units(4).industry(other)


def test_detached_logs_need_their_own_context(tmp_path):
    original = dict(tick=1, seq=0, kind=7, good_id=0, src=[3, "hold"], dst=[5, "hold"], qty=500)
    raw = (json.dumps(original) + "\n").encode()
    files = tmp_path / "first", tmp_path / "second"
    for path in files:
        path.write_bytes(raw)
        detached = next(Units().lines(path, kind="move"))
        assert detached["kind"] == 7
        with pytest.raises(UnitError, match="precision"):
            detached["qty"]
    for path, p, q in zip(files, [2, 4], [5, Fraction(1, 20)]):
        value = next(Units(p).lines(path, kind="move"))
        assert dict(value) == dict(original, qty=q)
        assert path.read_bytes() == raw
    assert Units.from_snapshot(MARKET_CHECKPOINT).move(original)["qty"] == 5
    positional = [7, 0, original["src"], original["dst"], 500]
    for source in (positional, tuple(positional), json.dumps(positional)):
        assert Units(2).move(source) == [7, 0, original["src"], original["dst"], 5]
    assert original["qty"] == 500
    with pytest.raises(UnitError, match="冲突"):
        Units(4).snapshot(MARKET_CHECKPOINT)
    with pytest.raises(UnitError, match="冲突"):
        Units(rate_precision=4).snapshot(MARKET_CHECKPOINT.read_bytes())
    with pytest.raises(UnitError, match="good_id"):
        Units(2, 6).read("Fill.price", 50)
    with pytest.raises(UnitError, match="rate_precision"):
        Units(2).read("Fill.price", 50, good_id=0)
    with pytest.raises(UnitError, match="未知字段"):
        Units(2).read("Unknown.price", 50)


@pytest.mark.parametrize("paused", [False, True])
def test_snapshot_requires_mode_in_the_saved_state(paused):
    state = json.loads(MARKET_CHECKPOINT.read_bytes())
    source = {"control_tick": state["tick"], "state": state} if paused else state
    assert snapshot(source)["mode"] == "market"
    del state["mode"]
    for fields in ({}, {"mode": False}, {"mode": "other"}, {"mode": {"market": None}}):
        state.update(fields)
        with pytest.raises(UnitError, match="mode"):
            snapshot(source)


def test_snapshot_read_is_lazy_and_tracks_only_the_selected_scalars(monkeypatch):
    seen = []
    scalar = Units._scalar
    def trace(self, record, key, value, write, good, path):
        seen.append(path)
        return scalar(self, record, key, value, write, good, path)
    monkeypatch.setattr(Units, "_scalar", trace)
    raw = json.loads(MARKET_CHECKPOINT.read_bytes())
    assert raw["business"]["debts"]["0"]["outstanding"] == 515
    state = snapshot(raw)
    debt = state["business"]["debts"]["0"]
    assert "outstanding" in debt and "missing" not in debt
    assert set(debt) == set(raw["business"]["debts"]["0"])
    assert seen == []
    assert state["business"]["debts"]["0"]["outstanding"] == Fraction(103, 20)
    assert seen == ["Snapshot[business][debts][0][outstanding]"]
    assert state["book"]["orders"][0]["qty"] == 1
    assert seen == ["Snapshot[business][debts][0][outstanding]", "Snapshot[book][orders][0][qty]"]
    assert raw == json.loads(MARKET_CHECKPOINT.read_bytes())


def test_persisted_data_is_typed_at_each_boundary(tmp_path):
    state = snapshot(MARKET_CHECKPOINT)
    assert state["schedule"]["queues"]["4"]["goods"][0]["price"] == Fraction(5, 2)
    assert state["schedule"]["queues"]["5"]["employment"][0]["qty"] == 1
    assert state["schedule"]["requests"]["2"]["listings"][0]["price_min"] == 2
    assert state["ledger"]["rows"][3][0]["bal"][0] == 55
    assert state["gi"]["entities"]["6"]["inventory"]["2"] == 12
    assert state["business"]["tasks"][0]["started"]["outputs"]["2"] == 12
    assert state["business"]["definition"]["households"]["3"][1] == 60
    assert state["market"]["loans"]["duration_avg"] == [3, 1]
    with pytest.raises(TypeError):
        state["tax"][0] = 1
    with pytest.raises(TypeError):
        state["gov"]["price"] = 20
    with pytest.raises(TypeError):
        state["business"]["debts"]["0"]["outstanding"] = 0
    assert state["history"][0]["0"]["weighted"] == Fraction(1, 20)
    assert state["history"][0]["1"]["weighted"] == 6
    assert state["initial"]["0"] == 270 and state["basis"]["outstanding"]["0"] == Fraction(103, 20)
    events = tmp_path / "events"
    events.write_text('{"default_amount": 350, "tick": 4}\n', encoding="utf-8")
    assert next(Units(2).lines(events, kind="default"))["default_amount"] == Fraction(7, 2)
    raw = dict(bankrupt={1: dict(cash=300, outstanding=2**63, inventory={2: 10})},
               defaults=[{"default_amount": 45}])
    result = Units(2).result(raw)
    assert result["bankrupt"][1]["outstanding"] == Fraction(2**63, 100)
    assert result["bankrupt"][1]["inventory"][2] == Fraction(1, 10)
    assert result["defaults"][0]["default_amount"] == Fraction(9, 20)
