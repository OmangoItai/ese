from ese.loader import World
import esey


def _experiment(mode="market"):
    world = World(seed=42, precision=2, rate_precision=6, pay_period=20,
                  tax_ratio=(0, 1), initial_mi={"钢材": 10})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("钢材", delivery=0)
    world.recipe({}, {"钢材": 1}, workers=0, duration=2, name="炼钢")
    world.household("家庭", people_per_household=4, money=100, labels=["全部"])
    for name, inventory, wage in (("甲", 100, 6), ("乙", 60, 9), ("丙", 80, 6)):
        world.enterprise(name, products=["钢材"], money=10000, wage=wage,
                         stock={"钢材": inventory}, labels=["全部", "钢厂"])
    return esey.Experiment(world, mode=mode)


def _empty(orders, ctx):
    pass
