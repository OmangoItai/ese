"""RC1h、k。运行一次，分别输出热替换和原生 Release 的 JSON 计时记录。"""
from contextlib import contextmanager
import ctypes as ct
from hashlib import sha256
from inspect import getsource
import json
import os
from pathlib import Path
from statistics import median
from subprocess import PIPE, Popen, run
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns, sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ese"))
from driver.ese_driver import interrupt, kernel
from driver.tick_runner import TickRunner
from ese.compiler.adapter import generate_native
from ese.loader import World


def market():
    return [], [], []


def allocate():
    return 1


@interrupt(when=lambda: kernel.tick in (1, 11, 51))
def hold():
    kernel.pause()


def compile_runner(project, pauses):
    source = "from ese import kernel, interrupt\n" + getsource(market) + getsource(allocate)
    if pauses:
        source += getsource(hold.body)
    generate_native(source, project)
    if not (project / "Cargo.lock").exists():
        run(["cargo", "generate-lockfile", "--offline"], cwd=project, check=True)
    run(["cargo", "build", "--release", "--offline", "--locked", "--target-dir", "target"],
        cwd=project, check=True)
    return project / "target/release" / ("ese_strategy.exe" if os.name == "nt" else "ese_strategy")


class Memory(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("faults", ct.c_uint32), ("peak", ct.c_size_t),
                ("rss", ct.c_size_t), ("rest", ct.c_size_t * 6)]


def usage(child):
    """CPU ns, working set and its high-water mark of the process holding the world."""
    if sys.platform == "win32":
        handle = ct.c_void_p(int(child._handle) if child else -1)
        memory = Memory()
        memory.size = ct.sizeof(memory)
        times = [ct.c_uint64() for _ in range(4)]
        if not ct.windll.kernel32.GetProcessTimes(handle, *(ct.byref(t) for t in times)):
            raise ct.WinError()
        if not ct.windll.psapi.GetProcessMemoryInfo(handle, ct.byref(memory), memory.size):
            raise ct.WinError()
        return (times[2].value + times[3].value) * 100, memory.rss, memory.peak
    if sys.platform.startswith("linux"):
        proc = Path("/proc") / (str(child.pid) if child else "self")
        fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        cpu = (int(fields[11]) + int(fields[12])) * 10**9 // os.sysconf("SC_CLK_TCK")
        memory = {line.split(":")[0]: int(line.split()[1]) * 1024
                  for line in (proc / "status").read_text().splitlines() if line.startswith("Vm")}
        return cpu, memory["VmRSS"], memory["VmHWM"]
    return (None if child else process_time_ns()), None, None


class Wire:
    """Count actual UTF-8 bytes including LF. Final result bytes are separate."""

    def __init__(self, child):
        self.child = child
        self.trips = self.sent = self.received = self.final = 0

    def counts(self):
        return self.trips, self.sent, self.received

    def read(self):
        line = self.child.stdout.readline()
        assert line.endswith(b"\n"), line[:120]
        reply = json.loads(line)
        if reply.get("event") == "result" or "status" in reply:
            self.final += len(line)
        else:
            self.received += len(line)
        return reply

    def call(self, cmd, **fields):
        self.trips += 1
        data = json.dumps(dict(id=self.trips, cmd=cmd, **fields), separators=(",", ":")).encode() + b"\n"
        self.sent += len(data)
        self.child.stdin.write(data)
        self.child.stdin.flush()
        reply = self.read()
        assert reply["id"] == self.trips and reply["ok"], reply
        return reply.get("value")

    def finish(self, interactive):
        reply = self.read()
        assert self.child.wait(timeout=10) == 0 and not self.child.stdout.read()
        if interactive:
            assert reply["event"] == "result"
            return reply["result"]
        return reply


@contextmanager
def native(program, path, mode, ticks, interactive, *extra):
    args = [program, "--world", path, "--seed", "42", "--mode", mode, "--ticks", str(ticks),
            "--reports", "off", "--hashes", "off", *extra]
    if interactive:
        args.append("--interactive")
    with Popen(args, stdin=PIPE, stdout=PIPE) as process:
        try:
            yield Wire(process)
        finally:
            if process.poll() is None:
                process.kill()


def hot(world, mode, pauses=False):
    return TickRunner(world, dict(market=market, allocate=allocate), macros=[hold] if pauses else (),
                      mode=mode, runtime="hot", seed=42, reports=False, hashes=False)


