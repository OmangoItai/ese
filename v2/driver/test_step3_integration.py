"""施工第 3 步：订单表与账本联调（状态机 ↔ 四态账本必须对得上）。

跑法：uv run pytest v2/driver/test_step3_integration.py -q

目的不是重复 step2 / step3 各自的单测，而是验证**两者接在一起时**：
    T1 挂出 -> T2 成交 -> T3 交付
每一步的账都平，且 A3 的口径（在途 = 未结算成交单剩余量）始终成立。

design 2.3 的时序在这里只按「记账顺序」模拟，不涉及 tick 主循环（那是第 4 步）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

V2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V2 / "driver"))

import ese_kernel  # noqa: E402


@pytest.fixture()
def sys_( ):
    """卖方 1 有 100 件商品 1；买方 2 有 1000 货币。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    b.seed(2, ese_kernel.MONEY_GOOD_ID, 1000)
    return b


def test_full_chain_keeps_a1_and_a3():
    """T1 -> 成交开票(T2) -> 到期交付(T3)，每步后在途与订单表对得上。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)

    # 1) 建挂出单 + T1 挂出（同一 tick 的两件事：订单入表，账上 hold->frozen）
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)
    assert b.states_of(1, 1) == {"hold": 90, "frozen": 10, "in_transit": 0, "gone": 0}

    # 2) 成交开票 + T2 成交（frozen -> 在途）
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    fid = b.fill_pair(s, c, 10, 150, 0, False, 5)  # 跨度 5，到期 tick 5
    b.t2_fill(1, 1, 10)
    assert b.states_of(1, 1) == {"hold": 90, "frozen": 0, "in_transit": 0, "gone": 0}
    assert b.total_in_transit(1) == 10
    # A3：在途 == 未结算成交单剩余量
    assert b.total_in_transit(1) == b.unsettled_remaining() == 10

    # 3) 到期交付：T3 在途 -> 买方，然后订单出表
    b.t3_settle(2, 1, 10)
    b.settle(fid, True)
    assert b.total_in_transit(1) == 0
    assert b.unsettled_remaining() == 0
    assert b.states_of(2, 1) == {"hold": 10, "frozen": 0, "in_transit": 0, "gone": 0}
    assert b.settled_count(1) == 1 and b.settled_count(2) == 1


def test_partial_fills_track_in_transit_exactly():
    """一张挂出单被反复消耗：每一次成交都必须在途加上去，且 A3 始终成立。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)

    total = 0
    for q in (3, 4, 3):
        b.fill_pair(s, c, q, 150, 0, False, 9)
        b.t2_fill(1, 1, q)
        total += q
        assert b.total_in_transit(1) == b.unsettled_remaining() == total
    assert b.get(s) is None, "三次吃掉 10，挂出单出表"
    assert b.states_of(1, 1)["frozen"] == 0


def test_cancel_returns_frozen_and_no_order_left():
    """挂出单撤单：账上 frozen 退回 hold，订单出表，在途不变。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)
    q = b.cancel(s)
    b.t1_unlist(1, 1, q)
    assert b.states_of(1, 1) == {"hold": 100, "frozen": 0, "in_transit": 0, "gone": 0}
    assert b.total_in_transit(1) == 0


def test_default_path_goes_to_sink_gone():
    """违约：在途的货不交给买方，作为缺口进 sink.gone（design 1.5 T5 第三条腿）。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)
    fid = b.fill_pair(s, c, 10, 150, 0, False, 3)
    b.t2_fill(1, 1, 10)

    b.t5_gap_to_sink(1, 10)
    b.settle(fid, False)
    assert b.total_in_transit(1) == 0
    assert b.default_count(1) == 1
    # 缺口记在 sink 的 gone（累计离开量），不是负数
    assert b.balance(ese_kernel.SINK_ENTITY_ID, 1, "gone") == 10


def test_a3_detects_missing_settlement():
    """A3 的用意：成交开了票但没交付 -> 在途与订单表对不上，必须能看出来。

    这里演示「漏交付」：结算订单但没做 T3，在途就挂在账上不走。
    """
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)
    fid = b.fill_pair(s, c, 10, 150, 0, False, 3)
    b.t2_fill(1, 1, 10)

    # 订单出表了，但账上在途没动 -> 两者不一致
    b.settle(fid, True)
    assert b.total_in_transit(1) == 10
    assert b.unsettled_remaining() == 0
    assert b.total_in_transit(1) != b.unsettled_remaining(), "A3 该抓到的错"


def test_t2_cannot_exceed_frozen():
    """成交记账受 A4 约束：冻结不够就是账写错，拦在账本层。"""
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    b.t1_list(1, 1, 10)
    with pytest.raises(ValueError, match="A4"):
        b.t2_fill(1, 1, 11)
    assert b.states_of(1, 1)["frozen"] == 10, "失败回滚"


def test_zero_span_cleared_in_same_tick():
    """零跨度全链路：照常挂 清算[成交 tick]，成交后当 tick 取出交付。

    这就是 design 2.3「本轮挣的钱本轮花」：成交即到期，本 tick 内走完清算。
    """
    b = ese_kernel.OrderBookView(5)
    b.seed(1, 1, 100)
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 10)

    fid = b.fill_pair(s, c, 10, 150, 0, False, 0)  # 跨度 0
    b.t2_fill(1, 1, 10)

    assert b.due_at(0) == [fid], "零跨度挂 清算[0]"
    assert b.total_in_transit(1) == b.unsettled_remaining() == 10, "A3 照常成立"

    # 本 tick 取出交付
    b.t3_settle(2, 1, 10)
    b.settle(fid, True)
    assert b.total_in_transit(1) == 0
    assert b.states_of(2, 1)["hold"] == 10
    assert b.due_at(0) == [fid]
