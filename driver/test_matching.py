"""第 4 批验收：撮合候选集 + 三硬条件（design 2.3 前半）。

跑法：uv run pytest driver/test_matching.py -q

判据来源：design 2.3「撮合的硬条件，先于排序，排序不能越过」+ design 1.3「两侧字段填法」
    + CONTRACT §3 + ACCEPTANCE §4 + PLAN 第 4 批。

挂出单只填自己一方，另一方留 0：
    卖方挂  list(id, "sell", good, qty, lo, hi, ...)   落表 (id, 0)
    买方挂  list(id, "buy",  good, qty, lo, hi, ...)   落表 (0, id)
配对条件只有：同一 good，一方 seller_id != 0、另一方 buyer_id != 0。

声明入口（A 段声明对象）在第 9 批才建；本批直接用挂出单代表它。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "driver"))

import ese_kernel  # noqa: E402


def sell(b, me, good, qty, lo, hi, tick=0, expires=99):
    return b.list(me, "sell", good, qty, lo, hi, tick, expires)


def buy(b, me, good, qty, lo, hi, tick=0, expires=99):
    return b.list(me, "buy", good, qty, lo, hi, tick, expires)


@pytest.fixture()
def b():
    return ese_kernel.OrderBookView(8, [(g, [], 0) for g in range(2, 12)])


# ---------- 挂出单只填一方 ----------

def test_open_order_fills_only_its_own_side(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    assert b.get(s)["seller_id"] == 1 and b.get(s)["buyer_id"] == 0
    assert b.get(c)["seller_id"] == 0 and b.get(c)["buyer_id"] == 2


def test_no_way_to_create_two_sided_open_order(b):
    """没有「两方都填、状态待成交」的入口：挂出单只能一方（design 1.3）。"""
    with pytest.raises(AttributeError):
        b.insert_open(1, 2, 1, 10, 100, 200, 0, 99)


# ---------- 硬条件 1：没挂出单 = 不存在 ----------

def test_no_open_order_means_no_fill(b):
    sell(b, 1, 11, 10, 100, 200)
    fills, remaining = b.match_good(11)
    assert fills == []
    assert remaining == [0]


def test_empty_book_matches_nothing(b):
    fills, remaining = b.match_good(11)
    assert fills == [] and remaining == []


def test_candidate_set_is_that_good_only(b):
    s1 = sell(b, 1, 11, 10, 100, 200)
    s2 = sell(b, 3, 2, 10, 100, 200)
    fills, remaining = b.match_good(11)
    assert fills == [], "good 11 只有一张卖单，无对手"
    assert remaining == [s1], "good 2 的单不混进来"
    assert b.open_orders_of_good(2) == [s2]


def test_same_side_orders_never_match(b):
    """两张都卖方，不是一对（都只有 seller_id）。"""
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 3, 11, 10, 100, 200)
    fills, remaining = b.match_good(11)
    assert fills == [] and len(remaining) == 2


def test_buyer_does_not_need_to_know_seller(b):
    """买方挂单时并不知道对手是谁，照样能与任意卖方成交。"""
    s1 = sell(b, 5, 11, 4, 100, 200)
    s2 = sell(b, 6, 11, 6, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    fills, _ = b.match_good(11)
    assert len(fills) == 2
    assert sum(f["qty"] for f in fills) == 10
    assert {f["seller_id"] for f in fills} == {5, 6}
    _ = (s1, s2, c)


# ---------- 硬条件 2：区间不重叠 = 不成交 ----------

def test_disjoint_intervals_do_not_trade(b):
    sell(b, 1, 11, 10, 200, 300)
    buy(b, 2, 11, 10, 100, 120)
    fills, remaining = b.match_good(11)
    assert fills == [], "200..300 与 100..120 不相交"
    assert len(remaining) == 2


def test_touching_endpoints_do_trade(b):
    sell(b, 1, 11, 10, 200, 300)
    buy(b, 2, 11, 10, 100, 200)
    fills, _ = b.match_good(11)
    assert len(fills) == 1
    assert fills[0]["price"] == 200


def test_one_sided_overlap_is_enough(b):
    sell(b, 1, 11, 10, 100, 300)
    buy(b, 2, 11, 10, 150, 160)
    fills, _ = b.match_good(11)
    assert len(fills) == 1
    assert 150 <= fills[0]["price"] <= 160


# ---------- 硬条件 3：多个满足时才排序 ----------

def test_sorting_cannot_pull_in_non_overlapping(b):
    """排序把价不重叠的那张排到最前，它仍然不能成交。"""
    bad_s = sell(b, 3, 11, 10, 400, 500)
    good_s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 100, 150)
    fills, _ = b.match_good(11, [bad_s, good_s, c])
    assert len(fills) == 1
    assert fills[0]["price"] <= 150


def test_sorting_decides_which_eligible_counterpart(b):
    c1 = buy(b, 2, 11, 5, 100, 150)
    c2 = buy(b, 4, 11, 5, 100, 150)
    s = sell(b, 1, 11, 10, 100, 200)
    first, _ = b.match_good(11, [c2, s, c1])
    assert first[0]["buyer_id"] == 4, "排序给定 c2 在前"
    assert len(first) == 2, "两名买方都能成交"


def test_sort_result_must_be_a_permutation(b):
    """排序结果必须是入参数组的排列：漏了 / 多了 / 重复都报错。"""
    s1 = sell(b, 1, 11, 5, 100, 200)
    s2 = sell(b, 2, 11, 5, 100, 200)
    with pytest.raises(ValueError):
        b.order_sequence(11, [s1])          # 漏了 s2
    with pytest.raises(ValueError):
        b.order_sequence(11, [s1, s2, 99])  # 多了
    with pytest.raises(ValueError):
        b.order_sequence(11, [s1, s1])      # 重复
    assert b.order_sequence(11, [s2, s1]) == [s2, s1]


# ---------- 反复撮合 / 多价 ----------

def test_one_open_order_fills_repeatedly(b):
    """一张买方挂出单被多个卖方逐次消耗。"""
    s1 = sell(b, 1, 11, 6, 100, 200)
    s2 = sell(b, 3, 11, 4, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    fills, _ = b.match_good(11)
    assert len(fills) == 2
    assert sum(f["qty"] for f in fills) == 10
    assert {f["seller_id"] for f in fills} == {1, 3}
    _ = (s1, s2, c)


def test_open_order_survives_partial_fill(b):
    s = sell(b, 1, 11, 10, 100, 200)
    buy(b, 2, 11, 4, 100, 200)
    fills, remaining = b.match_good(11)
    assert len(fills) == 1 and fills[0]["qty"] == 4
    assert remaining == [s], "剩量留表中"


def test_multiple_prices_same_good_same_tick(b):
    sell(b, 1, 11, 5, 100, 200)
    sell(b, 2, 11, 5, 100, 200)
    buy(b, 5, 11, 5, 100, 120)
    buy(b, 6, 11, 5, 180, 220)
    fills, _ = b.match_good(11)
    prices = sorted(f["price"] for f in fills)
    assert len(prices) == 2 and prices[0] != prices[1]


def test_matching_does_not_touch_book_or_ledger(b):
    s = sell(b, 1, 11, 10, 100, 200)
    buy(b, 2, 11, 10, 100, 200)
    before = b.next_id()
    fills, _ = b.match_good(11)
    assert len(fills) == 1
    assert b.next_id() == before, "没有新订单产生"
    assert b.get(s)["qty"] == 10, "挂出单剩余量不变"
    assert b.states_of(1, 11)["hold"] == 0, "账本没有任何搬运"


def test_filled_order_leaves_candidate_set(b):
    s = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 150, 250)
    fills, after = b.match_good(11)
    assert len(fills) == 1 and after == []
    b.fill_pair(s, c, 10, fills[0]["price"], 0)
    # 开票不动表；落库之后才出候选集
    b.commit_reserve(s, 0)
    b.commit_reserve(c, 0)
    fills2, after2 = b.match_good(11)
    assert fills2 == [] and after2 == []
