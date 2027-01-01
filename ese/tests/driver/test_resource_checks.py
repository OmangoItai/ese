"""普通商品不得透支或由银行代偿。"""
from ese_fixtures.market_fixture import sample_market
import json
import pytest


@pytest.mark.parametrize("goods,cash,allow", [(9, 150, True), (10, 149, True), (10, 150, False)])
def test_unfunded_or_rejected_keeps_both_orders(make, goods, cash, allow):
    hooks = []

    def quote(bid, ask, lo, hi):
        hooks.append((bid["buyer_id"], ask["seller_id"]))
        return 15

    r = make(holdings=[(3,71,goods),(4,0,cash),(1,71,100),(1,0,200)],
             admit=lambda f: allow, market=lambda: sample_market(quote=quote))
    before = json.loads(r.engine.snapshot())
    assert not r.step()["accepted"]
    after = json.loads(r.engine.snapshot())
    assert hooks == [(4, 3)]
    assert after["ledger"] == before["ledger"]
    assert not after["pending"] and not after["mi"]
    assert [o["qty"] for o in after["book"]["orders"]] == [10,10]


def test_exact_resources(make):
    r = make(holdings=[(3,71,10),(4,0,150)])
    assert len(r.step()["accepted"]) == 1
    assert not r.ledger_of(3) and not r.ledger_of(4)
    assert r.ledger_of(0)[0]["in_transit"] == 150
