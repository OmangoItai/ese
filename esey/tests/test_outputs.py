"""Y20。真实 ESE 运行，核对暂停结果的读取区间与延迟换算。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tracemalloc

import pytest
from ese.loader import World
from esey import Experiment
from esey.results import Segment


def experiment(total, pause):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"茶": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("茶", delivery=0)
    w.enterprise("厂", products=[], stock={"茶": 200}, money=0, wage=0)
    w.enterprise("店", products=[], stock={}, money=200, wage=0)
    x = Experiment(w)
    trade(x)

    if pause:
        @x.ese
        def stop(ese, ctx):
            if ctx.tick > 1 and ctx.tick % 10 == 1:
                ese.pause()
    return x


def trade(x):
    @x.decide(entity=3)
    def sell(self, ctx):
        self.sell(2, 1, price=1)

    @x.decide(entity=4)
    def buy(self, ctx):
        self.buy(2, 1, price=1)

    @x.market
    def clear(orders, ctx):
        orders.goods.match()


def check(folder, total, pause, memory, runtime="hot"):
    x = experiment(total, pause)
    reports = True if memory else folder / "reports"
    moves = folder / "moves"
    results, history = [], []
    result = x.run(total, seed=42, reports=reports, log=moves, runtime=runtime)
    while True:
        results.append(result)
        assert result.ticks == (10 * len(results) if pause else total)
        assert result.tick == result.ticks + 1
        view = result.reports
        if memory:
            assert view._limit == len(view._source) == result.ticks
            assert all(view._source[i] is row for i, row in enumerate(history))
            history.extend(view._source[len(history):])
            assert "moves" not in history[-1]
        else:
            assert isinstance(view._source, Segment) and view._limit == 0
        if result.status != "paused":
            break
        # 停稳后立刻可读，不依赖运行终态。
        assert next(iter(view)).tick == 1
        assert next(result.deliveries("茶", tick=result.ticks))["qty"] == 1
        result = x.resume()
    assert len(results) == (total // 10 if pause else 1)
    last = results[-1]
    assert (last.status, last.tick, last.ticks) == ("completed", total + 1, total)
    if memory:
        assert all(r.reports._source is last.reports._source for r in results)
        assert len(last.reports._source) == total
    for r in results:
        assert [row.tick for row in r.reports] == list(range(1, r.ticks + 1))
        assert sum(m["qty"] for m in r.deliveries(2)) == r.ticks
    return last


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("total", [100, 200])
def test_y20_history_and_streaming(tmp_path, total, runtime):
    for name in ("reports", "moves"):
        (tmp_path / name).write_bytes(b"prior output\n")
    runs = [check(tmp_path, total, pause, memory, runtime) for pause, memory in
            [(True, True), (True, False), (False, False)]]
    for result in runs:
        assert [f.quantity for r in result.reports for f in r.accepted] == [1] * total
        assert [m["tick"] for m in result.deliveries(2)] == list(range(1, total + 1))
    for result in runs[1:]:
        assert list(result.reports) == list(runs[0].reports)
        assert list(result.moves()) == list(runs[0].moves())
    assert len((tmp_path / "reports").read_bytes().splitlines()) == 2 * total + 1
    assert len((tmp_path / "moves").read_bytes().splitlines()) == 12 * total + 1


def test_y20_compiled_uninterrupted_segments(tmp_path):
    for path in ("reports", "moves"):
        (tmp_path / path).write_bytes(b"prior output\n")
    pairs = [(check(tmp_path, n, False, True, "compiled"),
              check(tmp_path, n, False, False, "compiled")) for n in (100, 200)]
    for memory, file in pairs:
        assert list(memory.reports) == list(file.reports)
        assert list(memory.deliveries(2)) == list(file.deliveries(2))
        assert sum(f.quantity for row in file.reports for f in row.accepted) == file.ticks
    assert len((tmp_path / "reports").read_bytes().splitlines()) == 301


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y11_reports_across_pauses_and_snapshot(tmp_path, runtime):
    x = experiment(120, False)

    @x.ese
    def inspect(ese, ctx):
        if ctx.tick == 101:
            ese.pause()

    moves = tmp_path / "moves"
    first = x.run(120, runtime=runtime, seed=42, reports=True, log=moves)
    assert (first.status, first.ticks, first.tick) == ("paused", 100, 101)
    assert len(list(first.reports)) == len(list(first.deliveries(2))) == 100
    snapshot = tmp_path / "checkpoint"
    x.save(snapshot)
    last = x.resume()
    assert (last.status, last.ticks, last.tick) == ("completed", 120, 121)
    assert len(list(last.reports)) == len(list(last.deliveries(2))) == 120

    # 同一文件再追加一场。绝对轮次从 101 开始，本次已完成轮数从 0 开始。
    branch = Experiment.from_snapshot(snapshot)
    trade(branch)
    branch.ese(inspect)

    @branch.ese
    def pause(ese, ctx):
        if ctx.tick == 111:
            ese.pause()

    middle = branch.run(20, runtime=runtime, reports=True, log=moves)
    assert (middle.status, middle.ticks, middle.tick) == ("paused", 10, 111)
    end = branch.resume()
    assert (end.status, end.ticks, end.tick) == ("completed", 20, 121)
    for result, start, stop in ((first, 1, 101), (last, 1, 121),
                                (middle, 101, 111), (end, 101, 121)):
        assert [row.tick for row in result.reports] == list(range(start, stop))
        assert [m["tick"] for m in result.deliveries(2)] == list(range(start, stop))


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y12_recorded_defaults_are_per_tick(tmp_path, runtime):
    from test_bank import firms

    x = firms([100, 0])

    @x.allocate(every=30)
    def lend(orders, plan, ctx):
        plan[3, 4].loan(100, rate=0, duration=1)

    @x.order_debts
    def pay(debts, ctx):
        payments = []
        for debt in debts:
            payments.append((debt.id, 40))
        return payments

    @x.ese
    def stop(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    path = tmp_path / "reports"
    for output in (True, path):
        paused = x.run(2, runtime=runtime, seed=42, reports=output)
        final = x.resume()
        assert [len(row.defaults) for row in paused.reports] == [0]
        assert [(row.tick, d.debt_id, d.default_amount) for row in final.reports
                for d in row.defaults] == [(2, 0, 60)]
    assert json.loads(path.read_bytes().splitlines()[1])["defaults"][0]["default_amount"] == 6000


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("file", [False, True])
def test_y20_lazy_conversions(tmp_path, monkeypatch, runtime, file):
    from ese.units import Units
    calls = []
    convert = Units._scalar

    def count(self, record, field, *args, **kwargs):
        calls.append((record, field))
        return convert(self, record, field, *args, **kwargs)

    r = experiment(2, False).run(2, runtime=runtime, seed=42,
                                  reports=tmp_path / "reports" if file else True,
                                  log=tmp_path / "moves")
    monkeypatch.setattr(Units, "_scalar", count)
    row = next(iter(r.reports))
    fill = row.accepted[0]
    assert row.tick == 1 and fill.due_at == 1
    move, = r.moves(tick=2, kind="t3_settle", good="茶")
    assert not calls
    # Move 还经过 U1 的整数范围校验与只读位置投影，均不触发定点换算。
    ids = move["tick"], move["seq"], move["good_id"], move["dst"][0]
    assert ids == (2, 2, 2, 4) and all(type(v) is int for v in ids)
    assert calls == [("Move", field) for field in ("tick", "seq", "good_id", "dst")]
    calls.clear()
    assert fill.quantity == 1
    assert calls == [("Receipt", "qty")]
    assert move["qty"] == 1
    assert calls == [("Receipt", "qty"), ("Move", "qty")]


def test_result_does_not_retain_initial_world(tmp_path):
    import gc
    import weakref

    x = experiment(1, False)
    ref = weakref.ref(x._names)
    result = x.run(1, seed=42, reports=True, log=tmp_path / "moves")
    del x
    gc.collect()
    assert ref() is None
    assert next(iter(result.reports)).accepted[0].quantity == 1
    assert list(result.deliveries("茶"))[0]["qty"] == 1


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("file", [True, False])
def test_changing_precision_does_not_reinterpret_history(tmp_path, file, runtime):
    x = experiment(2, False)

    @x.ese
    def edit(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    first = x.run(2, seed=42, runtime=runtime, reports=tmp_path / "reports" if file else True,
                  log=tmp_path / "moves")
    x.world.state["business"]["definition"]["precision"] = 1
    last = x.resume()
    for n, result in enumerate((first, last), 1):
        assert [f.quantity for r in result.reports for f in r.accepted] == [1] * n
        assert [m["qty"] for m in result.deliveries("茶")] == [1] * n


def _journal_views(tmp_path, runtime):
    x = experiment(2, False)
    journal = tmp_path / "reports"
    log = tmp_path / "moves"
    memory = x.run(2, runtime=runtime, seed=42, reports=True)
    file = x.run(2, runtime=runtime, seed=42, reports=journal, log=log)
    with pytest.raises(ValueError, match="log"):
        memory.moves()
    assert [m["qty"] for m in file.deliveries("茶")] == [1, 1]
    assert list(file.moves(kind="t3_settle", good=2)) == list(file.deliveries("茶"))
    rows = list(memory.reports)
    assert rows == list(file.reports)
    for source in (rows, file.reports):
        for r in source:
            assert tuple(r) == ("tick", "expired", "cleared_past", "skipped", "proposed",
                                "layoffs", "accepted", "cleared_now", "defaults")
            assert "moves" not in r and not hasattr(r, "moves")
            with pytest.raises(KeyError):
                _ = r["moves"]
            assert r.accepted[0].quantity == 1 and not r.defaults
    # 只规范 esey 的读取视图，保留 ESE 原始文件中的流水和存储整数。
    raw = json.loads(journal.read_bytes().splitlines()[-1])
    assert raw["moves"] and raw["accepted"][0]["qty"] == 100
    return rows


def test_y12_output_fields_hot(tmp_path):
    _journal_views(tmp_path, "hot")


def test_y12_output_fields_compiled(tmp_path):
    assert _journal_views(tmp_path, "compiled") == _journal_views(tmp_path, "hot")


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("changed", ["报告", "流水"])
def test_y20_foreign_append_blocks_resume_until_repaired(tmp_path, changed, runtime):
    reports, moves = tmp_path / "reports", tmp_path / "moves"
    x = experiment(11, True)
    paused = x.run(11, seed=42, reports=reports, log=moves, runtime=runtime)
    assert paused.status == "paused" and paused.ticks == 10
    world = x.world
    target = reports if changed == "报告" else moves
    original = target.stat().st_size
    other = experiment(1, False)
    other.run(1, seed=42, reports=reports if changed == "报告" else False,
              log=moves if changed == "流水" else None)
    assert target.stat().st_size > original
    before = reports.read_bytes(), moves.read_bytes()
    with pytest.raises(ValueError, match=changed):
        x.resume()
    assert x.world is world
    assert before == (reports.read_bytes(), moves.read_bytes())
    assert [r.tick for r in paused.reports] == list(range(1, 11))
    assert len(list(paused.deliveries(2))) == 10
    # 本用例的两场数据都由临时目录持有，仅在这里还原原尾位置。
    with target.open("r+b") as stream:
        stream.truncate(original)
    final = x.resume()
    assert final.status == "completed" and final.ticks == 11
    assert [r.tick for r in final.reports] == list(range(1, 12))
    assert [m["tick"] for m in final.deliveries(2)] == list(range(1, 12))
    assert len(list(paused.reports)) == len(list(paused.deliveries(2))) == 10


def test_y20_stop_does_not_absorb_other_runs(tmp_path):
    reports, moves = tmp_path / "reports", tmp_path / "moves"
    x = experiment(11, True)
    paused = x.run(11, seed=42, reports=reports, log=moves)
    experiment(1, False).run(1, seed=42, reports=reports, log=moves)
    stopped = x.stop()
    assert stopped.status == "terminated" and stopped.ticks == 10
    assert list(stopped.reports) == list(paused.reports)
    assert list(stopped.moves()) == list(paused.moves())


def _peak_working_set(process):
    """Windows 驻留子进程的工作集峰值，单独列出，不与 Python 分配字节相加。"""
    import sys
    if sys.platform != "win32":
        return None
    import ctypes as ct

    class Counters(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("faults", ct.c_uint32),
                    ("peak", ct.c_size_t), ("rest", ct.c_size_t * 7)]

    counters = Counters()
    counters.size = ct.sizeof(counters)
    handle = ct.c_void_p(int(process._handle))
    if not ct.windll.psapi.GetProcessMemoryInfo(handle, ct.byref(counters), counters.size):
        raise ct.WinError()
    return counters.peak


def measure(folder, total, memory, runtime):
    """保留所有暂停结果，分开量测运行与一次完整读回。排除编译和测试的历史比对。"""
    from collections import Counter
    import gc
    from unittest.mock import patch
    from ese.units import Units
    from esey import compiled, results

    x = experiment(total, True)
    report, moves = folder / "reports", folder / "moves"
    before = results.size(report), results.size(moves)
    original_build, project = compiled.build, results._report_fields
    projected = 0

    def build(*args, **kwargs):
        program = original_build(*args, **kwargs)
        tracemalloc.start()
        return program

    def count(row):
        nonlocal projected
        projected += 1
        return project(row)

    gc.collect()
    with patch.object(compiled, "build", build), patch.object(results, "_report_fields", count):
        if runtime == "hot":
            tracemalloc.start()
        held = [x.run(total, runtime=runtime, seed=42,
                      reports=True if memory else report, log=moves)]
        native_peak = None
        output = x._active.output
        while held[-1].status == "paused":
            if runtime == "compiled":
                native_peak = _peak_working_set(x._active.runner._process)
            assert projected == (held[-1].ticks if memory else 0)
            held.append(x.resume())
        live, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    last = held[-1]
    assert last.ticks == total and len(held) == total // 10
    assert projected == len(output.rows) == (total if memory else 0)
    assert output._journal is None or not output._journal.exists()

    calls = Counter()
    convert = Units._scalar

    def read(units, record, field, *args, **kwargs):
        calls[f"{record}.{field}"] += 1
        return convert(units, record, field, *args, **kwargs)

    with patch.object(Units, "_scalar", read):
        tracemalloc.start()
        assert sum(r.accepted[0].quantity for r in last.reports) == total
        assert sum(m["qty"] for m in last.deliveries(2)) == total
        _, read_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    assert calls == {"Receipt.qty": total, "Move.qty": total}
    print(json.dumps(dict(runtime=runtime, ticks=total, memory=memory, pauses=len(held) - 1,
                          received=projected, converted=calls, python_live=live, python_peak=peak,
                          read_peak=read_peak, native_peak_at_last_pause=native_peak,
                          journal_bytes=output._offset, report_bytes=results.size(report) - before[0],
                          move_bytes=results.size(moves) - before[1])), flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        check(Path(root), 1, False, True)
        for backend in ("hot", "compiled"):
            for n in (100, 200):
                for in_memory in (True, False):
                    measure(Path(root), n, in_memory, backend)
