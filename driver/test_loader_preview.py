"""M3 preview checks on the manual plan and at the sampler boundary."""
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from ese.loader import World
from ese.loader.preview import Sample, preview


def make_world(**options):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30, tax_ratio=(1, 10),
              initial_mi={"铁": "0.125", "煤": "0.135", "水": 1}, **options)
    w.bank(money="0.005", stock={"铁": "1.115"})
    w.government(money=50, stock={"煤": "2.225"})
    iron, coal, water = (w.good(name, delivery=0) for name in ("铁", "煤", "水"))
    w.recipe({}, {iron: 1}, workers=0, duration=1)
    w.recipe({}, {coal: 1}, workers=0, duration=1)
    firms = w.enterprises(4, products=[iron], wage=1, money=10,
                          stock={water: 1}, stock_per_product="1.005")
    firms[1:3].set(products=[coal])
    firms[2:].set(stock_per_product=2)
    firms[-1].set(products=[iron, coal], stock={})
    firms[0].set(wage=3, money=20)
    homes = w.households(3, people_per_household=2, money="1.005")
    homes[1:].set(money="1.025")
    homes[-1].set(people_per_household=0)
    return w


def test_exact_preview_matches_native_ledger_after_rounding():
    w = make_world()
    report = preview(w._plan(), estimate=w.estimate())
    assert w._cache is None
    assert report.seed == 0 and report.sample_size == 10_000
    assert report.industry_status == "not_run" and report.industry is None
    assert report.scale["households"].value == 3
    assert report.scale["enterprises"].value == 4
    assert report.scale["population"].value == 4
    assert report.scale["population"].unit == "人"
    assert report.money["Household"].value == Fraction("3.04")
    assert report.money["Household"].histogram == ((1, 1), (Fraction("1.02"), 2))
    assert report.money["Enterprise"].value == 50
    assert report.money["Bank"].value == 0
    assert report.money["Government"].value == 50
    assert report.wages.value == Fraction("1.5")
    assert report.wages.histogram == ((1, 3), (3, 1))
    assert report.initial_mi[2].value == Fraction("0.12")
    assert report.initial_mi[3].value == Fraction("0.14")
    assert report.stock[2].value == Fraction("4.12")
    assert report.stock[3].value == Fraction("7.22")
    assert report.stock[4].value == 3
    assert report.estimate == w.estimate()
    with pytest.raises(TypeError):
        report.money["Bank"] = None
    native = w.build().world
    for good, metric in report.stock.items():
        assert metric.status == "exact"
        observed = Counter(Fraction(dict(native.holdings(i)).get(good, 0), 100)
                           for i in range(1, native.n_entities))
        assert metric.histogram == tuple(sorted(observed.items()))


def test_preview_preserves_revision_ids_and_encoded_world(tmp_path):
    results = []
    for calls in (0, 1, 2):
        w = make_world()
        plan = w._plan()
        reports = [preview(plan, estimate=w.estimate(), seed=17) for _ in range(calls)]
        assert not reports or reports[0] == reports[-1]
        assert w._cache is None and w._plan() is plan
        assert w.revision == plan.revision and plan.seed == 42
        built = w.build()
        path = tmp_path / f"world-{calls}.bin"
        w.export(path)
        results.append((built.batches, built.fingerprint, path.read_bytes()))
        preview(plan, estimate=w.estimate(), seed=99)
        assert w.build() is built
    assert results[0] == results[1] == results[2]


def test_offline_histograms_and_rebuilt_rows_share_one_population():
    w = make_world()
    old = SimpleNamespace(
        households=3, enterprises=3, populations={3: 1, 1: 1},
        household_cash={102: 2}, enterprise_cash={1000: 1, 225: 1},
        wages={100: 2}, stock={2: {100: 2}, 4: {75: 1}},
    )
    report = preview(w._plan(), estimate=w.estimate(), baseline=old)
    assert report.scale["households"].value == 6
    assert report.scale["enterprises"].value == 7
    assert report.scale["population"].value == 8
    assert report.scale["population"].histogram == ((0, 2), (1, 1), (2, 2), (3, 1))
    assert report.money["Household"].value == Fraction("5.08")
    assert report.money["Household"].histogram == ((0, 1), (1, 1), (Fraction("1.02"), 4))
    assert report.money["Enterprise"].value == Fraction("62.25")
    assert report.money["Government"].value == 50
    assert report.wages.value == Fraction(8, 7)
    assert report.wages.histogram == ((0, 1), (1, 5), (3, 1))
    assert report.stock[2].value == Fraction("6.12")
    assert report.stock[2].histogram == ((0, 10), (1, 3), (Fraction("1.12"), 1), (2, 1))
    assert report.stock[3].value == Fraction("7.22")
    assert report.stock[4].value == Fraction("3.75")
    assert all(sum(n for _, n in field.histogram) == 15 for field in report.stock.values())
    assert old.stock == {2: {100: 2}, 4: {75: 1}}
    assert w._cache is None


