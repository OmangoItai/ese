"""Scarf 共同预算。固定初态和输入，直接运行即可核对。"""
import esey
from fractions import Fraction
from ese.loader import World

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"A": 30, "B": 20})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("A", delivery=0)
w.good("B", delivery=0)
w.household(people_per_household=1, money=50)
assert w.build().actual.deposit(3) == 50

def quantities(cash, target_cash, a=1, b=1):
    available = max(0, cash - target_cash)
    demand = a * 30 + b * 20
    if demand == 0:
        return 0, 0
    scale = min(1, Fraction(available) / demand)
    return Fraction(100*a*scale // 1, 100), Fraction(100*b*scale // 1, 100)

assert quantities(50, 0) == (1, 1)
assert quantities(50, 25) == (Fraction(1, 2), Fraction(1, 2))
assert quantities(50, 25, 0, 0) == (0, 0)
assert quantities(50, 25, 2, 1) == (Fraction(62, 100), Fraction(31, 100))

def budget(target_cash):
    x = esey.Experiment(w)

    @x.decide(entity=3)
    def buy(self, ctx):
        a, b = quantities(self.money, target_cash)
        if a > 0:
            self.buy("A", a, price=(0.01, 30))
        if b > 0:
            self.buy("B", b, price=(0.01, 20))

    @x.market
    def inspect(orders, ctx):
        a = orders.goods("A").buys[0]
        b = orders.goods("B").buys[0]
        print("预算", 50 - target_cash, "两品挂单", a.quantity, b.quantity)
        assert a.quantity == b.quantity == (50 - target_cash) / 50
        assert a.quantity * a.max_price + b.quantity * b.max_price == 50 - target_cash

    x.run(1, seed=42)

budget(0)
budget(25)
