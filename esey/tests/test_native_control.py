"""P4.5 / P5.9。用真实进程核对驻留、读档分支与暂停位置。"""
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import json
import re
from threading import Event
from time import monotonic

import pytest

from driver.native_control import NativeControl
from ese.compiler import adapter
from esey import Experiment
from esey_fixtures.experiment import blank, world


def test_y10_y11_y14_two_pauses_and_branch(tmp_path):
    w = world()

    def attach(exp):
        exp.market(blank)

        @exp.ese
        def inspect(ese, ctx):
            if ctx.tick == 101:
                ese.pause()

        @exp.ese
        def observe(ese, ctx):
            if ctx.tick == 101 and ctx.gov["quota"] == 7:
                return ese.pause()

    x = Experiment(w)
    attach(x)
    paused = x.run(120, runtime="compiled", seed=42, reports=True)
    assert (paused.status, paused.ticks, paused.tick, paused.mode) == ("paused", 100, 101, "market")
    process = x._active.runner._process
    assert process.poll() is None
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(RuntimeError):
        x.run(1)
    with pytest.raises(ValueError):
        x.switch("central", pending="keep")
    first = x.world
    mill, buyer = first["卖方"], first["买方"]
    assert [e.id for e in first.label("工业")] == [3, 4]
    assert [e.id for e in first] == [1, 2, 3, 4]
    buyer.money -= Fraction(1, 4)
    assert buyer.money == Fraction(3999, 4) and mill.money == 0
    mill.money += Fraction(1, 4)
    mill.stock["钢"] -= 1
    buyer.stock[2] = 1
    assert first.state["gi"]["entities"]["4"]["cash"] == 1000
    first.state["gov"]["quota"] = 7
    saved = tmp_path / "at-101"
    x.save(saved)
    contents = saved.read_bytes()
    assert json.loads(contents)["next_macro"] == 1
    x.pause()
    again = x.resume()
    assert (again.status, again.ticks, again.tick) == ("paused", 100, 101)
    assert x._active.runner._process is process and process.poll() is None
    assert x.world[3].money == Fraction(1, 4) and x.world[4].stock[2] == 1
    with pytest.raises(PermissionError):
        mill.money = 1

    # 同一线程编译另一个实验，老进程与两份名册仍各自独立。
    branch = Experiment.from_snapshot(saved, roster=w.roster())
    attach(branch)
    other = branch.run(20, runtime="compiled", reports=True)
    assert (other.status, other.ticks, other.tick) == ("paused", 0, 101)
    assert list(other.reports) == []
    branch.world.state["gov"]["quota"] = 9
    assert x.world.state["gov"]["quota"] == 7
    assert branch._active.runner._process.pid != process.pid
    tail = branch.resume()
    assert (tail.status, tail.ticks, tail.tick) == ("completed", 20, 121)
    assert saved.read_bytes() == contents
    done = x.resume()
    assert (done.status, done.ticks, done.tick) == ("completed", 120, 121)
    assert process.poll() == 0
    assert [r.tick for r in paused.reports] == list(range(1, 101))
    assert list(again.reports) == list(paused.reports)
    assert list(done.reports)[100:] == list(tail.reports)
    with pytest.raises(RuntimeError):
        x.resume()


def test_y11_external_pause_and_stop_during_native_wait(monkeypatch):
    # 只标记宿主已进入等待。所有命令、通知及退出都经真实控制通道。
    waiting = Event()
    wait = NativeControl.wait

    def observed(control):
        waiting.set()
        return wait(control)

    monkeypatch.setattr(NativeControl, "wait", observed)
    x = Experiment(world())
    x.market(blank)
    with ThreadPoolExecutor(max_workers=1) as worker:
        def request(command):
            if not waiting.wait(120):
                raise TimeoutError("未进入原生等待")
            command()

        future = worker.submit(request, x.pause)
        # 外部线程的等待从构建前开始，避免把 Release 冷构建计入控制超时。
        paused = x.run(100_000, seed=42, runtime="compiled", debug=True)
        future.result()
        assert paused.status == "paused" and paused.tick == paused.ticks + 1
        process = x._active.runner._process
        waiting.clear()
        future = worker.submit(request, x.stop)
        result = x.resume()
        future.result()
        assert result.status == "terminated" and paused.ticks <= result.ticks < 100_000
        assert result.tick == result.ticks + 1 and process.poll() == 0
        x.stop()


