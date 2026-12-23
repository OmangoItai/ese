"""第 6 批验收：价格钩子（design 2.3 / SPEC §2）。

跑法：uv run pytest driver/test_pricing.py -q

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
    return ese_kernel.OrderBookView(6, [(g, [], 0) for g in range(2, 12)])


LOW = (0, 1)   # 交集下界
HIGH = (1, 1)  # 交集上界
MID = (1, 2)   # 交集比例中点


# ---------- 成交价 = 交集区间内的比例点 ----------

def test_ratio_zero_is_lower_bound(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 150, 250)
    assert b.quote(s, c, LOW) == 150, "0 -> 交集下界"


def test_ratio_one_is_upper_bound(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 150, 250)
    assert b.quote(s, c, HIGH) == 200, "1 -> 交集上界"


def test_ratio_half_is_midpoint(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 150, 250)
    assert b.quote(s, c, MID) == 175, "比例 1/2 -> 交集中点"


def test_price_always_inside_intersection(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 150, 250)
    for ratio in (LOW, MID, HIGH, (1, 3), (2, 3)):
        assert 150 <= b.quote(s, c, ratio) <= 200


def test_single_point_intersection(b):
    """交集退化为一点（端点相接）时，任何比例都只能给那个点。"""
    s = sell(b, 1, 11, 10, 200, 300)
    c = buy(b, 3, 11, 10, 100, 200)
    for ratio in (LOW, MID, HIGH):
        assert b.quote(s, c, ratio) == 200


def test_user_hook_reads_both_sizes(make):
    from tick_runner import Listing, DecideDecl
    seen = []

    def decide(c):
        e = c.self_["entity_id"]
        if e == 3:
            return DecideDecl([Listing(71, 10, 10, 20, 2, seller_id=e)])
        if e == 4:
            return DecideDecl([Listing(71, 5, 10, 20, 2, buyer_id=e)])
        return {}

    def price(buyer, seller):
        assert (buyer["entity_id"], seller["entity_id"]) == (4, 3)
        assert set(buyer["ledger"]) == {0} and set(seller["ledger"]) == {71}
        with pytest.raises(TypeError):
            buyer["orders"][0]["quantity"] = 1
        with pytest.raises(TypeError):
            seller["ledger"][71]["hold"] = 1
        a, b = seller["orders"][0]["quantity"], buyer["orders"][0]["quantity"]
        seen.append((a, b))
        return a, a + b

    assert make(decide=decide, pricing=price).step()["accepted"][0]["price"] == 17
    assert seen == [(10, 5)]


# ---------- 只在成交时刻调一次 / 不进排序 ----------

def test_hook_called_once_per_fill(b):
    """一笔成交只调一次钩子。"""
    sell(b, 1, 11, 10, 100, 200)
    buy(b, 2, 11, 10, 100, 200)
    _, calls = b.market_phase()
    assert calls == 1


def test_hook_not_called_without_fill(b):
    sell(b, 1, 11, 10, 200, 300)
    buy(b, 3, 11, 10, 100, 120)
    _, calls = b.market_phase()
    assert calls == 0, "没成交就不调钩子"


def test_hook_called_once_per_repeated_fill(b):
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 1, 11, 10, 100, 200)
    buy(b, 3, 11, 4, 100, 200)
    buy(b, 4, 11, 6, 100, 200)
    res, calls = b.market_phase()
    n_fills = sum(len(f) for _, f in res)
    assert calls == n_fills, "每笔成交一次"


def test_hook_does_not_change_ranking(b):
    """换钩子只改价，不改「先跟谁成交」。"""
    s3 = sell(b, 1, 11, 10, 100, 200)
    s4 = sell(b, 1, 11, 10, 100, 200)
    c1 = buy(b, 3, 11, 10, 100, 200)
    c2 = buy(b, 4, 11, 10, 100, 200)
    perm = [(11, [s3, s4, c1, c2])]
    r1, _ = b.market_phase(order_perm=perm, ratio=LOW)
    r2, _ = b.market_phase(order_perm=perm, ratio=HIGH)
    b1 = [f["buyer_id"] for _, fs in r1 for f in fs]
    b2 = [f["buyer_id"] for _, fs in r2 for f in fs]
    assert b1 == b2, "排序结果不受钩子影响"
    p1 = [f["price"] for _, fs in r1 for f in fs]
    p2 = [f["price"] for _, fs in r2 for f in fs]
    assert p1 != p2, "但价必须变"


def test_hook_is_not_a_declaration_source(b):
    """钩子不产声明：撮合前后订单数与订单 id 水位都不变。"""
    sell(b, 1, 11, 10, 100, 200)
    buy(b, 3, 11, 10, 100, 200)
    before_id = b.next_id()
    before_n = len(b.all())
    b.market_phase(ratio=MID)
    assert b.next_id() == before_id
    assert len(b.all()) == before_n


def test_quote_is_pure(b):
    """quote 是纯函数：不改表、不消耗水位。"""
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 150, 250)
    before = (b.next_id(), b.get(s)["qty"], b.get(c)["qty"])
    b.quote(s, c, MID)
    assert (b.next_id(), b.get(s)["qty"], b.get(c)["qty"]) == before


def test_invalid_ratio_rejected(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 3, 11, 10, 100, 200)
    with pytest.raises(ValueError):
        b.quote(s, c, (3, 2))
    with pytest.raises(ValueError):
        b.quote(s, c, (-1, 2))
    with pytest.raises(ValueError):
        b.quote(s, c, (1, 0))
    with pytest.raises(ValueError):
        b.quote(s, c, (1, 1, 2))


def test_quote_rejects_non_overlapping(b):
    s = sell(b, 1, 11, 10, 200, 300)
    c = buy(b, 3, 11, 10, 100, 120)
    with pytest.raises(ValueError):
        b.quote(s, c, MID)
