import json
import pytest
from tick_runner import DecideDecl, Listing


@pytest.mark.parametrize("duration", [0, 1, 4])
def test_both_sides_settle_once(make, duration):
    r = make(duration)
    out = r.run(duration + 2)
    assert out[duration]["cleared_past" if duration else "cleared_now"] == [2]
    assert r.engine.settled_count(3) == r.engine.settled_count(4) == 1
    assert r.ledger_of(3)[0]["hold"] == 150
    assert r.ledger_of(4)[71]["hold"] == 10
    assert not r.ledger_of(0)
    r.engine.verify()


def test_wait_then_cancel_preserves_invoice(make):
    def decide(c):
        e = c.self_["entity_id"]
        if e == 3 and not c.t:
            return DecideDecl([Listing(71, 8, 1, 3, 7, seller_id=e)])
        if e == 4 and c.t == 2:
            return DecideDecl([Listing(71, 5, 2, 2, 7, buyer_id=e)])
        if e == 3 and c.t == 3:
            return DecideDecl(cancels=[0])
        return {}
    r = make(2, decide=decide)
    r.run(3)
    a, b = json.loads(r.engine.snapshot())["book"]["orders"]
    assert (a["qty"], a["created_at"], a["listed_until"], a["price_min"], a["price_max"]) == (3, 0, 7, 1, 3)
    assert (b["created_at"], b["deleted_at"]) == (2, 4)
    r.step()
    assert r.due_at(4) == [2]
    assert r.step()["cleared_past"] == [2]
