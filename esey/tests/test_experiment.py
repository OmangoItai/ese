"""保持实验和结果隔离，核对公开接口与实际引擎的交接。"""
from fractions import Fraction
import json
from threading import Event, Thread

import pytest
from ese.loader import World

from esey import Experiment, solve_industry


def test_y22_industry_reads_world_without_running_it(monkeypatch):
    w = world()
    w.recipe({}, {"钢": 1}, workers=1, duration=1)
    monkeypatch.setattr(World, "build", lambda *_: pytest.fail("静态求解不应构建运行世界"))
    demand = {2: 3}
    result = solve_industry(w, period=(1, 2), opening={2: 1}, closing_on_hand={2: 2},
                            final_demand=demand)
    demand[2] = 99
    assert result.status == "solved" and result.output == {2: 400}
    assert result.actual.output == {2: 4} and result.actual.final_demand == {2: 3}
    assert result == solve_industry(w, period=(1, 2), opening={2: 100}, closing_on_hand={2: 200},
                                    final_demand={2: 300}, paths={2: 0}, units="storage")


def test_y22_industry_preserves_missing_inputs_and_errors():
    w = world()
    w.recipe({}, {"钢": 1}, workers=1, duration=1)
    options = dict(period=(1, 2), opening={2: 1}, closing_on_hand={2: 0})
    missing = solve_industry(w, **options)
    assert missing.status == "missing" and missing.missing == ("final_demand",)
    infeasible = solve_industry(w, **options, final_demand={2: 0})
    assert infeasible.status == "infeasible" and infeasible.actual.signed_output == {2: -1}
    with pytest.raises(ValueError, match="units"):
        solve_industry(w, **options, units="invalid")
    with pytest.raises(ValueError, match="REFERENCE"):
        solve_industry(w, **options, paths={2: 99})


def world(*, delivery=0, overlap=False):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"钢": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("钢", delivery=delivery)
    w.enterprise("卖方", products=[], stock={"钢": 100}, wage=0, money=0,
                 labels=["工业", "钢厂"] + (["矿场"] if overlap else []))
    w.enterprise("买方", products=[], stock={}, wage=0, money=1000, labels=["工业", "矿场"])
    return w


def clear(orders, ctx):
    orders.goods.match()


def blank(orders, ctx):
    pass


def sell_once(x, qty, price=1):
    @x.decide(label="工业", together=True)
    def submit(pair, ctx):
        if ctx.tick == 1:
            pair[0].sell("钢", qty, price=price)
            pair[1].buy("钢", qty, price=price)
    x.market(clear)


def test_y01_isolated_mounts_and_restarts():
    w = world()
    a, b = Experiment(w), Experiment(w)
    stocks = []

    def seller(self, ctx):
        if ctx.tick == 1:
            self.sell("钢", 60, price=1)
        else:
            stocks.append(self.stock["钢"])

    for x in (a, b):
        assert x.decide(entity="卖方")(seller) is seller
        assert x.market(clear) is clear

    @a.decide(entity=4)
    def buyer(self, ctx):
        if ctx.tick == 1:
            self.buy(2, 60, price=1)

    with pytest.raises(ValueError):
        a.market(blank)
    for x in (a, b, a):
        x.run(2, seed=42)
    assert stocks == [40, 100, 40]


def test_y01_loaded_world_and_roster_with_protected_input(tmp_path):
    w = world()
    binary, roster = tmp_path / "initial.bin", tmp_path / "roster.csv"
    w.export(binary)
    w.export_roster(roster)
    before = binary.read_bytes()
    x = Experiment(World.load(binary, roster=roster))
    sell_once(x, 60)
    with pytest.raises(ValueError):
        x.run(1, log=binary)
    with pytest.raises(ValueError):
        x.run(1, reports=binary)
    assert binary.read_bytes() == before
    names = roster.read_bytes()
    with pytest.raises(ValueError):
        x.run(1, log=roster)
    with pytest.raises(ValueError):
        x.run(1, reports=roster)
    assert roster.read_bytes() == names
    result = x.run(1, seed=42, log=tmp_path / "moves")
    assert [r["qty"] for r in result.deliveries("钢")] == [60]
    x = Experiment(World.load(binary))
    with pytest.raises(ValueError):
        x.decide(entity="卖方")(blank)
    x.decide(entity=3)(blank)
    x.market(blank)
    assert x.run(1, seed=42).ticks == 1