def hundred(world, path, program, mode, case):
    active = case != "plain"
    stops = (1, 11, 51) if case == "paused" else ()
    hot_samples = []
    end = None
    for _ in range(5):
        runner = hot(world, mode, bool(stops))
        start = perf_counter_ns()
        if active:
            control = runner.run(100, interactive=True)
            for tick in stops:
                assert control.wait()["control_tick"] == tick
                control.resume()
            assert control.wait()["ticks"] == 100
        else:
            assert runner.run(100) == []
        hot_samples.append(perf_counter_ns() - start)
        assert runner.completed == 100
        snapshot = runner.engine.snapshot().encode()
        assert end is None or snapshot == end
        end = snapshot

    def execute(*extra):
        with native(program, path, mode, 100, active, *extra) as wire:
            for tick in stops:
                event = wire.read()
                assert event["event"] == "paused" and event["control_tick"] == tick
                wire.call("resume")
            result = wire.finish(active)
            assert result["ticks"] == 100 and not result["state_hash"] and not result["reports"]
            assert wire.trips == len(stops)
            return wire

    # Include CLI startup and exit. Re-run with --save only outside the timed path.
    native_samples = []
    for _ in range(5):
        start = perf_counter_ns()
        wire = execute()
        native_samples.append(perf_counter_ns() - start)
    saved = path.with_name(f"{mode}-{case}.json")
    execute("--save", saved)
    assert saved.read_bytes() == end
    print(json.dumps(dict(case=case, mode=mode, hot_ns=median(hot_samples), native_ns=median(native_samples),
                          hot_samples_ns=hot_samples, native_samples_ns=native_samples, wakes=len(stops),
                          trips=wire.trips, sent=wire.sent, received=wire.received, result=wire.final,
                          sha256=sha256(end).hexdigest())), flush=True)
    return end


def commands(control, wire, target, batch):
    paths = [["gov", f"k{i}"] for i in range(10_000)]
    items = [dict(path=p, value=i) if wire else (p, i) for i, p in enumerate(paths)]
    reverse = paths[::-1]
    # Storage mode, with only unscaled gov and book.next_id in the local requests.
    data = dict(runtime="compiled" if wire else "hot", case="batch" if batch else "single",
                units="storage", fixed_fields=0, values=len(paths))
    child = wire.child if wire else None

    def call(cmd, **fields):
        return wire.call(cmd, **fields) if wire else getattr(control, cmd)(*fields.values())

    def measure(name, fn):
        before = wire.counts() if wire else (0, 0, 0)
        start = perf_counter_ns()
        value = fn()
        ns = perf_counter_ns() - start
        after = wire.counts() if wire else before
        trips, sent, received = (b - a for a, b in zip(before, after))
        data[name] = dict(ns=ns, trips=trips, sent=sent, received=received)
        return value

    assert call("get", path=["gov"]) == {}
    cpu, data["rss_before"], _ = usage(child)
    measure("idle", lambda: sleep(1))
    now, data["rss_idle"], _ = usage(child)
    data["idle_cpu_ns"] = now - cpu if cpu is not None else None

    def single():
        return call("get", path=["book", "next_id"])

    def write():
        if batch:
            call("set_many", items=items)
        else:
            for i, path in enumerate(paths):
                call("set", path=path, value=i)

    assert measure("before", single) == 0
    measure("write", write)
    assert measure("after", single) == 0
    result = measure("read", lambda: call("get_many", paths=reverse) if batch
                     else [call("get", path=p) for p in reverse])
    assert result == list(reversed(range(len(paths))))
    expected = 1 if batch else len(paths)
    assert data["write"]["trips"] == data["read"]["trips"] == (expected if wire else 0)
    _, data["rss_after"], data["peak_rss"] = usage(child)
    state = measure("export", lambda: call("get", path=[]))
    measure("save", lambda: call("save", path=str(target)))
    assert json.loads(target.read_bytes())["state"] == state
    _, _, data["peak_with_save"] = usage(child)
    measure("wake", lambda: call("resume"))
    result = wire.finish(True) if wire else control.wait()
    assert result["ticks"] == 1 and not result["reports"] and not result["state_hash"]
    print(json.dumps(data), flush=True)


def main(root):
    draft = World.preset("small", version=1, seed=42, precision=2, rate_precision=6)
    world, path = draft.build().world, draft.export(root / "world.bin")
    program = compile_runner(root / "strategy", False)
    ends = {}
    for mode in ("market", "allocate"):
        ends[mode] = hundred(world, path, program, mode, "plain")
        assert hundred(world, path, program, mode, "quiet") == ends[mode]
    for batch in (True, False):
        runner = hot(world, "market")
        runner.interrupt()
        control = runner.run(1, interactive=True)
        assert control.wait()["control_tick"] == 1
        commands(control, None, root / "hot.json", batch)
        with native(program, path, "market", 1, True, "--interrupt") as wire:
            assert wire.read()["control_tick"] == 1
            commands(None, wire, root / "native.json", batch)
    program = compile_runner(root / "strategy", True)
    for mode in ends:
        assert hundred(world, path, program, mode, "paused") == ends[mode]


if __name__ == "__main__":
    if not __debug__:
        sys.exit("请勿关闭 Python 断言")
    with TemporaryDirectory() as folder:
        main(Path(folder))
