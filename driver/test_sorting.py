"""用户市场三组拟成交顺序及旧版订单簿调试接口验收。"""
from __future__ import annotations
from ese_driver import kernel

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
    return ese_kernel.OrderBookView(8, [(g, [], 0) for g in range(2, 12)])


# ---------- 产业顺序 ----------

def test_good_sequence_defaults_to_id_order(b):
    sell(b, 1, 3, 10, 100, 200)
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 1, 2, 10, 100, 200)
    assert b.good_sequence() == [2, 3, 11]


def test_good_sequence_follows_given_perm(b):
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 1, 2, 10, 100, 200)
    assert b.good_sequence([2, 11]) == [2, 11]


def test_good_sequence_rejects_bad_perm(b):
    """不是排列就报错：内核只检测，不替它排（design 2.4 数组进数组出）。"""
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 1, 3, 10, 100, 200)
    with pytest.raises(ValueError):
        b.good_sequence([3])          # 漏了 1
    with pytest.raises(ValueError):
        b.good_sequence([3, 11, 9])    # 多了 9
    with pytest.raises(ValueError):
        b.good_sequence([3, 3, 1])    # 重复
    # 没挂策略（None）不是「排错了」，按 id 升序是缺省
    assert b.good_sequence(None) == [3, 11]


def test_good_sequence_only_lists_tradable_goods(b):
    sell(b, 1, 2, 10, 100, 200)
    with pytest.raises(ValueError):
        b.good_sequence([2, 3, 11])    # 1 与 3 没有挂出单，不是同一集合
    assert b.good_sequence([2]) == [2]


# ---------- 同产品交易顺序 ----------

def test_order_ids_is_the_input_array(b):
    a = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    assert b.order_ids(11) == [a, c]


def test_order_sequence_returns_the_given_perm(b):
    a = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    assert b.order_sequence(11, [c, a]) == [c, a]


def test_order_sequence_rejects_bad_perm(b):
    a = sell(b, 1, 11, 10, 100, 200)
    c = buy(b, 2, 11, 10, 100, 200)
    with pytest.raises(ValueError):
        b.order_sequence(11, [a])
    with pytest.raises(ValueError):
        b.order_sequence(11, [a, c, 99])
    with pytest.raises(ValueError):
        b.order_sequence(11, [a, a])


def test_order_sequence_only_returns_ids(b):
    a = sell(b, 1, 11, 10, 100, 200)
    out = b.order_sequence(11, [a])
    assert out == [a]
    assert all(isinstance(x, int) and x < 2**32 for x in out)


# ---------- 排序决定成交先后 ----------

def test_good_rank_decides_which_good_trades_first(b):
    sell(b, 1, 11, 10, 100, 200)
    buy(b, 2, 11, 10, 100, 200)
    sell(b, 3, 2, 10, 100, 200)
    buy(b, 4, 2, 10, 100, 200)
    out_a, _ = b.market_phase(good_rank=[2, 11])
    out_b, _ = b.market_phase(good_rank=[11, 2])
    assert [g for g, _ in out_a] == [2, 11]
    assert [g for g, _ in out_b] == [11, 2]


def test_order_perm_decides_counterpart_pick(b):
    """表内顺序决定先跟哪个对手成交。"""
    c1 = buy(b, 2, 11, 10, 100, 200)
    c2 = buy(b, 4, 11, 10, 100, 200)
    s = sell(b, 1, 11, 10, 100, 200)
    first, _ = b.market_phase(order_perm=[(11, [s, c1, c2])])
    second, _ = b.market_phase(order_perm=[(11, [s, c2, c1])])
    assert first[0][1][0]["buyer_id"] == 2
    assert second[0][1][0]["buyer_id"] == 4


# ---------- 换排列必分叉 / 无 key 面 ----------

def test_changing_perm_forks_the_signature(b):
    a = sell(b, 1, 11, 10, 100, 200)
    c = sell(b, 3, 11, 10, 100, 200)
    sig_a = b.rank_signature(order_perm=[(11, [a, c])])
    sig_b = b.rank_signature(order_perm=[(11, [c, a])])
    assert sig_a != sig_b


def test_same_perm_same_signature(b):
    a = sell(b, 1, 11, 10, 100, 200)
    c = sell(b, 3, 11, 10, 100, 200)
    assert b.rank_signature(order_perm=[(11, [a, c])]) == b.rank_signature(
        order_perm=[(11, [a, c])]
    )


