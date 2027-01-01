import json
import pytest
from driver.tick_runner import Listing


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
    def decide(c, plan):
        e = c.self_["entity_id"]
        if e == 3 and c.t == 1:
            plan.goods_orders[c.t].append(Listing(71, 8, 1, 3, 7, seller_id=e))
            return plan, 1
        if e == 4 and c.t == 3:
            plan.goods_orders[c.t].append(Listing(71, 5, 2, 2, 7, buyer_id=e))
            return plan, 1
        if e == 3 and c.t == 4:
            plan.cancels[c.t].append(entity_id=e, order_id=0)
            return plan, 1
        return plan, 1
    r = make(2, decide=decide)
    r.run(3)
    a, b = json.loads(r.engine.snapshot())["book"]["orders"]
    assert (a["qty"], a["created_at"], a["deleted_at"], a["price_min"], a["price_max"]) == (3, 1, 7, 1, 3)
    assert (b["created_at"], b["deleted_at"]) == (3, 5)
    r.step()
    assert r.due_at(5) == [2]
    assert r.step()["cleared_past"] == [2]


def test_only_current_invoices_are_visible_until_callback_returns(make):
    retained = []

    def due(orders):
        if orders:
            row, = orders
            assert (row.order_id, row.seller_id, row.buyer_id, row.good_id) == (2, 3, 4, 71)
            assert (row.qty, row.price_min, row.price_max, row.status) == (10, 15, 15, "成交")
            assert (row.created_at, row.duration, row.deleted_at) == (1, 1, 2)
            retained.extend([orders, row])
            with pytest.raises(TypeError):
                orders[0] = row
        return [o.order_id for o in orders]

    make(1, order_due=due).run(2)
    with pytest.raises(RuntimeError, match="回调已结束"):
        _ = retained[0][0]
    with pytest.raises(RuntimeError, match="回调已结束"):
        _ = retained[1].qty
