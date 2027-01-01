"""14e。轮前暂停和终止存档、恢复校验、试验分支。"""
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed
from driver.ese_driver import decide, interrupt, kernel, terminate
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.worlds import world
from driver.tick_runner import TickRunner


def launch(policy, **kwargs):
    return TickRunner(world(), policy, mode="market", runtime="hot", **kwargs)


@pytest.mark.parametrize("manual", [True, False])
def test_branch_edits_and_position_survive_failure_in_valid_save(tmp_path, manual):
    events = []
    path = tmp_path / "branch"
    fail = False

    @decide(entity_id=6)
    def factory(me, plan):
        plan.production[11].add(entity_id=6, recipe=8, batches=1)
        return plan, 30

    @interrupt(when=lambda: kernel.tick == 11)
    def first():
        events.append(1)
        kernel.run()

    def edit():
        state = kernel.state
        state["gov"]["limit"] = 7
        state["ledger"]["rows"][3][0]["bal"][0] -= 1
        state["ledger"]["rows"][4][0]["bal"][0] += 1
        state["schedule"]["queues"]["11"]["production"][0][2] = 3
        kernel.save_as(path)

    @interrupt(when=lambda: kernel.tick == 11)
    def second():
        events.append(2)
        if not manual:
            edit()
            kernel.state["gov"]["limit"] = 8
        kernel.run()

    @interrupt(when=lambda: kernel.tick == 11)
    def third():
        events.append(3)
        kernel.run()

    def market():
        if fail:
            raise RuntimeError("late")
        return sample_market()

    policy = dict(market=market, decide=factory)
    macros = [first, second, third]
    r = launch(policy)
    r.run(10)
    original = r.save(10, tmp_path / "base")
    raw = original.read_bytes()
    branch = TickRunner.load(original, policy, macros=macros)
    if manual:
        branch.interrupt()
        assert branch.step() is None
        edit()
        with pytest.raises(ValueError, match="原档"):
            branch.save_as(original)
    else:
        branch.step()
    info = json.loads(path.read_bytes())
    assert (info["completed_tick"], info["control_tick"], info["next_macro"]) == (10, 11, 0 if manual else 2)
    assert info["state"]["gov"]["limit"] == (7 if manual else 8)
    events.clear()
    restored = TickRunner.load(path, policy, macros=macros)
    assert not events and restored.paused
    fail = True
    with pytest.raises(RuntimeError, match="late"):
        restored.step()
    assert events == ([1, 2, 3] if manual else [3])
    assert_failed(restored)
    assert original.read_bytes() == raw and json.loads(path.read_bytes()) == info
    assert "before" not in info
    legacy = tmp_path / "legacy"
    legacy.write_text(json.dumps(dict(info, before=json.loads(raw))), encoding="utf8")
    assert TickRunner.load(legacy, policy, macros=macros).paused
    fail = False
    r.step()
    edited = TickRunner.load(path, policy, macros=macros)
    edited.step()
    assert edited.ledger_of(6)[71]["hold"] == 7 and r.ledger_of(6)[71]["hold"] == 5
    assert edited.ledger_of(3)[0]["hold"] == 29
    assert original.read_bytes() == raw
    for key, value in [("next_macro", -1), ("completed_tick", 0), ("control_tick", True),
                       ("applied_switch", [True, True]), ("state", {})]:
        path.write_text(json.dumps(dict(info, **{key: value})), encoding="utf8")
        with pytest.raises(ValueError):
            TickRunner.load(path, policy)


def test_first_tick_pause_and_terminate_resume_after_macro(tmp_path):
    path = tmp_path / "terminated"
    calls = []

    @terminate(when=lambda: True)
    def finish():
        calls.append("stop")
        kernel.state["mi"]["71"] = 42

    @interrupt(when=lambda: True)
    def next_one():
        calls.append(kernel.mi[71])
        kernel.run()

    policy = dict(market=sample_market)
    r = launch(policy, macros=[finish, next_one], on_terminate=path)
    r.interrupt()
    assert r.step() is None
    before = r.save_as(tmp_path / "first")
    assert json.loads(before.read_bytes())["completed_tick"] == 0
    assert r.step() is None and r.terminated
    assert json.loads(path.read_bytes())["next_macro"] == 1
    copy = TickRunner.load(path, policy, version="2", macros=[finish, next_one])
    assert copy.step()["tick"] == 1 and calls == ["stop", 42]
    assert TickRunner.load(path, policy, macros=[]).step()["tick"] == 1


def test_unchanged_members_keep_due_and_new_members_call_immediately(tmp_path):
    calls = []

    @decide(entity_id=6)
    def same(me, plan):
        calls.append((6, kernel.tick))
        return plan, 3

    @decide(entity_id=7)
    def added(me, plan):
        calls.append((7, kernel.tick))
        return plan, 30

    r = launch(dict(market=sample_market, decide=same))
    r.step()
    p = r.save(1, tmp_path / "checkpoint")
    resumed = TickRunner.load(p, dict(market=sample_market, decide=[added, same]), version="new")
    assert calls == [(6, 1)]
    resumed.run(3)
    assert calls == [(6, 1), (7, 2), (6, 4)]


def test_resume_switched_pause_without_inactive_mode_and_nested_frame(tmp_path):
    path = tmp_path / "switched"

    @interrupt(when=lambda: True)
    def activate():
        kernel.switch("allocate", pending="keep")
        kernel.state["gov"]["mark"] = 8
        kernel.save_as(path)

    def market():
        inner = launch(dict(market=sample_market, allocate=lambda: 30), macros=[activate])
        assert inner.step() is None
        assert kernel.mode == "market" and "mark" not in kernel.gov
        return [], [], []

    outer = launch(dict(market=market))
    outer.step()
    assert outer.mode == "market"
    restored = TickRunner.load(path, dict(allocate=lambda: 30))
    assert restored.mode == restored.state["mode"] == "allocate"
    assert restored.state["gov"]["mark"] == 8
    assert restored.step()["tick"] == 1
