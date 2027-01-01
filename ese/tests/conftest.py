from ese_fixtures.market_fixture import sample_market
import pytest
from driver.tick_runner import TickRunner, Listing


def both(ctx, plan):
    e = ctx.self_["entity_id"]
    if ctx.t != 1 or e not in (3, 4):
        return plan, 1
    side = {"seller_id" if e == 3 else "buyer_id": e}
    plan.goods_orders[ctx.t].append(Listing(71, 10, 10, 20, 8, **side))
    return plan, 1


@pytest.fixture
def make():
    def build(duration=1, holdings=None, check=True, log=None, seed=4, reports=True, runner_type=TickRunner, **overrides):
        world = dict(initial_mi={71: 1}, household_count=0, households={}, recipes={}, precision=0, rate_precision=6, pay_period=1,
                     entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3,
                     enterprises={e: ([], 0) for e in range(3, 6)},
                     tax_ratio=(0, 1), n_entities=6, bank_id=1, government_id=2,
                     goods=[(71, [9], duration)], labels={3: [1, 2], 4: [1]},
                     holdings=holdings if holdings is not None else [(3, 71, 20), (4, 0, 200)])
        policy = dict(admit=lambda f: True, market=sample_market, kind=str)
        if "allocate" not in overrides:
            policy["decide"] = both
        policy.update(overrides)
        return runner_type(world, policy, check=check, reports=reports, log=log, seed=seed, mode="allocate" if "allocate" in overrides else "market", runtime="hot")
    return build
