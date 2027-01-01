from collections import Counter

from ese_fixtures.market_fixture import sample_market
import pytest
from ese_fixtures.failure_fixture import assert_failed
from driver.tick_runner import Listing, RegulateDecl


def test_nine_stages(make):
    seen = []
    def due(orders):
        ids = tuple(o.order_id for o in orders)
        seen.append(("due", ids))
        return ids
    def decide(c, plan):
        e = c.self_["entity_id"]
        seen.append(("decide", e))
        with pytest.raises(TypeError):
            c.gov["x"] = 3
        assert c.gov.get("x") == (None if c.t == 1 else 2)
        if e not in (3, 4) or c.t > 1:
            return plan, 1
        side = {"seller_id": 3} if e == 3 else {"buyer_id": 4}
        plan.goods_orders[c.t].append(Listing(71, 3, 15, 15, 2, **side))
        return plan, 1
    def mark(name, value):
        def fn(*args):
            seen.append(name)
            return value
        return fn
    r = make(0, decide=decide, order_due=due, regulate=mark("rules", RegulateDecl(gov_next={"x":2})),
             market=lambda *groups: seen.append("market") or sample_market(*groups), admit=mark("admit",True))
    assert r.step()["cleared_now"] == [2]
    assert seen[0] == ("due", ())
    assert Counter(seen[1:7]) == Counter([*(("decide", e) for e in range(1, 6)), "rules"])
    assert seen[7:] == ["market", "admit", ("due", (2,))]
    r.step()


def test_past_clears_before_decision(make):
    r = make()
    r.step()
    states = {}
    def observe(c, plan):
        states[c.self_["entity_id"]] = c.self_
        return plan, 1
    r.mount({"decide": observe, "market": sample_market}, "2", schedule="inherit")
    assert r.step()["cleared_past"] == [2]
    assert states[3]["ledger"][0]["hold"] == 150
    assert states[4]["ledger"][71]["hold"] == 10
    assert not states[4]["orders"]


@pytest.mark.parametrize("bad", [
    None, {"unknown": 1}, {"tax_ratio": (0, 1)}, {"listings": 2}, {},
])
def test_invalid_declarations_are_atomic(make, bad):
    r = make(decide=lambda c, plan: bad)
    with pytest.raises(ValueError, match="plan"):
        r.step()
    assert_failed(r)


@pytest.mark.parametrize("bad", [
    2, {},
    *[dict(Listing(71, 1, 1, 2, 3, seller_id=3), **d)
      for d in ({"qty": "1"}, {"side": "sell"}, {"settle_in": 0}, {"deleted_at": 0}, {"buyer_id": 3})],
    {"entity_id": 3, "order_id": "x"},
])
def test_invalid_market_request_is_atomic(make, bad):
    def decide(c, plan):
        if c.self_["entity_id"] == 3:
            plan.goods_orders[1].append(Listing(71, 1, 1, 2, 3, seller_id=3))
            queue = plan.cancels if isinstance(bad, dict) and "order_id" in bad else plan.goods_orders
            queue[1].append(bad)
        return plan, 1

    r = make(decide=decide)
    with pytest.raises((ValueError, TypeError)):
        r.step()
    assert_failed(r)


@pytest.mark.parametrize("bad", [{"listings":[]},{"cancels":[]},{"verdict":True},
                                  {"tax_ratio":(1,0)},{"gov_next":{"x":"s"}}])
def test_invalid_policy(make,bad):
    with pytest.raises((ValueError, TypeError)):
        make(regulate=lambda c:bad).step()


def test_invalid_due_permutation(make):
    r = make(order_due=lambda orders: [99,99])
    with pytest.raises(ValueError):
        r.step()
    assert_failed(r)


def test_expiry_before_decision(make):
    def fn(c, plan):
        if c.self_["entity_id"] != 3:
            return plan, 1
        if c.t > 1:
            assert c.self_["ledger"][71]["hold"] == 20
            assert not c.self_["orders"]
            return plan, 1
        plan.goods_orders[c.t].append(Listing(71,5,1,2,2,seller_id=3))
        return plan, 1
    r = make(decide=fn)
    r.step()
    assert r.step()["expired"] == 1


def test_listing_never_reserves_stock(make):
    def fn(c, plan):
        if c.self_["entity_id"] != 3:
            return plan, 1
        for q in (2, 22, 1):
            plan.goods_orders[c.t].append(Listing(71, q, 1, 2, 2, seller_id=3))
        return plan, 1
    r = make(decide=fn)
    assert r.step()["skipped"] == 0
    assert r.ledger_of(3)[71]["hold"] == 20


def test_no_strategy_and_long_run(make):
    r = make(decide=lambda c, plan: (plan, 1))
    assert not any(o["proposed"] for o in r.run(100))
    r.engine.verify()

def test_all_cancellations_before_new_listings(make):
    def decide(c, plan):
        if c.self_["entity_id"] != 3:
            return plan, 1
        listing = Listing(71,10,1,2,4,seller_id=3)
        plan.goods_orders[c.t].append(listing)
        if c.t > 1:
            plan.cancels[c.t].append(entity_id=3, order_id=0)
        return plan, 1
    r = make(decide=decide)
    r.step()
    assert r.step()["skipped"] == 0
    assert r.ledger_of(3)[71]["hold"] == 20


def test_mixed_side_batch(make):
    def decide(c, plan):
        if c.self_["entity_id"] != 3:
            return plan, 1
        plan.goods_orders[c.t].append(Listing(71, 1, 10, 15, 2, seller_id=3))
        plan.goods_orders[c.t].append(Listing(71, 1, 1, 3, 2, buyer_id=3))
        return plan, 1
    r = make(decide=decide)
    assert r.step()["proposed"] == 0
    import json
    orders = json.loads(r.engine.snapshot())["book"]["orders"]
    assert [(o["seller_id"],o["buyer_id"]) for o in orders] == [(3,0),(0,3)]
