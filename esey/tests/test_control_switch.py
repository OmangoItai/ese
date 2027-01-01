"""P5.5 / Y08、Y11、Y14。两个运行端使用同一组策略和停稳位置。"""

import json

import pytest
from ese.compiler import CompileError

from esey_fixtures.decisions import _empty, _experiment


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y04_independent_intervals_across_pauses(runtime):
    exp = _experiment("central")

    @exp.decide(entity="乙", every=3)
    def listing(seller, ctx):
        if ctx.tick == 1:
            seller.sell(2, 60, expires_at=7).at(2)
        elif ctx.tick == 4:
            seller.sell(2, 4)
        else:
            seller.sell(2, ctx.tick, expires_at=12)

    @exp.allocate(every=5)
    def distribute(orders, plan, ctx):
        # 从每次分配的成交量反查本轮可见的申报。分配本身不消耗申报。
        total = 0
        for order in orders.goods:
            total += order.quantity
        if total:
            plan["丙", "甲"].goods(2, total, price=1)

    @exp.ese
    def inspect(ese, ctx):
        if ctx.tick in (5, 6, 7, 11):
            ese.pause()

    assert exp.run(11, seed=42, runtime=runtime, reports=True).tick == 5
    assert [o.quantity for o in exp.world["乙"].orders] == [60, 4]
    assert exp.resume().tick == 6
    assert [o.quantity for o in exp.world["乙"].orders] == [60]
    assert exp.resume().tick == 7
    assert [o.quantity for o in exp.world["乙"].orders] == [60]
    assert exp.resume().tick == 11
    assert [o.quantity for o in exp.world["乙"].orders] == [7, 10]
    final = exp.resume()
    assert [(r.tick, f.quantity) for r in final.reports for f in r.accepted] == [
        (6, 60), (11, 17)]


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y08_clear_after_rereading_unconsumed_declarations(runtime):
    exp = _experiment("central")

    @exp.decide(entity="甲")
    def buy(buyer, ctx):
        if ctx.tick == 1:
            buyer.buy(2, 100, price=12, expires_at=3)
        if ctx.tick == 2:
            buyer.orders[0].cancel().at(4)
            buyer.buy(2, 2).at(3)

    @exp.decide(entity="乙")
    def sell(seller, ctx):
        if ctx.tick == 1:
            seller.sell(2, 60, expires_at=3)

    @exp.decide(entity="家庭")
    def offer(home, ctx):
        if ctx.tick == 2:
            home.lend(10, rate=0, duration=5, expires_at=6)
            home.offer_labor(1, wage=6, expires_at=6)

    @exp.allocate
    def distribute(orders, plan, ctx):
        if ctx.tick <= 2:
            book = orders.goods(2)
            demand, supply = book.buys[0], book.sells[0]
            stock = ctx.gi.entities[supply.seller_id].inventory[2]
            if (demand.min_price == demand.max_price == 12 and demand.quantity == 100
                    and supply.min_price == supply.max_price == 0 and supply.quantity == 60):
                if ctx.tick == 1 and stock == 60:
                    plan["乙", "甲"].goods(2, 60, price=10)
                elif ctx.tick == 2 and stock == 0 and len(orders.loans) == len(orders.labor) == 1:
                    orders.clear()

    @exp.ese
    def inspect(ese, ctx):
        if ctx.tick in (3, 4):
            ese.pause()

    result = exp.run(4, seed=42, runtime=runtime, reports=True)
    assert (result.status, result.tick) == ("paused", 3)
    assert [(r.tick, f.quantity, f.price) for r in result.reports for f in r.accepted] == [
        (1, 60, 10)]
    assert not exp.world.state["book"]["orders"]
    assert set(exp.world.state["schedule"]["requests"]) == {"3"}
    assert exp.resume().tick == 4
    assert [o.quantity for o in exp.world["甲"].orders] == [2]
    assert [len(r.accepted) for r in exp.resume().reports] == [1, 0, 0, 0]


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y08_explicit_none_is_not_an_omitted_price(runtime):
    exp = _experiment("central")

    @exp.decide(entity="甲")
    def missing(buyer, ctx):
        buyer.buy(2, 100, price=None)

    @exp.allocate
    def wait(orders, plan, ctx):
        pass

    # 常量 None 在转译时即可被 ESE 拒绝，热替换在主体回调时报错。
    error, reason = ((CompileError, r"test_control_switch.py:\d+:\d+: .*price_min.*\[missing\]")
                     if runtime == "compiled" else (ValueError, r"tick=1 P2\.1"))
    with pytest.raises(error, match=reason):
        exp.run(1, seed=42, runtime=runtime)


