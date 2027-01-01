"""存储整数与实际值共用的 v9 市场样例。"""
from pathlib import Path

from driver.ese_driver import decide
from driver.tick_runner import TickRunner


MARKET_CHECKPOINT = Path(__file__).resolve().parents[2] / "ese/docs/design/vectors/market-v9-t1.json"
MARKET_END = "a39bbe4484723a1b1ec521a839f60f89e9cc5215df85f8d636e6c273da77d4bd"


def admit(fill):
    return True


def market_world():
    return dict(
        n_entities=7, bank_id=1, government_id=2,
        entity_kinds=["Sink", "Bank", "Government", "Household", "Household", "Enterprise", "Enterprise"],
        labels={i: [7] for i in (3, 4, 5, 6)}, household_count=2,
        households={3: (3, 6000), 4: (3, 6000)}, enterprises={5: ([2], 200), 6: ([3], 200)},
        goods=[(2, [7, 8], 1), (3, [], 1)],
        holdings=[(1, 0, 6000), (5, 0, 3000), (6, 0, 6000), (6, 2, 1200)],
        recipes={0: ({}, {2: 1200}, 3, 3), 1: ({2: 1200}, {3: 600}, 3, 3)},
        initial_mi={2: 250, 3: 1000}, precision=2, rate_precision=6, pay_period=5, tax_ratio=(0, 1),
    )


@decide(labels=[7], mode="once")
def schedule(subjects, plan):
    plan.loans[1].add(seller_id=3, buyer_id=5, good_id=0, qty=500, price=10000, duration=3)
    plan.employment[1].add(seller_id=3, buyer_id=5, good_id=1, qty=3, price=200)
    plan.production[1].add(entity_id=5, recipe=0, batches=1)
    plan.goods_orders[1].add(seller_id=6, good_id=2, qty=100, price_min=200, price_max=300, deleted_at=7)
    plan.goods_orders[2].add(buyer_id=4, good_id=2, qty=100, price_min=200, price_max=300, deleted_at=7)
    plan.layoffs[4].add(entity_id=5, count=1)
    plan.goods[4].add(seller_id=6, buyer_id=4, good_id=2, qty=100, price=250)
    plan.employment[5].add(seller_id=4, buyer_id=5, good_id=1, qty=1, price=200)
    plan.production[6].add(entity_id=5, recipe=0, batches=1)
    return plan, 30


def market():
    return [], [], []


@decide(labels=[7], mode="once")
def actual_schedule(subjects, plan):
    plan.loans[1].add(seller_id=3, buyer_id=5, good_id=0, qty=5, price=0.01, duration=3)
    plan.employment[1].add(seller_id=3, buyer_id=5, good_id=1, qty=3, price=2)
    plan.production[1].add(entity_id=5, recipe=0, batches=1)
    plan.goods_orders[1].add(seller_id=6, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=7)
    plan.goods_orders[2].add(buyer_id=4, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=7)
    plan.layoffs[4].add(entity_id=5, count=1)
    plan.goods[4].add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=2.5)
    plan.employment[5].add(seller_id=4, buyer_id=5, good_id=1, qty=1, price=2)
    plan.production[6].add(entity_id=5, recipe=0, batches=1)
    return plan, 30


def hot(world, strategies, mode="market", units="actual", **kw):
    return TickRunner(world, strategies, mode=mode, seed=42, runtime="hot", units=units, **kw)
