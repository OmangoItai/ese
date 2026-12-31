"""RC1.2，热替换端的真实运行与轮界控制。"""
from fractions import Fraction
import json
from threading import Event

import pytest

import tick_runner
from ese_driver import ControlError, RunControl, interrupt, kernel, run
from test_interchange import (CHECKPOINT, HASHES, MARKET_CHECKPOINT, MARKET_END, admit, allocate,
                              market, market_world, schedule, small)
from tick_runner import RegulateDecl, TickRunner

A = ["ledger", "rows", 3, 0, "bal", 0]
B = ["ledger", "rows", 6, 0, "bal", 0]
WATER = ["book", "next_id"]
POLICY = dict(market=market, allocate=lambda: 1)
OPTIONS = dict(seed=42, mode="market", runtime="hot", reports=True, hashes=True)


def paused(control, completed=0, cursor=0):
    expected = dict(status="paused", completed_tick=completed, control_tick=completed+1, next_macro=cursor)
    assert control.wait() == control.wait() == control.status() == expected
    assert control.paused


def start(runner, ticks):
    completed = runner.tick - 1
    runner.interrupt()
    c = runner.run(ticks, interactive=True)
    assert isinstance(c, RunControl)
    paused(c, completed)
    return c


def test_rc1ae_manual_ack_macro_replacement_and_checkpoint(tmp_path, monkeypatch):
    ready, release = Event(), Event()
    trace = []

    def regulate():
        if kernel.tick == 10:
            kernel.switch("allocate", pending="keep")
            ready.set()
            assert release.wait(15)
        return RegulateDecl()

    @interrupt(when=lambda: kernel.tick >= 11)
    def first():
        trace.append(1)
        kernel.run()

    @interrupt(when=lambda: kernel.tick == 11)
    def second():
        trace.append(2)

    @interrupt(when=lambda: kernel.tick >= 11)
    def third():
        trace.append(3)
        kernel.run()

    checkpoint = tmp_path / "periodic"
    written = []
    save = tick_runner.atomic_save

    def record(path, data):
        save(path, data)
        written.append((path, json.loads(data)["tick"] - 1))

    monkeypatch.setattr(tick_runner, "atomic_save", record)
    runner = TickRunner(market_world(), dict(POLICY, regulate=regulate), **OPTIONS,
                        checkpoint=checkpoint, checkpoint_every=5, macros=[first, second, third])
    control = runner.run(20, interactive=True)
    assert ready.wait(15)
    try:
        control.pause()
        control.pause()
        assert control.status() == dict(status="pause_requested", completed_tick=9,
                                        control_tick=None, next_macro=None)
        for command in (control.resume, lambda: control.get(WATER), runner.step,
                        lambda: runner.run(1, interactive=True)):
            with pytest.raises(ControlError, match="INVALID_STATE"):
                command()
    finally:
        release.set()
    paused(control, 10)
    assert control.get(["mode"]) == "allocate" and not trace
    control.pause()
    control.switch("allocate", pending="keep")
    stale = control.state["book"]
    runner.mount(macros=[])
    before = checkpoint.read_bytes()
    control.resume()
    paused(control, 10, 2)
    with pytest.raises(ControlError, match="ACCESS_DENIED"):
        stale["next_id"] = 8
    assert trace == [1, 2]
    branch = tmp_path / "paused"
    control.save(branch)
    assert control.paused and checkpoint.read_bytes() == before
    assert json.loads(branch.read_bytes())["next_macro"] == 2
    control.resume()
    result = control.wait()
    assert trace == [1, 2, 3]
    assert (result["status"], result["ticks"], result["tick"]) == ("completed", 20, 21)
    assert len(result["reports"]) == 20 and len(result["state_hash"]) == 21
    assert json.loads(checkpoint.read_bytes())["tick"] == 21
    assert written == [(checkpoint, t) for t in (5, 10, 15, 20)]
    written.clear()
    again = tmp_path / "again"
    restored = TickRunner.load(branch, runner.policy.functions, macros=[first, second, third],
                               checkpoint=again, checkpoint_every=5)
    restored.step()
    assert trace == [1, 2, 3, 3]
    restored.mount(macros=[])
    restored.run(9)
    assert written == [(again, 15), (again, 20)]
    assert checkpoint.read_bytes() == again.read_bytes()
    assert restored.engine.snapshot() == runner.engine.snapshot()


