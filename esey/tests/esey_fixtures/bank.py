from ese.loader import World
from esey import Experiment


def firms(cash, goods=(0,), inventory=None):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1, tax_ratio=(0, 1),
              initial_mi={f"G{i}": 1 for i in range(len(goods))})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for i, delivery in enumerate(goods):
        w.good(f"G{i}", delivery=delivery)
    for i, money in enumerate(cash, 3):
        w.enterprise(f"E{i}", products=[], stock=(inventory or {}).get(i, {}),
                     money=money, wage=0, labels=["企业"])
    return Experiment(w, mode="central")
