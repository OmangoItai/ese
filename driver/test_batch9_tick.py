import pytest
from tick_runner import DecideDecl, Listing, RegulateDecl


def test_nine_stages(make):
    seen = []
    def due(ids):
        seen.append(("due", ids))
        return ids
    def decide(c):
        e = c.self_["entity_id"]
        seen.append(("decide", e))
        with pytest.raises(TypeError):
            c.gov["x"] = 3
        assert c.gov.get("x") == (None if not c.t else 2)
        if e not in (3, 4) or c.t:
            return {}
        return DecideDecl([Listing(71, 3, 15, 15, 2, seller_id=3) if e == 3
                           else Listing(71, 3, 15, 15, 2, buyer_id=4)])
    def mark(name, value):
        def fn(*args):
            seen.append(name)
            return value
        return fn
    r = make(0, decide=decide, order_due=due, regulate=mark("rules", RegulateDecl(gov_next={"x":2})),
             deposit=mark("deposit",(0,0)), price=mark("price",(0,1)), admit=mark("admit",True))
    assert r.step()["cleared_now"] == [2]
    assert seen == [("due", ()), *(("decide", e) for e in range(1,6)), "rules",
                    "deposit", "deposit", "price", "admit", ("due", (2,))]
    r.step()


def test_past_clears_before_decision(make):
    r = make()
    r.step()
    states = {}
    def observe(c):
        states[c.self_["entity_id"]] = c.self_
        return {}
    r.mount({"decide": observe}, "2")
    assert r.step()["cleared_past"] == [2]
    assert states[3]["ledger"][0]["hold"] == 150
    assert states[4]["ledger"][71]["hold"] == 10
    assert not states[4]["orders"]


@pytest.mark.parametrize("bad", [
    None, {"unknown": 1}, {"tax_ratio": (0,1)}, {"listings": 2}, {"listings":[2]},
    {"listings":[{}]}, {"cancels": ["x"]},
    *[{"listings":[dict(Listing(71,1,1,2,3,seller_id=1), **d)]}
      for d in ({"qty":"1"},{"side":"sell"},{"settle_in":0},{"deleted_at":0},{"buyer_id":3})]
])
def test_invalid_declarations_are_atomic(make, bad):
    r = make(decide=lambda c: bad)
    before = r.engine.snapshot()
    with pytest.raises((ValueError, TypeError)):
        r.step()
    assert r.engine.snapshot() == before


@pytest.mark.parametrize("bad", [{"listings":[]},{"cancels":[]},{"verdict":True},
                                  {"tax_ratio":(1,0)},{"gov_next":{"x":"s"}}])
def test_invalid_policy(make,bad):
    with pytest.raises((ValueError, TypeError)):
        make(regulate=lambda c:bad).step()


@pytest.mark.parametrize("key", ["rank_goods","rank_orders","order_due"])
def test_invalid_permutation(make,key):
    r = make(**{key:lambda ids: [99,99]})
    with pytest.raises(ValueError):
        r.step()
    assert r.tick == 0


def test_expiry_before_decision_and_no_recomputed_deposit(make):
    calls = []
    def fn(c):
        if c.self_["entity_id"] != 3:
            return {}
        if c.t:
            assert c.self_["ledger"][71]["hold"] == 20
            assert not c.self_["orders"]
            return {}
        return DecideDecl([Listing(71,5,1,2,1,seller_id=3)])
    r = make(decide=fn,deposit=lambda l:calls.append(1) or (71,5))
    r.step()
    assert r.step()["expired"] == 1 and calls == [1]


def test_failed_freeze_stops_remaining_orders(make):
    def fn(c):
        if c.self_["entity_id"] != 3:
            return {}
        return DecideDecl([Listing(71,q,1,2,1,seller_id=3) for q in (2,22,1)])
    r = make(decide=fn,deposit=lambda l:(71,l["qty"]))
    assert r.step()["skipped"] == 2
    assert r.ledger_of(3)[71]["frozen"] == 2


def test_no_strategy_and_long_run(make):
    r = make(decide=lambda c: {})
    assert not any(o["proposed"] for o in r.run(100))
    r.engine.verify()

def test_all_cancellations_before_new_freezes(make):
    def decide(c):
        if c.self_["entity_id"] != 3:
            return {}
        listing = Listing(71,10,1,2,4,seller_id=3)
        return DecideDecl([listing], [0] if c.t else [])
    r = make(decide=decide,deposit=lambda order:(71,20))
    r.step()
    assert r.step()["skipped"] == 0
    assert r.ledger_of(3)[71]["frozen"] == 20


def test_mixed_side_batch(make):
    def decide(c):
        if c.self_["entity_id"] != 3:
            return {}
        return DecideDecl([Listing(71,1,10,15,2,seller_id=3),
                           Listing(71,1,1,3,2,buyer_id=3)])
    r = make(decide=decide,deposit=lambda order:(0,0))
    assert r.step()["proposed"] == 0
    import json
    orders = json.loads(r.engine.snapshot())["book"]["orders"]
    assert [(o["seller_id"],o["buyer_id"]) for o in orders] == [(3,0),(0,3)]
