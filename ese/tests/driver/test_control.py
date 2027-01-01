"""14c，P0 中断、终止与宏装载。"""
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, interrupt, kernel, terminate
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.worlds import world
from driver.tick_runner import RegulateDecl, TickRunner


def make(macros, **options):
    return TickRunner(world(), dict(market=sample_market, kind=str), macros=macros, **options, mode="market", runtime="hot", reports=True)


def test_pause_resume_multiple_breakpoints_intervals_and_state():
    seen = []

    @interrupt(when=lambda: 1 <= kernel.tick <= 3 and kernel.tick % 2)
    def auto():
        seen.append(("auto", kernel.tick))
        kernel.state["gov"]["quota"] = 8
        kernel.run()

    @interrupt(when=lambda: kernel.gov.get("quota") == 8)
    def check():
        seen.append(("check", kernel.tick))
        kernel.state["gov"]["quota"] = 3

    @interrupt(when=lambda: kernel.tick == 1)
    def last():
        seen.append(("last", kernel.tick))
        assert kernel.gov["quota"] == 3
        kernel.run()

    r = make([auto, check, last])
    assert r.run(5) == [] and r.paused and r.tick == 1
    assert seen == [("auto", 1), ("check", 1)]
    assert kernel.run()["tick"] == 1
    assert [x["tick"] for x in r.run(5)] == [2]
    assert r.paused and r.tick == 3
    assert r.step()["tick"] == 3
    assert seen == [("auto", 1), ("check", 1), ("last", 1), ("auto", 3), ("check", 3)]


def test_manual_interrupt_before_macros_and_edit_all_state():
    stages = []

    @decide(entity_id=6)
    def factory(me, plan):
        plan.production[11].add(entity_id=6, recipe=8, batches=1)
        return plan, 30

    def regulate():
        if kernel.tick == 10:
            r.interrupt()
            r.interrupt()
        if kernel.tick == 11:
            assert kernel.gov["quota"] == 18
            assert kernel.plan.production[11].find()[0]["batches"] == 2
        with pytest.raises(PermissionError):
            _ = kernel.state
        return RegulateDecl()

    @interrupt(when=lambda: kernel.tick == 11)
    def stop():
        assert kernel.state["ledger"]["rows"][3][0]["bal"][0] == 29
        stages.append(kernel.tick)

    r = TickRunner(world(), dict(market=sample_market, decide=factory, regulate=regulate), macros=[stop], mode="market", runtime="hot", reports=True)
    assert len(r.run(12)) == 10 and not stages and r.tick == 11
    assert r.ledger_of(6)[71]["hold"] == 4
    draft = kernel.state
    draft["ledger"]["rows"][3][0]["bal"][0] -= 1
    draft["ledger"]["rows"][4][0]["bal"][0] += 1
    draft["schedule"]["queues"]["11"]["production"][0][2] = 2
    draft["gov"]["quota"] = 18
    draft["seed"] = 902
    assert kernel.run() is None and stages == [11]
    assert r.step()["tick"] == 11
    assert r.ledger_of(6)[71]["hold"] == 6
    assert json.loads(r.engine.snapshot())["seed"] == 902


def test_macros_hot_replacement_is_atomic_and_next_tick_only():
    seen = []

    @interrupt(when=lambda: True)
    def first():
        seen.append("first")

    @interrupt(when=lambda: True)
    def rest():
        seen.append("rest")
        kernel.run()

    r = make([first, rest])
    assert r.step() is None
    r.mount(macros=[first])
    with pytest.raises((ValueError, TypeError)):
        r.mount(macros=[None])
    r.mount(r.policy.functions, "2")
    assert r.step()["tick"] == 1
    assert r.step() is None
    r.mount(macros=[])
    assert [x["tick"] for x in r.run(2)] == [2, 3]
    assert seen == ["first", "rest", "first"]


@pytest.mark.parametrize("save", [True, False])
def test_termination_has_no_business_for_current_tick(tmp_path, save):
    path = tmp_path / "end"
    log = tmp_path / "moves"
    seen = []

    @terminate(when=lambda: kernel.tick == 2)
    def end():
        seen.append(kernel.tick)
        kernel.state["gov"]["done"] = 1

    r = make([end], on_terminate=path if save else None, log=log if save else None)
    assert len(r.run(10)) == 1
    assert r.terminated and r.step() is None and seen == [2]
    assert path.exists() == save
    if save:
        assert "done" in path.read_text(encoding="utf8")
    assert r.tick == 2


def test_broken_macro_aborts_edited_world():
    @interrupt(when=lambda: True)
    def fail():
        kernel.state["seed"] = 33
        raise RuntimeError("fail")

    r = make([fail])
    with pytest.raises(RuntimeError, match="fail"):
        r.step()
    assert_failed(r)
