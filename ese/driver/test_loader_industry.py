"""M3 cross-checks using real Loader plans, generated records and encoded bytes."""
from fractions import Fraction

import pytest

from ese.loader import ValidationError, World, allocate_industries
from ese.loader.industry_checks import Capacity, FinalUse, Scale, Start, meets_benchmark
from ese.loader.templates import TemplateCatalog


def test_largest_remainder_and_exact_weights():
    assert allocate_industries(counts={"raw": 2, "mill": 8}) == {"raw": 2, "mill": 8}
    assert allocate_industries(total=10, weights={"C": 1, "A": 1, "B": 1, "D": 0}) == {
        "C": 4, "A": 3, "B": 3, "D": 0}
    assert allocate_industries(total=1, weights={"A": "0.1", "B": "0.1000000000000000001"}) == {
        "A": 0, "B": 1}
    assert allocate_industries(total=7, weights={"A": Fraction(1, 3), "B": Fraction(2, 3)}) == {
        "A": 2, "B": 5}
    assert allocate_industries(total=0, weights={"A": 1}) == {"A": 0}


@pytest.mark.parametrize("options", [
    dict(total=2, counts={"a": 1}, weights={"a": 1}), dict(total=2),
    dict(counts={"x": 2**32-1, "y": 1}), dict(counts={"a": True}),
    dict(weights={"a": -1}, total=0), dict(weights={"a": 0}, total=1),
    dict(weights={"a": float("inf")}, total=1), dict(weights={"a": "1e4095"}, total=10),
])
def test_invalid_allocation(options):
    with pytest.raises(ValidationError):
        allocate_industries(**options)


