"""C4 §3–4. Retry a pending switch from an unchanged checkpoint after a rebuild."""
from inspect import getsource

import pytest

from driver.ese_driver import decide, kernel
from tools.fixtures.business import world
from ese_fixtures.native import build_debug_native, execute, read
from driver.tick_runner import RegulateDecl, TickRunner, build_world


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
    if kernel.tick == 2 and kernel.mode == "allocate" and kernel.gi.households[7].population == 1:
        kernel.switch("market", pending="keep")
    return RegulateDecl()
"""

MARKET = """
@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mode == "market" and kernel.tick == 1:
        plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=4)
    return plan, 30

def market():
    if kernel.tick == 1:
        kernel.switch("market", pending="cancel")
    return [], [], []
"""

PENDING = """
def market():
    kernel.switch("allocate", pending="keep")
    kernel.switch("allocate", pending="keep")
    return [], [], []

@interrupt(when=lambda: kernel.tick == 2)
def activate():
    kernel.switch("allocate", pending="keep")
    kernel.run()
"""


def start(folder, mode):
    w = world(holdings=[(3, 2, 1), (4, 0, 4)], labels={3: [1], 4: [1]},
              households={6: (2, 0), 7: (1 if mode == "allocate" else 2, 0)},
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
    binary = build_debug_native(BASE.replace("return 30", "return " + value), project)
    checkpoint = tmp_path / "day0"
    execute(binary, *start(tmp_path, "allocate"), "--ticks", 0, "--save", checkpoint)
    reject(binary, checkpoint, "next_tick")


def test_missing_market_then_rebuild(project, tmp_path):
    checkpoint, end = tmp_path / "day1", tmp_path / "day3"
    binary = build_debug_native(BASE, project)
    execute(binary, *start(tmp_path, "allocate"), "--ticks", 1, "--save", checkpoint)
    state = read(checkpoint)
    assert state["mode"] == "allocate" and "3" in state["schedule"]["queues"]
    reject(binary, checkpoint, "market")
    updated = build_debug_native(BASE + MARKET, project)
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
    assert state["mode"] == "market" and state.get("pending_switch") is None
    assert state["next_decision"] == [31]


def test_pending_switch_is_applied_once_after_conflict_or_overflow(project, tmp_path):
    checkpoint, end, full = (tmp_path / name for name in ("day1", "day3", "full"))
    args = start(tmp_path, "market")
    conflict = PENDING.replace('    kernel.switch("allocate", pending="keep")\n    kernel.run()',
                               '    kernel.switch("allocate", pending="cancel")\n    kernel.run()')
    binary = build_debug_native(BASE + conflict, project)
    execute(binary, *args, "--ticks", 1, "--save", checkpoint)
    assert read(checkpoint)["pending_switch"] == [True, False]
    reject(binary, checkpoint, "冲突")
    overflow = BASE.replace("batches=2", "batches=9223372036854775807")
    reject(build_debug_native(overflow + PENDING, project), checkpoint, "溢出")
    fixed = build_debug_native(BASE + PENDING, project)
    execute(fixed, "--load", checkpoint, "--ticks", 2, "--save", end)
    execute(fixed, *args, "--ticks", 3, "--save", full)
    assert end.read_bytes() == full.read_bytes()
    state = read(end)
    assert state["mode"] == "allocate" and state.get("pending_switch") is None
    assert state["business"]["outputs"] == {"3": 6}


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.tick == 1:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=1, price_min=0, price_max=1, deleted_at=7)
        plan.goods_orders[4].add(seller_id=3, good_id=2, qty=2, price_min=0, price_max=1, deleted_at=7)
        if kernel.mode == "market":
            plan.layoffs[5].add(entity_id=4, count=1)
        return plan, 1
    if kernel.tick == 2:
        plan.cancels[4].add(entity_id=3, order_id=subjects[3]["orders"][0]["order_id"])
    elif kernel.tick == 3:
        if subjects[3]["orders"] or plan.cancels.ticks() or plan.goods_orders.ticks():
            return plan, 0
        if 5 in plan.layoffs.ticks() and subjects[3]["labels"][-1] == 3:
            plan.layoffs[5].delete()
        plan.goods_orders[3].add(seller_id=3, good_id=2, qty=3, price_min=1, price_max=1, deleted_at=7)
    return plan, 30


def allocate():
    if kernel.tick == 1:
        kernel.plan.layoffs[5].add(entity_id=4, count=1)
    elif kernel.tick != 3 or kernel.orders.goods[0]["quantity"] != 3:
        return 0
    return 5


def market():
    if kernel.tick == 3 and kernel.orders.goods[0]["quantity"] != 3:
        return None
    return [], [], []


def regulate():
    if kernel.tick == 2:
        target = "allocate" if kernel.mode == "market" else "market"
        kernel.switch(target, pending="cancel" if kernel.gi.households[7].population == 2 else "keep")
    return RegulateDecl()


def test_cp1_switch_discards_both_kinds_of_requests_in_both_directions(project, tmp_path):
    policy = dict(decide=group, allocate=allocate, market=market, regulate=regulate)
    source = "from ese import kernel, decide, RegulateDecl\n" + "\n".join(getsource(fn) for fn in policy.values())
    binary = build_debug_native(source, project)
    for mode in ("allocate", "market"):
        for choice in (1, 2, 3):
            data = world(labels={3: [1, choice] if choice != 1 else [1], 4: [1]},
                         households={6: (1, 0), 7: (choice, 0)})
            initial, saved, end = (tmp_path / p for p in ("input", "signal", "after"))
            build_world(data).write(str(initial))
            hot = TickRunner(data, policy, mode=mode, runtime="hot", seed=1, reports=True)
            hot.run(2)
            execute(binary, "--world", initial, "--mode", mode, "--seed", 1, "--ticks", 2, "--save", saved)
            assert saved.read_bytes() == hot.engine.snapshot().encode()
            pending = read(saved)["schedule"]["requests"]["4"]
            assert pending["cancels"] == [[3, 0]] and len(pending["listings"]) == 1
            if choice == 3 and mode == "market":
                with pytest.raises(PermissionError, match="allocate"):
                    hot.step()
                reject(binary, saved, "allocate")
                continue
            result = execute(binary, "--load", saved, "--ticks", 3, "--save", end)
            assert result["reports"] == [dict(row, moves=[], defaults=[]) for row in hot.run(3)]
            assert end.read_bytes() == hot.engine.snapshot().encode()
            state = read(end)
            assert [(o["order_id"], o["qty"]) for o in state["book"]["orders"]] == [(1, 3)]
            assert not state["schedule"]["requests"] and state["next_decision"] == [33]
            assert state["next_allocation"] == (8 if mode == "market" else None)
            assert len(result["reports"][-1]["layoffs"]) == int(choice == 1)