def test_y02_repeatability_defaults_and_preflight():
    x = Experiment(world())
    sell_once(x, 60)
    trace = []

    @x.ese
    def mark(ese, ctx):
        trace.append(ctx.tick)

    for _ in range(2):
        result = x.run(3, seed=42, reports=True)
        assert [(r.tick, [f.quantity for f in r.accepted]) for r in result.reports] == [
            (1, [60]), (2, []), (3, [])]
    for r in (x.run(3), x.run(3, seed=0, runtime="hot", mi_period=1,
                             mi_noise=0, gi_noise=0, reports=False, log=None)):
        assert (r.mode, r.status, r.ticks, r.tick) == ("market", "completed", 3, 4)
        assert not list(r.reports)
        with pytest.raises(ValueError):
            r.moves()
        with pytest.raises(ValueError):
            r.deliveries(2)
    for bad in (dict(seed=True), dict(mi_period=0), dict(mi_noise=1.1),
                dict(gi_noise=0.0000001), dict(runtime="other")):
        with pytest.raises((TypeError, ValueError)):
            x.run(3, **bad)
    assert trace == [1, 2, 3] * 4


def test_y03_competition_and_atomic_registration():
    priority = {"工业": 10, "钢厂": 30, "矿场": 30}
    with pytest.raises(ValueError):
        Experiment(world(), label=list(priority))
    calls = []
    for overlap, special, expected in [
        (False, False, ["钢厂", "矿场"]), (True, False, ["钢厂", "工业"]),
        (True, True, ["专属", "矿场"]),
    ]:
        x = Experiment(world(overlap=overlap), label=priority)
        x.market(blank)
        if special:
            x.decide(entity=3)(lambda self, ctx: calls.append("专属"))
        x.decide(label="工业")(lambda self, ctx: calls.append("工业"))
        x.decide(label="钢厂")(lambda self, ctx: calls.append("钢厂"))
        if overlap and not special:
            with pytest.raises(ValueError, match="并列"):
                x.decide(label="矿场")(lambda self, ctx: None)
        else:
            x.decide(label="矿场")(lambda self, ctx: calls.append("矿场"))
        calls.clear()
        x.run(1, seed=42)
        assert calls == expected
    x = Experiment(world())
    x.decide(label="工业")(lambda self, ctx: None)
    with pytest.raises(ValueError, match="priority"):
        x.decide(label="钢厂")(lambda self, ctx: None)