def test_industry_replacement_validates_candidates_and_replans_once():
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi={"iron": 3, "steel": 8, "rock": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for good in ("iron", "steel", "rock"):
        w.good(good, delivery=1)
    w.recipe({}, {"iron": 2}, workers=1, duration=2)
    w.recipe({"iron": 2}, {"steel": 1}, workers=1, duration=2)
    w.industry("mine", products=["iron"])
    w.industry("mill", products=["steel"])
    groups = {k: w.enterprises(n, wage=2, money=10, industry=k, key=k)
              for k, n in allocate_industries(total=7, weights={"mine": 2, "mill": 1}).items()}
    firms = groups["mine"]
    with pytest.raises(AttributeError, match=r"IndustryBatch\.key.*只读"):
        firms.key = "mill"
    assert firms.key == "mine"
    old = w.build()
    revision = w.revision
    for operation in (lambda: w.industry("quarry", products=["rock"]),
                      lambda: w.industry("other", products=["nothing"]),
                      lambda: firms[:].replace_industry("mill"),
                      lambda: firms[:2].replace_industry("mill"),
                      lambda: firms.replace_industry("missing"),
                      lambda: firms.set(products=["steel"])):
        with pytest.raises(ValidationError):
            operation()
        assert w.revision == revision and w.build() is old
    assert w.industry_composition()[0].share == Fraction(5, 7)
    firms.replace_industry("mill")
    assert w.revision == revision + 1
    assert old.world.enterprise(3)[0] == [2]
    assert w.build().world.enterprise(3)[0] == [3]
    assert w.industry_composition(targets={"mine": 5, "mill": 2})[1].deviation == 5


def fixture_template(**overrides):
    # Test-only economy. Two shifts cover four units of final demand. Three
    # units of early input are in stock, another three arrive for shift two.
    class Factory(World):
        templates = TemplateCatalog()

    Factory.templates.register("factory", 1, dict(
        pay_period=30, tax_ratio=(1, 10), initial_mi={"ore": 1, "steel": 2},
        bank=dict(money=0, stock={}), government=dict(money=0, stock={}),
        goods={"ore": dict(delivery=1), "steel": dict(delivery=0)},
        recipes={"mine": dict(inputs={}, outputs={"ore": 3}, workers=1, duration=1),
                 "mill": dict(inputs={"ore": 3}, outputs={"steel": 2}, workers=2, duration=2)},
        industries={"mines": dict(products=["ore"]), "mills": dict(products=["steel"])},
        batches={"homes": dict(kind="Household", count=2, people_per_household=2, money=100),
                 "supply": dict(kind="Enterprise", count=2, industry="mines", wage=2, money=500),
                 "smelter": dict(kind="Enterprise", count=1, industry="mills", stock={"ore": 3},
                                 wage=2, money=500)},
        industry_checks=dict(period=(1, 6),
                             schedule=(Start(1, 0, 2, {2: 3}), Start(1, 1, 1, {3: 3}),
                                       Start(3, 1, 1, {3: 5}), FinalUse(5, 3, 400)),
                             capacity={0: Capacity(2, 1), 1: Capacity(1, 2)},
                             targets={2: 600, 3: 400}, closing_on_hand={2: 300, 3: 0}),
    ), aliases=["钢厂"], default=True)
    return Factory.preset("钢厂", seed=42, precision=2, rate_precision=6, **overrides)


def test_enabled_checks_match_actual_world_and_preserve_bytes(tmp_path):
    exports = []
    for repeats in (0, 1, 2):
        w = fixture_template()
        revision = w.revision
        for seed in range(repeats):
            preview = w.preview(sample_size=2, seed=seed)
            assert w.revision == revision and w._cache is None and w.last_industry is None
            assert preview.industry_status == "checked"
        built = w.build()
        if repeats:
            assert w.last_industry == preview.industry
        counts = {k: sum(len(b) for b in built.batches if b.kind == k)
                  for k in ("Household", "Enterprise")}
        actual = Scale(w.seed, counts["Household"], counts["Enterprise"])
        assert meets_benchmark(w.last_industry, Scale(42, 2, 3), actual)
        assert not w.last_industry.missing
        assert w.last_industry.labor[0] == (1, 4, 4)
        assert w.last_industry.flows[0].before_first_arrival_gap == 0
        assert w.last_industry.flows[1].balance_error == 0
        assert w.preview().industry == w.last_industry and w.build() is built
        exports.append(w.export(tmp_path / f"{repeats}.bin").read_bytes())
    assert exports[0] == exports[1] == exports[2]


def test_shortfall_is_visible_and_kept():
    w = fixture_template(batches={"supply": {"count": 0}})
    assert w.preview().industry.unserved_inputs == (2,)
    assert w.build().world.n_entities == 6
    assert w.last_industry.outputs[0].gap == 600
    assert not meets_benchmark(w.last_industry, Scale(42, 2, 3), Scale(42, 2, 1))


def test_recipe_batches_split_shared_output_and_preserve_delivery_times():
    w = World(seed=42, precision=0, rate_precision=6, pay_period=5,
              tax_ratio=(0, 1), initial_mi={"power": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("power", delivery=1)
    for qty in (2, 1):
        w.recipe({}, {"power": qty}, workers=1, duration=1)
    w.enterprises(2, key="gas", products=["power"], wage=1, money=10)
    wind = w.enterprises(3, key="wind", products=["power"], wage=1, money=10)
    paths = {"recipe:0": "gas", "recipe:1": "wind"}
    w.enable_industry_checks(
        recipe_batches=paths, period=(1, 6), capacity={0: Capacity(2, 1), 1: Capacity(3, 1)},
        schedule=(Start(1, 0, 2, {2: 3}), Start(1, 1, 3, {2: 4}), FinalUse(3, 2, 7)),
        targets={2: 7}, closing_on_hand={2: 0})
    paths.clear()
    # Adding a household shifts the enterprise IDs after the checks were enabled.
    w.household(people_per_household=5, money=10)
    preview = w.preview()
    w.build()
    report = w.last_industry
    assert report == preview.industry
    assert report.sources == ((0, (range(4, 6),)), (1, (range(6, 9),)))
    assert report.inventory == ((3, 2, 4), (3, 2, -3), (4, 2, 0))
    assert report.outputs[0].gap == report.flows[0].balance_error == 0
    wind[1].set(products=[])
    w.build()
    report = w.last_industry
    assert report == w.preview().industry
    assert report.sources[1] == (1, (range(6, 7), range(8, 9)))
    assert report.over_capacity == ((1, 1),)
    assert report.outputs[0].gap == 1
    assert report.flows[0].produced == 7  # Keep the original schedule.


def test_empty_bound_batch_cannot_borrow_other_suppliers():
    reserve = dict(kind="Enterprise", count=2, industry="mines", wage=2, money=500)
    w = fixture_template(batches={"supply": {"count": 0}}, append={"batches": {"extra": reserve}},
                         industry_checks={"recipe_batches": {"mine": "supply"}})
    w.build()
    assert w.last_industry == w.preview().industry
    assert w.last_industry.sources == ((0, ()), (1, (range(5, 6),)))
    assert w.last_industry.unserved_inputs == (2,)
    assert w.last_industry.outputs[0].gap == 600


@pytest.mark.parametrize("bindings,code", [
    ({"unknown": "supply"}, "REFERENCE"), ({"mine": "unknown"}, "REFERENCE"),
    ({"mine": "homes"}, "REFERENCE"), ({"mine": 2}, "SCHEMA"), ([], "SCHEMA"),
])
def test_invalid_binding_preserves_prior_checks_and_build(bindings, code):
    w = fixture_template()
    built = w.build()
    report = w.last_industry
    with pytest.raises(ValidationError, match=code):
        w.enable_industry_checks(recipe_batches=bindings)
    assert w.build() is built and w.last_industry is report


def test_offline_binding_uses_final_placements(tmp_path):
    w = World.load(fixture_template().export(tmp_path / "base.bin"))
    w.enterprises(2, key="new", money=10, products=[2], wage=1)
    w.household(people_per_household=2, money=10)
    w.enable_industry_checks(recipe_batches={"recipe:0": "new"})
    preview = w.preview()
    assert w.build().batches[0].ids == range(8, 10)
    assert w.last_industry.sources == preview.industry.sources == (
        (0, (range(8, 10),)), (1, (range(7, 8),)))


def test_loaded_preview_combines_original_and_edited_records(tmp_path):
    w = World.load(fixture_template().export(tmp_path / "industry.bin"))
    assert w.preview().industry_status == "not_run"
    w.get_entity(3).set(money=33, people_per_household=7)
    w.get_entity(7).set(stock={2: 1})
    w.enterprise(money=5, products=[3], wage=1, stock={2: 4})
    w.household(money=44, people_per_household=1)
    w.enable_industry_checks()
    p = w.preview()
    assert p.scale["population"].value == 10
    assert p.scale["enterprises"].value == 4
    assert p.stock[2].value == 5
    assert p.money["Enterprise"].value == 1505
    assert p.money["Household"].value == 177
    assert p.industry.flows is None and "period" in p.industry.missing
    assert w.build().world.n_entities == 10
    assert w.last_industry.sources == ((0, (range(5, 7),)), (1, (range(7, 9),)))
