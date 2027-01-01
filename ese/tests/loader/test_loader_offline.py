"""M2 editing of real encoded worlds, including discontiguous household IDs."""
from dataclasses import replace

import pytest

from ese.loader import World, ValidationError
from ese.loader.roster import Roster
from driver.tick_runner import TickRunner, build_world


def source(tmp_path):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(1, 10), initial_mi={"铁": "1.235"})
    w.bank("银行", money=1, stock={})
    w.government(money=2, stock={"铁": "1.21"})
    iron = w.good("铁", delivery=2, labels=["金属"])
    w.recipe({}, {iron: 2}, workers=2, duration=1, name="炼铁")
    w.enterprises(100, products=[iron], money=20, wage=10, stock={iron: 2},
                  labels=["工厂"])[0].rename("甲")
    w.households(100, people_per_household=3, money=50, labels=["消费者"])
    return w.export(tmp_path / "world.bin"), w.export_roster(tmp_path / "roster.csv")


def test_append_edit_and_resave_do_not_touch_original_world(tmp_path):
    path, _ = source(tmp_path)
    data = path.read_bytes()
    w = World.load(path)
    original = w.build()
    runner = TickRunner(original.world, {"market": lambda *args: ([], [], [])}, mode="market", runtime="hot")
    before = runner.engine.snapshot()
    assert w.seed is None and w.revision == 0
    assert w.get_entity(103).kind == "Enterprise"
    assert w.revision == 0 and len(w._decls) == 4
    w.get_entity(103).set(money=80_000, stock={})
    w.get_entity(4).set(people_per_household=4, money="20.015")
    w.households(10, people_per_household=2, money=500)
    assert w.revision == 3 and w.validate().ok
    updated = w.build()
    assert w.build() is updated
    assert updated.batches[0].ids == range(203, 213)
    assert updated.world.household(203) == (2, 50_000)
    assert updated.world.household(4) == (4, 2002)
    assert updated.world.holdings(4) == [(0, 2002)]
    assert updated.world.holdings(103) == [(0, 8_000_000)]
    assert updated.world.holdings(104) == original.world.holdings(104)
    assert updated.world.parameters == original.world.parameters
    assert updated.world.initial_mi == {2: 124}
    assert original.world.n_entities == 203
    assert original.world.holdings(103) == [(0, 2000), (2, 200)]
    dest = w.export(tmp_path / "v2.bin")
    loaded = World.load(dest)
    assert loaded.build().fingerprint == updated.fingerprint
    assert loaded.get_entity(212).kind == "Household"
    assert loaded.get_entity(202).kind == "Enterprise"
    assert runner.engine.snapshot() == before and path.read_bytes() == data
    runner.step()
    assert runner.ledger_of(4)[0]["hold"] == 5000


def test_mixed_append_order_and_roster_roundtrip(tmp_path):
    path, roster = source(tmp_path)
    bare = World.load(path)
    assert bare.get_entity_label(0).name is bare.get_good_label(0).name is None
    assert not tuple(bare.roster().rows())
    w = World.load(path, roster=roster)
    assert w.get_good_label(0).name == "金属" and w.get_entity_label(0).name == "工厂"
    assert tuple(w.roster().rows()) == tuple(Roster.load(roster).rows())
    w.get_entity(103).rename("乙")
    w.get_entity_label(0).rename("企业")
    w.get_good(2).rename("iron")
    assert w.export(tmp_path / "named.bin").read_bytes() == path.read_bytes()
    w.enterprise("A", products=["iron"], money=0, wage=1, labels=["企业"])
    w.households(10, people_per_household=2, money=5, labels=["追加"])[-1].rename("B")
    w.enterprise("C", products=[2], money=0, wage=2)
    assert [b.first_entity_id for b in w.build().batches] == [203, 204, 214]
    saved = w.export(tmp_path / "v2.bin")
    names = w.export_roster(tmp_path / "v2.csv")
    result = World.load(saved, roster=names)
    assert result.get_entity(203).kind == "Enterprise"
    assert result.get_entity(213).kind == "Household"
    assert result.get_entity_label(2).name == "追加"
    assert [result.roster().name("entity", i) for i in (103, 203, 213, 214)] == ["乙", "A", "B", "C"]