def test_rc1a_step_at_same_p0_then_next_boundary():
    @interrupt(when=lambda: kernel.tick == 1)
    def first():
        kernel.pause()

    r = TickRunner(market_world(), POLICY, **OPTIONS, macros=[first])
    c = start(r, 3)
    c.step()
    paused(c, 0, 1)
    c.step()
    paused(c, 1)
    c.resume()
    assert c.wait()["ticks"] == 3
    assert c.wait()["status"] == "completed"
    with pytest.raises(ControlError, match="INVALID_STATE"):
        c.resume()
    empty = run(world=market_world(), strategies=POLICY, **OPTIONS, ticks=0, interactive=True)
    assert empty.wait()["ticks"] == 0


@pytest.mark.parametrize("actual", [False, True])
def test_rc1bj_batch_edits_and_cross_unit_load(actual, tmp_path):
    policy = dict(allocate=allocate, admit=admit)
    r = TickRunner.load(CHECKPOINT, policy, units="actual" if actual else "storage", reports=True)
    c = start(r, 1)
    unit = lambda n: Fraction(n, 100) if actual else n
    state = c.get([])
    if not actual:
        assert state == json.loads(CHECKPOINT.read_bytes())
    assert state["ledger"]["rows"][3][0]["bal"][0] == unit(5750)
    state["ledger"]["rows"][3][0]["bal"][0] = 0
    assert c.get_many([B, A, B]) == [unit(6000), unit(5750), unit(6000)]
    assert c.get_many([]) == [] and c.set_many([]) is None
    assert kernel.state["ledger"]["rows"][3][0]["bal"][0] == unit(5750)
    c.set(A, unit(5650))
    assert r.ledger_of(3)[0]["hold"] == unit(5650)
    assert c.get_many([A, B]) == [unit(5650), unit(6000)]
    assert c.get_many([["mi", "2"], ["gi", "entities", "3", "cash"]]) == [unit(246), unit(5563)]
    quote = ["market", "goods", "2", "price_avg"]
    assert c.get(quote) == unit(246)
    c.set(quote, None)
    assert c.get(quote) is None
    c.set(quote, unit(246))
    with pytest.raises(ControlError, match="VALIDATION_FAILED.*A2"):
        c.resume()
    for path, value, code in [(B, -1, "INVALID_VALUE"), (B, 10**30, "INVALID_VALUE"),
                              (["ledger", "rows", 99], [], "INVALID_PATH"),
                              (["tick"], True, "INVALID_VALUE")]:
        with pytest.raises(ControlError) as bad:
            c.set_many([(A, unit(5600)), (path, value), (B, unit(6150))])
        assert (bad.value.code, bad.value.index, bad.value.path) == (code, 1, path)
        assert c.get_many([A, B]) == [unit(5650), unit(6000)]
    with pytest.raises(ControlError, match="INVALID_PATH") as missing:
        c.get_many([A, ["book", "missing"]])
    assert missing.value.index == 1
    c.set_many([(["gov"], {"a": 1}), (["gov", "a"], 2)])
    assert c.get(["gov"]) == {"a": 2}
    if actual:
        c.set(A, 2.675)
        assert c.get(A) == unit(267)
        c.set(A, "2.675")
        assert c.get(A) == unit(268)
    c.set_many([(A, "57.00" if actual else 5700), (A, unit(5650)), (B, "61.00" if actual else 6100)])
    assert c.get_many([B, A, B]) == [unit(6100), unit(5650), unit(6100)]
    with pytest.raises(ControlError, match="SAVE_FAILED"):
        c.save(CHECKPOINT)
    target = tmp_path / "pause"
    c.save(target)
    saved = json.loads(target.read_bytes())
    assert saved["state"]["ledger"]["rows"][3][0]["bal"][0] == 5650
    other = TickRunner.load(target, policy)
    other.step()
    c.resume()
    assert c.wait()["ticks"] == 1
    assert other.engine.snapshot() == r.engine.snapshot()
    assert other.ledger_of(6)[0]["hold"] == 6350
    assert other.engine.settled_count(6) == 1


