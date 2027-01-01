"""交易、挂单、排程与切换策略。"""
import json

from driver.ese_driver import kernel
from driver.tick_runner import Fill, Listing
from tools.fixtures.business import world


def direct(*fills):
    """为逐轮直接成交测试构造 allocate 策略。"""
    def allocate():
        plan = kernel.plan
        for fill in fills:
            good = fill.get("good_id") if isinstance(fill, dict) else None
            queue = {0: plan.loans, 1: plan.employment}.get(good, plan.goods)
            queue[kernel.tick].append(fill)
        return 1

    return allocate


def state(r):
    return json.loads(r.engine.snapshot())


def submit(c, plan, listings=(), *, layoffs=0, production=()):
    """业务用例每轮将当轮指令分别加入相应队列。"""
    entity = c.self_["entity_id"]
    for order in listings:
        queue = {0: plan.loan_orders, 1: plan.labor_orders}.get(order["good_id"], plan.goods_orders)
        queue[c.t].append(order)
    if layoffs:
        plan.layoffs[c.t].append(entity_id=entity, count=layoffs)
    for recipe, batches in production:
        plan.production[c.t].append(entity_id=entity, recipe=recipe, batches=batches)
    return plan, 1


def orders(group):
    def decide(c, plan):
        return submit(c, plan, group.get(c.self_["entity_id"], [])) if c.t == 1 else (plan, 1)
    return decide


def ask(e, g, q, p):
    return Listing(g, q, p, p, 10, seller_id=e, duration=10 if g == 0 else None)


def bid(e, g, q, p, deleted_at=10, *, duration=1):
    return Listing(g, q, p, p, deleted_at, buyer_id=e, duration=duration if g == 0 else None)


def model():
    return world(labels={e: [1] for e in (3, 4, 5, 6)},
                 holdings=[(3, 0, 100), (3, 2, 10), (4, 0, 100)], pay_period=20)


def append_all(plan, tick):
    plan.goods[tick].append(Fill(3, 4, 2, 1, 3))
    plan.loans[tick].append(Fill(3, 4, 0, 3, 0, 10))
    plan.employment[tick].append(Fill(6, 4, 1, 1, 5))
    plan.layoffs[tick].append(entity_id=4, count=1)
    plan.production[tick].append(entity_id=4, recipe=8, batches=1)
