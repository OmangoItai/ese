"""RC1，直接经原生标准流和 Python 驱动验证同进程暂停、编辑及续跑。"""
from contextlib import contextmanager
from decimal import Decimal
from fractions import Fraction
from inspect import getsource
import json
import os
import subprocess
from threading import Timer

import pytest

from ese_driver import ControlError, RunControl, interrupt, kernel, run
from native_control import NativeControl
from test_interchange import (CHECKPOINT, HASHES, MARKET_CHECKPOINT, MARKET_END,
                              admit, allocate, market, schedule, small)
from test_native import build_debug_native, execute, read
from test_run_control import A, B, WATER, paused
from test_switching import model
from tick_runner import TickRunner, build_world


BASE = """
from ese import kernel, interrupt, terminate, decide

def market():
    return [], [], []

def allocate():
    return 1

def kind(template):
    return template
"""


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    # 各策略依次使用同一 Cargo 工程。只有当前源码对应的程序可以启动。
    project = tmp_path_factory.mktemp("interactive")
    source = binary = None

    def build(code=BASE):
        nonlocal source, binary
        if code != source:
            binary = build_debug_native(code, project)
            source = code
        return binary

    return build


@pytest.fixture
def world(tmp_path):
    return small().export(tmp_path / "small.bin")


def initial(world, ticks=20, mode="market"):
    return ["--world", world, "--mode", mode, "--seed", "42", "--ticks", str(ticks)]


@contextmanager
def wire(binary, *args):
    """No interpreter on PATH. A blocked read must fail the test, not hang the gate."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    env["PATH"] = os.environ["SystemRoot"] + r"\System32" if os.name == "nt" else ""
    with subprocess.Popen([binary, "--interactive", *map(str, args)], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        deadline = Timer(30, p.kill)
        deadline.start()
        try:
            yield p
        finally:
            deadline.cancel()
            deadline.join()
            if p.poll() is None:
                p.kill()


def send(p, raw):
    p.stdin.write(raw)
    p.stdin.flush()


def receive(p):
    raw = p.stdout.readline()
    assert raw, (p.wait(timeout=5), p.stderr.read().decode("utf8", errors="replace"))
    assert raw.endswith(b"\n")
    return json.loads(raw)


def command(p, request_id, cmd, **fields):
    send(p, json.dumps(dict(id=request_id, cmd=cmd, **fields)).encode() + b"\n")
    reply = receive(p)
    assert reply["id"] == request_id and reply["ok"] is True, reply
    assert set(reply) == ({"id", "ok", "value"} if cmd in ("status", "get", "get_many") else {"id", "ok"})
    return reply.get("value")


def event(completed=0, cursor=0):
    return dict(event="paused", completed_tick=completed, control_tick=completed + 1, next_macro=cursor)


def finish(p):
    response = receive(p)
    assert set(response) == {"event", "result"} and response["event"] == "result"
    assert p.wait(timeout=10) == 0 and not p.stdout.read()
    assert not p.stderr.read()
    return response["result"]


@contextmanager
def owned(control):
    """No leftover worker even when an assertion fails while paused."""
    try:
        yield control
    finally:
        if control._process.poll() is None:
            control._process.kill()
            control._process.wait(timeout=10)


def attached(binary, *args, actual=False):
    cmd = [binary, *map(str, args)]
    if actual:
        cmd.extend(["--units", "actual"])
    return owned(NativeControl(cmd, actual=actual))


def closed(c):
    p = c._process
    assert p.poll() is not None
    assert p.stdin.closed and p.stdout.closed and p.stderr.closed
    assert not c._thread.is_alive() and not c._stderr_thread.is_alive()


def test_rc1ag_fragmented_and_coalesced_lines_step_and_macro(program, world, tmp_path):
    binary = program(BASE + """
@interrupt(when=lambda: kernel.tick == 1)
def first():
    kernel.state["gov"]["seen"] = kernel.gov["limit"]
    kernel.pause()