def test_failed_changes_are_atomic_and_aliases_protected(tmp_path):
    path, _ = source(tmp_path)
    w = World.load(path)
    before = w.build()
    for operation in (lambda: w.bank(money=0, stock={}), lambda: w.government(money=0, stock={}),
                      lambda: w.get_entity(3).set(kind="Enterprise", money=1),
                      lambda: w.get_entity(103).set(money=2, products=["铁"]),
                      lambda: w.get_entity(103).set(id=1), lambda: w.get_entity(203),
                      lambda: w.get_good(1), lambda: w.get_recipe(1),
                      lambda: w.get_good_label(1), lambda: w.get_entity_label(2),
                      lambda: w.good("漏价", delivery=2)):
        with pytest.raises(ValidationError):
            operation()
        assert w.revision == 0 and w.build() is before
    w.household(money=1, people_per_household=1)
    alias = tmp_path / "alias.bin"
    alias.hardlink_to(path)
    for target in (path, alias):
        for method in (w.export, w.export_roster, w.roster().export):
            with pytest.raises(ValidationError, match="IO"):
                method(target, overwrite=True)
    assert World.load(path).build().fingerprint == before.fingerprint


def test_detached_labels_and_display_names_do_not_rebind_ids(tmp_path):
    path, roster = source(tmp_path)
    w = World.load(path, roster=roster)
    w.get_good(2).set(labels=[])
    w.good("good:0", delivery=1, initial_price=5)
    saved = w.export(tmp_path / "renamed.bin")
    names = w.export_roster(tmp_path / "renamed.csv")
    copy = World.load(saved, roster=names)
    assert copy.get_good_label(0).name == "金属"
    assert copy.build().world.initial_mi == {2: 124, 3: 500}
    copy.get_good(3).set(labels=["新"])
    assert copy.roster().label_id("good_label", "新") == 1
    assert copy.build().world.enterprise(103) == ([2], 1000)


def test_sparse_catalogue_and_labels_keep_id_high_water_marks(tmp_path):
    from ese_fixtures.worlds import definition
    raw = definition()
    raw.update(goods=[(71, [9], 2)], recipes={81: ({}, {71: 2}, 1, 0)},
               holdings=[(3, 71, 2), (4, 71, 7)])
    path = tmp_path / "sparse.bin"
    build_world(raw).write(str(path))
    w = World.load(path, seed=0)
    w.get_entity(4).set(people_per_household=5)
    w.get_entity(1).set(money=50, stock={71: 5})
    good = w.good(delivery=1, labels=["新"], initial_price=17)
    w.recipe({71: 1}, {good: 1}, workers=0, duration=0)
    w.enterprise(products=[good], labels=["新"], wage=4, money=1, stock={good: 5})
    assert w.roster().label_id("good_label", "新") == 10
    assert w.roster().label_id("entity_label", "新") == 10
    v = World.load(w.export(tmp_path / "sparse2.bin"))
    assert v.get_recipe(82).kind == "Recipe"
    assert v.build().world.initial_mi == {71: 10, 72: 17}
    assert v.build().world.holdings(1) == [(0, 50), (71, 5)]
    assert v.build().world.holdings(4) == [(0, 20), (71, 7)]
    assert v.build().world.enterprise(5) == ([72], 4)
    assert v.build().world.holdings(5) == [(0, 1), (72, 5)]


def test_native_refuses_corrupt_placements_and_excessive_allocation(tmp_path, monkeypatch):
    path, _ = source(tmp_path)
    w = World.load(path, warning_bytes=1, confirm_large=True)
    w.household(money=1, people_per_household=1)
    monkeypatch.setattr("sys.stdin", None)
    with pytest.raises(ValidationError, match="RESOURCE"):
        w.build()
    plan, ids = w._edit_plan()
    for bad in ((103,), (1,), (205,), ()):
        with pytest.raises(ValueError):
            w._edit.estimate(plan, bad)
    with pytest.raises(ValueError):
        w._edit.estimate(replace(plan, precision=1), ids)
    assert w.build(confirm_large=True).world.household(203) == (1, 100)
    w.households(2**32 - 100, money=0, people_per_household=1)
    with pytest.raises(ValidationError, match="CAPACITY"):
        w.validate()
