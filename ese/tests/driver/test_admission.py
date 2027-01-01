"""通过运行入口验证银行策略、部分成交与成交记账。"""
from driver.ese_driver import kernel
from ese_fixtures.market_fixture import sample_market
import pytest
from driver.tick_runner import RegulateDecl, Listing


def test_fully_funded_trade(make):
    r = make()
    out = r.step()
    assert out["accepted"][0]["price"] == 15
    assert r.ledger_of(3)[71]["hold"] == 10
    assert r.ledger_of(4)[0]["hold"] == 50
    assert r.ledger_of(0)[0]["in_transit"] == 150
    assert r.ledger_of(0)[71]["in_transit"] == 10
    assert r.due_at(2) == [2]
    assert r.ledger_of(2) == {}


def test_reject_has_no_side_effects(make):
    r = make(admit=lambda f: False)
    out = r.step()
    assert out["proposed"] == 1 and not out["accepted"]
    assert not r.due_at(2) and not r.ledger_of(0) and not r.ledger_of(2)
    assert r.ledger_of(3)[71]["hold"] == 20
    assert r.step()["proposed"] == 1


def test_tax_uses_effective_policy_and_net_is_fixed(make):
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t != 2 or e not in (3, 4):
            return plan, 1
        side = {"seller_id": 3} if e == 3 else {"buyer_id": 4}
        plan.goods_orders[c.t].append(Listing(71, 10, 15, 15, 5, **side))
        return plan, 1
    r = make(decide=decide, regulate=lambda c: RegulateDecl((1, 10) if c.t == 1 else (0, 1)))
    r.step()
    assert r.step()["accepted"][0]["tax"] == 15
    assert r.ledger_of(2)[0]["hold"] == 15
    assert r.ledger_of(0)[0]["in_transit"] == 135
    r.step()
    assert r.ledger_of(3)[0]["hold"] == 135


@pytest.mark.parametrize("reverse", [False, True])
def test_partial_fill_and_cancel(make, reverse):
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 2 and e == 3:
            plan.cancels[c.t].append(entity_id=e, order_id=0)
            return plan, 1
        if c.t > 1:
            return plan, 1
        if e == 3:
            plan.goods_orders[c.t].append(Listing(71, 10, 10, 10, 4, seller_id=e))
            return plan, 1
        if e in (4, 5):
            plan.goods_orders[c.t].append(Listing(71, e, 10, 10, 4, buyer_id=e))
            return plan, 1
        return plan, 1
    r = make(duration=2, holdings=[(3,71,20),(4,0,100),(5,0,100)], decide=decide,
             market=lambda: sample_market(kernel.orders.goods[::-1] if reverse else kernel.orders.goods,
                                          kernel.orders.loans, kernel.orders.labor),
             admit=lambda f: f["buyer_id"] == 4)
    assert len(r.step()["accepted"]) == 1
    r.step()
    r.step()
    assert r.ledger_of(3)[71]["hold"] == 16
    assert r.ledger_of(4)[71]["hold"] == 4

def test_multiple_fills_have_separate_tickets(make):
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t != 1 or e<3:
            return plan, 1
        if e == 3:
            plan.goods_orders[c.t].append(Listing(71,10,10,10,5,seller_id=e))
            return plan, 1
        plan.goods_orders[c.t].append(Listing(71,4 if e==4 else 6,10,10,5,buyer_id=e))
        return plan, 1
    r = make(holdings=[(3,71,20),(4,0,60),(5,0,60)],decide=decide)
    assert len(r.step()["accepted"]) == 2
    import json
    pending = json.loads(r.engine.snapshot())["pending"]
    assert [p["goods"] for p in pending.values()] == [4,6]
    r.step()
    assert r.ledger_of(3)[71]["hold"] == 10
