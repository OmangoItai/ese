"""施工第 3 步验收：订单表 + 清算表 + 状态机（design 1.3 / 1.4 / 4.3）。

跑法：uv run --locked pytest ese/driver/test_orders.py -q
判据来源：design 1.3（字段集 / 两侧填法 / 两形态 / 状态集 / 两个绝对 tick / 终态出表）、
          1.4（生命周期 / 部分成交保价 / 吃净消失 / 结算 tick 从成交起算）、
          4.3（清算表按 tick 索引 / 到点整批）、
          ACCEPTANCE §3「订单字段 / 订单两形态 / 状态开放 / 终态出表」。

挂出单只有一方（design 1.3）：
    卖方  list(me, "sell", good, ...)  -> 落表 (me, 0)
    买方  list(me, "buy",  good, ...)  -> 落表 (0, me)
成交单两边都有值。除订单簿配对外，另验 CP1 直接安排的在途单。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "driver"))

import ese_kernel  # noqa: E402


def test_allocate_clear_keeps_deliveries_future_requests_and_old_views(tmp_path):
    from ese_driver import decide, kernel
    from test_business import state, world
    from tick_runner import Fill, Listing, TickRunner

    saved = []

    @decide(labels=[1], mode="once")
    def declare(subjects, plan):
        if kernel.tick == 2:
            plan.cancels[6].add(entity_id=3, order_id=0)
            plan.cancels[7].add(entity_id=6, order_id=2)
            return plan, 30
        plan.goods_orders[1].add(Listing(3, 100, 0, 10, 5, seller_id=3))
        plan.loan_orders[1].add(Listing(0, 80, 1, 2, 5, seller_id=3, duration=3))
        plan.labor_orders[1].add(Listing(1, 2, 5, 9, 5, seller_id=6))
        plan.goods_orders[6].add(Listing(3, 12, 1, 1, 9, buyer_id=4))
        return plan, 1

    def allocate():
        if kernel.tick == 1:
            kernel.plan.goods[1].add(Fill(3, 4, 3, 60, 10))
            kernel.plan.layoffs[4].add(entity_id=4, count=1)
            return 1
        orders = kernel.orders
        saved.append(orders)
        assert orders.goods[0]["quantity"] == 100
        orders.clear()
        assert orders.loans[0]["principal"] == 80
        assert orders.labor[0]["headcount"] == 2
        return 30

    data = world(labels={3: [1], 4: [1], 6: [1]}, holdings=[(3, 3, 100), (4, 0, 600)])
    policy = dict(decide=declare, allocate=allocate, admit=lambda _: True)
    runner = TickRunner(data, policy, mode="allocate", runtime="hot", reports=True, check=True)
    first, second = runner.run(2)
    assert first["accepted"][0]["order_id"] == 3 and not second["proposed"]
    snapshot = state(runner)
    assert [o["order_id"] for o in snapshot["book"]["orders"]] == [3]
    assert snapshot["book"]["next_id"] == 4
    assert list(snapshot["pending"]) == ["3"]
    assert list(snapshot["schedule"]["requests"]) == ["6"]
    assert snapshot["schedule"]["requests"]["6"]["cancels"] == []
    path = runner.save(2, tmp_path / "cleared")
    restored = TickRunner.load(path, policy, reports=True, check=True)
    assert restored.engine.snapshot().encode() == path.read_bytes()
    reports = restored.run(4)
    assert reports == runner.run(4)
    assert reports[1]["layoffs"] == [dict(entity_id=4, requested=1, actual=0)]
    assert reports[2]["expired"] == 0 and reports[2]["cleared_past"] == [3]
    assert restored.ledger_of(4)[3]["hold"] == 60
    assert restored.engine.snapshot() == runner.engine.snapshot()
    new, = state(restored)["book"]["orders"]
    assert (new["order_id"], new["qty"], new["created_at"]) == (4, 12, 6)
    old, = saved
    assert [o["order_id"] for group in (old.goods, old.loans, old.labor) for o in group] == [0, 1, 2]
    restored.engine.verify()


@pytest.fixture()
def b():
    return ese_kernel.OrderBookView(5, [(i, [], 0) for i in range(2, 12)])


def sell(b, me=1, good=11, qty=10, lo=100, hi=200, tick=0, exp=9):
    return b.list(me, "sell", good, qty, lo, hi, tick, exp)


def buy(b, me=2, good=11, qty=10, lo=100, hi=200, tick=0, exp=9):
    return b.list(me, "buy", good, qty, lo, hi, tick, exp)


def pair(b, good=11, qty=10, lo=100, hi=200, tick=0, exp=9):
    """挂一对（卖方 1 / 买方 2）并撮合成交，返回 (卖方挂出单, 买方挂出单, 成交单)。"""
    s = sell(b, 1, good, qty, lo, hi, tick, exp)
    c = buy(b, 2, good, qty, lo, hi, tick, exp)
    price = b.match_good(good)[0][0]["price"]
    fid = b.fill_pair(s, c, qty, price, tick)
    # 开票不动表：落库是「准入放行之后」的事，测试直接给定
    _commit(b, s, c, qty)
    return s, c, fid


def _commit(b, s, c, qty):
    """把一对挂出单按成交量落库（生产路径由 bank_phase 在准入放行后做）。"""
    for oid in (s, c):
        o = b.get(oid)
        if o is None:
            continue
        rest = o["qty"] - qty
        b.commit_reserve(oid, rest)


# ---------- 字段集 ----------

def test_field_set_matches_design(b):
    oid = sell(b)
    assert set(b.get(oid)) == {
        "order_id", "seller_id", "buyer_id", "good_id", "qty",
        "price_min", "price_max", "duration", "created_at", "deleted_at",
        "status",
    }, "字段集必须与 design 1.3 完全一致，不增不减"


def test_single_field_set_for_both_sides(b):
    """供需同一套字段：卖单和买单都用 price_min / price_max，不按买卖分字段。"""
    for oid in (sell(b), buy(b)):
        o = b.get(oid)
        assert "price_min" in o and "price_max" in o
        assert "bid" not in o and "ask" not in o


def test_ids_and_ticks_injected_by_kernel(b):
    oid = sell(b, tick=3)
    o = b.get(oid)
    assert o["order_id"] == oid
    assert o["created_at"] == 3, "created_at 由内核注入"
    assert b.next_id() == 1


# ---------- 挂出单只有一方 ----------

def test_open_order_has_exactly_one_side(b):
    s = sell(b, me=1)
    c = buy(b, me=2)
    assert (b.get(s)["seller_id"], b.get(s)["buyer_id"]) == (1, 0)
    assert (b.get(c)["seller_id"], b.get(c)["buyer_id"]) == (0, 2)


def test_filled_order_has_both_sides(b):
    _, _, fid = pair(b)
    f = b.get(fid)
    assert f["seller_id"] == 1 and f["buyer_id"] == 2


# ---------- 两形态 ----------

def test_open_order_keeps_range(b):
    o = b.get(sell(b))
    assert o["status"] == "挂单"
    assert (o["price_min"], o["price_max"]) == (100, 200), "挂出单保留价区间"


def test_filled_order_degenerates_to_point(b):
    _, _, fid = pair(b)
    f = b.get(fid)
    assert f["status"] == "成交"
    assert f["price_min"] == f["price_max"] == 150, "区间退化为一点"


def test_fill_does_not_touch_price_range_of_remainder(b):
    s = sell(b, qty=10)
    c = buy(b, qty=4)
    b.fill_pair(s, c, 4, 120, 0)
    _commit(b, s, c, 4)
    rest = b.get(s)
    assert (rest["price_min"], rest["price_max"]) == (100, 200), "剩余量保持原价区间"
    assert rest["qty"] == 6


# ---------- 状态集 ----------

def test_listing_and_delivery_status(b):
    _, _, fid = pair(b)
    assert b.get(fid)["status"] == "成交"
    assert b.settle(fid, True) == "结束"


def test_default_path_rejected(b):
    _, _, fid = pair(b)
    with pytest.raises(ValueError):
        b.settle(fid, False)
    assert b.get(fid)["status"] == "成交"


def test_unknown_status_name_rejected(b):
    with pytest.raises(ValueError):
        b.ids_by_status("已撤销")  # design 1.3：撤单不新增状态


# ---------- 终态出表 + 结算计数 ----------

def test_terminal_order_leaves_memory_immediately(b):
    _, _, fid = pair(b)
    assert fid in [o["order_id"] for o in b.all()]
    b.settle(fid, True)
    assert b.get(fid) is None, "结束必须立即出表"
    assert fid not in [o["order_id"] for o in b.all()]


def test_entity_keeps_only_settled_count(b):
    s = sell(b, qty=10)
    c = buy(b, qty=10)
    f1 = b.fill_pair(s, c, 4, 150, 0)
    f2 = b.fill_pair(s, c, 6, 150, 0)
    b.settle(f1, True)
    b.settle(f2, True)
    assert b.settled_count(1) == 2
    assert b.settled_count(3) == 0


def test_settle_twice_rejected(b):
    _, _, fid = pair(b)
    b.settle(fid, True)
    with pytest.raises(ValueError):
        b.settle(fid, True)


def test_open_order_cannot_be_settled(b):
    with pytest.raises(ValueError):
        b.settle(sell(b), True)


# ---------- 生命周期细节 ----------

def test_partial_fill_repeatable(b):
    s = sell(b, qty=10)
    c = buy(b, qty=10)
    ids = []
    for _ in range(3):
        ids.append(b.fill_pair(s, c, 3, 150, 0))
        _commit(b, s, c, 3)
    assert len(set(ids)) == 3, "每次撮合产出一张新成交单"
    assert b.get(s)["qty"] == 1, "剩量留表"
    b.fill_pair(s, c, 1, 150, 0)
    _commit(b, s, c, 1)
    assert b.get(s) is None, "吃净即消失"


def test_same_tick_list_and_fill_keeps_created_at(b):
    """挂单与成交同一 tick、结算时间 0：deleted_at 就是本 tick，created_at 为成交 tick。"""
    _, _, fid = pair(b, tick=5)
    f = b.get(fid)
    assert f["created_at"] == 5, "created_at = 挂单 tick"
    assert f["deleted_at"] == 5, "结算时间 0 -> 结算 tick = 挂单 tick"
    assert b.due_at(5) == [fid], "按 deleted_at 入表，无特殊分支"


def test_settlement_tick_absorbs_the_wait(b):
    """t=3 挂、t=3 成交、结算时间 7：deleted_at = 3 + (3-3) + 7 = 10。"""
    b = ese_kernel.OrderBookView(5, [(11, [], 7)])
    _, _, fid = pair(b, tick=3)
    f = b.get(fid)
    assert f["created_at"] == 3
    assert f["deleted_at"] == 10
    assert b.due_at(10) == [fid], "挂进 清算[deleted_at]"
    assert b.due_at(3) == []


def test_wait_is_added_to_the_settlement_tick(b):
    """t=0 挂、t=4 成交、商品运输时长 7：deleted_at = 7 + 4 = 11。"""
    b = ese_kernel.OrderBookView(5, [(11, [], 7)])
    s = sell(b)
    c = buy(b)
    fid = b.fill_pair(s, c, 10, 150, 4)
    f = b.get(fid)
    assert f["created_at"] == 4
    assert f["deleted_at"] == 11, "成交时刻加运输时长"
    assert b.due_at(11) == [fid]


def test_fill_rejects_price_outside_range(b):
    s = sell(b)
    c = buy(b)
    with pytest.raises(ValueError):
        b.fill_pair(s, c, 1, 99, 0)
    with pytest.raises(ValueError):
        b.fill_pair(s, c, 1, 201, 0)
    assert b.fill_pair(s, c, 1, 100, 0) > 0
    assert b.fill_pair(s, c, 1, 200, 0) > 0


def test_fill_rejects_overfill(b):
    s = sell(b)
    c = buy(b, qty=20)
    with pytest.raises(ValueError):
        b.fill_pair(s, c, 11, 150, 0)


def test_cancel_removes_open_and_returns_qty(b):
    s = sell(b, qty=10)
    c = buy(b, qty=4)
    b.fill_pair(s, c, 4, 150, 0)
    _commit(b, s, c, 4)
    assert b.cancel(s) == 6, "撤的是剩余量"
    assert b.get(s) is None


def test_cancel_rejects_filled_order(b):
    _, _, fid = pair(b)
    with pytest.raises(ValueError):
        b.cancel(fid)


# ---------- 清算表 ----------

def test_clearing_table_indexed_by_tick():
    b = ese_kernel.OrderBookView(5, [(11, [], 3), (2, [], 3)])
    s1 = sell(b, 1, 11, 10, 100, 200, 0, 9)
    c1 = buy(b, 2, 11, 10, 100, 200, 0, 9)
    f1 = b.fill_pair(s1, c1, 10, 150, 0)
    s2 = sell(b, 3, 2, 10, 100, 200, 0, 9)
    c2 = buy(b, 4, 2, 10, 100, 200, 0, 9)
    f2 = b.fill_pair(s2, c2, 10, 150, 0)
    assert b.due_at(3) == [f1, f2], "同一 tick 整批，id 升序"
    assert len(b.clearing_entries()) == 2


def test_unsettled_remaining_counts_only_filled(b):
    s = sell(b, 1, 11, 10, 100, 200, 0, 9)
    c = buy(b, 2, 11, 10, 100, 200, 0, 9)
    sell(b, 3, 2, 7, 100, 200, 0, 9)
    assert b.unsettled_remaining() == 0, "挂出单不算在途"
    f1 = b.fill_pair(s, c, 4, 150, 0)
    b.fill_pair(s, c, 2, 150, 0)
    assert b.unsettled_remaining() == 6
    b.settle(f1, True)
    assert b.unsettled_remaining() == 2, "结算后剩余量减少"


def test_unsettled_by_good_matches_a3_shape(b):
    s1 = sell(b, 1, 11)
    c1 = buy(b, 2, 11)
    s2 = sell(b, 3, 2)
    c2 = buy(b, 4, 2)
    b.fill_pair(s1, c1, 4, 150, 0)
    b.fill_pair(s2, c2, 6, 150, 0)
    assert dict(b.unsettled_remaining_by_good()) == {11: 4, 2: 6}


# ---------- 其它 ----------

def test_of_entity_lists_open_and_unsettled(b):
    s = sell(b, 1)
    c = buy(b, 2)
    fid = b.fill_pair(s, c, 4, 150, 0)
    assert set(b.of_entity(1)) == {s, fid}
    assert set(b.of_entity(2)) == {c, fid}
    assert b.of_entity(3) == []


def test_open_orders_of_good(b):
    sell(b, 1, 11)
    sell(b, 1, 11, qty=5)
    sell(b, 3, 2, qty=5)
    assert len(b.open_orders_of_good(11)) == 2
    assert len(b.open_orders_of_good(2)) == 1


def test_min_max_inverted_rejected(b):
    with pytest.raises(ValueError):
        b.list(1, "sell", 11, 10, 300, 200, 0, 9)


@pytest.mark.parametrize("deleted_at", [3, 5])
def test_expired_on_arrival_rejected(b, deleted_at):
    with pytest.raises(ValueError, match="deleted_at"):
        b.list(1, "sell", 11, 10, 100, 200, 5, deleted_at=deleted_at)