@pytest.fixture
def switching(start):
    exp = _experiment(start)
    exp.market(_empty)

    @exp.decide(label="全部", together=True)
    def submit(group, ctx):
        home, mill, buyer, other = group
        if ctx.tick == 1:
            mill.sell(2, 8, price=10, expires_at=7)
            mill.sell(2, 9, price=10).at(4)
            if ctx.mode == "market":
                other.produce(0, 2)
                home.labor(1).to(mill)
                mill.goods(2, 5, price=10).to(buyer).at(4)
                mill.loan(10, rate=0, duration=5).to(buyer).at(4)
                home.labor(2).to(mill).at(4)
                mill.fire(1).at(4)
                mill.produce(0, 3).at(4)
        elif ctx.tick == 2:
            mill.orders[0].cancel().at(5)
        elif ctx.tick == 3:
            if ctx.mode == "central":
                mill.buy(2, 3, price=12, expires_at=7)
                buyer.sell(2, 2, expires_at=7)
                home.lend(10, rate=0, duration=5, expires_at=7)
                home.offer_labor(1, wage=6, expires_at=7)
                buyer.sell(2, 4).at(4)
            else:
                buyer.sell(2, 2, price=10, expires_at=7)

    @exp.allocate(every=5)
    def distribute(orders, plan, ctx):
        if ctx.tick == 1:
            plan["丙"].produce(0, 2)
            plan["家庭", "甲"].labor(1)
            plan["甲", "乙"].goods(2, 5, price=10).at(4)
            plan["甲", "乙"].loan(10, rate=0, duration=5).at(4)
            plan["家庭", "甲"].labor(2).at(4)
            plan["甲"].fire(1).at(4)
            plan["甲"].produce(0, 3).at(4)
        elif ctx.tick == 3:
            book = orders.goods(2)
            buy, sell = book.buys[0], book.sells[0]
            if (buy.min_price == buy.max_price == 12 and sell.min_price == sell.max_price == 0
                    and len(orders.loans) == len(orders.labor) == 1):
                plan["乙", "甲"].goods(2, min(buy.quantity, sell.quantity), price=10)
                orders.clear()

    @exp.ese
    def control(ese, ctx):
        if ctx.tick == 5:
            target = "central" if ctx.mode == "market" else "market"
            ese.switch(mode=target, pending="keep")
        if ctx.tick in (3, 4, 5):
            ese.pause()

    yield exp
    if exp._status == "paused":
        exp.stop()


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("start,target", [("market", "central"), ("central", "market")])
@pytest.mark.parametrize("pending", ["keep", "cancel"])
def test_y08_y11_switch_at_pause_then_back_in_control(switching, runtime, start, target, pending):
    exp = switching
    first = exp.run(5, runtime=runtime, seed=42)
    assert (first.status, first.tick, first.mode) == ("paused", 3, start)
    mill = exp.world["甲"]
    schedule = exp.world.state["schedule"]
    assert set(schedule["requests"]) == {"4", "5"}
    assert len(schedule["requests"]["5"]["cancels"]) == 1
    queues = ("goods", "loans", "employment", "layoffs", "production")
    assert all(len(schedule["queues"]["4"][q]) == 1 for q in queues)

    with pytest.raises(ValueError):
        exp.switch(target, pending="discard")
    with pytest.raises(ValueError):
        exp.switch("allocate", pending=pending)
    assert mill.orders[0].quantity == 8
    exp.switch(target, pending=pending)
    exp.switch(target, pending=pending)
    assert not mill.orders and not schedule["requests"]
    keep = pending == "keep"
    if keep:
        assert all(len(schedule["queues"]["4"][q]) == 1 for q in queues)
    else:
        assert not schedule["queues"]
    assert mill.employed == 1 and exp.world["丙"].production[0].due_tick == 3

    second = exp.resume()
    assert (second.status, second.tick, second.mode) == ("paused", 4, target)
    assert exp.world["丙"].stock[2] == 82
    buyer = exp.world["乙"]
    if target == "central":
        assert not exp.world.state["book"]["orders"]
        assert buyer.stock[2] == 58
        assert len(exp.world.state["schedule"]["requests"]["4"]["listings"]) == 1
    else:
        assert buyer.stock[2] == 60 and buyer.orders[0].quantity == 2

    # 第 4 轮按原来源执行保留的指令。第 5 轮由控制函数切回初始模式。
    third = exp.resume()
    assert (third.status, third.tick, third.mode) == ("paused", 5, start)
    assert not exp.world["乙"].orders
    assert exp.world["乙"].stock[2] == (58 if target == "central" else 60) + (5 if keep else 0)
    assert len(exp.world["乙"].debts) == int(keep)
    assert exp.world["甲"].employed == (2 if keep else 1)
    assert [job.batches for job in exp.world["甲"].production] == ([3] if keep else [])
    assert exp.resume().status == "completed"
    assert (first.mode, second.mode) == (start, target)


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("start", ["market"])
def test_y11_y14_conflicting_switch_ends_only_current_run(switching, runtime):
    exp = switching
    assert exp.run(5, runtime=runtime, seed=42).tick == 3
    view = exp.world
    exp.switch("central", pending="keep")
    with pytest.raises(ValueError, match="冲突"):
        exp.switch("central", pending="cancel")
    with pytest.raises(PermissionError):
        _ = view["甲"]
    with pytest.raises(RuntimeError):
        exp.resume()
    assert exp.run(1, runtime=runtime, seed=42).status == "completed"


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y14_switch_revokes_direct_production_before_decision(runtime):
    exp = _experiment()
    exp.market(_empty)

    @exp.allocate
    def distribute(orders, plan, ctx):
        pass

    @exp.decide(entity="甲", every=5)
    def produce(mill, ctx):
        mill.produce(0, 1)

    @exp.ese
    def change(ese, ctx):
        if ctx.tick == 2:
            ese.switch("central", pending="keep")

    # 切换使主体提前到期。上一轮可提交的生产指令此时只能由分配函数提交。
    with pytest.raises((PermissionError, ValueError), match=r"tick=2 P2\.1.*挂撤单"):
        exp.run(2, runtime=runtime, seed=42)


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
def test_y14_pausing_does_not_grant_global_statistics_to_subjects(tmp_path, runtime):
    exp = _experiment()
    exp.market(_empty)

    @exp.ese
    def inspect(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    @exp.decide(entity="甲")
    def forbidden(mill, ctx):
        if ctx.tick == 2:
            _ = ctx.gi

    reports = tmp_path / "reports"
    assert exp.run(3, runtime=runtime, seed=42, reports=reports).tick == 2
    view = exp.world
    with pytest.raises(RuntimeError):
        exp.run(1)
    with pytest.raises(ValueError):
        exp.switch("central", pending="keep")
    exp.pause()
    assert exp.world is view and view.state["tick"] == 2
    with pytest.raises((PermissionError, ValueError), match=r"tick=2 P2\.1.*gi"):
        exp.resume()
    assert [json.loads(row)["tick"] for row in reports.read_bytes().splitlines()] == [1]
    with pytest.raises(PermissionError):
        _ = view["甲"]
    with pytest.raises(RuntimeError):
        exp.resume()
