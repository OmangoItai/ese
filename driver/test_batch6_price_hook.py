"""第 6 批验收：价格钩子（design 2.3 / SPEC §2）。

跑法：uv run pytest driver/test_batch6_price_hook.py -q

判据来源：design 3.1「价格钩子不是策略：不产出声明、不占入口、不进排序；
            只在成交时刻被内核调一次，读双方体量给出让价比例」、
          SPEC §2「成交价取交集区间内该比例点」、ACCEPTANCE §4「价格钩子」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "driver"))

import ese_kernel  # noqa: E402


def sell(b, me, good, qty, lo, hi):
    return b.list(me, "sell", good, qty, lo, hi, 0, 99)


def buy(b, me, good, qty, lo, hi):
    return b.list(me, "buy", good, qty, lo, hi, 0, 99)


@pytest.fixture()
def b():
    return ese_kernel.OrderBookView(6, [(g, [], 0) for g in range(1, 11)])


LOW = ("fixed", 0, 1)   # 交集下界
HIGH = ("fixed", 1, 1)  # 交集上界
MID = ("fixed", 1, 2)   # 交集比例中点


# ---------- 成交价 = 交集区间内的比例点 ----------

def test_ratio_zero_is_lower_bound(b):
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    assert b.quote(s, c, LOW, LOW) == 150, "0 -> 交集下界"


def test_ratio_one_is_upper_bound(b):
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    assert b.quote(s, c, HIGH, HIGH) == 200, "1 -> 交集上界"


def test_ratio_half_is_midpoint(b):
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    assert b.quote(s, c, MID, MID) == 175, "两侧各 1/2 -> 交集中点"


def test_mixed_ratios_average_out(b):
    """一侧 0、一侧 1 -> 仍落交集中点：谁也不因为「是卖方」就占便宜。"""
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    assert b.quote(s, c, LOW, HIGH) == 175
    assert b.quote(s, c, HIGH, LOW) == 175


def test_price_always_inside_intersection(b):
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    for ask in (LOW, MID, HIGH, ("fixed", 1, 3), ("fixed", 2, 3)):
        for bid in (LOW, MID, HIGH, ("fixed", 1, 3), ("fixed", 2, 3)):
            p = b.quote(s, c, ask, bid)
            assert 150 <= p <= 200


def test_single_point_intersection(b):
    """交集退化为一点（端点相接）时，任何比例都只能给那个点。"""
    s = sell(b, 1, 1, 10, 200, 300)
    c = buy(b, 3, 1, 10, 100, 200)
    for ask in (LOW, MID, HIGH):
        for bid in (LOW, MID, HIGH):
            assert b.quote(s, c, ask, bid) == 200


# ---------- 输入双方体量 ----------

def test_by_volume_reads_both_sides(b):
    """按体量给比例：钩子的输入确实是双方体量，不同体量给出不同比例。"""
    s = sell(b, 1, 1, 90, 100, 200)
    c = buy(b, 3, 1, 10, 100, 200)
    # 只挂卖方按体量：90/(90+10) -> 0.9，价落交集 90% 处
    assert b.quote(s, c, ("by_volume", 0, 0), LOW) == 100 + (200 - 100) * 9 // 20
    # 只挂买方按体量：10/(10+90) -> 0.1，价落交集 10% 处
    assert b.quote(s, c, LOW, ("by_volume", 0, 0)) == 100 + (200 - 100) * 1 // 20
    # 两侧都按体量：比例互补，中点是 0.5
    assert b.quote(s, c, ("by_volume", 0, 0), ("by_volume", 0, 0)) == 150


def test_by_volume_with_zero_qty_is_defined(b):
    """量都是 0 时比例取 0，不崩、不出负数。"""
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 100, 200)
    assert 100 <= b.quote(s, c, ("by_volume", 0, 0), LOW) <= 200


# ---------- 只在成交时刻调一次 / 不进排序 ----------

def test_hook_called_once_per_fill(b):
    """一笔成交只调一次钩子。"""
    sell(b, 1, 1, 10, 100, 200)
    buy(b, 2, 1, 10, 100, 200)
    _, calls = b.market_phase()
    assert calls == 1


def test_hook_not_called_without_fill(b):
    sell(b, 1, 1, 10, 200, 300)
    buy(b, 3, 1, 10, 100, 120)
    _, calls = b.market_phase()
    assert calls == 0, "没成交就不调钩子"


def test_hook_called_once_per_repeated_fill(b):
    sell(b, 1, 1, 10, 100, 200)
    sell(b, 1, 1, 10, 100, 200)
    buy(b, 3, 1, 4, 100, 200)
    buy(b, 4, 1, 6, 100, 200)
    res, calls = b.market_phase()
    n_fills = sum(len(f) for _, f in res)
    assert calls == n_fills, "每笔成交一次"


def test_hook_does_not_change_ranking(b):
    """换钩子只改价，不改「先跟谁成交」。"""
    s3 = sell(b, 1, 1, 10, 100, 200)
    s4 = sell(b, 1, 1, 10, 100, 200)
    c1 = buy(b, 3, 1, 10, 100, 200)
    c2 = buy(b, 4, 1, 10, 100, 200)
    perm = [(1, [s3, s4, c1, c2])]
    r1, _ = b.market_phase(order_perm=perm, ask_hook=LOW, bid_hook=LOW)
    r2, _ = b.market_phase(order_perm=perm, ask_hook=HIGH, bid_hook=HIGH)
    b1 = [f["buyer_id"] for _, fs in r1 for f in fs]
    b2 = [f["buyer_id"] for _, fs in r2 for f in fs]
    assert b1 == b2, "排序结果不受钩子影响"
    p1 = [f["price"] for _, fs in r1 for f in fs]
    p2 = [f["price"] for _, fs in r2 for f in fs]
    assert p1 != p2, "但价必须变"


def test_hook_is_not_a_declaration_source(b):
    """钩子不产声明：撮合前后订单数与订单 id 水位都不变。"""
    sell(b, 1, 1, 10, 100, 200)
    buy(b, 3, 1, 10, 100, 200)
    before_id = b.next_id()
    before_n = len(b.all())
    b.market_phase(ask_hook=MID, bid_hook=MID)
    assert b.next_id() == before_id
    assert len(b.all()) == before_n


def test_quote_is_pure(b):
    """quote 是纯函数：不改表、不消耗水位。"""
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 150, 250)
    before = (b.next_id(), b.get(s)["qty"], b.get(c)["qty"])
    b.quote(s, c, MID, MID)
    assert (b.next_id(), b.get(s)["qty"], b.get(c)["qty"]) == before


def test_invalid_ratio_rejected(b):
    s = sell(b, 1, 1, 10, 100, 200)
    c = buy(b, 3, 1, 10, 100, 200)
    with pytest.raises(ValueError):
        b.quote(s, c, ("fixed", 3, 2), MID)
    with pytest.raises(ValueError):
        b.quote(s, c, ("fixed", -1, 2), MID)
    with pytest.raises(ValueError):
        b.quote(s, c, ("fixed", 1, 0), MID)
    with pytest.raises(ValueError):
        b.quote(s, c, ("whatever", 1, 2), MID)


def test_quote_rejects_non_overlapping(b):
    s = sell(b, 1, 1, 10, 200, 300)
    c = buy(b, 3, 1, 10, 100, 120)
    with pytest.raises(ValueError):
        b.quote(s, c, MID, MID)
