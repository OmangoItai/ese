"""A bakery sets a price, buys flour, bakes to order and sells the bread."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from esey import Experiment, World


BUDGETS = (5, 5, 5, 5, 7, 7, 7, 7, 9, 9)
PRICES = (5, 7, 9)
FLOUR_COST = 3

# The two README translations use the same model with different names.
ENGLISH = "--en" in sys.argv[1:]
if ENGLISH:
    FLOUR, BREAD, BAKE = "Flour", "Bread", "Bake bread"
    MILL, BAKERY, CUSTOMER = "Flour mill", "Happy Bakery", "Customer"
    FOOD_RETAIL = "Food Retail"
else:
    FLOUR, BREAD, BAKE = "面粉", "面包", "烤面包"
    MILL, BAKERY, CUSTOMER = "面粉厂", "幸福面包店", "顾客"
    FOOD_RETAIL = "食品零售"


def make_bread(shop, orders, price, cost):
    if not orders or price <= cost:
        return
    missing = orders - shop.stock[FLOUR]
    if missing > 0:
        shop.buy(FLOUR, missing, price=cost)
    else:
        shop.produce(BAKE, orders)


def trial(price, cost):
    # Each customer preorders one loaf if the price fits their budget.
    orders = sum(budget >= price for budget in BUDGETS)
    world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={FLOUR: cost, BREAD: price})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good(FLOUR, delivery=0)
    world.good(BREAD, delivery=0)
    world.recipe({FLOUR: 1}, {BREAD: 1}, workers=0, duration=1).rename(BAKE)
    world.enterprise(MILL, products=[], stock={FLOUR: 10}, money=0, wage=0)
    world.enterprise(BAKERY, products=[BREAD], stock={}, money=100, wage=0,
                     labels=[FOOD_RETAIL])
    for budget in BUDGETS:
        world.household(people_per_household=1, money=budget, labels=[CUSTOMER])

    exp = Experiment(world)

    @exp.decide(label=FOOD_RETAIL)
    def retail(shop, ctx):
        bread = shop.stock[BREAD]
        if bread:
            shop.sell(BREAD, bread, price=price)

    @exp.decide(entity=BAKERY)
    def bakery(shop, ctx):
        if shop.stock[BREAD]:
            retail(shop, ctx)
        else:
            make_bread(shop, orders, price, cost)

    @exp.decide(entity=MILL)
    def supply(mill, ctx):
        if ctx.tick == 1:
            mill.sell(FLOUR, 10, price=cost)

    @exp.decide(label=CUSTOMER)
    def buy(home, ctx):
        if ctx.tick == 3 and home.money >= price:
            home.buy(BREAD, 1, price=price)

    @exp.market
    def clear(orders, ctx):
        orders.goods.match()

    with TemporaryDirectory() as folder:
        result = exp.run(3, seed=42, log=Path(folder) / "moves.jsonl")
        bought = sum(row["qty"] for row in result.deliveries(FLOUR))
        sold = sum(row["qty"] for row in result.deliveries(BREAD))
        profit = price * sold - cost * bought
        return sold, profit


if __name__ == "__main__":
    print("Price | Sold | Profit" if ENGLISH else " 售价 | 销量 |   利润")
    profits = {}
    for price in PRICES:
        sold, profits[price] = trial(price, FLOUR_COST)
        print(f"{price:>5} | {str(sold):>4} | {str(profits[price]):>6}")
    print("Best price:" if ENGLISH else "最佳售价", max(profits, key=profits.get))