""")
    with wire(binary, *initial(world, 3), "--interrupt") as p:
        pid = p.pid
        assert receive(p) == event()
        send(p, b'{"id":90,"cmd":"sta')
        send(p, b'tus"}\r\n{"id":5,"cmd":"pause"}\n')
        status = dict(status="paused", completed_tick=0, control_tick=1, next_macro=0)
        assert receive(p) == dict(id=90, ok=True, value=status)
        assert receive(p) == dict(id=5, ok=True)
        assert command(p, 5, "get", path=["gov"]) == {}
        command(p, 6, "set", path=["gov", "limit"], value=8)
        command(p, 7, "step")
        assert receive(p) == event(0, 1)
        assert command(p, 8, "get", path=["gov", "seen"]) == 8
        command(p, 9, "set", path=["gov", "limit"], value=9)
        command(p, 10, "step")
        assert receive(p) == event(1)
        assert command(p, 11, "get", path=["gov", "limit"]) == 9
        assert p.pid == pid and p.poll() is None
        command(p, 12, "resume")
        result = finish(p)
        assert (result["status"], result["ticks"], result["tick"]) == ("completed", 3, 4)
        assert [r["tick"] for r in result["reports"]] == [1, 2, 3]
    assert list(tmp_path.iterdir()) == [world]


def test_rc1af_pause_ack_precedes_notification_stop_and_zero_ticks(program, world):
    binary = program()
    with wire(binary, *initial(world, 0), "--interrupt") as p:
        result = finish(p)
        assert result["ticks"] == 0 and result["status"] == "completed"
    # The exact tick depends on when the request arrives. The ordering must not.
    args = [*initial(world, 100_000), "--reports", "off", "--hashes", "off"]
    with wire(binary, *args) as p:
        send(p, b'{"id":1,"cmd":"resume"}\n{"id":2,"cmd":"pause"}\n')
        refused = receive(p)
        assert refused["id"] == 1 and refused["error"]["code"] == "INVALID_STATE"
        assert receive(p) == dict(id=2, ok=True)
        notification = receive(p)
        completed = notification["completed_tick"]
        assert notification == event(completed)
        command(p, 3, "pause")
        command(p, 4, "stop")
        result = finish(p)
        assert result["ticks"] == completed and result["status"] == "terminated"
    with wire(binary, *args) as p:
        command(p, 1, "stop")
        assert finish(p)["status"] == "terminated"


def test_rc1eg_final_save_and_backwards_compatibility(program, world, tmp_path):
    binary = program()
    args = initial(world, 2)
    for cmd in ("resume", "stop"):
        target = tmp_path / cmd
        with wire(binary, *args, "--interrupt", "--save", target) as p:
            assert receive(p) == event() and not target.exists()
            command(p, 1, cmd)
            result = finish(p)
        saved = read(target)
        if cmd == "stop":
            assert result["status"] == "terminated"
            assert saved["control_tick"] == 1 and saved["next_macro"] == 0
        else:
            assert result["status"] == "completed"
            assert saved["tick"] == 3 and "control_tick" not in saved
    assert "control-stdin" in execute(binary, *args, "--interactive", "--control-stdin", fail=True)
    legacy = tmp_path / "legacy"
    old = execute(binary, *args, "--interrupt", "--save", legacy)
    assert old["status"] == "paused" and read(legacy)["completed_tick"] == 0
    assert execute(binary, "--load", legacy, "--ticks", 2) == execute(binary, *args)
    prior = subprocess.run([binary, *initial(world, 100_000), "--control-stdin",
                            "--reports", "off", "--hashes", "off", "--save", legacy],
                           input=b"interrupt\n", capture_output=True, timeout=20, check=True)
    old = json.loads(prior.stdout)
    assert old["status"] == "paused" and old["ticks"] == read(legacy)["completed_tick"]


@pytest.mark.parametrize("disconnect", ["stdin", "partial", "stdout"])
def test_rc1f_standalone_broken_pipes_are_not_stop(program, world, tmp_path, disconnect):
    target = tmp_path / "auto"
    with wire(program(), *initial(world), "--interrupt", "--save", target) as p:
        assert receive(p) == event()
        if disconnect == "stdout":
            p.stdout.close()
            send(p, b'{"id":1,"cmd":"status"}\n')
        else:
            if disconnect == "partial":
                send(p, b'{"id":1,"cmd":"resume"}')
            p.stdin.close()
        assert p.wait(timeout=10) == 3
        assert b"CONTROL_IO" in p.stderr.read()
        if disconnect != "stdout":
            assert p.stdout.read() == b""
    assert not target.exists()


@pytest.mark.parametrize("pipe", ["stdin", "stdout"])
def test_rc1f_driver_reports_connection_error_and_reaps(program, world, tmp_path, pipe):
    target = tmp_path / "auto"
    with attached(program(), *initial(world), "--interrupt", "--save", target) as c:
        paused(c)
        getattr(c._process, pipe).close()
        with pytest.raises(ConnectionError):
            c.get(WATER)
        with pytest.raises(ConnectionError):
            c.wait()
        closed(c)
        assert not target.exists()


def test_rc1j_raw_units_and_rounding(program):
    with wire(program(), "--load", CHECKPOINT, "--ticks", 1, "--interrupt", "--units", "actual") as p:
        assert receive(p) == event(1)
        assert command(p, 1, "get_many", paths=[B, A, B]) == ["60.00", "57.50", "60.00"]
        for value, expected in [(2.675, "2.67"), ("2.675", "2.68"), (dict(num=107, den=40), "2.68")]:
            command(p, 2, "set", path=A, value=value)
            assert command(p, 3, "get", path=A) == expected
        command(p, 4, "stop")
        assert finish(p)["status"] == "terminated"


def test_rc1k_two_round_trips_and_one_unchanged_lookup(program, world):
    paths = [["gov", f"k{i}"] for i in range(10_000)]
    with wire(program(), *initial(world, 1), "--interrupt", "--hashes", "off", "--reports", "off") as p:
        assert receive(p) == event()
        assert command(p, 1, "get", path=WATER) == 0
        command(p, 2, "set_many", items=[dict(path=path, value=i) for i, path in enumerate(paths)])
        assert command(p, 3, "get", path=WATER) == 0
        assert command(p, 4, "get_many", paths=paths[::-1]) == list(range(9999, -1, -1))
        command(p, 5, "resume")
        result = finish(p)
        assert result["ticks"] == 1 and not result["reports"] and not result["state_hash"]


def test_rc1dk_driver_round_trips_and_denied_callback_access(program, world):
    with attached(program(), *initial(world, 1), "--interrupt") as c:
        paused(c)
        view = c.state["gov"]
        paths = [["gov", f"k{i}"] for i in range(10_000)]
        before = c._channel._id
        c.set_many(list(zip(paths, range(10_000))))
        assert c.get_many(paths[::-1]) == list(range(9999, -1, -1))
        assert c._channel._id == before + 2

        def attempt():
            with pytest.raises(ControlError, match="ACCESS_DENIED"):
                c.get(WATER)
            with pytest.raises(ControlError, match="ACCESS_DENIED"):
                view["k0"] = 10

        @interrupt(when=lambda: True)
        def inspect():
            attempt()
            kernel.run()

        def trade():
            attempt()
            return [], [], []

        r = TickRunner({"path": world}, dict(market=trade), mode="market", runtime="hot",
                       macros=[inspect], seed=42)
        assert r.step()["tick"] == 1
        assert c._channel._id == before + 2 and view["k0"] == 0
        c.resume()
        assert c.wait()["ticks"] == 1


@pytest.mark.parametrize("actual", [False, True])
def test_rc1bej_atomic_batch_across_engines(program, tmp_path, actual):
    binary = program()
    source = tmp_path / "source"
    source.write_bytes(CHECKPOINT.read_bytes())
    branch, end = tmp_path / "branch", tmp_path / "end"
    policy = dict(allocate=allocate, admit=admit)
    unit = lambda n: Fraction(n, 100) if actual else n
    updates = [(A, unit(5700)), (A, unit(5650)), (B, unit(6100))]
    with attached(binary, "--load", source, "--ticks", 1, "--interrupt", "--save", end, actual=actual) as c:
        paused(c, 1)
        assert c.get_many([B, A, B]) == [unit(6000), unit(5750), unit(6000)]
        if actual:
            assert type(c.get(A)) is Fraction
            for x, expected in [(2.675, 267), (Decimal("2.675"), 268), (Fraction(107, 40), 268)]:
                c.set(A, x)
                assert c.get(A) == unit(expected)
        assert c.set_many([]) is None and c.get_many([]) == []
        c.set(A, unit(5650))
        assert c.get_many([A, B, ["mi", "2"], ["gi", "entities", "3", "cash"]]) == [
            unit(5650), unit(6000), unit(246), unit(5563)]
        with pytest.raises(ControlError, match="VALIDATION_FAILED"):
            c.resume()
        for path, value, reason in [(B, -1, "INVALID_VALUE"), (["ledger", "rows", 99], [], "INVALID_PATH"),
                                    (B, "1e30" if actual else 10**30, "INVALID_VALUE")]:
            with pytest.raises(ControlError) as exc:
                c.set_many([(A, unit(5600)), (path, value), (B, unit(6150))])
            assert (exc.value.code, exc.value.tick, exc.value.index, exc.value.path) == (reason, 2, 1, path)
            assert c.get_many([A, B]) == [unit(5650), unit(6000)]
        with pytest.raises(ControlError, match="INVALID_PATH") as exc:
            c.get_many([A, ["book", "missing"]])
        assert exc.value.index == 1 and exc.value.path == ["book", "missing"]
        c.set_many([(["gov"], {"a": 1}), (["gov", "a"], 2)])
        assert c.get(["gov"]) == {"a": 2}
        c.set(["gov"], {})
        c.set_many(updates)
        assert c.get_many([B, A, B]) == [unit(6100), unit(5650), unit(6100)]
        with pytest.raises(ControlError, match="SAVE_FAILED"):
            c.save(source)
        assert source.read_bytes() == CHECKPOINT.read_bytes()
        c.save(branch)
        paused(c, 1)
        saved = read(branch)
        assert set(saved) == {"completed_tick", "control_tick", "next_macro", "applied_switch", "state"}
        rows = saved["state"]["ledger"]["rows"]
        assert [rows[e][0]["bal"][0] for e in (3, 6)] == [5650, 6100]
        c.resume()
        assert c.wait()["ticks"] == 1
    hot = TickRunner.resume(branch, 2, policy)
    assert hot.ledger_of(6)[0]["hold"] == 6350 and hot.engine.settled_count(6) == 1
    assert end.read_bytes() == hot.engine.snapshot().encode()
    # Change engines and units at the opposite end of the same P0 handoff.
    other = TickRunner.load(source, policy, units="actual" if actual else "storage")
    other.interrupt()
    control = other.run(1, interactive=True)
    paused(control, 1)
    control.set_many(updates)
    control.save(tmp_path / "hot")
    control.resume()
    assert control.wait()["ticks"] == 1
    execute(binary, "--load", tmp_path / "hot", "--ticks", 1, "--save", tmp_path / "native")
    assert (tmp_path / "native").read_bytes() == end.read_bytes() == other.engine.snapshot().encode()


def test_rc1bc_repair_an_incomplete_macro_edit_in_place(program, tmp_path):
    binary = program(BASE + """
