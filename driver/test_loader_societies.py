"""M6 release checks and single-change scenarios from loader-templates §§4–6."""
from dataclasses import replace

import pytest

from ese.loader import ValidationError, World, uniform
from ese.loader.industry_checks import Scale, Start, meets_benchmark
from ese.loader.templates import TemplateInfo


ALIASES = {
    "agrarian": ("农业社会", "Agrarian Society"),
    "industrial": ("工业社会", "Industrial Society"),
    "modern-industrial": ("现代工业社会", "Modern Industrial Society"),
}


def preset(name, **overrides):
    return World.preset(name, **(dict(seed=42, precision=2, rate_precision=6) | overrides))


@pytest.mark.parametrize("key", ALIASES)
@pytest.mark.parametrize("randomize", [False, True])
def test_release_version_alias_chunk_and_preview_isolation(key, randomize, tmp_path):
    results = []
    overrides = {"households": {"money": uniform(45, 75)}} if randomize else {}
    for calls, name in enumerate((key, *ALIASES[key])):
        w = preset(name, version=1 if calls else None, batches=overrides,
                   batch_size=(10_000, 1, 7)[calls])
        revision = w.revision
        assert w.validate().template == TemplateInfo(key, 1, None, None, 1, 42)
        for seed in range(calls):
            preview = w.preview(sample_size=3, seed=seed)
            assert preview.revision == w.revision == revision
            assert w._cache is None and w.last_industry is None
            assert preview.money["Household"].status == ("estimated" if randomize else "exact")
            assert preview.industry_status == "checked"
        built = w.build()
        if calls:
            assert preview.industry == w.last_industry
        path = w.export(tmp_path / f"{calls}.bin")
        assert path.stat().st_size == built.stats.encoded_bytes <= built.estimate.disk
        loaded = World.load(path)
        assert loaded.build().fingerprint == built.fingerprint
        assert loaded.last_industry is None
        assert w.build() is built
        results.append((built.batches, built.fingerprint, w.last_industry, path.read_bytes()))
    assert results[0] == results[1] == results[2]


@pytest.mark.parametrize("key", ALIASES)
def test_no_preview_still_checks_resources_and_versions(key, monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    with pytest.raises(ValidationError, match="VERSION"):
        preset(key, version=2)
    w = preset(key, warning_bytes=1)
    with pytest.warns(ResourceWarning), pytest.raises(ValidationError, match="RESOURCE"):
        w.build()
    assert w._cache is None and w.last_industry is None


def contrast(key, path, product, **change):
    base = preset(key)
    w = preset(key, **change)
    plan = w._plan()
    recipe = next(r.recipe_id for r in plan.recipes if r.key == path)
    good = next(g.good_id for g in plan.goods if g.key == product)
    before, after = base._checks["schedule"], w._checks["schedule"]
    edits = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    first, = (a for a in before if isinstance(a, Start) and a.tick == 1 and a.recipe_id == recipe)
    expected = replace(first, multiples=9) if path == "A03" else replace(first, arrivals={good: 7})
    assert edits == [(first, expected)]
    preview = w.preview()
    initial = w.build()
    assert initial.fingerprint == base.build().fingerprint
    report = w.last_industry
    assert preview.industry == report
    homes, *firms = initial.batches
    scale = Scale(42, len(homes), sum(map(len, firms)))
    assert not meets_benchmark(report, scale, scale)
    deficits = {(t, g) for t, g, q in report.inventory if q < 0}
    assert min(deficits) == (6, good)
    if path != "A03":
        assert deficits == {(6, good)}
        # The delayed delivery adds one observation while the same tasks are active.
        assert tuple(row for row in report.labor if row[0] != 7) == base.last_industry.labor
        assert (7, scale.households * 3, scale.households * 3) in report.labor
        assert (7, good, 0) in report.inventory
        assert all(f.balance_error == f.material_gap == 0 for f in report.flows)
    return w, report, good


def test_one_idle_paddy_farm_preserves_tools_and_cotton():
    w, report, paddy = contrast("agrarian", "A03", "稻谷", first_paddy_starts=9)
    goods = {g.key: g.good_id for g in w._plan().goods}
    assert [(t, q) for t, g, q in report.inventory if t <= 6 and g == paddy] == [
        (1, 0), (5, 36000), (6, -4000)]
    # Returning to ten farms replaces current use without making up the missed harvest.
    assert [(t, g, q) for t, g, q in report.inventory if q < 0] == [
        (tick, paddy, -4000) for tick in (6, 11, 16, 21, 26)]
    assert (1, goods["农具"], 400) in report.inventory
    assert (6, goods["棉花"], 0) in report.inventory
    assert next(f for f in report.flows if f.good_id == goods["棉布"]).final_use == 60000
    assert next(o for o in report.outputs if o.good_id == paddy).gap == 4000
    assert [peak for _, peak, _ in report.labor if peak] == [284] + [300] * 5


def test_delayed_steel_affects_twenty_firms_and_780_workers():
    w, report, steel = contrast("industrial", "I03", "钢材", first_steel_arrival=7)
    assert [q for t, g, q in report.inventory if (t, g) == (6, steel)] == [-30000, -75000]
    assert next(f for f in report.flows if f.good_id == steel).before_first_arrival_gap == 75000
    recipes = w._plan().recipes
    blocked = [w._checks["schedule"][i] for i, ready in report.startable if not ready]
    assert [(recipes[e.recipe_id].key, e.multiples) for e in blocked] == [("I04", 10), ("I09", 10)]
    assert sum(recipes[e.recipe_id].workers * e.multiples for e in blocked) == 780
    assert (6, 3000, 3000) in report.labor


def test_wind_delay_keeps_gas_on_time_without_assigning_the_shortage():
    _, report, power = contrast("modern-industrial", "D03", "电能包", first_wind_arrival=7)
    assert [q for t, g, q in report.inventory if (t, g) == (5, power)] == [5_000_000]
    assert min(q for t, g, q in report.inventory if (t, g) == (6, power)) == -2_500_000
    assert [q for t, g, q in report.inventory if (t, g) == (10, power)] == [5_000_000, 7_500_000]
    assert next(f for f in report.flows if f.good_id == power).before_first_arrival_gap == 0


def test_changed_scale_precision_and_wind_capacity_use_actual_records():
    w = preset("modern-industrial", precision=3, households=9999, batches={"D03": {"count": 24}})
    preview = w.preview()
    w.build()
    report = w.last_industry
    assert preview.industry == report
    assert report.labor_gap == 3
    assert report.over_capacity == ((2, 6),)
    assert report.outputs[1].gap == 6 * 1000 * 1000
    assert report.flows[-1].final_use == 6 * 9999 * 1000
    assert report.flows[-1].balance_error == 6000
    assert not preset("modern-industrial").preview().industry.over_capacity


@pytest.mark.parametrize("key,options", [
    ("agrarian", {"first_paddy_starts": 11}),
    ("industrial", {"first_steel_arrival": 4}),
    ("modern-industrial", {"first_wind_arrival": True}),
])
def test_invalid_first_cycle_override(key, options):
    with pytest.raises(ValidationError) as exc:
        preset(key, **options)
    assert exc.value.report.errors[0].field_path in options
