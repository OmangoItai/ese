"""M2 session names must be independent of native world state."""
import os

import pytest

from ese.loader import ValidationError, World
from ese.loader.roster import Roster, SourceGuard, export_roster
from driver.scopes import _roster


def make_world():
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi={"铁": 1})
    w.bank("央行", money=0, stock={})
    w.government(money=0, stock={})
    iron = w.good("铁", delivery=1, labels=("金属", "工业"))
    w.recipe({}, {"铁": 2}, workers=1, duration=1, name="采矿")
    firms = w.enterprises(2, products=[iron], wage=1, money=100, labels=["工业"])
    firms[1].rename('企业,"一"\n厂')
    homes = w.households(100, people_per_household=2, money=20)
    homes[1].rename("邻居")
    return w, iron, firms


def test_sparse_sorted_csv_and_strategy_labels(tmp_path):
    w, _, _ = make_world()
    revision = w.revision
    path = tmp_path / "名册.csv"
    assert export_roster(w, path) == path
    assert w.revision == revision
    assert path.read_bytes().startswith(b"kind,id,name\r\n")
    loaded = Roster.load(path)
    assert list(loaded.rows()) == [
        ("entity", 1, "央行"), ("entity", 4, "邻居"), ("entity", 104, '企业,"一"\n厂'),
        ("entity_label", 0, "工业"), ("good", 2, "铁"), ("good_label", 0, "金属"),
        ("good_label", 1, "工业"), ("recipe", 0, "采矿"),
    ]
    assert loaded.name("entity", 2) is None
    assert loaded.name("entity_label", 0) == "工业"
    assert loaded.label_id("entity_label", "工业") == 0
    assert loaded.label_id("good_label", "工业") == 1
    assert loaded.label_id("entity_label", "金属") is None
    assert _roster(path) == {"工业": {0}}
    assert Roster.load(None).name("good", 2) is None


def test_snapshot_renames_never_affect_world_or_fingerprint(tmp_path):
    w, iron, firms = make_world()
    first = w.build()
    snapshot = Roster.from_draft(w)
    w.export(tmp_path / "old.bin")
    export_roster(w, tmp_path / "names.csv")
    assert w.build() is first
    revision = w.revision
    iron.rename("矿")
    firms[1].rename(None)
    firms[0].rename("乙")
    assert w.revision == revision + 3
    updated = Roster.from_draft(w)
    assert updated.name("good", 2) == "矿"
    assert updated.name("entity", 103) == "乙"
    assert updated.name("entity", 104) is None
    assert snapshot == Roster.load(tmp_path / "names.csv")
    assert snapshot.name("good", 2) == "铁"
    updated.export(tmp_path / "names.csv", overwrite=True)
    w.export(tmp_path / "new.bin")
    assert first.fingerprint == w.build().fingerprint
    assert (tmp_path / "old.bin").read_bytes() == (tmp_path / "new.bin").read_bytes()


def test_only_known_names_in_large_batch():
    w, _, firms = make_world()
    extra = w.households(4_000_000_000, people_per_household=0, money=0)
    extra[-1].rename("末户")
    firms[0].rename("首企")
    names = Roster.from_draft(w)
    assert names.name("entity", 4_000_000_102) == "末户"
    assert names.name("entity", 4_000_000_103) == "首企"
    assert len(list(names.rows())) == 10


def test_no_implicit_names_or_headers_from_a_different_schema(tmp_path):
    w = World(seed=0, precision=0, rate_precision=0, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"ore": 5})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good(key="ore", delivery=1)
    w.households(5, key="homes", people_per_household=3, money=2)
    path = export_roster(w, tmp_path / "empty.csv")
    assert path.read_bytes() == b"kind,id,name\r\n"
    assert Roster.load(path) == Roster()
    for contents in (b"name,kind,id\n", b"kind,id,name\nentity,1,\xff"):
        path.write_bytes(contents)
        with pytest.raises(ValidationError, match="SCHEMA"):
            Roster.load(path)


@pytest.mark.parametrize("body", [
    "bad,1,a", "entity,0,a", "good,1,a", "entity,4294967296,a",
    "entity,3,x\nentity,3,y", "entity_label,0,x\nentity_label,1,x",
    "good_label,-1,x", "good,+2,x", "entity,1,", "entity,1", 'recipe,1,"bad',
])
def test_invalid_rows_are_located(tmp_path, body):
    path = tmp_path / "roster.csv"
    path.write_text("kind,id,name\n" + body, encoding="utf8")
    with pytest.raises(ValidationError) as caught:
        Roster.load(path)
    assert caught.value.report.errors[0].source.origin == str(path)
    assert caught.value.report.errors[0].source.line >= 2


def test_atomic_failure_and_source_guard(tmp_path, monkeypatch):
    roster = Roster([("entity", 1, "银")])
    path = tmp_path / "old.csv"
    path.write_bytes(b"old")
    with pytest.raises(ValidationError, match="IO"):
        roster.export(path)
    assert path.read_bytes() == b"old"

    def fail_sync(_fd):
        raise OSError("模拟写入故障")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_sync)
        with pytest.raises(ValidationError, match="模拟写入故障"):
            roster.export(path, overwrite=True)
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"old"
    guard = SourceGuard(path)
    hard = tmp_path / "alias.csv"
    hard.hardlink_to(path)
    aliases = [path, hard, tmp_path / ".." / tmp_path.name / path.name]
    if os.name == "nt":
        aliases.append(tmp_path / path.name.upper())
    symbolic = tmp_path / "link.csv"
    try:
        symbolic.symlink_to(path)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:  # Windows symlink privilege
            raise
    else:
        aliases.append(symbolic)
    for target in aliases:
        with pytest.raises(ValidationError, match="IO"):
            roster.export(target, overwrite=True, source=guard)
    assert path.read_bytes() == b"old"
    assert hard.samefile(path)
    other = tmp_path / "new.csv"
    assert roster.export(other, source=guard).path == other
    assert Roster.load(other) == roster