def test_y11_external_stop_in_tenth_native_market(monkeypatch, tmp_path):
    # 只给本次生成的 market 加同步点。等真实 stop 应答后再让该轮完成。
    generate = adapter.generate_native
    entered, release = tmp_path / "entered", tmp_path / "release"

    def observed(*args, **kwargs):
        project = generate(*args, **kwargs)
        source = project / "src/program.rs"
        rust = source.read_text(encoding="utf8")
        # C6.2 将变长参数校验留在分发入口，market 函数体只接收 host。
        symbol = re.search(r'(?m)^"market"=>.*\b(f\d+)\(host[,)]', rust)[1]
        start = re.search(rf"(?m)^fn {symbol}\(host:&mut dyn Host,?\)->V \{{", rust)[0]
        assert rust.count(start) == 1
        barrier = """
if matches!(host.call("kernel.tick", vec![], vec![])?, Value::Int(10)) {
    let dir = std::path::Path::new(TEST_DIR);
    std::fs::write(dir.join("entered"), b"").map_err(|e| e.to_string())?;
    let start = std::time::Instant::now();
    while !dir.join("release").exists() {
        if start.elapsed().as_secs() >= 15 { return Err("等待外部终止超时".into()); }
        std::thread::sleep(std::time::Duration::from_millis(5));
    }
}
""".replace("TEST_DIR", json.dumps(tmp_path.as_posix(), ensure_ascii=False))
        source.write_text(rust.replace(start, start + barrier), encoding="utf8")
        return project

    monkeypatch.setattr(adapter, "generate_native", observed)
    x = Experiment(world())
    x.market(blank)
    waiting, finished = Event(), Event()
    wait = NativeControl.wait

    def host_wait(control):
        waiting.set()
        return wait(control)

    monkeypatch.setattr(NativeControl, "wait", host_wait)

    def stop():
        deadline = monotonic() + 120
        try:
            while not (waiting.is_set() and entered.exists()):
                if finished.wait(0.01) or monotonic() >= deadline:
                    raise TimeoutError("未进入第 10 轮 market")
            assert x._active.runner.status()["completed_tick"] == 9
            x.stop()
        finally:
            release.touch()

    with ThreadPoolExecutor(max_workers=1) as worker:
        request = worker.submit(stop)
        try:
            result = x.run(20, seed=42, runtime="compiled", debug=True, reports=True)
        finally:
            finished.set()
        request.result()
    assert (result.status, result.ticks, result.tick) == ("terminated", 10, 11)
    assert [row.tick for row in result.reports] == list(range(1, 11))


def test_y11_y14_stop_at_pause_and_restart():
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def pause(ese, ctx):
        if ctx.tick == 11:
            ese.pause()

    first = x.run(20, seed=42, runtime="compiled", reports=True)
    assert (first.status, first.ticks, first.tick) == ("paused", 10, 11)
    view = x.world.state["book"]
    process = x._active.runner._process
    final = x.stop()
    assert (final.status, final.ticks, final.tick) == ("terminated", 10, 11)
    assert list(final.reports) == list(first.reports)
    assert process.poll() == 0
    with pytest.raises(PermissionError):
        _ = view["next_id"]
    x.stop()
    assert x.run(0, runtime="compiled").tick == 1