def test_rc1b_edit_rules_calendar_published_price_and_seed():
    r = TickRunner.load(CHECKPOINT, dict(allocate=allocate, admit=admit), hashes=True)
    c = start(r, 1)
    before = c.get([])
    paths = [["gov", "limit"], ["next_allocation"], ["mi", "2"], ["seed"]]
    values = [8, 32, 245, 43]
    c.set_many(list(zip(paths, values)))
    assert c.get_many(paths) == values
    assert kernel.gov["limit"] == 8
    assert c.get_many([["gi"], ["history"]]) == [before["gi"], before["history"]]
    c.set(["clearing", "entries", 0, 0], 3)
    assert r.due_at(2) == [] and r.due_at(3) == [0]
    c.set(["clearing", "entries", 0, 0], 2)
    c.set_many([([name], before[name]) for name in ("gov", "next_allocation", "mi", "seed")])
    assert c.get([]) == before
    c.resume()
    assert c.wait()["state_hash"] == HASHES[1:]


def test_rc1j_nested_rollback_and_gone_is_monotone():
    r = TickRunner.load(CHECKPOINT, dict(allocate=allocate, admit=admit))
    c = start(r, 1)
    before = c.get([])
    gone = ["ledger", "rows", 0, 0, "bal", 2]
    old = c.get(gone)
    bad_row = c.get(A[:3])
    bad_row[0]["bal"][0] = -1
    for path, value in [(A[:3], bad_row), (["gov"], {"v": 2**63}), ([], before)]:
        with pytest.raises(ControlError, match="INVALID_VALUE") as bad:
            c.set_many([(["gov"], {"a": 1}), (["gov", "a"], 2), (gone, old + 1), (path, value)])
        assert bad.value.index == 3 and bad.value.path == path
        assert c.get([]) == before
    for path in [["ledger", "rows", True], ["mi", 2], ["ledger", "rows", -1]]:
        with pytest.raises(ControlError, match="INVALID_PATH") as bad:
            c.get_many([A, path])
        assert bad.value.index == 1 and bad.value.path == path
    c.resume()
    assert c.wait()["ticks"] == 1


@pytest.mark.parametrize("interactive", [False, True])
def test_rc1c_failed_preflight_preserves_cursor_and_edits(interactive, tmp_path):
    policy = dict(decide=schedule, market=market, admit=admit)
    r = TickRunner.load(MARKET_CHECKPOINT, policy, hashes=True)
    if interactive:
        c = start(r, 9)
    else:
        r.interrupt()
        assert r.step() is None
    view = r.state
    view["gov"]["saved"] = 8
    view["book"]["next_id"] = 0
    before = r.engine.snapshot()
    target = r.save_as(tmp_path / "unfinished")
    with pytest.raises(ValueError, match="book.next_id"):
        TickRunner.load(target, policy)
    for attempt in ((c.resume, c.step) if interactive else (lambda: r.run(9), r.step)):
        with pytest.raises(ControlError) as refused:
            attempt()
        assert refused.value.code == "VALIDATION_FAILED"
        assert refused.value.path == WATER and refused.value.tick == 2
        assert view["book"]["next_id"] == 0 and view["gov"]["saved"] == 8
        assert r.paused and not r.failed and r.engine.snapshot() == before and r.completed == 0
    view["book"]["next_id"] = 1
    del view["gov"]["saved"]
    if interactive:
        c.resume()
        assert c.wait()["ticks"] == 9
    else:
        r.run(9)
    assert r.state_hash[-1] == MARKET_END
    with pytest.raises(ControlError, match="ACCESS_DENIED"):
        _ = view["book"]


def test_rc1c_repair_publishes_only_valid_work_and_preserves_prior_edits(tmp_path):
    policy = dict(decide=schedule, market=market, admit=admit)
    r = TickRunner.load(MARKET_CHECKPOINT, policy)
    c = start(r, 1)
    c.set(["gov", "limit"], 8)
    for path, invalid, valid in [(WATER, 0, 1), (["tick"], 3, 2), (["mode"], "allocate", "market")]:
        c.set(path, invalid)
        with pytest.raises(ControlError, match="VALIDATION_FAILED") as bad:
            c.resume()
        assert bad.value.path == path
        c.set(path, valid)
    target = tmp_path / "valid"
    c.save(target)
    other = TickRunner.resume(target, 2, policy)
    c.resume()
    assert c.wait()["tick"] == 3
    assert r.engine.snapshot() == other.engine.snapshot()
    data = json.loads(r.engine.snapshot())
    assert data["gov"]["limit"] == 8
    assert [o["order_id"] for o in data["book"]["orders"]] == [0, 1]


