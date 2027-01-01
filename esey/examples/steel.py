"""How much steel is ready on day 4 if the ore arrives a day late?"""

from pathlib import Path
from tempfile import TemporaryDirectory

from esey import Experiment, World


def trial(delivery_days):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi={"铁矿石": 20, "钢": 100})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("铁矿石", delivery=delivery_days)
    w.good("钢", delivery=1)
    w.recipe({"铁矿石": 10}, {"钢": 1}, workers=1, duration=1).rename("炼钢")
    w.household("工人", people_per_household=10, money=2000)
    w.enterprise("矿场", products=[], stock={"铁矿石": 100}, money=0, wage=0)
    w.enterprise("钢厂", products=["钢"], stock={}, money=200, wage=10)
    x = Experiment(w)

    @x.decide(entity="钢厂")
    def plan(mill, ctx):
        if ctx.tick == 1:
            mill.borrow(2000, rate=0.01, duration=30)
            mill.buy("铁矿石", 100, price=20)
            mill.hire(5)
            mill.produce("炼钢", 10).at(3)

    @x.decide(entity="矿场")
    def supply(mine, ctx):
        if ctx.tick == 1:
            mine.sell("铁矿石", 100, price=20)

    @x.decide(entity="工人")
    def work(home, ctx):
        if ctx.tick == 1:
            home.lend(2000, rate=0.01, duration=30)
            home.offer_labor(10, wage=10)

    @x.market
    def clear(orders, ctx):
        orders.loans.match()
        orders.goods.match()
        orders.labor.match()

    with TemporaryDirectory() as folder:
        result = x.run(4, seed=42, log=Path(folder) / "moves.jsonl")
        shipment, = result.deliveries("铁矿石")
        output = sum(m["qty"] for m in result.moves(good="钢", kind="production"))
        return shipment["tick"], output


if __name__ == "__main__":
    for days in (2, 3):
        arrival, steel = trial(days)
        print(f"Ore arrives on day {arrival} -> steel by day 4: {steel}")
