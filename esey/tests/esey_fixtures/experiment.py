from ese.loader import World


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


def blank(orders, ctx):
    pass
