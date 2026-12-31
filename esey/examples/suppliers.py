"""两厂在第 1 轮各挂出全部库存，只改变卖单的排序权重。"""
from pathlib import Path
from tempfile import TemporaryDirectory

from ese.loader import World
from esey import Experiment


world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"面包": 2})
world.bank(money=0, stock={})
world.government(money=0, stock={})
world.good("面包", delivery=1)
for factory, quantity in [("甲厂", 4), ("乙厂", 7)]:
    world.enterprise(factory, products=[], stock={"面包": quantity},
                     labels=["面包厂"], money=0, wage=0)
world.enterprise("面包店", products=[], stock={}, money=100, wage=0)


def trial(priority, log):
    x = Experiment(world)

    @x.decide(label="面包厂")
    def sell(self, ctx):
        if ctx.tick == 1:
            self.sell("面包", self.stock["面包"], price=2)

    @x.decide(entity="面包店")
    def buy(self, ctx):
        if ctx.tick == 1:
            self.buy("面包", 8, price=2)

    @x.market
    def market(orders, ctx):
        orders.goods.match(sells=priority)

    result = x.run(2, seed=42, mi_noise=0, gi_noise=0, reports=True, log=log)
    names = world.roster()
    sold = {"甲厂": 0, "乙厂": 0}
    first, second = result.reports
    # 按实际扣货流水认卖方，再用本轮唯一市场的成交报告核对量价。
    for move in result.moves(good="面包", tick=1, kind="t2_fill"):
        sold[names.name("entity", move["src"][0])] += move["qty"]
    assert all(fill.price == 2 for fill in first.accepted)
    assert sum(fill.quantity for fill in first.accepted) == sum(sold.values())
    assert not list(second.accepted)
    assert not list(result.deliveries("面包", tick=1))
    received = sum(m["qty"] for m in result.deliveries("面包", tick=2)
                   if names.name("entity", m["dst"][0]) == "面包店")
    return sold["甲厂"], sold["乙厂"], received


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        log = Path(folder) / "bread.jsonl"
        # 权重越大越优先。每厂只有一张全库存卖单。
        more = trial(lambda order: order.quantity, log)
        less = trial(lambda order: -order.quantity, log)
    print("规则  甲厂成交  乙厂成交  第2轮面包店收货")
    print("多者优先", *more)
    print("少者优先", *less)
    print("少减多", *(b - a for a, b in zip(more, less)))
    assert more == (1, 7, 8) and less == (4, 4, 8)