@pytest.mark.parametrize("initial,target", [("market", "allocate"), ("allocate", "market")])
@pytest.mark.parametrize("pending", ["keep", "cancel"])
def test_rc1d_switch_paused_with_incomplete_edits(initial, target, pending):
    observed = []

    @interrupt(when=lambda: kernel.tick == 1)
    def observe():
        observed.append((kernel.gov["limit"], kernel.mode))
        kernel.run()

    r = TickRunner(market_world(), POLICY, **dict(OPTIONS, mode=initial), macros=[observe])
    c = start(r, 1)
    c.set(A, 5900)
    c.set(["gov", "limit"], 8)
    with pytest.raises(ControlError, match="INVALID_COMMAND"):
        c.switch(target)
    c.switch(target, pending=pending)
    c.switch(target, pending=pending)
    assert c.get(["mode"]) == target and c.get(A) == 5900
    c.set(B, 6100)
    c.resume()
    assert c.wait()["mode"] == target and observed == [(8, target)]


def test_rc1d_switch_conflict_disables_instance():
    r = TickRunner(market_world(), POLICY, **OPTIONS)
    c = start(r, 2)
    c.switch("allocate", pending="keep")
    with pytest.raises(ValueError, match="tick=1 P0.*冲突"):
        c.switch("allocate", pending="cancel")
    with pytest.raises(ValueError, match="冲突"):
        c.wait()
    assert r.failed


@pytest.mark.parametrize("stop,ticks", [(False, 10), (True, 10), (True, 20)])
def test_rc1f_stop_or_finish_in_last_tick(stop, ticks, tmp_path):
    ready, release = Event(), Event()

    def regulate():
        if kernel.tick == 10:
            ready.set()
            assert release.wait(15)
        return RegulateDecl()

    target = tmp_path / "end"
    c = run(world=market_world(), strategies=dict(POLICY, regulate=regulate),
            ticks=ticks, interactive=True, on_terminate=target, **OPTIONS)
    assert ready.wait(15)
    try:
        c.pause()
        if stop:
            c.stop()
            assert c.status()["status"] == "stop_requested"
    finally:
        release.set()
    result = c.wait()
    assert (result["status"], result["ticks"], result["tick"]) == (
        "terminated" if stop else "completed", 10, 11)
    if stop:
        saved = json.loads(target.read_bytes())
        if ticks == 10:
            assert saved["tick"] == 11 and "control_tick" not in saved
        else:
            assert (saved["completed_tick"], saved["next_macro"]) == (10, 0)
        c.stop()
        with pytest.raises(ControlError):
            c.resume()
    else:
        assert not target.exists()


def test_rc1f_stop_paused_and_count_only_new_ticks(tmp_path):
    target = tmp_path / "end"
    r = TickRunner(market_world(), POLICY, **OPTIONS, on_terminate=target)
    r.run(9)
    c = start(r, 11)
    c.step()
    paused(c, 10)
    view = c.state
    c.stop()
    result = c.wait()
    assert result["status"] == "terminated" and result["tick"] == 11
    assert result["ticks"] == len(result["reports"]) == 1
    assert result["state_hash"] == r.state_hash[9:]
    assert json.loads(target.read_bytes())["control_tick"] == 11
    with pytest.raises(ControlError, match="ACCESS_DENIED"):
        _ = view["tick"]


def test_rc1f_strategy_failure_after_waking():
    def fail():
        raise ArithmeticError("after wake")

    r = TickRunner(market_world(), dict(market=fail), **OPTIONS)
    c = start(r, 1)
    c.resume()
    with pytest.raises(ArithmeticError, match="tick=1 P3.2.*after wake"):
        c.wait()
    assert r.failed and r.completed == 0