@interrupt(when=lambda: kernel.tick == 2)
def first():
    cash = kernel.state["ledger"]["rows"][3][0]["bal"]
    cash[0] = cash[0] - 100
    kernel.pause()

@interrupt(when=lambda: kernel.tick == 2)
def second():
    kernel.state["gov"]["seen"] = kernel.state["ledger"]["rows"][6][0]["bal"][0]
    kernel.run()
""")
    end = tmp_path / "end"
    with attached(binary, "--load", CHECKPOINT, "--ticks", 1, "--save", end) as c:
        paused(c, 1, 1)
        assert c.get_many([A, B]) == [5650, 6000]
        with pytest.raises(ControlError, match="VALIDATION_FAILED"):
            c.resume()
        paused(c, 1, 1)
        assert c.get_many([A, B, ["gov"]]) == [5650, 6000, {}]
        c.set(B, 6100)
        c.resume()
        assert c.wait()["ticks"] == 1
    state = read(end)
    assert state["gov"]["seen"] == 6100
    assert state["ledger"]["rows"][6][0]["bal"][0] == 6350


def test_rc1b_policy_schedule_market_seed_are_independent(program):
    with attached(program(), "--load", CHECKPOINT, "--ticks", 1, "--interrupt") as c:
        paused(c, 1)
        before = read(CHECKPOINT)
        paths = [["gov", "limit"], ["next_allocation"], ["mi", "2"], ["seed"]]
        c.set_many(list(zip(paths, [8, 32, 245, 43])))
        assert c.get_many(paths) == [8, 32, 245, 43]
        assert c.get_many([["gi"], ["history"]]) == [before["gi"], before["history"]]
        c.set_many([([name], before[name]) for name in ("gov", "next_allocation", "mi", "seed")])
        assert c.get([]) == before
        c.resume()
        assert c.wait()["state_hash"] == HASHES[1:]


def test_rc1cf_recoverable_wire_errors_and_watermark(program, tmp_path):
    source = "from ese import kernel, decide\n" + "\n".join(getsource(f) for f in (schedule, market, admit))
    binary = program(source)
    bad, good, log = (tmp_path / name for name in ("invalid", "valid", "reports"))
    with wire(binary, "--load", MARKET_CHECKPOINT, "--ticks", 9, "--interrupt", "--log", log) as p:
        assert receive(p) == event(1)
        for line, request_id in [(b"{", None), (b'{"id":0,"cmd":"WAIT"}', 0),
                                 (b'{"id":1,"cmd":"resume","extra":0}', 1),
                                 (b'{"id":2,"cmd":"resume","cmd":"status"}', 2),
                                 (b'{"id":3,"id":4,"cmd":"step"}', None),
                                 (b'{"id":true,"cmd":"status"}', None)]:
            send(p, line + b"\n")
            reply = receive(p)
            assert reply["id"] == request_id and reply["ok"] is False
            assert reply["error"]["code"] == "INVALID_COMMAND" and reply["error"]["tick"] == 2
        command(p, 5, "set", path=WATER, value=0)
        command(p, 6, "save", path=str(bad))
        assert read(bad)["state"]["book"]["next_id"] == 0
        for cmd in ("resume", "step"):
            send(p, json.dumps(dict(id=7, cmd=cmd)).encode() + b"\n")
            reply = receive(p)
            assert reply["id"] == 7 and reply["ok"] is False
            error = reply["error"]
            assert (error["code"], error["tick"], error["path"]) == ("VALIDATION_FAILED", 2, WATER)
            assert error["message"] and command(p, 8, "get", path=WATER) == 0
            assert command(p, 9, "status") == dict(status="paused", completed_tick=1, control_tick=2, next_macro=0)
            assert log.read_bytes() == b""
        command(p, 10, "set", path=WATER, value=1)
        command(p, 11, "save", path=str(good))
        command(p, 12, "resume")
        result = finish(p)
    assert result["ticks"] == 9 and result["state_hash"][-1] == MARKET_END
    assert [json.loads(b)["tick"] for b in log.read_bytes().splitlines()] == list(range(2, 11))
    assert "book.next_id" in execute(binary, "--load", bad, "--ticks", 9, fail=True)
    assert execute(binary, "--load", good, "--ticks", 9)["state_hash"] == result["state_hash"]

    with attached(binary, "--load", MARKET_CHECKPOINT, "--ticks", 2, "--interrupt") as c:
        paused(c, 1)
        view = c.state["book"]
        c.set(["gov", "limit"], 8)
        view["next_id"] = 0
        with pytest.raises(ControlError, match="VALIDATION_FAILED") as err:
            c.resume()
        assert err.value.path == WATER and view["next_id"] == 0
        view["next_id"] = 1
        c.step()
        paused(c, 2)
        assert [o["order_id"] for o in c.get(["book", "orders"])] == [0, 1]
        assert c.get(["gov", "limit"]) == 8
        with pytest.raises(ControlError, match="ACCESS_DENIED"):
            view["next_id"] = 3
        c.stop()
        assert c.wait()["status"] == "terminated"


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_rc1gh_one_hundred_ticks_no_changes_and_p0_exchange(program, mode, world, tmp_path):
    def native(binary, path, interactive=False):
        return run(world={"path": world}, seed=42, ticks=100, mode=mode, strategies=binary,
                   runtime="compiled", hashes=True, reports=True, log=tmp_path / path, interactive=interactive)

    binary = program()
    reference = native(binary, "normal")
    with owned(native(binary, "quiet", interactive=True)) as c:
        assert isinstance(c, RunControl)
        assert c.wait() == reference
        closed(c)

    binary = program(BASE + """
