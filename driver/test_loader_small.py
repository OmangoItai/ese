"""Independent M3 acceptance values from loader-templates §§1–3, in storage units."""
from dataclasses import replace

import pytest

from ese.loader import ValidationError, World, uniform
from ese.loader.industry_checks import Capacity, FinalUse, Flow, Output, Scale, Start, meets_benchmark
from ese.loader.templates import TemplateInfo


BASE = dict(seed=42, precision=2, rate_precision=6)
SCALE = Scale(42, 2, 2)
STARTS = (1, 6, 11, 16, 21, 26)


def small(key="small", **options):
    return World.preset(key, **(BASE | options))


def test_initial_records_and_cycle_accounts(tmp_path):
    w = small(version=1)
    assert w.validate().template == TemplateInfo("small", 1, None, None, 1, 42)
    plan = w._plan()
    assert [g.key for g in plan.goods] == ["wheat", "bread"]
    assert [r.key for r in plan.recipes] == ["grow", "bake"]
    assert [row.count for row in w.industry_composition()] == [1, 1]
    built = w.build()
    assert [(b.key, list(b.ids)) for b in built.batches] == [
        ("households", [3, 4]), ("S01", [5]), ("S02", [6])]
    initial = built.world
    assert initial.parameters == (2, 6, 5, (0, 1))
    assert initial.initial_mi == {2: 250, 3: 1000}
    assert [initial.kind(i) for i in range(initial.n_entities)] == [
        "Sink", "Bank", "Government", "Household", "Household", "Enterprise", "Enterprise"]
    assert initial.household(3) == initial.household(4) == (3, 6000)
    assert initial.enterprise(5) == ([2], 200)
    assert initial.enterprise(6) == ([3], 200)
    assets = [dict(initial.holdings(i)) for i in range(initial.n_entities)]
    assert assets == [{}, {0: 6000}, {}, {0: 6000}, {0: 6000}, {0: 3000}, {0: 6000, 2: 1200}]
    assert sum(row.get(0, 0) for row in assets) == 27000

    # Inspect the serialized records, including the quantities and delays used by the kernel.
    loaded = World.load(w.export(tmp_path / "small.bin"))
    assert loaded.build().fingerprint == built.fingerprint
    assert [(g, delay) for g, _, delay in loaded._edit.goods] == [(2, 1), (3, 1)]
    recipes = loaded._edit.recipes
    assert recipes == {0: ({}, {2: 1200}, 3, 3), 1: ({2: 1200}, {3: 600}, 3, 3)}

    def value(basket):
        return sum(q * initial.initial_mi[g] for g, q in basket.items()) // 100

    daily = gross = materials = 0
    period = initial.parameters[2]
    for firm, recipe in ((5, 0), (6, 1)):
        inputs, outputs, workers, _ = recipes[recipe]
        payroll = initial.enterprise(firm)[1] * workers
        assert value(inputs) + period * payroll == assets[firm][0] == value(outputs)
        daily += payroll
        gross += value(outputs)
        materials += value(inputs)
    assert (gross, materials, daily * period, daily * (period - 1)) == (9000, 3000, 6000, 4800)
    assert value({3: 300}) == 3000


def test_six_cycles_balance_sources_capacity_inventory_and_labor():
    w = small()
    built = w.build()
    report = w.last_industry
    counts = [sum(len(b) for b in built.batches if b.kind == kind)
              for kind in ("Household", "Enterprise")]
    assert meets_benchmark(report, SCALE, Scale(w.seed, *counts))
    assert report.sources == ((0, (range(5, 6),)), (1, (range(6, 7),)))
    assert report.flows == (
        Flow(2, 7200, 7200, 0, 0, 1200, 0, 0, 0),
        Flow(3, 3600, 0, 3600, 0, 0, 0, 0, 0),
    )
    assert report.outputs == (Output(2, 7200, 7200, 0), Output(3, 3600, 3600, 0))
    assert w._checks["period"] == (1, 31)
    assert w._checks["capacity"] == {0: Capacity(1, 6), 1: Capacity(1, 6)}
    assert report.startable == tuple((3 * i + j, 1) for i in range(6) for j in (0, 1))
    assert report.labor == tuple(row for tick in STARTS for row in (
        (tick, 6, 6), (tick + 3, 0, 0), (tick + 4, 0, 0)))
    assert report.inventory == tuple(row for tick in STARTS for row in (
        (tick, 2, 0), (tick + 4, 2, 1200), (tick + 4, 3, 600), (tick + 4, 3, 0)))