def test_duplicate_names_and_every():
    x = Experiment(world())
    for bad in (False, True, 0, -1, 1.5):
        with pytest.raises(ValueError):
            x.allocate(every=bad)
        with pytest.raises(ValueError):
            x.decide(entity=3, every=bad)
    x.market.goods(clear)
    x.market.loans(clear)
    with pytest.raises(ValueError):
        x.market.goods(clear)
    with pytest.raises(ValueError):
        @x.market.goods
        def match(goods, ctx):
            return []
    with pytest.raises(ValueError, match="缺少"):
        x.run(1)


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("destination", ["file", "memory", "moves"])
def test_y12_units_and_segments(tmp_path, destination, runtime):
    x = Experiment(world(delivery=1))
    sell_once(x, 1, 2.5)
    moves, reports = tmp_path / "moves", tmp_path / "reports"
    moves.write_bytes(b"previous\n")
    reports.write_bytes(b"previous\n")
    output = reports if destination == "file" else destination == "memory"
    runs = [x.run(2, runtime=runtime, reports=output, log=moves, seed=42) for _ in range(2)]
    expected = [(1, 0, "t2_fill", 2, 100), (1, 1, "t2_fill", 0, 250),
                (2, 0, "t3_settle", 2, 100), (2, 1, "t3_settle", 0, 250)]

    def fields(row):
        return row["tick"], row["seq"], row["kind"], row["good_id"], row["qty"]

    raw_moves = [json.loads(line) for line in moves.read_bytes().splitlines()[1:]]
    assert [fields(row) for row in raw_moves] == expected * 2
    for result in runs:
        if output:
            first, last = result.reports
            fill, = first.accepted
            assert fill.quantity == 1 and fill.price == Fraction(5, 2)
            assert not last.accepted
            with pytest.raises(AttributeError, match="quantity.*只读"):
                fill.quantity = 5
        else:
            assert not list(result.reports)
        assert [fields(m) for m in result.moves()] == [
            (*keys, Fraction(qty, 100)) for *keys, qty in expected]
        assert not list(result.deliveries(2, tick=1))
        assert not list(result.deliveries(0))
        move, = result.deliveries("钢", tick=2)
        assert move["qty"] == 1 and move["dst"][0] == 4
        assert list(result.moves(good=2, tick=2, kind="t3_settle")) == [move]
        assert not list(result.moves(good="钢", tick=1, kind="t3_settle"))
        with pytest.raises(TypeError):
            move["qty"] = 2
    if destination == "file":
        raw = json.loads(reports.read_bytes().splitlines()[1])["accepted"][0]
        assert (raw["qty"], raw["price"]) == (100, 250)
    else:
        assert reports.read_bytes() == b"previous\n"
    with pytest.raises(ValueError):
        x.run(2, runtime=runtime, reports=moves, log=moves)


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y12_log_off(tmp_path, runtime):
    x = Experiment(world(delivery=1))
    sell_once(x, 1, 2.5)
    for reports in (False, True, tmp_path / "reports"):
        result = x.run(2, runtime=runtime, seed=42, reports=reports)
        assert [r.tick for r in result.reports] == ([1, 2] if reports else [])
        with pytest.raises(ValueError, match="log"):
            result.moves()
        with pytest.raises(ValueError, match="log"):
            result.deliveries(2)


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y12_macro_save_protects_loaded_files(tmp_path, runtime):
    w = world()
    binary, roster = tmp_path / "world", tmp_path / "roster"
    w.export(binary)
    w.export_roster(roster)
    roster.write_bytes(b"\xef\xbb\xbf" + b"\r".join(roster.read_bytes().splitlines()))
    loaded = World.load(binary, roster=roster)
    for target in (binary, str(roster)):
        x = Experiment(loaded)
        x.market(blank)

        @x.ese
        def save(ese, ctx):
            ese.save(target)

        before = binary.read_bytes(), roster.read_bytes()
        with pytest.raises(ValueError, match="不能覆盖"):
            x.run(1, seed=42, runtime=runtime)
        assert (binary.read_bytes(), roster.read_bytes()) == before


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y12_protect_outputs_and_snapshot_links(tmp_path, runtime):
    w = world(delivery=1)
    x = Experiment(w)
    sell_once(x, 1, 2.5)

    @x.ese
    def pause(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    reports, moves = tmp_path / "reports", tmp_path / "moves"
    paused = x.run(2, runtime=runtime, reports=reports, log=moves, seed=42)
    assert paused.status == "paused" and paused.ticks == 1
    for path in (reports, moves):
        before = path.read_bytes()
        alias = tmp_path / (path.name + ".link")
        alias.hardlink_to(path)
        with pytest.raises(ValueError):
            x.save(alias)
        assert alias.samefile(path) and alias.read_bytes() == before
    snapshot, roster = tmp_path / "snapshot", tmp_path / "roster.csv"
    x.save(snapshot)
    w.export_roster(roster)
    assert x.resume().ticks == 2
    assert not list(paused.deliveries("钢"))
    with pytest.raises(ValueError):
        x.run(2, runtime=runtime, reports=reports, log=tmp_path / "reports.link")

    branch = Experiment.from_snapshot(snapshot, roster=roster)
    sell_once(branch, 1, 2.5)
    branch.ese(pause)
    for source in (snapshot, roster):
        before = source.read_bytes()
        alias = tmp_path / (source.name + ".link")
        alias.hardlink_to(source)
        with pytest.raises(ValueError):
            branch.run(1, runtime=runtime, reports=alias)
        with pytest.raises(ValueError):
            branch.run(1, runtime=runtime, log=alias)
        assert alias.samefile(source) and alias.read_bytes() == before


def test_y14_recursive_run_and_failed_tick(tmp_path):
    x = Experiment(world())
    path = tmp_path / "reports"

    @x.market
    def fail(orders, ctx):
        with pytest.raises(RuntimeError):
            x.run(1)
        with pytest.raises(RuntimeError):
            x.pause()
        if ctx.tick == 2:
            raise ValueError("业务异常")
    with pytest.raises(ValueError, match="tick=2"):
        x.run(3, reports=path)
    assert [json.loads(row)["tick"] for row in path.read_bytes().splitlines()] == [1]


def test_y11_external_stop_after_tenth_tick():
    x = Experiment(world())
    ready, done = Event(), Event()
    ticks = []

    @x.market
    def busy(orders, ctx):
        ticks.append(ctx.tick)
        if ctx.tick == 10:
            ready.set()
            assert done.wait(5)

    def external():
        if ready.wait(5):
            x.stop()
            done.set()

    worker = Thread(target=external)
    worker.start()
    result = x.run(20, seed=42)
    worker.join()
    assert result.status == "terminated" and result.ticks == 10
    assert ticks == list(range(1, 11))
    x.stop()


def test_y11_external_stop_during_control_saves_before_next_macro(tmp_path):
    x = Experiment(world())
    x.market(blank)
    path = tmp_path / "before-11"
    ready, done = Event(), Event()
    calls = []

    @x.ese
    def before(ese, ctx):
        if ctx.tick == 11:
            ese.save(path)
            ready.set()
            assert done.wait(5)

    @x.ese
    def after(ese, ctx):
        calls.append(ctx.tick)

    def external():
        if ready.wait(5):
            x.stop()
            done.set()

    worker = Thread(target=external)
    worker.start()
    try:
        result = x.run(20, seed=42, reports=True)
    finally:
        worker.join()
    assert (result.status, result.ticks, result.tick) == ("terminated", 10, 11)
    assert [row.tick for row in result.reports] == calls == list(range(1, 11))
    saved = json.loads(path.read_bytes())
    assert (saved["completed_tick"], saved["control_tick"], saved["next_macro"]) == (10, 11, 1)


def test_y14_external_controls_and_context_do_not_cross_callbacks(tmp_path):
    a, b = Experiment(world()), Experiment(world())
    a.market(blank)
    held = []

    @a.ese
    def wait(ese, ctx):
        held.append(ctx)
        ese.pause()

    assert a.run(1).status == "paused"
    original = a.world

    @b.regulate
    def hold(gov, ctx):
        held.extend([ctx, gov])

    @b.market
    def other(orders, ctx):
        assert ctx.tick == 1
        for action in (a.pause, a.stop, a.resume, lambda: a.world,
                       lambda: a.save(tmp_path / "forbidden"), lambda: a.switch("market", pending="keep")):
            with pytest.raises(RuntimeError):
                action()
        for previous in held[:2]:
            with pytest.raises(PermissionError):
                _ = previous.gi
        with pytest.raises(PermissionError):
            held[2].tax = 0.2

    b.run(1)
    assert not list(tmp_path.iterdir())
    assert a.world is original
    assert a.resume().status == "completed"
    with pytest.raises(PermissionError):
        _ = held[0].tick


def test_y10_saved_cursor_and_branches(tmp_path):
    w = world()
    x = Experiment(w)
    path = tmp_path / "year10"
    calls = []

    def attach(e):
        e.market(blank)

        @e.ese
        def first(ese, ctx):
            calls.append((1, ctx.tick))

        @e.ese
        def save(ese, ctx):
            calls.append((2, ctx.tick))
            if ctx.tick == 101:
                ese.save(path)

        @e.ese
        def last(ese, ctx):
            calls.append((3, ctx.tick))

    attach(x)
    original = x.run(120, reports=True, seed=42)
    raw = path.read_bytes()
    assert list(tmp_path.iterdir()) == [path]
    for roster in (None, w.roster()):
        branch = Experiment.from_snapshot(path, roster=roster)
        attach(branch)
        calls.clear()
        with pytest.raises(ValueError):
            branch.run(20, seed=0)
        with pytest.raises(ValueError):
            branch.run(1, log=path)
        r = branch.run(20, reports=True)
        assert calls[0] == (3, 101) and len(calls) == 58
        assert (r.status, r.ticks, r.tick) == ("completed", 20, 121)
        assert list(r.reports) == list(original.reports)[100:]
        assert path.read_bytes() == raw
    doc = json.loads(raw)
    doc["state"]["mode"] = "central"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        Experiment.from_snapshot(path)


def test_readonly_context_subject_and_results():
    def check(obj, *fields):
        for name in fields:
            for change, args in ((setattr, (100,)), (delattr, ())):
                with pytest.raises(AttributeError, match=rf"\b{name} 是只读属性"):
                    change(obj, name, *args)

    x = Experiment(world())
    check(x, "market", "world")

    @x.ese
    def inspect(ese, ctx):
        with pytest.raises(AttributeError, match=r"ctx\.tick 是只读属性"):
            ctx.tick = 100
        check(ctx, "tick", "mode", "mi", "gi", "gov", "goods")
        check(ctx.mi, "loans", "labor")
        check(ctx.mi["钢"], "price_avg")
        check(ctx.gi, "tick", "entities")
        assert ctx.tick == 1 and ctx.mode == "market"

    @x.decide(entity="卖方")
    def seller(self, ctx):
        check(self, "id", "money", "wage", "stock", "orders", "employees", "available")
        check(ctx, "gi")  # 拒绝赋值不应先尝试读取受限数据。
        with pytest.raises(PermissionError):
            _ = ctx.gi
        with pytest.raises(TypeError, match="stock.*只读"):
            self.stock["钢"] = 0
        with pytest.raises(TypeError, match="stock.*只读"):
            del self.stock["钢"]
        assert self.stock["钢"] == 100 and self.money == 0

    x.market(blank)
    result = x.run(1, seed=42, reports=True)
    check(result, "status", "tick", "ticks", "mode", "reports", "build_seconds")
    report, = result.reports
    check(report, "tick", "accepted", "defaults")
    assert result.status == "completed" and report.tick == 1 and not report.accepted


def test_readonly_source_diagnostics_before_build():
    from ese.compiler import CompileError
    from esey.compiled import _Program

    def change(ese, ctx):
        ctx.tick = 100

    def remove(ese, ctx):
        del ctx.mi

    def quote(ese, ctx):
        ctx.mi[2].price_avg = 0

    for fn, field in ((change, "tick"), (remove, "mi"), (quote, "mi[2].price_avg")):
        with pytest.raises(CompileError) as error:
            _Program({}, None).source([], {}, [fn], {})
        assert f"ctx.{field} 是只读属性" in error.value.reason
        assert error.value.function == fn.__name__

    def cash(self, ctx):
        self.money += 1

    def stock(self, ctx):
        self.stock[2] = 0

    for fn, field in ((cash, "money"), (stock, "stock")):
        with pytest.raises(CompileError) as error:
            _Program({}, None).source([(3, None, False, fn, 1)], {}, [], {})
        assert f"self.{field}" in error.value.reason and "只读" in error.value.reason

    def tax(gov, ctx):
        gov.tax = 0.1

    _Program({}, None).source([], {"regulate": tax}, [], {})
