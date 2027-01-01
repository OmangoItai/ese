"""Public manual loader, native plan boundary and independent resource checks."""
import os
from dataclasses import FrozenInstanceError, replace

import ese_kernel as k
import pytest

from ese.loader import (World, ValidationError, ExecutionPolicy, LoadLimits,
                        industry_inputs, solve_industry)
from driver.tick_runner import TickRunner, build_world


def manual(*, threshold=10**9, chunks=10_000):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi={"油": "1.25", "钢": 2},
              batch_size=chunks, warning_bytes=threshold)
    w.bank(money=20, stock={})
    w.government(money=0, stock={})
    oil = w.good("油", delivery=1, labels=["原料"])
    steel = w.good("钢", delivery=0)
    w.recipe({oil: 1}, {steel: 2}, workers=1, duration=10)
    w.enterprise("厂", products=[steel], money=0, wage="0.015",
                 stock={oil: 2, steel: 0}, labels=["企业"])
    group = w.households(2, people_per_household=1, money=500)
    group[1].set(people_per_household=3, money=800)
    return w, group


def engine(initial, **kwargs):
    return TickRunner(initial, {"market": lambda *args: ([], [], [])}, mode="market", runtime="hot", **kwargs)


def assert_readonly(obj, *fields):
    for field in fields:
        for operation, args in ((setattr, (None,)), (delattr, ())):
            with pytest.raises(FrozenInstanceError) as error:
                operation(obj, field, *args)
            assert f"{type(obj).__name__}.{field}" in str(error.value)
            assert "只读" in str(error.value)


def test_readonly_loader_properties_identify_object_and_field(tmp_path):
    w, group = manual()
    result = w.build()
    assert_readonly(result, "actual", "fingerprint")
    assert_readonly(result.estimate, "items", "peak")
    assert_readonly(result.batches[0], "ids")
    assert_readonly(result.report, "warnings", "errors", "ok")
    assert_readonly(group, "key")
    assert_readonly(group[0], "world_uid")
    assert w.build() is result and result.report.ok
    assert result.batches[0].key == group.key and group[0].world_uid == id(w)

    loaded = World.load(w.export(tmp_path / "labels.bin"))
    label = loaded.get_good_label(0)
    assert_readonly(label, "name")
    label.rename("金属")
    assert label.name == "金属"


def test_readonly_loader_analysis_and_inherited_report_properties():
    w = World.preset("small", version=1, seed=42, precision=2, rate_precision=6)
    report = w.validate()
    w.build()
    opening = {2: 1200, 3: 0}
    data = industry_inputs(w, period=(1, 31), opening=opening, closing_on_hand=opening)
    solution = solve_industry(data, final_demand={2: 0, 3: 3600})
    assert_readonly(report, "warnings", "errors", "ok")
    assert_readonly(w.preview(), "industry_status")
    assert_readonly(w.analyze(), "industry_status")
    assert_readonly(w.last_industry, "actual")
    assert_readonly(data, "actual")
    assert_readonly(solution, "actual")
    assert solution.actual.output == {2: 72, 3: 36} and report.ok


def test_readonly_revision_preserves_declaration_edits():
    w, group = manual()
    revision = w.revision
    assert_readonly(w, "revision")
    assert w.revision == revision
    group.set(money=7)
    assert w.revision > revision and w.build().world.household(3) == (1, 700)


def test_manual_direct_file_snapshot_equivalence(tmp_path):
    w, group = manual()
    assert w.validate().ok and w._cache is None
    result = w.build()
    assert w.build() is result
    initial = result.world
    assert [initial.kind(i) for i in range(6)] == [
        "Sink", "Bank", "Government", "Household", "Household", "Enterprise"]
    assert initial.initial_mi == {2: 125, 3: 200}
    assert initial.household(3) == (1, 50000) and initial.household(4) == (3, 80000)
    assert initial.enterprise(5) == ([3], 2) and initial.holdings(5) == [(2, 200)]
    assert result.stats.nonzero_holdings == 4 and result.stats.generated_entities == 5
    assert result.batches[0].ids == range(3, 5) and result.batches[1][0] == 5
    assert result.batches[0].key == group.key
    direct = build_world(dict(
        n_entities=6, goods=[(2, [0], 1), (3, [], 0)], holdings=[(1, 0, 2000), (5, 2, 200)],
        bank_id=1, government_id=2, labels={5: [0]}, household_count=2,
        households={3: (1, 50000), 4: (3, 80000)}, enterprises={5: ([3], 2)},
        recipes={0: ({2: 100}, {3: 200}, 1, 10)}, precision=2, rate_precision=6,
        pay_period=30, tax_ratio=(0, 1), initial_mi={2: 125, 3: 200},
        entity_kinds=["Sink", "Bank", "Government", "Household", "Household", "Enterprise"]))
    assert direct.write(str(tmp_path / "direct.bin")) == result.fingerprint
    path = w.export(tmp_path / "世界.bin")
    assert w.last_export.written_bytes == result.stats.encoded_bytes == path.stat().st_size
    assert path.read_bytes() == (tmp_path / "direct.bin").read_bytes()
    assert w.last_export.durable or w.last_report.warnings[0].code == "IO"
    loaded = World.load(path)
    assert loaded.seed is None and loaded.build().fingerprint == result.fingerprint
    assert loaded.build().world.initial_mi == initial.initial_mi
    assert loaded.export(tmp_path / "copy.bin").read_bytes() == path.read_bytes()
    assert loaded.build().world.kind(4) == "Household"
    runner = engine(initial)
    assert runner.engine.snapshot() == engine(loaded.build().world).engine.snapshot()
    runner.step()
    saved = runner.save(1, tmp_path / "tick.json")
    resumed = TickRunner.load(saved, {"market": lambda *args: ([], [], [])})
    assert sum(resumed.ledger_of(i)[0]["hold"] for i in (3, 4)) == 130000
    with pytest.raises(ValidationError):
        World.load(saved)
    with pytest.raises(AttributeError):
        initial.n_entities = 7
    initial.initial_mi.clear()
    assert initial.initial_mi == {2: 125, 3: 200}
    with pytest.raises(ValidationError):
        group.set(money=10, people_per_household=-1)
    assert w.build() is result
    group.set(money=7)
    assert w.build().world.household(3) == (1, 700)
    assert initial.household(3) == (1, 50000) and runner.ledger_of(3)[0]["hold"] == 50000


