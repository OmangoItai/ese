"""十期蛛网对照。命令行可选 hot 或 compiled。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from ese.loader import World
from esey import Experiment


def farm_world():
    world = World(seed=42, precision=0, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"粮": 32768})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("粮", delivery=0)
    world.recipe({}, {"粮": 1}, workers=0, duration=1)
    world.enterprise("农场", products=["粮"], money=0, wage=0,
                     stock={"粮": 33280}, labels=["交易方"])
    world.enterprise("买家", products=[], money=12000000000, wage=0,
                     stock={}, labels=["交易方"])
    return world


def trial(world, a, b, bump, rounds, runtime, log):
    """反应系数为 a/b，首期成交价增加 bump。"""
    expected = 33280
    for t in range(2, rounds + 1, 2):
        delta, remainder = divmod(a * (32768 - expected + (bump if t == 2 else 0)), b)
        if remainder:
            raise ValueError(f"第 {t} 轮开工倍数须为整数")
        expected = 32768 + delta
    invalid = str(Path(log).with_suffix(".invalid"))
    x = Experiment(world)

    @x.decide(label="交易方", together=True)
    def trade(group, ctx):
        farm, buyer = group
        if ctx.tick % 2 == 1:
            q = farm.stock[2]
            farm.sell(2, q, price=(1, 65535))
            buyer.buy(2, q, price=(1, 65535))
        else:
            change = a * (ctx.mi[2].price_avg - 32768)
            farm.produce(0, 32768 + change // b)

    @x.market.goods
    def clear_grain(goods, ctx):
        if ctx.tick % 2 == 0:
            return []
        book = goods(2)
        buy, sell = book.buys[0], book.sells[0]
        price = 65536 - sell.quantity
        if ctx.tick == 1:
            price += bump
        return [(buy, sell, sell.quantity, price)]

    @x.market
    def market(orders, ctx):
        orders.goods.clear_grain()

    @x.ese
    def check_start(ese, ctx):
        if ctx.tick == 3:
            jobs = ctx.gi.production[3]
            expected = 32768 + a * (32256 + bump - 32768) // b
            if len(jobs) != 1 or jobs[0].due_tick != 3 or jobs[0].batches != expected:
                ese.save(invalid)

    result = x.run(rounds, runtime=runtime, seed=42, reports=True, log=log)
    assert not Path(invalid).exists(), "第 3 轮在制任务与预期不符"
    fills = [f for report in result.reports for f in report.accepted]
    assert len(fills) == (rounds + 1) // 2
    assert (fills[0].price, fills[0].quantity) == (32256 + bump, 33280)
    made = sum(m["qty"] for m in result.moves(good=2, tick=3, kind="production")
               if m["src"] is None)
    sent = sum(m["qty"] for m in result.deliveries("粮", tick=3))
    assert made == sent == fills[1].quantity == 32768 + a * (bump - 512) // b
    return fills[-1].price, sent


def compare(runtime="hot"):
    world = farm_world()
    with TemporaryDirectory() as directory:
        log = Path(directory) / "grain.jsonl"
        prices = [trial(world, a, b, 0, 19, runtime, log)[0] for a, b in [(1, 1), (1, 2)]]
        assert prices == [33280, 32769]
        print("第十期价格", *prices)
        for a, b in [(1, 2), (1, 1), (3, 2)]:
            base = trial(world, a, b, 0, 3, runtime, log)[1]
            changed = trial(world, a, b, 2, 3, runtime, log)[1]
            assert changed - base == 2 * a // b
            print(f"反应系数 {a}/{b}  第三轮交货 {base} → {changed}  差值 +{changed - base}")


if __name__ == "__main__":
    compare(*sys.argv[1:])
