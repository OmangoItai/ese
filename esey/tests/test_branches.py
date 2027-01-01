"""相同控制顺序下的 P0 档和轮末档互操作。"""
import json

import pytest

from esey import Experiment
from esey_fixtures.experiment import blank, world
from esey_fixtures.outputs import trade


def test_y10_both_directions_and_end_of_tick(tmp_path):
    from driver.tick_runner import TickRunner
    w = world()
    path = tmp_path / "pause"
    # 同一份策略在两个方向复用。第 2 轮的首个宏另存，从第二个宏继续。
    def attach(x):
        x.market(blank)

        @x.ese
        def save(ese, ctx):
            if ctx.tick == 2:
                ese.save(path)

        @x.ese
        def observe(ese, ctx):
            pass

        @x.decide(entity="卖方")
        def sell(self, ctx):
            if ctx.tick == 2:
                self.sell("钢", 5, price=1)

    for source, target in [("hot", "compiled"), ("compiled", "hot")]:
        x = Experiment(w)
        attach(x)
        x.run(3, seed=42, runtime=source)
        raw = path.read_bytes()
        assert json.loads(raw)["next_macro"] == 1
        y = Experiment.from_snapshot(path, roster=w.roster())
        attach(y)
        r = y.run(2, runtime=target, reports=True)
        assert (r.status, r.tick, r.ticks) == ("completed", 4, 2)
        assert [row.tick for row in r.reports] == [2, 3]
        assert path.read_bytes() == raw

    runner = TickRunner(w.build().world, {"market": lambda: ([], [], []),
                                         "admit": lambda f: True},
                        mode="market", runtime="hot", seed=42)
    runner.step()
    end = runner.save(1, tmp_path / "end")
    x = Experiment.from_snapshot(end)
    x.market(blank)
    with pytest.raises(ValueError):
        x.decide(entity="卖方")(blank)
    assert x.run(2).tick == 4


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("mode", ["market", "central"])
def test_y11_no_change_pauses_and_cross_runtime_tail(tmp_path, runtime, mode):
    # 同一组报价在两种模式都成交。两个控制函数分别留存参照和请求暂停。
    w = world()
    source = tmp_path / "p0"

    def attach(x, name, pause):
        trade(x)
        latest = tmp_path / name

        @x.allocate
        def distribute(orders, plan, ctx):
            plan[3, 4].goods(2, 1, price=1)
            orders.clear()

        @x.ese
        def capture(ese, ctx):
            if ctx.tick in (6, 11, 16, 21, 100):
                ese.save(latest)

        @x.ese
        def inspect(ese, ctx):
            if pause and ctx.tick in (1, 11, 51):
                ese.pause()

        return latest

    reference = Experiment(w, mode=mode)
    expected = attach(reference, "continuous", False)
    full = reference.run(100, seed=42, runtime=runtime, reports=True, log=tmp_path / "full")
    x = Experiment(w, mode=mode)
    latest = attach(x, "interrupted", True)
    log = tmp_path / "moves"
    result = x.run(100, seed=42, runtime=runtime, reports=True, log=log)
    for tick in (1, 11, 51):
        assert (result.status, result.ticks, result.tick, result.mode) == (
            "paused", tick - 1, tick, mode)
        assert x.world[3].stock[2] == 101 - tick
        if tick == 11:
            before = latest.read_bytes(), log.read_bytes()
            assert json.loads(before[0])["completed_tick"] == 10
            x.save(tmp_path / "after-second")
            assert x.world[3].stock[2] == 90
            assert (latest.read_bytes(), log.read_bytes()) == before
            assert json.loads((tmp_path / "after-second").read_bytes())["next_macro"] == 2
        if tick == 51:
            x.save(source)
        result = x.resume()
    assert (result.status, result.ticks, result.tick) == ("completed", 100, 101)
    assert list(result.reports) == list(full.reports)
    assert list(result.moves()) == list(full.moves())
    assert len(list(result.deliveries(2))) == 100
    assert json.loads(latest.read_bytes()) == json.loads(expected.read_bytes())

    raw = source.read_bytes()
    branch = Experiment.from_snapshot(source)
    resumed = attach(branch, "resumed", True)
    other = "hot" if runtime == "compiled" else "compiled"
    tail = branch.run(50, runtime=other, reports=True, log=tmp_path / "tail")
    assert (tail.status, tail.ticks, tail.tick, tail.mode) == ("completed", 50, 101, mode)
    assert list(tail.reports) == list(full.reports)[50:]
    assert list(tail.moves()) == [m for m in full.moves() if m["tick"] >= 51]
    assert json.loads(resumed.read_bytes()) == json.loads(expected.read_bytes())
    assert source.read_bytes() == raw


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y11_fix_invalid_watermark_on_same_pause(tmp_path, runtime):
    x = Experiment(world())
    x.market(blank)

    @x.decide(entity=3, every=3)
    def submit(self, ctx):
        self.sell(2, 1, price=1, expires_at=4)

    @x.ese
    def stop(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    r = x.run(3, seed=42, reports=True, runtime=runtime)
    assert r.status == "paused" and r.ticks == 1
    book = x.world.state["book"]
    assert book["next_id"] == 1
    book["next_id"] = 0
    saved = tmp_path / "invalid"
    x.save(saved)
    with pytest.raises(ValueError):
        y = Experiment.from_snapshot(saved)
        y.market(blank)
        y.run(1)
    with pytest.raises(ValueError, match="book.next_id"):
        x.resume()
    assert book["next_id"] == 0
    book["next_id"] = 1
    assert x.resume().ticks == 3
    assert [r.tick for r in r.reports] == [1]


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y11_repair_keeps_earlier_edits_and_advances_order_id(tmp_path, runtime):
    x = Experiment(world())
    x.market(blank)

    @x.decide(entity=3, every=3)
    def submit(self, ctx):
        self.sell(2, 1, price=1, expires_at=4)

    @x.decide(entity=4)
    def buy(self, ctx):
        if ctx.tick == 2:
            self.buy(2, 1, price=1, expires_at=4)

    @x.ese
    def stop(ese, ctx):
        if ctx.tick in (2, 3):
            ese.pause()

    r = x.run(3, seed=42, reports=True, runtime=runtime)
    assert r.status == "paused" and r.ticks == 1
    view = x.world
    view.state["gov"]["quota"] = 7
    book = view.state["book"]
    assert book["next_id"] == 1
    book["next_id"] = 0
    saved = tmp_path / "invalid"
    x.save(saved)
    original = saved.read_bytes()
    y = Experiment.from_snapshot(saved)
    y.market(blank)
    y.decide(entity=3, every=3)(submit)
    y.decide(entity=4)(buy)
    y.ese(stop)
    with pytest.raises(ValueError, match="book.next_id"):
        y.run(1, runtime=runtime)
    for _ in range(2):
        with pytest.raises(ValueError, match="book.next_id"):
            x.resume()
        assert x.world is view and view.state["tick"] == 2
        assert book["next_id"] == 0 and view.state["gov"]["quota"] == 7
    book["next_id"] = 1
    assert x.resume().tick == 3
    assert [order["order_id"] for order in x.world.state["book"]["orders"]] == [0, 1]
    assert x.world.state["gov"]["quota"] == 7
    with pytest.raises(PermissionError):
        book["next_id"] = 0
    assert x.resume().ticks == 3
    assert [r.tick for r in r.reports] == [1]
    assert saved.read_bytes() == original


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y11_save_and_terminate_at_control(tmp_path, runtime):
    path = tmp_path / "stop"
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def decide(ese, ctx):
        if ctx.tick == 101:
            ese.pause()
        if ctx.tick == 501:
            ese.save(path)
            ese.stop()

    @x.ese
    def last(ese, ctx):
        if ctx.tick == 501:
            ese.pause()

    assert x.run(520, seed=42, runtime=runtime).ticks == 100
    result = x.resume()
    assert (result.status, result.ticks, result.tick) == ("terminated", 500, 501)
    assert json.loads(path.read_bytes())["next_macro"] == 1
    y = Experiment.from_snapshot(path)
    y.market(blank)
    calls = []
    y.ese(decide)
    y.ese(lambda ese, ctx: calls.append(ctx.tick))
    assert y.run(1).tick == 502 and calls == [501]


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y11_conflicting_control_does_not_publish(tmp_path, runtime):
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def invalid(ese, ctx):
        ese.pause()
        ese.stop()
    path = tmp_path / "out"
    with pytest.raises(ValueError, match="冲突"):
        x.run(1, reports=path, runtime=runtime)
    assert not path.exists() or not path.read_bytes()