def test_good_perm_forks_signature(b):
    sell(b, 1, 11, 10, 100, 200)
    sell(b, 1, 2, 10, 100, 200)
    assert b.rank_signature(good_rank=[11, 2]) != b.rank_signature(good_rank=[2, 11])


def test_no_key_surface_on_order_book(b):
    """订单字段集仍与 design 1.3 一致：排序 key 不落进订单。"""
    oid = sell(b, 1, 11, 10, 100, 200)
    assert set(b.get(oid)) == {
        "order_id", "seller_id", "buyer_id", "good_id", "qty",
        "price_min", "price_max", "duration", "created_at", "deleted_at",
        "status",
    }
    assert not hasattr(b, "key") and not hasattr(b, "keys")


def test_sorting_does_not_change_eligibility(b):
    s = sell(b, 1, 11, 10, 200, 300)
    bad = buy(b, 2, 11, 10, 10, 100)
    out, _ = b.market_phase(order_perm=[(11, [bad, s])])
    assert out[0][1] == []


@pytest.mark.parametrize("bad", [
    None, [0, 1], ([], [], [0]), ([], [], [0, 0]), ([], [], [0, 99]),
    ([0], [], [1]), ([], [1], [0]), ([], [], [[0], 1]), ([], [], [False, 1]),
])
def test_market_rejects_invalid_sequences_before_admission(make, bad):
    def forbidden(*args):
        pytest.fail("整份拟成交校验通过后才能准入")

    r = make(market=lambda *groups: bad, pricing=forbidden, admit=forbidden)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="market"):
        r.step()
    assert r.engine.snapshot() == before


def test_market_called_once_across_all_categories():
    from test_business import submit
    from tick_runner import TickRunner, Listing
    calls, proposed = [], []
    world = dict(n_entities=7, bank_id=1, government_id=2, goods=[(5, [], 0), (2, [], 0)],
                 entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3 + ["Household"],
                 enterprises={3: ([], 0), 4: ([], 5), 5: ([], 0)}, initial_mi={2: 1, 5: 1},
                 household_count=1, households={6: (1, 0)}, labels={}, holdings=[], recipes={},
                 precision=0, rate_precision=6, tax_ratio=(0, 1), pay_period=1)

    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t > 1:
            return plan, 1
        if e == 3:
            return submit(c, plan, [Listing(g, 1, 0, 0, 2, seller_id=e, duration=1 if g == 0 else None) for g in (2, 5, 5, 0)])
        if e == 4:
            return submit(c, plan, [Listing(g, 1, 0, 5, 2, buyer_id=e, duration=1 if g == 0 else None) for g in (2, 5, 5, 0, 1)])
        if e == 6:
            return submit(c, plan, [Listing(1, 1, 5, 5, 2, seller_id=e)])
        return plan, 1

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        from tick_runner import Fill
        calls.append(tuple(tuple(o["order_id"] for o in rows) for rows in (goods, loans, labor)))
        if not goods:
            return [], [], []
        with pytest.raises(TypeError):
            goods[0]["quantity"] = 5
        assert [o["good_id"] for o in goods] == [2, 5, 5, 2, 5, 5]
        assert all(o["duration"] == o["principal"] == 1 for o in loans)
        assert all("duration" not in o for o in goods + labor)
        assert labor[0]["min_wage"] == labor[0]["max_wage"] == 5
        return ([Fill(3, 4, good, 1, 0, ask_order=a, bid_order=b)
                 for good, a, b in [(5, 2, 6), (2, 0, 4), (5, 1, 5)]],
                [Fill(3, 4, 0, 1, 0, 1, ask_order=3, bid_order=7)],
                [Fill(6, 4, 1, 1, 5, ask_order=9, bid_order=8)])

    def admit(f):
        proposed.append((f["good_id"], f["ask_order"], f["bid_order"]))
        return False

    r = TickRunner(world, dict(decide=decide, market=market, admit=admit), mode="market", runtime="hot")
    r.run(2)
    assert calls == [((0, 1, 2, 4, 5, 6), (3, 7), (8, 9)), ((), (), ())]
    # §3.1 借贷先完成，商品与雇佣可交错，各自按 §2.5 保持 FIFO。
    assert len(proposed) == 5
    assert proposed[0] == (0, 3, 7)
    assert [row for row in proposed if row[0] == 1] == [(1, 9, 8)]
    assert [row for row in proposed if row[0] > 1] == [(5, 2, 6), (2, 0, 4), (5, 1, 5)]
