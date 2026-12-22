import pytest
from tick_runner import TickRunner, DecideDecl, Listing


def both(ctx):
    e = ctx.self_["entity_id"]
    if ctx.t or e not in (3, 4):
        return DecideDecl()
    return DecideDecl([Listing(71, 10, 10, 20, 8, **{"seller_id" if e == 3 else "buyer_id": e})])


@pytest.fixture
def make():
    def build(duration=1, holdings=None, check=True, log=None, seed=4, **overrides):
        world = dict(n_entities=6, bank_id=1, government_id=2,
                     goods=[(71, [9], duration)], labels={3: [1, 2], 4: [1]},
                     holdings=holdings if holdings is not None else [(3, 71, 20), (4, 0, 200)])
        policy = dict(decide=both, deposit=lambda o: (71, 2) if o["seller_id"] else (0, 5),
                      admit=lambda f: True, price=lambda a, b: (1, 2), kind=str)
        policy.update(overrides)
        return TickRunner(world, policy, check=check, log=log, seed=seed)
    return build
