"""同一张卖单多留一轮，第二笔订单能买到多少茶杯？"""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ese.loader import World
from esey import Experiment


world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"茶杯": 2.5})
world.bank(money=0, stock={})
world.government(money=0, stock={})
world.good("茶杯", delivery=1)
world.enterprise("瓷厂", products=[], stock={"茶杯": 6}, money=0, wage=0)
world.enterprise("店", products=[], stock={}, money=100, wage=0)


def quantities(result):
    """一次遍历交货流水，按轮返回（成交量，收货量）。"""
    received = Counter()
    for move in result.deliveries("茶杯"):
        received[move["tick"]] += move["qty"]
    rows = []
    for report in result.reports:
        assert report.tick == len(rows) + 1
        assert all(f.price == 2.5 and f.due_at == report.tick + 1 for f in report.accepted)
        sold = sum(f.quantity for f in report.accepted)
        rows.append((sold, received[report.tick]))
    return rows


def trial(expires_at, reports, log):
    x = Experiment(world)

    @x.decide(entity="瓷厂")
    def supply(self, ctx):
        if ctx.tick == 1:
            self.sell("茶杯", self.stock["茶杯"], price=2.5, expires_at=expires_at)

    @x.decide(entity="店")
    def buy(self, ctx):
        if ctx.tick == 1:
            self.buy("茶杯", 2, price=2.5)
        elif ctx.tick == 2:
            self.buy("茶杯", 5, price=2.5)

    @x.market
    def clear(orders, ctx):
        orders.goods.match()

    @x.ese
    def inspect(ese, ctx):
        if ctx.tick == 3:
            ese.pause()

    before = x.run(3, seed=42, reports=reports, log=log)
    assert (before.status, before.ticks, before.tick) == ("paused", 2, 3)
    assert x.world["店"].stock["茶杯"] == 2
    first_two = quantities(before)
    after = x.resume()
    assert (after.status, after.ticks, after.tick) == ("completed", 3, 4)
    return before, after, first_two, quantities(after)


def reread(run):
    before, after, first_two, all_three = run
    assert quantities(before) == first_two == all_three[:2]
    assert quantities(after) == all_three
    return all_three


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        reports = Path(folder) / "reports.jsonl"
        log = Path(folder) / "moves.jsonl"
        # expires_at 指开始失效的轮次。两场都只在第 1 轮挂一次卖单。
        base = trial(2, reports, log)
        extended = trial(3, reports, log)
        # 文件已追加两场。重读四份结果，核对各自的起止位置。
        original, changed = reread(base), reread(extended)

    assert original == [(2, 0), (0, 2), (0, 0)]
    assert changed == [(2, 0), (4, 2), (0, 4)]
    for tick, ((sold, got), (new_sold, new_got)) in enumerate(zip(original, changed, strict=True), 1):
        print(f"第 {tick} 轮  成交 {sold} → {new_sold}，差值 {new_sold - sold}  "
              f"收货 {got} → {new_got}，差值 {new_got - got}")
