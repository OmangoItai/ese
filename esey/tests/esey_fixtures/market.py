from ese.loader import World
from esey import Experiment


def world(*, households=False):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=10, tax_ratio=(0, 1),
              initial_mi={"钢": 10, "粮": 10})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("钢", delivery=0)
    w.good("粮", delivery=0)
    if households:
        w.household("家庭", people_per_household=3, money=0)
    for name, wage in [("卖方", 0), ("甲", 6), ("乙", 9)]:
        w.enterprise(name, products=[], money=2000, wage=wage, labels=["企业"],
                     stock={"钢": 100, "粮": 100} if name == "卖方" else {})
    return w


def offers(*, expires=2):
    ex = Experiment(world())

    @ex.decide(label="企业", together=True, every=3)
    def decide(firms, ctx):
        seller, a, b = firms
        seller.sell("钢", 100, price=10, expires_at=expires)
        a.buy("钢", 60, price=10, expires_at=expires)
        b.buy("钢", 41, price=10, expires_at=expires)

    return ex
