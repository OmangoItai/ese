"""成交时按实际余额判违约，代偿与原付款在到期时一起交付。"""
import pytest
from tick_runner import Listing, DecideDecl, TickRunner


@pytest.mark.parametrize("reserve,paid", [(0,0),(20,20),(30,30),(100,30)])
def test_cash_shortfall_and_recovery(make, reserve, paid):
    r = make(holdings=[(1,0,reserve),(3,71,20),(4,0,125)])
    f = r.step()["accepted"][0]
    assert f["defaults"] == [False, True]
    assert f["shortfall"] == (0,30-paid)
    assert r.engine.counts(4) == (0,1)
    assert r.ledger_of(1)[0]["hold"] == reserve-paid+5
    assert r.ledger_of(0)[0]["in_transit"] == 120+paid
    assert r.ledger_of(0)[0]["gone"] == 0
    assert r.ledger_of(3)[71]["frozen"] == 2
    r.step()
    assert not r.ledger_of(0)
    assert r.ledger_of(3)[0]["hold"] == 120+paid
    assert r.ledger_of(4)[71]["hold"] == 10
    assert r.engine.counts(4) == (0,1) and r.engine.counts(3) == (1,0)


@pytest.mark.parametrize("reserve", [0,2,4,5])
def test_goods_default(make,reserve):
    r = make(0, holdings=[(1,71,reserve),(3,71,8),(4,0,200)])
    trade = r.step()["accepted"][0]
    assert trade["defaults"] == [True,False]
    assert r.ledger_of(4)[71]["hold"] == 6+min(4,reserve)
    assert r.ledger_of(3)[0]["hold"] == 150
    assert r.engine.counts(3) == (0,1)
    assert not r.due_at(0)


def test_both_default_before_recovery(make):
    r = make(0,holdings=[(3,71,4),(4,0,50),(3,0,3),(4,71,2)],
             deposit=lambda l:(0,3) if l["seller_id"] else (71,2))
    assert r.step()["accepted"][0]["shortfall"] == (6,100)
    assert r.ledger_of(1)[71]["hold"] == 2
    assert r.ledger_of(1)[0]["hold"] == 3
    assert r.engine.counts(3) == r.engine.counts(4) == (0,1)


def test_liquidity_loss_propagates(make,tmp_path):
    def chain(c):
        e = c.self_["entity_id"]
        seller,buyer = (3,4) if not c.t else (5,3)
        if c.t>1 or e not in (seller,buyer):
            return {}
        return DecideDecl([Listing(71,10,15,15,8,**{"seller_id" if e==seller else "buyer_id":e})])
    r = make(holdings=[(1,0,20),(3,71,10),(4,0,120),(5,71,10)],
             deposit=lambda l:(0,0),decide=chain)
    assert r.step()["accepted"][0]["shortfall"] == (0,10)
    save = r.save(0,tmp_path/"default")
    resumed = TickRunner.load(save,r.policy.functions)
    assert r.step()["accepted"][0]["shortfall"] == (0,10)
    assert r.engine.counts(3) == (1,1)
    r.step()
    assert r.ledger_of(5)[0]["hold"] == 140
    resumed.run(2)
    assert r.engine.snapshot() == resumed.engine.snapshot()