def test_rc1d_nested_world_and_callback_cannot_use_pause():
    outer = TickRunner(market_world(), POLICY, **OPTIONS)
    c = start(outer, 1)
    view = c.state["gov"]

    def attempt():
        with pytest.raises(ControlError, match="ACCESS_DENIED"):
            c.set(["gov", "quota"], 9)
        with pytest.raises(ControlError, match="ACCESS_DENIED"):
            view["quota"] = 9

    @interrupt(when=lambda: True)
    def check():
        attempt()
        kernel.run()

    def inside():
        attempt()
        return market()

    other = TickRunner(market_world(), dict(market=inside), **OPTIONS, macros=[check])
    assert other.step()["tick"] == 1
    assert "quota" not in view
    c.stop()
    assert c.wait()["status"] == "terminated"


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_rc1h_hundred_ticks_no_edits(mode, tmp_path):
    policy = dict(market=market, allocate=allocate, admit=admit, kind=str)
    options = dict(OPTIONS, mode=mode, ticks=100, strategies=policy,
                   world=small().build().world, mi_period=2, mi_noise="0.05", gi_noise="0.05")
    normal = run(**options, log=tmp_path / "normal")
    quiet = run(**options, interactive=True, log=tmp_path / "quiet").wait()

    @interrupt(when=lambda: kernel.tick in (1, 11, 51))
    def stop_here():
        pass

    c = run(**options, interactive=True, macros=[stop_here], log=tmp_path / "paused")
    for t in (1, 11, 51):
        paused(c, t-1, 1)
        before = c.get_many([["gi"], ["mi"], ["seed"]])
        assert c.get_many([["gi"], ["mi"], ["seed"]]) == before
        c.resume()
    result = c.wait()
    assert quiet == result
    assert {key: result[key] for key in normal} == normal
    assert (tmp_path / "normal").read_bytes() == (tmp_path / "quiet").read_bytes() == (tmp_path / "paused").read_bytes()


def test_rc1i_termination_inside_macro_and_conflict(tmp_path):
    trace = []
    target = tmp_path / "stopped"

    @interrupt(when=lambda: kernel.tick in (101, 501))
    def control():
        if kernel.tick == 101:
            kernel.pause()
        else:
            kernel.save_as(target)
            kernel.stop()

    @interrupt(when=lambda: kernel.tick == 501)
    def next_one():
        trace.append(kernel.tick)
        kernel.run()

    macros = [control, next_one]
    r = TickRunner(market_world(), POLICY, **OPTIONS, macros=macros)
    c = r.run(600, interactive=True)
    paused(c, 100, 1)
    c.resume()
    result = c.wait()
    assert (result["ticks"], result["status"]) == (500, "terminated") and not trace
    saved = json.loads(target.read_bytes())
    assert (saved["completed_tick"], saved["control_tick"], saved["next_macro"]) == (500, 501, 1)
    TickRunner.resume(target, 501, POLICY, macros=macros)
    assert trace == [501]

    @interrupt(when=lambda: True)
    def conflict():
        kernel.pause()
        kernel.stop()

    c = run(world=market_world(), strategies=POLICY, macros=[conflict], **OPTIONS,
            ticks=2, interactive=True)
    with pytest.raises(ValueError, match="tick=1 P0.*冲突"):
        c.wait()


def test_rc1k_one_batch_and_no_full_snapshot_on_local_access():
    r = TickRunner(market_world(), POLICY, **dict(OPTIONS, hashes=False, reports=False))
    c = start(r, 1)
    engine = r.engine
    paths = []

    class Probe:
        def _inspect(self, path, shallow):
            assert path
            paths.append(tuple(path))
            return engine._inspect(path, shallow)

        def snapshot(self):
            pytest.fail("local access copied the entire state")

        def __getattr__(self, name):
            return getattr(engine, name)

    r.engine = Probe()
    assert c.get(WATER) == 0
    c.set_many([(["gov", f"k{i}"], i) for i in range(10_000)])
    assert c.get_many([["gov", f"k{i}"] for i in reversed(range(10_000))]) == list(reversed(range(10_000)))
    paths.clear()
    assert c.get(WATER) == 0 and paths == [tuple(WATER)]
    r.engine = engine
    c.stop()
    assert c.wait()["ticks"] == 0
