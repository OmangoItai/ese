"""热替换原地暂停。用真实 ESE 工作状态核对权限、单位和跨轮失效。"""

from fractions import Fraction

import pytest
from ese.loader import World

import esey


def _experiment(mode="market"):
    world = World(seed=42, precision=2, rate_precision=6, pay_period=10,
                  initial_mi={"钢材": 10}, tax_ratio=(0, 1))
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("钢材", delivery=0)
    world.recipe({}, {"钢材": 2}, workers=1, duration=2, name="炼钢")
    world.household(people_per_household=3, money=50, labels=["参与"])
    world.enterprise("轧钢厂", products=["钢材"], wage=5, money=100,
                     stock={"钢材": 10}, labels=["企业", "参与"])
    world.enterprise(products=[], wage=1, money=0, stock={})
    exp = esey.Experiment(world, mode=mode)

    @exp.market
    def empty(orders, ctx):
        pass

    @exp.allocate
    def central(orders, plan, ctx):
        if ctx.tick == 1:
            plan["轧钢厂"].fire(1).at(3)

    return exp


def test_y11_y14_working_state_and_stale_views():
    exp = _experiment()
    before, after = [], []

    @exp.ese
    def stop(ese, ctx):
        before.append(ctx.tick)
        if ctx.tick == 101:
            ese.pause()

    @exp.ese
    def observe(ese, ctx):
        after.append(ctx.tick)
        if ctx.tick == 101:
            assert ctx.gov["quota"] == 7

    @exp.decide(entity="轧钢厂")
    def see(self, ctx):
        if ctx.tick == 101:
            assert self.stock[2] == 0 and self.money == Fraction(401, 4)

    paused = exp.run(120, seed=42, reports=True)
    assert (paused.status, paused.ticks, paused.tick) == ("paused", 100, 101)
    w = exp.world
    assert [e.id for e in w] == [1, 2, 3, 4, 5]
    assert [e.id for e in w.enterprises] == [4, 5]
    assert [e.id for e in w.households] == [3]
    assert [e.id for e in w.label("企业")] == [4]
    assert (w.bank.id, w.government.id) == (1, 2)
    assert w.households[3].population == 3 and w.enterprises[5].available == 0
    assert w.enterprises["轧钢厂"].id == w[4].id
    with pytest.raises(KeyError):
        _ = w.enterprises[3]

    home, mill = w[3], w["轧钢厂"]
    gov = w.state["gov"]
    stock = mill.stock
    cash = w.state["ledger"]["rows"][3][0]["bal"]
    assert stock["钢材"] == 10
    home.money -= 0.25
    assert cash[0] == Fraction(199, 4) and mill.money == 100
    mill.money += Fraction(1, 4)
    stock["钢材"] = 0
    assert w[4].stock[2] == 0
    home.stock[2] = 10
    assert w.state["ledger"]["rows"][3][1]["bal"][0] == 10
    gov["quota"] = 7
    assert w.state["gi"]["entities"]["4"]["cash"] == 100
    assert len(before) == 101 and len(after) == 100
    completed = exp.resume()
    assert (completed.status, completed.ticks, completed.tick) == ("completed", 120, 121)
    assert before == after == list(range(1, 121))
    assert len(list(paused.reports)) == 100 and len(list(completed.reports)) == 120
    for access in (lambda: w[4], lambda: home.money, lambda: stock[2], lambda: cash[0],
                   lambda: gov.__setitem__("quota", 9), lambda: setattr(mill, "money", 0)):
        with pytest.raises(PermissionError):
            access()


def test_repeated_pause_releases_previous_nested_handles():
    exp = _experiment()

    @exp.ese
    def pause(ese, ctx):
        if ctx.tick < 3:
            ese.pause()

    assert exp.run(3, seed=42).ticks == 0
    old = exp.world
    old_map = old.state["business"]["definition"]["households"]
    old_map["3"][0] = 3
    with pytest.raises(ValueError):
        old[3].money = -1
    assert old[3].money == 50
    assert exp.resume().ticks == 1
    assert exp.world is not old
    with pytest.raises(PermissionError):
        _ = old_map["3"]
    assert exp.world[3].population == 3
    state = exp.world.state
    assert exp.stop().status == "terminated"
    with pytest.raises(PermissionError):
        _ = state["tick"]


def test_edited_definition_is_local_to_one_run():
    exp = _experiment()
    seen = []

    @exp.ese
    def pause(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    @exp.decide(label="参与", together=True)
    def observe(pair, ctx):
        home, mill = pair
        seen.append((home.population, home.available, mill.wage))

    assert exp.run(2, seed=42).ticks == 1
    exp.world[3].population = 4
    exp.world.state["business"]["definition"]["enterprises"]["4"][1] = 6
    assert exp.resume().ticks == 2
    assert exp.run(1, seed=42).ticks == 1
    assert seen == [(3, 3, 5), (4, 4, 6), (3, 3, 5)]


def test_pause_reads_live_orders_work_debt_and_employment():
    exp = _experiment()

    @exp.decide(label="参与", together=True)
    def schedule(group, ctx):
        home, mill = group
        if ctx.tick == 1:
            home.loan(5, rate=0, duration=4).to(mill)
            home.labor(1).to(mill)
            mill.produce("炼钢", 1)
            mill.sell(2, 2, price=(9, 11), expires_at=4)
        if ctx.tick == 2:
            assert mill.orders[0].quantity == 1

    @exp.ese
    def pause(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    assert exp.run(3, seed=42).status == "paused"
    home, mill = exp.world[3], exp.world[4]
    for row in (mill, mill.debts[0]):
        with pytest.raises(AttributeError, match="id.*只读"):
            row.id = 42
        with pytest.raises(AttributeError, match="id.*只读"):
            del row.id
    assert mill.id == 4
    order, = mill.orders
    assert (order.quantity, order.min_price, order.max_price) == (2, 9, 11)
    order.quantity = 1
    assert mill.orders[0].quantity == 1
    assert home.available == 2 and home.employers[0].enterprise_id == 4
    assert mill.wage == 5 and mill.employees[0].count == 1
    assert (mill.employed, mill.occupied, mill.available) == (1, 1, 0)
    assert home.claims[0].id == mill.debts[0].id
    assert (mill.debts[0].creditor_id, mill.debts[0].outstanding) == (3, 5)
    task, = mill.production("炼钢")
    assert (task.workers, task.batches, task.due_tick) == (1, 1, 3)
    assert exp.resume().ticks == 3
    with pytest.raises(PermissionError):
        order.quantity = 1


@pytest.mark.parametrize("start, target", [("market", "central"), ("central", "market")])
@pytest.mark.parametrize("pending", ["keep", "cancel"])
def test_p55_switch_clears_current_and_future_listings(start, target, pending):
    exp = _experiment(start)
    seen = []

    @exp.decide(entity="轧钢厂")
    def submit(self, ctx):
        seen.append(ctx.mode)
        if ctx.tick == 1:
            self.sell(2, 2, price=5, expires_at=5)
            self.sell(2, 2, price=5).at(3)
            if ctx.mode == "market":
                self.fire(1).at(3)
        else:
            assert not self.orders
            assert not self.plan.at(3).goods_orders
            assert len(self.plan.at(3).layoffs) == int(pending == "keep")

    @exp.ese
    def pause(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    exp.run(3, seed=42)
    mill = exp.world[4]
    assert len(mill.orders) == 1
    exp.switch(target, pending=pending)
    assert not mill.orders
    assert exp.resume().mode == target
    assert seen == [start, target, target]