def test_offline_without_new_households_or_enterprises():
    w = World(seed=42, precision=3, rate_precision=6, pay_period=1, tax_ratio=(0, 1),
              initial_mi={"a": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("a", delivery=1)
    old = SimpleNamespace(
        households=1_000_000, enterprises=2, populations={3: 1_000_000},
        household_cash={}, enterprise_cash={}, wages={}, stock={2: {1: 1}},
    )
    report = preview(w._plan(), estimate=w.estimate(), baseline=old)
    assert report.scale["population"].value == 3_000_000
    assert report.money["Household"].histogram == ((0, 1_000_000),)
    assert report.wages.status == "exact" and report.wages.value == 0
    assert report.stock[2].histogram == ((0, 1_000_003), (Fraction("0.001"), 1))
    old.stock = {7: {1: 1}}
    with pytest.raises(ValueError, match="REFERENCE"):
        preview(w._plan(), estimate=w.estimate(), baseline=old)


@pytest.mark.parametrize("run_preview", [False, True])
def test_resources_still_checked_at_build(run_preview, monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    w = make_world(warning_bytes=1)
    if run_preview:
        assert preview(w._plan(), estimate=w.estimate()).estimate.peak > 1
    with pytest.warns(ResourceWarning), pytest.raises(ValueError, match="RESOURCE"):
        w.build()
    assert w._cache is None


def test_scale_does_not_require_per_entity_work():
    w = World(seed=1, precision=0, rate_precision=0, pay_period=1,
              tax_ratio=(0, 1), initial_mi={})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    homes = w.households(4_000_000_000, people_per_household=3, money=500)
    homes[1:3].set(people_per_household=0)
    homes[-1].set(money=0)
    report = preview(w._plan(), estimate=w.estimate())
    assert report.scale["population"].value == 11_999_999_994
    assert report.money["Household"].histogram == ((0, 1), (500, 3_999_999_999))
    assert report.money["Enterprise"].value == 0
    assert report.wages.status == "missing" and report.wages.value is None
    assert w._cache is None


def test_preview_sampler_gets_a_private_seed_and_unavailable_values_stay_blank():
    w = make_world()
    original = w._plan()
    homes, firms = original.batches
    # Opaque future numeric rules. This is a sampler contract test, not an
    # implementation of M1 distributions or a substitute for their golden vectors.
    money = replace(homes.fields.money, base=object())
    people = replace(homes.fields.people_per_household, base=object())
    changed = replace(homes, fields=replace(homes.fields, money=money,
                                           people_per_household=people))
    plan = replace(original, batches=(changed, firms))
    calls = []

    def summarize(snapshot, limit):
        assert snapshot is not plan
        calls.append((snapshot.seed, limit))
        return {"money:Household": Sample(Fraction("3.5"), 2, (3, 4))}

    report = preview(plan, estimate=w.estimate(), seed=13, sample_size=2, sampler=summarize)
    assert calls == [(13, 2)]
    assert plan.seed == original.seed == 42 and w._plan() is original
    total = report.money["Household"]
    assert (total.status, total.value, total.interval) == ("estimated", Fraction("3.5"), (3, 4))
    assert total.seed == 13 and total.sample_size == 2 and total.histogram is None
    assert report.scale["population"].status == "missing"
    assert report.scale["population"].value is None
    assert report.money["Enterprise"].status == "exact"
    with pytest.raises(ValueError, match="sample_size"):
        preview(plan, estimate=w.estimate(), sample_size=1, sampler=summarize)


@pytest.mark.parametrize("invalid", [
    {"sample_size": 0}, {"sample_size": True}, {"sample_size": 1.5},
    {"seed": -1}, {"seed": 2 ** 64}, {"seed": False},
])
def test_preview_options_are_checked_even_without_sampling(invalid):
    w = make_world()
    with pytest.raises(ValueError):
        preview(w._plan(), estimate=w.estimate(), **invalid)
    assert w._cache is None