def test_y11_y14_disconnected_pause_releases_process_and_views(tmp_path):
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def inspect(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    paused = x.run(3, seed=42, runtime="compiled", reports=True)
    assert (paused.status, paused.tick) == ("paused", 2)
    view = x.world
    checkpoint = tmp_path / "valid"
    x.save(checkpoint)
    before = checkpoint.read_bytes()
    view[3].wage = 1
    process = x._active.runner._process
    process.stdin.close()
    with pytest.raises(ConnectionError, match="CONTROL_IO"):
        x.resume()
    assert process.poll() == 3
    assert checkpoint.read_bytes() == before
    assert [row.tick for row in paused.reports] == [1]
    with pytest.raises(RuntimeError, match="未暂停"):
        _ = x.world
    with pytest.raises(PermissionError):
        _ = view[3]
    with pytest.raises(RuntimeError):
        x.resume()
    assert x.run(1, seed=42).status == "completed"


def test_y14_resumed_error_keeps_original_strategy_location(tmp_path):
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def before_failure(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    @x.decide(entity=3)
    def fail_after_pause(seller, ctx):
        seller.sell(2, 1 // (2 - ctx.tick), price=1)

    log = tmp_path / "report"
    assert x.run(3, runtime="compiled", seed=42, reports=log).ticks == 1
    view = x.world
    process = x._active.runner._process
    # 续跑线程没有编译该程序。错误映射仍应来自此次启动。
    with ThreadPoolExecutor(max_workers=1) as worker:
        with pytest.raises(ValueError, match=r"tick=2 P2\.1.*除零") as exc:
            worker.submit(x.resume).result()
    assert "test_native_control.py" in str(exc.value) and "fail_after_pause" in str(exc.value)
    assert process.poll() not in (None, 0)
    assert [json.loads(line)["tick"] for line in log.read_bytes().splitlines()] == [1]
    with pytest.raises(PermissionError):
        _ = view[3]
    with pytest.raises(RuntimeError):
        x.resume()


def test_y02_debug_requires_compiled_and_bool():
    x = Experiment(world())
    x.market(blank)
    with pytest.raises(ValueError, match="debug"):
        x.run(1, debug=True)
    for runtime in ("hot", "compiled"):
        for value in (0, 1, None, "false"):
            with pytest.raises(TypeError, match="debug"):
                x.run(1, runtime=runtime, debug=value)


def test_y02_native_start_options_and_fresh_runs(tmp_path, monkeypatch):
    from esey import compiled

    x = Experiment(world())
    x.market(blank)
    checkpoint = tmp_path / "start"

    @x.ese
    def capture(ese, ctx):
        if ctx.tick == 1:
            ese.save(path=checkpoint)

    for invalid in (dict(mi_period=0), dict(mi_noise=1.1), dict(gi_noise=0.0000001)):
        with pytest.raises(ValueError):
            x.run(3, runtime="compiled", **invalid)
        assert not checkpoint.exists()

    profiles, snapshots = [], []
    build = compiled.build

    def observed(*args, **kwargs):
        program, remap = build(*args, **kwargs)
        profiles.append(program.parent.name)
        return program, remap

    monkeypatch.setattr(compiled, "build", observed)
    for settings in ({}, dict(seed=0, mi_period=1, mi_noise=0, gi_noise=0,
                              reports=False, log=None, debug=False), dict(debug=True)):
        result = x.run(3, runtime="compiled", **settings)
        assert (result.status, result.tick, result.ticks, result.mode) == (
            "completed", 4, 3, "market")
        assert not list(result.reports)
        snapshots.append(checkpoint.read_bytes())
        checkpoint.unlink()
    assert profiles == ["release", "release", "debug"]
    assert snapshots[0] == snapshots[1] == snapshots[2]


def test_native_rebuild_retries_only_a_locked_executable(monkeypatch, tmp_path):
    from unittest.mock import Mock
    from ese.compiler import CompileError
    from esey import compiled

    binary = tmp_path / "ese_strategy.exe"
    locked = CompileError(f"failed to remove file `{binary}` (os error 32)")
    compiler = Mock(side_effect=[locked, binary])
    monkeypatch.setattr(compiled, "build_native", compiler)
    monkeypatch.setattr(compiled, "sleep", lambda delay: None)
    assert compiled._build_native("source", tmp_path) == binary
    assert compiler.call_count == 2
    assert all(call.kwargs["debug"] is False for call in compiler.call_args_list)

    compiler.reset_mock()
    compiler.side_effect = locked
    with pytest.raises(CompileError, match="os error 32"):
        compiled._build_native("source", tmp_path, debug=True)
    assert compiler.call_count == 3
    assert all(call.kwargs["debug"] is True for call in compiler.call_args_list)

    compiler.reset_mock()
    compiler.side_effect = CompileError("invalid source", filename="strategy.py")
    with pytest.raises(CompileError, match="invalid source"):
        compiled._build_native("source", tmp_path)
    assert compiler.call_count == 1
