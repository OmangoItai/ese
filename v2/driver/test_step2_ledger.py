"""施工第 2 步验收：账本四态 + t1_list / t2_fill + A1 / A4（design 1.5 / 1.6）。

跑法：uv run pytest v2/driver/test_step2_ledger.py -q
判据来源：design 1.5（四态、五个模板、四式来自搬运）、1.6（A1 / A4）、
          ACCEPTANCE §5「A1 搬运不变量 / A4 非负 / 逐笔定位 / 冻结独立 / 货币不分科目」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

V2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V2 / "driver"))

import ese_kernel  # noqa: E402

MONEY = ese_kernel.MONEY_GOOD_ID
SINK = ese_kernel.SINK_ENTITY_ID


@pytest.fixture()
def L():
    """实体 1/2/3 各持 100 个商品 1，实体 1 另有 1000 货币。"""
    lv = ese_kernel.LedgerView(4)
    lv.seed(1, 1, 100)
    lv.seed(2, 1, 100)
    lv.seed(3, 1, 100)
    lv.seed(1, 2, 50)
    # 货币：内核不禁止 seed 货币；这里走同一条 seed 路径
    lv.seed(1, MONEY, 1000)
    return lv


def states(lv, e, g):
    return dict(lv.states_of(e, g))


# ---------- 四态与命名 ----------

def test_state_names_are_the_four_decided_ones():
    assert list(ese_kernel.STATE_NAMES) == ["hold", "frozen", "in_transit", "gone"]


def test_unknown_state_name_rejected(L):
    with pytest.raises(ValueError):
        L.balance(1, 1, "available")


# ---------- T1 挂出 ----------

def test_t1_moves_hold_to_frozen_and_keeps_owner(L):
    L.t1_list(1, 1, 40)
    assert states(L, 1, 1) == {"hold": 60, "frozen": 40, "in_transit": 0, "gone": 0}
    # 冻结是账上真实余额，不是订单上的标记（ACCEPTANCE §5「冻结独立」）
    assert L.balance(1, 1, "frozen") == 40


def test_t1_unlist_returns_frozen_to_hold(L):
    L.t1_list(1, 1, 40)
    L.t1_unlist(1, 1, 40)
    assert states(L, 1, 1) == {"hold": 100, "frozen": 0, "in_transit": 0, "gone": 0}


def test_t1_overdraw_blocked_by_a4(L):
    before = L.move_count()
    with pytest.raises(ValueError, match="A4"):
        L.t1_list(1, 1, 101)
    assert states(L, 1, 1)["hold"] == 100, "失败必须回滚"
    assert L.move_count() == before, "失败不计笔数"


# ---------- T2 成交 ----------

def test_t2_moves_frozen_to_in_transit(L):
    L.t1_list(1, 1, 40)
    L.t2_fill(1, 1, 40)
    # 主体的在途必须是 0：在途不属于任何实体
    assert states(L, 1, 1) == {"hold": 60, "frozen": 0, "in_transit": 0, "gone": 0}
    assert L.total_in_transit(1) == 40


def test_t2_without_t1_blocked_by_a4(L):
    with pytest.raises(ValueError, match="A4"):
        L.t2_fill(1, 1, 10)
    assert L.total_in_transit(1) == 0


def test_in_transit_invisible_to_other_entities(L):
    L.t1_list(1, 1, 40)
    L.t2_fill(1, 1, 40)
    assert states(L, 2, 1)["in_transit"] == 0
    assert states(L, 3, 1)["in_transit"] == 0


# ---------- 库存视图 = hold 态 ----------

def test_inventory_view_shows_only_hold_and_excludes_money(L):
    assert L.holdings(1) == {1: 100, 2: 50}
    L.t1_list(1, 1, 40)
    assert L.holdings(1) == {1: 60, 2: 50}, "挂出后库存减少"
    assert L.balance(1, MONEY, "hold") == 1000, "货币不进库存视图"


# ---------- A2 口径的逐物总量（本步只做读，不做全表断言） ----------

def test_circulation_total_unchanged_through_t1_t2(L):
    g = 1
    assert L.total_in_circulation(g) == 300
    L.t1_list(1, g, 40)
    assert L.total_in_circulation(g) == 300, "挂出不改总量"
    L.t2_fill(1, g, 40)
    assert L.total_in_circulation(g) == 300, "成交不改总量"


def test_gone_is_excluded_from_circulation(L):
    """gone 已离开系统，不计入 A2 的逐物总量（design 1.6）。

    另一面同样重要：初值**不**走 sink.gone。若初值走 gone，gone 会因「进入」而变负，
    而 design 明说 gone 是「总共离开了多少」、只增不减。
    """
    g = 1
    lv = ese_kernel.LedgerView(3)
    lv.seed(1, g, 30)
    assert lv.total_in_circulation(g) == 30
    # 初值不是「离开」：sink 的 gone 必须仍是 0
    assert lv.balance(SINK, g, "gone") == 0
    assert lv.balance(SINK, g, "hold") == 0


# ---------- 货币与商品共用 key 空间 ----------

def test_money_and_good_do_not_collide(L):
    L.t1_list(1, MONEY, 400)
    assert L.balance(1, MONEY, "hold") == 600
    assert L.balance(1, MONEY, "frozen") == 400
    assert L.balance(1, 1, "hold") == 100, "商品不受货币搬运影响"


# ---------- 实体计数 ----------

def test_settled_and_default_counts_are_entity_level(L):
    L.bump_settled(1)
    L.bump_default(1)
    L.bump_default(2)
    assert (L.settled_count(1), L.default_count(1)) == (1, 1)
    assert (L.settled_count(2), L.default_count(2)) == (0, 1)
    # 计数不进账：格子不变
    assert states(L, 1, 1) == {"hold": 100, "frozen": 0, "in_transit": 0, "gone": 0}


# ---------- 地基约束 ----------

def test_sink_cannot_be_holder():
    lv = ese_kernel.LedgerView(3)
    with pytest.raises(ValueError):
        lv.seed(SINK, 1, 10)


def test_negative_seed_rejected():
    lv = ese_kernel.LedgerView(3)
    with pytest.raises(ValueError):
        lv.seed(1, 1, -1)


def test_sink_id_out_of_range_rejected():
    with pytest.raises(ValueError):
        ese_kernel.LedgerView(3, sink_id=99)