@interrupt(when=lambda: kernel.tick in (1, 11, 51))
def hold():
    kernel.pause()
""")

    @interrupt(when=lambda: kernel.tick in (1, 11, 51))
    def hold():
        kernel.pause()

    strategy = dict(market=market, allocate=lambda: 1, kind=str)
    hot = run(world={"path": world}, seed=42, ticks=100, mode=mode, runtime="hot", hashes=True,
              reports=True, strategies=strategy, macros=[hold], log=tmp_path / "hot", interactive=True)
    with owned(native(binary, "paused", interactive=True)) as c:
        pid = c._process.pid
        for t in (1, 11, 51):
            paused(c, t - 1, 1)
            paused(hot, t - 1, 1)
            assert c._process.pid == pid and c._process.poll() is None
            assert c.get([]) == hot.get([])
            if t == 51:
                c.save(tmp_path / "native-p0")
                hot.save(tmp_path / "hot-p0")
                assert read(tmp_path / "native-p0") == read(tmp_path / "hot-p0")
            c.resume()
            hot.resume()
        assert c.wait() == c.wait() == reference
        assert json.loads(json.dumps(hot.wait())) == reference
        closed(c)
    assert all((tmp_path / name).read_bytes() == (tmp_path / "normal").read_bytes()
               for name in ("quiet", "paused", "hot"))
    tail = reference["state_hash"][50:]
    restored = TickRunner.resume(tmp_path / "native-p0", 100, strategy, macros=[hold], hashes=True)
    assert restored.state_hash == tail
    assert execute(binary, "--load", tmp_path / "hot-p0", "--ticks", 50)["state_hash"] == tail
    broken = read(tmp_path / "hot-p0")
    del broken["state"]["mode"]
    corrupt = tmp_path / "missing-mode"
    corrupt.write_text(json.dumps(broken), encoding="utf8")
    assert "mode" in execute(binary, "--load", corrupt, "--ticks", 1, fail=True)
    with pytest.raises(ValueError, match="mode"):
        TickRunner.load(corrupt, strategy)


def test_rc1ae_periodic_checkpoints_and_resuming_at_the_third_macro(program, world, tmp_path):
    binary = program(BASE + """
