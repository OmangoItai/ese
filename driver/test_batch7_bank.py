"""通过运行入口验证银行策略、分摊与成交记账。"""
import pytest
from tick_runner import DecideDecl, RegulateDecl, Listing


@pytest.mark.parametrize("deposit", [0, 1, 5])
def test_admit_independent_of_deposit(make, deposit):
    r = make(deposit=lambda x: (71 if x["seller_id"] else 0, deposit))
    out = r.step()
    assert out["accepted"][0]["price"] == 15
    assert r.ledger_of(3)[71]["frozen"] == deposit
    assert r.ledger_of(3)[71]["hold"] == 10-deposit
    assert r.ledger_of(4)[0]["hold"] == 50-deposit
    assert r.ledger_of(0)[0]["in_transit"] == 150
    assert r.ledger_of(0)[71]["in_transit"] == 10
    assert r.due_at(1) == [2]
    assert r.ledger_of(2) == {}


def test_reject_has_no_side_effects(make):
    r = make(admit=lambda f: False)
    out = r.step()
    assert out["proposed"] == 1 and not out["accepted"]
    assert not r.due_at(1) and not r.ledger_of(0) and not r.ledger_of(2)
    assert r.ledger_of(3)[71]["hold"] == 18
    assert r.step()["proposed"] == 1


def test_tax_uses_effective_policy_and_net_is_fixed(make):
    def decide(c):
        e = c.self_["entity_id"]
        if c.t != 1 or e not in (3, 4):
            return {}
        return DecideDecl([Listing(71, 10, 15, 15, 5, seller_id=3) if e == 3
                           else Listing(71, 10, 15, 15, 5, buyer_id=4)])
    r = make(decide=decide, regulate=lambda c: RegulateDecl((1, 10) if not c.t else (0, 1)))
    r.step()
    assert r.step()["accepted"][0]["tax"] == 15
    assert r.ledger_of(2)[0]["hold"] == 15
    assert r.ledger_of(0)[0]["in_transit"] == 135
    r.step()
    assert r.ledger_of(3)[0]["hold"] == 135


@pytest.mark.parametrize("reverse", [False, True])
def test_partial_fill_and_cancel(make, reverse):
    def decide(c):
        e = c.self_["entity_id"]
        if c.t == 1 and e == 3:
            return DecideDecl(cancels=[0])
        if c.t:
            return {}
        if e == 3:
            return DecideDecl([Listing(71, 10, 10, 10, 4, seller_id=e)])
        if e in (4, 5):
            return DecideDecl([Listing(71, e, 10, 10, 4, buyer_id=e)])
        return {}
    r = make(duration=2, holdings=[(3,71,20),(4,0,100),(5,0,100)], decide=decide,
             deposit=lambda o: (71,7) if o["seller_id"] else (0,0),
             rank_orders=lambda ids: ids[::-1] if reverse else ids,
             admit=lambda f: f["buyer_id"] == 4)
    assert len(r.step()["accepted"]) == 1
    r.step()
    assert r.ledger_of(3)[71]["frozen"] == 2
    r.step()
    assert r.ledger_of(3)[71]["hold"] == 16
    assert r.ledger_of(4)[71]["hold"] == 4

def test_multiple_fills_allocate_all_collateral(make):
    def decide(c):
        e = c.self_["entity_id"]
        if c.t or e<3:
            return {}
        if e == 3:
            return DecideDecl([Listing(71,10,10,10,5,seller_id=e)])
        return DecideDecl([Listing(71,4 if e==4 else 6,10,10,5,buyer_id=e)])
    r = make(holdings=[(3,71,20),(4,0,60),(5,0,60)],decide=decide,
             deposit=lambda o:(71,7) if o["seller_id"] else (0,0))
    assert len(r.step()["accepted"]) == 2
    import json
    pending = json.loads(r.engine.snapshot())["pending"]
    assert [p["deposits"][0][1] for p in pending.values()] == [2,5]
    r.step()
    assert r.ledger_of(3)[71]["hold"] == 10
    assert r.ledger_of(3)[71]["frozen"] == 0
