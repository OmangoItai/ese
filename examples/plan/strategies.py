"""计划经济示例：行为函数（每个主体的行为，纯函数）。"""

import numpy as np
from leontief import GOOD_IDS, PER_CAPITA, POPULATION, SECTORS, A, V, compute_targets

import ese
from ese import Good, MarketIntelligence, OrderSide


def survey(firm, orders, mi, market):
    """摸底：上报产能。"""
    return {"capacity": firm.capacity}


def execute(firm, orders, mi, market, target, output_gid, inputs):
    """按计划执行: 生产 → 供应 → 需求。

    inputs: {投入商品id: 系数}，由 A 矩阵第 output_gid 列给出。
    初级部门(能源)的 inputs 为空，循环自然跳过。
    """
    qty = target.get(output_gid, 0.0)
    if qty <= 0:
        return

    # 1 生产: 受产能与投入库存共同约束
    produce = min(qty, firm.capacity)
    for in_gid, coeff in inputs.items():
        produce = min(produce, firm.inventory.get(in_gid, 0) / coeff)
    produce = max(0.0, produce)

    if produce > 0:
        for in_gid, coeff in inputs.items():
            firm.inventory[in_gid] = firm.inventory.get(in_gid, 0) - produce * coeff
        firm.inventory[output_gid] = firm.inventory.get(output_gid, 0) + produce

    # 2 供应: 卖出全部产出（劳动含量价）
    supply_qty = firm.inventory.get(output_gid, 0)
    if supply_qty > 0.1:
        orders.new(
            good_id=output_gid,
            quantity=supply_qty,
            price=V[output_gid - 1],
            side=OrderSide.SUPPLY,
        )

    # 3 需求: 为下一轮订购投入（扣除已有库存，避免积压）
    for in_gid, coeff in inputs.items():
        need = qty * coeff - firm.inventory.get(in_gid, 0)
        if need > 0:
            orders.new(
                good_id=in_gid,
                quantity=need,
                price=V[in_gid - 1],
                side=OrderSide.DEMAND,
            )


def household_consume(hh, orders, mi, market):
    """家庭按劳动含量价购买最终品。"""
    budget = hh.cash * 0.25
    if budget < V[2]:
        return
    qty = min(budget / V[2], 8.0)
    if qty > 0.1:
        orders.new(good_id=3, quantity=qty, price=V[2], side=OrderSide.DEMAND)


def adjust_tax(gov, orders, mi, market):
    """(设计选择) 政府根据 mi 的失业率微调税率；可替换为任意政策规则。"""
    if mi.unemployment_rate > 0.25:
        gov.tax_rate = 0.05
    elif mi.unemployment_rate < 0.05:
        gov.tax_rate = 0.15
    else:
        gov.tax_rate = 0.10


# ============================================================
# 宏函数：企业（= 计划者）
# ============================================================


@ese.firm
def plan_macro(mi: MarketIntelligence, goods: dict[int, Good], market):
    """计划经济计划者：摸底 → 求解 Leontief → 摊派。"""

    # Phase 1: 摸底产能
    caps = {}
    for label, gid in SECTORS.items():
        caps[gid] = sum(r["capacity"] for r in ese.firm.apply(label, survey))

    # Phase 2: 拟定计划
    # (设计选择) 需求来源 = 人均定额 × 人口；仅机器(商品3)为最终品。
    d = np.zeros(3)
    d[2] = POPULATION * PER_CAPITA
    targets = compute_targets(d, caps)

    # Phase 3: 摊派
    # (设计选择) 此处规划者直接使用技术矩阵 A。
    # 若改为从 market.history 交易记录估计 A，见 README「扩展实验」。
    for label, gid in SECTORS.items():
        inputs = {i: A[i - 1, gid - 1] for i in GOOD_IDS if A[i - 1, gid - 1] > 0}
        ese.firm.apply(label, execute, target=targets, output_gid=gid, inputs=inputs)


# ============================================================
# 宏函数：家庭
# ============================================================


@ese.household
def hh_macro(mi: MarketIntelligence, goods: dict[int, Good], market):
    ese.household.apply("default", household_consume)


# ============================================================
# 宏函数：政府
# ============================================================


@ese.government
def gov_macro(mi: MarketIntelligence, goods: dict[int, Good], market):
    ese.government.apply("default", adjust_tax)
