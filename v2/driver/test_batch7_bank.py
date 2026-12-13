"""第 7 批验收：银行准入 + 成交记账三件事（design 2.3 / 3.1 / 1.5 T2·T4）。

跑法：uv run pytest v2/driver/test_batch7_bank.py -q

判据来源：design 2.3「执行银行策略s：对拟成交逐笔准入：救活 / 否决；抵押冻结声明
            通过后按序：生成成交单（区间退化）-> 按 gov 比例抽税 -> 挂进 清算[deleted_at]」、
          design 3.1「税 = 成交时强制抽取的记账规则，不是订单，不进偏序，无生命周期」、
          ACCEPTANCE §4「税是记账规则」、§5「冻结独立 / 货币不分科目」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

V2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V2 / "driver"))

import ese_kernel  # noqa: E402

MONEY = ese_kernel.MONEY_GOOD_ID


def prep(b, seller_goods=10, buyer_money=10_000, frozen=True):
    """卖方挂 10 件货、买方挂 10 件买单；两边都把量冻上（T1），准入才有东西可放。"""
    s = b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    c = b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    if frozen:
        # 成交价缺省落交集中点 150；买方需冻 10 * 150 = 1500
        b.t1_list(1, 1, seller_goods)
        b.t1_list(2, MONEY, 1500)
    return s, c


@pytest.fixture()
def b():
    v = ese_kernel.OrderBookView(6)
    v.seed(1, 1, 10)
    v.seed(2, MONEY, 10_000)
    v.seed(5, MONEY, 0)  # 政府
    return v


# ---------- 准入：救活 / 否决 ----------

def test_both_frozen_is_admitted(b):
    prep(b)
    out, due = b.bank_phase(tick=0)
    assert out["rejected"] == 0
    assert len(out["accepted"]) == 1
    assert due == [out["accepted"][0]["order_id"]], "零跨度挂 清算[成交 tick]"


def test_insufficient_freeze_rejects_without_trace(b):
    """冻结不够 -> 否决：不产生成交单、不动账本、不抽税。"""
    prep(b, frozen=False)  # 没冻
    before_id = b.next_id()
    before_states = b.states_of(1, 1)
    out, due = b.bank_phase(tick=0)
    assert out["accepted"] == []
    assert out["rejected"] == 1
    assert b.next_id() == before_id, "没有成交单"
    assert b.states_of(1, 1) == before_states, "账本一笔都没动"
    assert due == []


def test_partial_freeze_rejects_whole_fill(b):
    """只冻住一半 -> 这一笔整体否决，不做部分成交（内核不替谁裁量）。"""
    b.list(1, "sell", 1, 10, 100, 200, 0, 99)
    b.list(2, "buy", 1, 10, 100, 200, 0, 99)
    b.t1_list(1, 1, 4)
    b.t1_list(2, MONEY, 600)  # 4 * 150
    out, _ = b.bank_phase(tick=0)
    assert out["accepted"] == [] and out["rejected"] == 1


def test_each_fill_admitted_individually(b):
    """逐笔判：一笔被否不影响别的拟成交；两笔的钱够不够各自算，不互相借。"""
    b.seed(3, 2, 10)
    # good 1：货与钱都冻够；good 2：货冻够、钱只冻了一半
    b.list(1, "sell", 1, 5, 100, 100, 0, 99)
    b.list(2, "buy", 1, 5, 100, 100, 0, 99)
    b.list(3, "sell", 2, 5, 100, 100, 0, 99)
    b.list(2, "buy", 2, 5, 100, 100, 0, 99)
    b.t1_list(1, 1, 5)
    b.t1_list(3, 2, 5)
    b.t1_list(2, MONEY, 750)  # 够一笔 500，不够两笔 1000
    out, _ = b.bank_phase(tick=0)
    assert len(out["accepted"]) == 1
    assert out["rejected"] == 1, "第二笔钱不够被否"
    assert out["accepted"][0]["good_id"] in (1, 2)


# ---------- 成交记账三件事：开票 -> 抽税 -> 挂清算表 ----------

def test_filled_order_has_degenerated_price(b):
    prep(b)
    out, _ = b.bank_phase(tick=0)
    fid = out["accepted"][0]["order_id"]
    o = b.get(fid)
    assert o["status"] == "履行中"
    p = out["accepted"][0]["price"]
    assert o["price_min"] == o["price_max"] == p, "区间退化到一点"


def test_tax_moves_money_from_transit_to_gov(b):
    """税：在途货币 -> 政府 hold。抽 10% 的 1000 = 100。"""
    prep(b)
    out, _ = b.bank_phase(tick=0, tax=(1, 10), gov_id=5)
    assert out["accepted"][0]["tax"] == 150, "10 * 150 = 1500 的 10%"
    assert b.balance(5, MONEY, "hold") == 150
    # 在途里剩下的是成交金额 - 税
    assert b.total_in_transit(MONEY) == 1350


def test_no_tax_leaves_all_in_transit(b):
    prep(b)
    out, _ = b.bank_phase(tick=0)
    assert out["accepted"][0]["tax"] == 0
    assert b.balance(5, MONEY, "hold") == 0
    assert b.total_in_transit(MONEY) == 1500


def test_tax_creates_no_order(b):
    """税不是订单：订单数只多了一张成交单，没有第二张。"""
    prep(b)
    before = len(b.all())
    out, _ = b.bank_phase(tick=0, tax=(1, 4), gov_id=5)
    assert len(b.all()) == before - 1, "两张挂出单换一张成交单（买方的被吃净、卖方的出表）"
    assert len(out["accepted"]) == 1


def test_tax_unchanged_by_sorting_keys(b):
    """税不进偏序：换排序 key 不改变税额。"""
    prep(b)
    out1, _ = b.bank_phase(tick=0, tax=(1, 4), gov_id=5)

    b2 = ese_kernel.OrderBookView(6)
    b2.seed(1, 1, 10)
    b2.seed(2, MONEY, 10_000)
    s, c = prep(b2)
    out2, _ = b2.bank_phase(tick=0, tax=(1, 4), gov_id=5, order_perm=[(1, [c, s])])
    assert out1["accepted"][0]["tax"] == out2["accepted"][0]["tax"]


def test_clearing_tick_is_deleted_at(b):
    """成交单挂进 清算[deleted_at]；跨度 0 就是 清算[成交 tick]。"""
    prep(b)
    out, due = b.bank_phase(tick=3, span=0)
    fid = out["accepted"][0]["order_id"]
    assert b.get(fid)["deleted_at"] == 3
    assert due == [fid]

    b2 = ese_kernel.OrderBookView(6)
    b2.seed(1, 1, 10)
    b2.seed(2, MONEY, 10_000)
    prep(b2)
    out2, due2 = b2.bank_phase(tick=3, span=5)
    fid2 = out2["accepted"][0]["order_id"]
    assert b2.get(fid2)["deleted_at"] == 8
    assert due2 == [], "跨度 5 不在本 tick 到期"
    assert b2.due_at(8) == [fid2]


# ---------- 成交只开票不动库存 ----------

def test_fill_only_moves_to_in_transit(b):
    """T2 只到在途：卖方 hold 不恢复、买方 hold 不到货，交付（T3）才落地。"""
    prep(b)
    out, _ = b.bank_phase(tick=0)
    fid = out["accepted"][0]["order_id"]
    sv = b.states_of(1, 1)
    bv = b.states_of(2, MONEY)
    assert sv["hold"] == 0 and sv["frozen"] == 0, "货已离开卖方，但没到任何人手上"
    assert bv["hold"] == 8500 and bv["frozen"] == 0, "钱冻结已释放到在途，买方 hold 未变"
    assert b.total_in_transit(1) == 10
    assert b.total_in_transit(MONEY) == 1500
    assert b.unsettled_remaining() == 10, "A3 右侧：未结算成交单剩余量"
    assert b.get(fid)["qty"] == 10


def test_a1_holds_through_bank_phase(b):
    """银行阶段每笔搬运都过 A1/A4（apply 内建），末态逐物总量不变。"""
    prep(b)
    before_goods = sum(b.states_of(e, 1)[k] for e in (1, 2) for k in ("hold", "frozen")) + b.total_in_transit(1)
    before_money = sum(b.states_of(e, MONEY)[k] for e in (1, 2, 5) for k in ("hold", "frozen")) + b.total_in_transit(MONEY)
    b.bank_phase(tick=0, tax=(1, 10), gov_id=5)
    after_goods = sum(b.states_of(e, 1)[k] for e in (1, 2) for k in ("hold", "frozen")) + b.total_in_transit(1)
    after_money = sum(b.states_of(e, MONEY)[k] for e in (1, 2, 5) for k in ("hold", "frozen")) + b.total_in_transit(MONEY)
    assert after_goods == before_goods
    assert after_money == before_money


def test_no_admission_leaves_everything_untouched(b):
    """没冻就没成交：所有格子回到起点量，A3 两侧都为 0。"""
    prep(b, frozen=False)
    b.bank_phase(tick=0, tax=(1, 10), gov_id=5)
    assert b.states_of(1, 1)["hold"] == 10
    assert b.total_in_transit(1) == 0
    assert b.unsettled_remaining() == 0