@interrupt(when=lambda: kernel.tick == 11)
def first():
    kernel.state["gov"]["trace"] = 1
    kernel.run()

@interrupt(when=lambda: kernel.tick == 11)
def second():
    kernel.state["gov"]["trace"] = kernel.gov["trace"] * 10 + 2
    kernel.pause()

@interrupt(when=lambda: kernel.tick == 11)
def third():
    kernel.state["gov"]["trace"] = kernel.gov["trace"] * 10 + 3
    kernel.run()
""")
    periodic, branch, log, moves = (tmp_path / name for name in ("periodic", "branch", "log", "moves"))
    args = [*initial(world), "--checkpoint", periodic, "--checkpoint-every", 5, "--log", log, "--moves", moves]
    with attached(binary, *args) as c:
        paused(c, 10, 2)
        assert read(periodic)["tick"] == 11
        assert c.get(["gov", "trace"]) == 12
        before = [f.read_bytes() for f in (periodic, log, moves)]
        queries = [["mi"], ["gi"], ["seed"], ["seq"]]
        values = c.get_many(queries)
        c.save(branch)
        assert c.get_many(queries) == values
        assert before == [f.read_bytes() for f in (periodic, log, moves)]
        assert read(branch)["next_macro"] == 2
        paused(c, 10, 2)
        for completed in range(11, 16):
            c.step()
            paused(c, completed)
        assert read(periodic)["tick"] == 16
        fifteen = periodic.read_bytes()
        c.resume()
        result = c.wait()
    assert result["ticks"] == 20 and result["reports"] == []
    assert [json.loads(b)["tick"] for b in log.read_bytes().splitlines()] == list(range(1, 21))
    assert read(periodic)["tick"] == 21 and read(periodic)["gov"]["trace"] == 123
    due = tmp_path / "restored"
    partial = execute(binary, "--load", branch, "--ticks", 5, "--checkpoint", due, "--checkpoint-every", 5)
    assert due.read_bytes() == fifteen and partial["ticks"] == 5
    resumed = execute(binary, "--load", branch, "--ticks", 10, "--checkpoint", due, "--checkpoint-every", 5)
    assert resumed["ticks"] == 10 and due.read_bytes() == periodic.read_bytes()
    # The P0 image includes macro edits made after the periodic hash at tick 10.
    assert resumed["state_hash"][1:] == result["state_hash"][11:]


SWITCH = """
from ese import kernel, decide, interrupt