def test_empty_and_manual_hundred_households():
    w = World(seed=0, precision=0, rate_precision=6, pay_period=1, tax_ratio=(0, 1), initial_mi={})
    w.government(money=0, stock={})
    w.bank(money=0, stock={})
    assert w.build().world.n_entities == 3
    w.households(100, people_per_household=3, money=500)
    result = w.build()
    assert sum(result.world.household(i)[0] for i in result.batches[0].ids) == 300
    assert sum(dict(result.world.holdings(i))[0] for i in result.batches[0].ids) == 50000
    assert result.stats.nonzero_holdings == 100


def test_overwrite_and_source_aliases(tmp_path):
    w, _ = manual()
    path = w.export(tmp_path / "source.bin")
    old = path.read_bytes()
    destination = tmp_path / "existing.bin"
    destination.write_bytes(b"keep")
    with pytest.raises(ValidationError, match="IO"):
        w.export(destination)
    assert destination.read_bytes() == b"keep"
    w.export(destination, overwrite=True)
    assert destination.read_bytes() == old
    loaded = World.load(path)
    alias = tmp_path / "alias.bin"
    alias.hardlink_to(path)
    aliases = [alias, path, path.parent / "." / path.name]
    if os.name == "nt":
        aliases.append(path.with_name("SOURCE.bin"))
    link = tmp_path / "symlink.bin"
    try:
        link.symlink_to(path)
    except OSError:
        pass  # Windows without the OS privilege is covered by the Linux run.
    else:
        aliases.append(link)
    for target in aliases:
        with pytest.raises(ValidationError, match="IO"):
            loaded.export(target, overwrite=True)
        assert target.samefile(path)
    assert path.read_bytes() == old and not list(tmp_path.glob(".ese-*"))
    original = path.rename(tmp_path / "moved.bin")
    for target in [path, original]:
        with pytest.raises(ValidationError, match="IO"):
            loaded.export(target, overwrite=True)
    assert not path.exists() and original.read_bytes() == old


def test_native_schema_and_preflight_limits(tmp_path):
    with pytest.raises(ValidationError) as missing:
        World.load(tmp_path / "absent.bin")
    assert missing.value.report.errors[0].code == "IO"
    w, _ = manual()
    plan = w._plan()
    for bad in [replace(plan, format_version=2**32-1), replace(plan, generator_version=0),
                replace(plan, initial_mi=plan.initial_mi[::-1]), replace(plan, goods=plan.goods[::-1]),
                replace(plan, batches=(replace(plan.batches[0], count=2**32-1),))]:
        with pytest.raises(ValueError):
            k.loader.expand(bad, ExecutionPolicy(1, 1, True))
    with pytest.raises(ValueError, match="RESOURCE_CONFIRMATION_REQUIRED"):
        k.loader.expand(plan, ExecutionPolicy(1, 1, False))
    path = w.export(tmp_path / "test.bin")
    for field in ("max_file_bytes", "max_entities", "max_goods", "max_holdings"):
        with pytest.raises(ValueError, match="CAPACITY"):
            k.loader.preflight(path, LoadLimits(**{field: 0}))
    original = path.read_bytes()
    for offset in (8, 12, 16, 28):
        path.write_bytes(original[:offset] + b"\xff"*4 + original[offset+4:])
        with pytest.raises(ValidationError) as exc:
            World.load(path, confirm_large=True)
        assert exc.value.report.errors[0].code == ("VERSION" if offset == 8 else "SCHEMA")


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_thresholds_per_operation(tmp_path, monkeypatch, delta):
    monkeypatch.setattr("sys.stdin", None)
    base, _ = manual()
    initial = base.build().world
    path = base.export(tmp_path / "source.bin")
    target = tmp_path / "target.bin"
    target.write_bytes(b"keep")
    load = k.loader.preflight(path, LoadLimits()).estimate
    cases = {
        "build": base.estimate().peak,
        "export": max(initial.estimate.generation_memory, initial.estimate.runtime_memory, initial.estimate.disk),
        "startup": initial.estimate.runtime_memory,
        "load": max(load.generation_memory, load.runtime_memory, load.disk),
    }
    for stage, limit in cases.items():
        threshold = limit + delta
        draft, _ = manual(threshold=threshold)
        if stage == "build":
            action = draft.build
        elif stage == "load":
            action = lambda **kw: World.load(path, warning_bytes=threshold, **kw)
        elif stage == "export":
            draft.build(confirm_large=True)
            action = lambda **kw: draft.export(target, overwrite=True, **kw)
        else:
            built = draft.build(confirm_large=True)
            action = lambda **kw: engine(built.world, **kw)
        if delta <= 0:
            with pytest.raises(ValueError, match="RESOURCE"):
                action()
            if stage == "export":
                assert target.read_bytes() == b"keep"
            with pytest.warns(Warning, match="字节|bytes"):
                action(confirm_large=True)
        else:
            action()
    assert target.read_bytes() == path.read_bytes()
