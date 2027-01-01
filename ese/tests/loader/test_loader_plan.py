"""Loader declarations must never allocate an object per entity."""
from dataclasses import FrozenInstanceError

import pytest

from ese.loader.errors import ValidationError
from ese.loader.plan import Decimal, Draft, ZERO


def world(prices=None, **options):
    settings = dict(seed=42, precision=2, rate_precision=6, pay_period=30,
                    tax_ratio=(0, 1), initial_mi=prices or {})
    w = Draft(**(settings | options))
    w.government(money=0, stock={})
    w.bank(money=0, stock={})
    return w


def test_symbol_resolution_and_stable_id_order():
    w = world({"汽车": 100, "good:0": 5, "铁": 10})
    oil = w.good("石油", delivery=1, labels=["原料", "原料"])
    iron = w.good("铁", delivery=2, labels=["金属", "原料"])
    car = w.good("汽车", delivery=5)
    w.recipe({iron: 1, oil: 1}, {"汽车": 1}, workers=1, duration=10)
    w.enterprise("汽车厂", products=[car], wage=100, money=50000,
                 stock={"铁": 20, "石油": 20}, labels=["金属"])
    w.households(100, people_per_household=3, money=500)
    p = w._plan()
    assert w._plan() is p
    assert [i.kind for i in p.institutions] == ["Bank", "Government"]
    assert [i.entity_id for i in p.institutions] == [1, 2]
    assert [g.good_id for g in p.initial_mi] == [2, 3, 4]
    assert [i.good_id for i in p.recipes[0].inputs] == [2, 3]
    assert [g.label_ids for g in p.goods] == [(0,), (0, 1), ()]
    assert [b.first_entity_id for b in p.batches] == [3, 103]
    firm = p.batches[1].fields
    assert firm.labels.base == (0,)
    assert firm.products.base == (4,)
    assert [(s.good_id, s.good_key) for s in firm.stock] == [(2, "good:0"), (3, "good:1")]
    with pytest.raises(FrozenInstanceError, match=r"\.base.*只读"):
        firm.products.base = ()
    car.rename("车")
    assert w._plan().initial_mi == p.initial_mi
    assert w._plan().batches == p.batches


def test_interval_resolution_does_not_scale_with_entity_count():
    w = world()
    b = w.households(4_000_000_000, people_per_household=0, money=1)
    b[10:1_000_000_000].set(money=2)
    b[5:20][1:9].set(money=3)
    b[-1].set(people_per_household=4)
    b[100:200].set(money=4)
    fields = w._plan().batches[0].fields
    assert b[-1].index == len(b) - 1
    assert [(s.start, s.stop, s.rule.digits) for s in fields.money.segments] == [
        (6, 14, "3"), (14, 100, "2"), (100, 200, "4"), (200, 1_000_000_000, "2")]
    assert fields.people_per_household.segments[0].start == len(b) - 1
    w.households(300_000_000, people_per_household=1, money=1)
    with pytest.raises(ValidationError, match="CAPACITY"):
        w._plan()


def test_override_replaces_entire_stock_and_failed_change_is_atomic():
    w = world({"a": 1, "b": 2})
    a = w.good("a", delivery=0)
    b = w.good("b", delivery=0)
    w.recipe({}, {b: 1}, workers=0, duration=0)
    firms = w.enterprises(200, products=[b], wage=1, money=0, stock={a: 5})
    firms[5:10].set(stock={b: 1})
    plan = w._plan()
    stock = plan.batches[0].fields.stock
    assert stock[0].rule.segments[0].rule == ZERO
    assert stock[1].rule.base == ZERO
    assert stock[1].rule.segments[0].rule.digits == "1"
    for invalid in (dict(wage=-1), dict(unknown=3), dict(stock_per_product=0),
                    dict(stock={a: 1, "a": 1}), dict(products=[a]), dict(stock={"x": 1})):
        with pytest.raises(ValidationError):
            firms.set(money=2, labels=["extra"], **invalid)
        assert w.revision == plan.revision and w._plan() is plan
    firms[5:10].set(stock={}, stock_per_product=10, labels=["first"])
    fields = w._plan().batches[0].fields
    assert fields.labels.segments[0].rule == (0,)
    assert fields.stock_per_product.segments[0].rule.digits == "10"


def test_multiple_diagnostics_without_publication():
    w = Draft(seed=0, precision=0, rate_precision=0, pay_period=1,
              tax_ratio=(1, 1), initial_mi={"x": 3, "good:0": 4, 0: 5})
    w.good("x", delivery=1)
    w.good("y", delivery=1)
    w.enterprise(products=["y"], money=0, wage=0)
    with pytest.raises(ValidationError) as caught:
        w._plan()
    errors = caught.value.report.errors
    assert [d.field_path for d in errors] == [
        "Bank", "Government", "initial_mi", "initial_mi", "initial_mi", "products"]
    assert all(d.source.origin.endswith("test_loader_plan.py") for d in errors)
    assert w._validated is None


def test_snapshot_input_and_foreign_references():
    prices = {"a": 1}
    w = world(prices)
    prices["a"] = 10
    w.good("a", delivery=0)
    foreign = world({"a": 1}).good("a", delivery=0)
    with pytest.raises(ValidationError, match="REFERENCE"):
        w.enterprise(products=[foreign], money=0, wage=0)
    with pytest.raises(ValidationError, match="Bank"):
        w.bank(money=1, stock={})
    assert w._plan().initial_mi[0].rule.digits == "1"


@pytest.mark.parametrize("invalid", [
    -1, True, "NaN", float("inf"), "1e4096", "9" * 4097, "1e-4096", "92233720368547758.075",
])
def test_invalid_static_values(invalid):
    w = world()
    with pytest.raises(ValidationError, match="NUMERIC"):
        w.household(people_per_household=1, money=invalid)


def test_decimal_input_representation():
    w = world()
    w.household(people_per_household="1.0", money="-0.000")
    w.household(people_per_household=0, money=1.25)
    w.household(people_per_household=0, money="1e-4095")
    w.household(people_per_household=0, money="92233720368547758.074")
    assert [b.fields.money.base for b in w._plan().batches] == [
        ZERO, Decimal(False, "125", -2), Decimal(False, "1", -4095),
        Decimal(False, "92233720368547758074", -3)]