def submit(plan):
    plan.goods[1].add(seller_id=3, buyer_id=4, good_id=3, qty=1, price=2)
    plan.goods[4].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=3)
    plan.loans[4].add(seller_id=3, buyer_id=4, good_id=0, qty=3, price=0, duration=10)
    plan.employment[4].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)
    plan.layoffs[4].add(entity_id=4, count=1)
    plan.production[4].add(entity_id=4, recipe=8, batches=1)

@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.tick == 1:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=3, price_min=1, price_max=1, deleted_at=10)
        plan.goods_orders[4].add(seller_id=3, good_id=2, qty=1, price_min=1, price_max=1, deleted_at=10)
        if kernel.mode == "market":
            submit(plan)
    if kernel.tick == 2:
        plan.cancels[5].add(entity_id=3, order_id=subjects[3]["orders"][0]["order_id"])
    return plan, 1

def allocate():
    if kernel.tick == 1:
        submit(kernel.plan)
    return 1

def market():
    return [], [], []

def admit(fill):
    return True

@interrupt(when=lambda: kernel.tick == 3)
def inspect_policy():
    kernel.state["gov"]["seen"] = kernel.gov["limit"]
    kernel.run()
"""


@pytest.mark.parametrize("mode,target", [("market", "allocate"), ("allocate", "market")])
@pytest.mark.parametrize("pending", ["keep", "cancel"])
def test_rc1d_switch_discards_orders_preserves_delivery_and_scopes(program, mode, target, pending, tmp_path):
    data = model()
    data["holdings"].append((3, 3, 1))
    path = tmp_path / "initial"
    build_world(data).write(str(path))
    final = tmp_path / "final"
    with attached(program(SWITCH), *initial(path, 5, mode), "--interrupt", "--save", final) as c:
        paused(c)
        c.step()
        paused(c, 1)
        c.step()
        paused(c, 2)
        assert set(c.get(["schedule", "requests"])) == {"4", "5"}
        orders = c.get(["book", "orders"])
        assert sorted(o["status"] for o in orders) == ["Filled", "Open"]
        filled = [o for o in orders if o["status"] == "Filled"]
        queues = c.get(["schedule", "queues"])
        assert all(queues["4"][q] for q in ("goods", "loans", "employment", "layoffs", "production"))
        c.set(["gov", "limit"], 8)
        with pytest.raises(ControlError, match="INVALID_COMMAND"):
            c.switch(target)
        assert c.get(["mode"]) == mode
        c.switch(target, pending=pending)
        c.switch(target, pending=pending)
        assert c.get(["mode"]) == target
        assert c.get(["book", "orders"]) == filled and c.get(["schedule", "requests"]) == {}
        assert c.get(["schedule", "queues"]) == (queues if pending == "keep" else {})
        c.resume()
        result = c.wait()
    assert read(final)["gov"]["seen"] == 8
    assert result["mode"] == target and result["tick"] == 6
    assert result["reports"][3]["proposed"] == (3 if pending == "keep" else 0)
    assert result["reports"][4]["cleared_past"] == [filled[0]["order_id"]]


def test_rc1df_switch_conflict_or_strategy_failure_does_not_look_like_eof(program, world, tmp_path):
    code = BASE.replace("return [], [], []", "return 1 // (kernel.tick - 1), [], []")
    binary = program(code)
    for conflict in (True, False):
        saved, final = tmp_path / "valid", tmp_path / "failed"
        with attached(binary, *initial(world), "--interrupt", "--save", final) as c:
            paused(c)
            c.save(saved)
            before = saved.read_bytes()
            if conflict:
                c.switch("allocate", pending="keep")
                with pytest.raises(ValueError, match="tick=1 P0.*冲突"):
                    c.switch("market", pending="keep")
            else:
                c.resume()
            for command in (c.wait, c.status):
                with pytest.raises(ValueError, match="tick=1 P0" if conflict else "tick=1 P3.2.*除零"):
                    command()
            closed(c)
            assert c._process.returncode not in (0, 3)
            assert saved.read_bytes() == before and not final.exists()


def test_rc1i_pause_and_stop_in_same_function_terminate_and_conflict(program, world, tmp_path):
    saved, ended = tmp_path / "macro", tmp_path / "end"
    source = BASE + f"""
