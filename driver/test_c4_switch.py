"""C4 §3–4. Retry a pending switch from an unchanged checkpoint after a rebuild."""
import pytest

from ese.compiler.adapter import build_native
from test_business import world
from test_native import execute, read
from tick_runner import build_world


BASE = """
from ese import kernel, interrupt, RegulateDecl, decide

def allocate():
    if kernel.tick == 1:
        kernel.plan.goods[3].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=4)
    else:
        kernel.plan.production[2].add(entity_id=4, recipe=8, batches=2)
    return 30

def admit(fill):
    return True

def regulate():
    if kernel.tick == 2 and kernel.mode == "central" and kernel.gi.households[7].population == 1:
        kernel.switch("market", pending="keep")
    return RegulateDecl()
"""

MARKET = """
@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.tick == 1:
        plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=4)
    return plan, 30

def market():
    if kernel.tick == 1:
        kernel.switch("market", pending="cancel")
    return [], [], []
"""

PENDING = """
def market():
    kernel.switch("central", pending="keep")
    kernel.switch("central", pending="keep")
    return [], [], []

@interrupt(when=lambda: kernel.tick == 2)
def activate():
    kernel.switch("central", pending="keep")
    kernel.run()
"""


def start(folder, mode):
    w = world(holdings=[(3, 2, 1), (4, 0, 4)], labels={3: [1], 4: [1]},
              households={6: (2, 0), 7: (1 if mode == "central" else 2, 0)},
              recipes={8: ({}, {3: 3}, 0, 0)})
    initial = folder / "initial"
    build_world(w).write(str(initial))
    return ["--world", initial, "--mode", mode]


def reject(binary, checkpoint, reason):
    before = checkpoint.read_bytes()
    after = checkpoint.with_name("failed")
    message = execute(binary, "--load", checkpoint, "--ticks", 1, "--save", after, fail=True)
    assert reason in message
    assert checkpoint.read_bytes() == before and not after.exists()


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return tmp_path_factory.mktemp("c4-switch")


@pytest.mark.parametrize("value", ["True", "(1, 30)"])
def test_allocate_rejects_invalid_interval_after_edit(project, tmp_path, value):
    binary = build_native(BASE.replace("return 30", "return " + value), project)
    checkpoint = tmp_path / "day0"
    execute(binary, *start(tmp_path, "central"), "--ticks", 0, "--save", checkpoint)
    reject(binary, checkpoint, "next_tick")


def test_missing_market_then_rebuild(project, tmp_path):
    checkpoint, end = tmp_path / "day1", tmp_path / "day3"
    binary = build_native(BASE, project)
    execute(binary, *start(tmp_path, "central"), "--ticks", 1, "--save", checkpoint)
    assert read(checkpoint)["custom"] and "3" in read(checkpoint)["schedule"]["queues"]
    reject(binary, checkpoint, "market")
    updated = build_native(BASE + MARKET, project)
    result = execute(updated, "--load", checkpoint, "--ticks", 2, "--save", end)
    assert result["mode"] == "market"
    assert [row["price"] for row in result["reports"][1]["accepted"]] == [4]
    assert read(end).get("pending_switch") is None
    current = tmp_path / "current"
    execute(updated, "--world", tmp_path / "initial", "--mode", "market", "--ticks", 1, "--save", current)
    # A matching request still participates in conflict checks at the next P0.
    assert read(current)["pending_switch"] == [False, True]
    after = tmp_path / "after"
    result = execute(updated, "--load", current, "--ticks", 1, "--save", after)
    assert [row["price"] for row in result["reports"][0]["accepted"]] == [4]
    state = read(after)
    assert not state["custom"] and state.get("pending_switch") is None
    assert state["next_decision"] == [31]


def test_pending_switch_is_applied_once_after_conflict_or_overflow(project, tmp_path):
    checkpoint, end, full = (tmp_path / name for name in ("day1", "day3", "full"))
    args = start(tmp_path, "market")
    conflict = PENDING.replace('    kernel.switch("central", pending="keep")\n    kernel.run()',
                               '    kernel.switch("central", pending="cancel")\n    kernel.run()')
    binary = build_native(BASE + conflict, project)
    execute(binary, *args, "--ticks", 1, "--save", checkpoint)
    assert read(checkpoint)["pending_switch"] == [True, False]
    reject(binary, checkpoint, "冲突")
    overflow = BASE.replace("batches=2", "batches=9223372036854775807")
    reject(build_native(overflow + PENDING, project), checkpoint, "溢出")
    fixed = build_native(BASE + PENDING, project)
    execute(fixed, "--load", checkpoint, "--ticks", 2, "--save", end)
    execute(fixed, *args, "--ticks", 3, "--save", full)
    assert end.read_bytes() == full.read_bytes()
    state = read(end)
    assert state["custom"] and state.get("pending_switch") is None
    assert state["business"]["outputs"] == {"3": 6}