def test_delayed_wheat_blocks_second_start_without_changing_period_totals():
    base = small()
    schedule = base._checks["schedule"]
    assert tuple(schedule) == tuple(event for t in STARTS for event in (
        Start(t, 0, 1, {2: t + 4}), Start(t, 1, 1, {3: t + 4}), FinalUse(t + 4, 3, 600)))
    delayed = (replace(schedule[0], arrivals={2: 7}), *schedule[1:])
    w = small(industry_checks={"schedule": delayed})
    assert w.build().fingerprint == base.build().fingerprint
    report = w.last_industry
    assert [(t, g, q) for t, g, q in report.inventory if q < 0] == [(6, 2, -1200)]
    assert (7, 2, 0) in report.inventory
    assert [(i, n) for i, n in report.startable if not n] == [(4, 0)]
    assert report.flows[0] == replace(base.last_industry.flows[0], before_first_arrival_gap=1200)
    assert report.flows[1] == base.last_industry.flows[1]
    scenario = small(first_wheat_arrival=7)
    assert scenario.build().fingerprint == base.build().fingerprint
    assert scenario.last_industry == report
    assert not meets_benchmark(report, SCALE, SCALE)


@pytest.mark.parametrize("randomize", [False, True])
def test_preview_paths_and_aliases_preserve_formal_results(tmp_path, randomize):
    outputs = []
    overrides = {"households": {"money": uniform(45, 75)}} if randomize else {}
    for calls, key in enumerate(("small", "小型社会", "Small Society")):
        w = small(key, batches=overrides)
        revision = w.revision
        for seed in range(calls):
            p = w.preview(seed=seed, sample_size=1)
            assert p.revision == w.revision == revision and w._cache is None
            assert p.industry_status == "checked" and w.last_industry is None
            assert p.scale["population"].value == 6
            assert p.stock[2].value == 12 and p.stock[3].value == 0
            if randomize:
                assert p.money["Household"].status == "estimated"
            else:
                assert p.money["Household"].value == 120
        result = w.build()
        if calls:
            assert w.last_industry == p.industry
        path = w.export(tmp_path / f"{calls}.bin")
        outputs.append((result.batches, result.fingerprint, w.last_industry, path.read_bytes()))
    assert outputs[0] == outputs[1] == outputs[2]


def test_overrides_use_actual_records_and_callers_precision():
    w = small(precision=3)
    assert w.build().world.initial_mi == {2: 2500, 3: 10000}
    assert w.last_industry.outputs == (Output(2, 72000, 72000, 0), Output(3, 36000, 36000, 0))
    assert w.last_industry.flows[1].final_use == 36000
    w = small(households=1)
    assert w.build().world.n_entities == 6
    assert w.last_industry.labor_gap == 3
    bread = w.last_industry.flows[1]
    assert (bread.final_use, bread.on_hand, bread.balance_error) == (1800, 1800, 1800)
    w = small(batches={"S01": {"count": 0}})
    assert w.build().world.n_entities == 6
    assert w.last_industry.unserved_inputs == (2,)
    assert w.last_industry.outputs[0].gap == 7200
    w = small(batches={"S02": {"stock": {"wheat": 11}}})
    assert dict(w.build().world.holdings(6))[2] == 1100
    assert w.last_industry.flows[0].before_first_arrival_gap == 100


def test_skipping_preview_still_checks_resources(monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    w = small(warning_bytes=1)
    with pytest.warns(ResourceWarning), pytest.raises(ValidationError, match="RESOURCE"):
        w.build()
    assert w._cache is None and w.last_industry is None