@interrupt(when=lambda: True)
def control():
    if kernel.tick == 101:
        kernel.pause()
    elif kernel.tick == 501:
        kernel.save_as({str(saved)!r})
        kernel.stop()
    else:
        kernel.run()

@interrupt(when=lambda: True)
def record():
    kernel.state["gov"]["seen"] = kernel.tick
    kernel.run()

@terminate(when=lambda: kernel.tick == 502)
def finish():
    kernel.state["gov"]["done"] = 1
"""
    binary = program(source)
    with owned(run(world=small().build().world, strategies=binary, seed=42, ticks=600, mode="market",
                   runtime="compiled", interactive=True, reports=False, hashes=False)) as c:
        paused(c, 100, 1)
        assert c.get(["gov", "seen"]) == 100
        c.resume()
        result = c.wait()
        assert (result["ticks"], result["tick"], result["status"]) == (500, 501, "terminated")
        c.stop()
        with pytest.raises(ControlError, match="INVALID_STATE"):
            c.resume()
        closed(c)
    data = read(saved)
    assert (data["completed_tick"], data["control_tick"], data["next_macro"]) == (500, 501, 1)
    assert data["state"]["gov"]["seen"] == 500
    execute(binary, "--load", saved, "--ticks", 1, "--save", ended)
    assert read(ended)["gov"]["seen"] == 501
    with attached(binary, "--load", saved, "--ticks", 2, "--save", ended) as c:
        result = c.wait()
        assert (result["ticks"], result["tick"], result["status"]) == (1, 502, "terminated")
    assert read(ended)["state"]["gov"] == {"seen": 502, "done": 1}

    forbidden = tmp_path / "conflict"
    conflict = program(BASE + f"""
@interrupt(when=lambda: True)
def conflict():
    kernel.save_as({str(forbidden)!r})
    kernel.pause()
    kernel.stop()
""")
    with attached(conflict, *initial(world, 1), "--save", tmp_path / "output") as c:
        with pytest.raises(ValueError, match="tick=1 P0.*冲突"):
            c.wait()
        assert c._process.returncode not in (0, 3)
        assert not forbidden.exists() and not (tmp_path / "output").exists()
