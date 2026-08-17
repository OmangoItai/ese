"""小镇经济示例：行为函数（每个主体的行为，纯函数）。"""

import ese
from typing import Dict

from ese import Good, MarketIntelligence, OrderSide

# ============================================================
# 商品 id 与基准价
# ============================================================
FOOD, TOOL = 1, 2
FOOD_PRICE, TOOL_PRICE = 2.0, 3.0


def farm_behavior(firm, orders, mi, market):
    """农场：消耗工具 → 产出食物 → 卖食物、买工具"""
    if firm.inventory[TOOL] >= 1.0:
        firm.inventory[TOOL] -= 1.0
        firm.inventory[FOOD] += 5.0

    food_qty = firm.inventory[FOOD]
    if food_qty > 2.0:
        sell_qty = min(food_qty - 2.0, 10.0)
        orders.new(
            good_id=FOOD,
            quantity=sell_qty,
            price=FOOD_PRICE,
            side=OrderSide.SUPPLY,
            description="农场卖食物",
        )

    if firm.cash > 50.0 and firm.inventory[TOOL] < 10.0:
        orders.new(
            good_id=TOOL,
            quantity=2.0,
            price=TOOL_PRICE,
            side=OrderSide.DEMAND,
            description="农场买工具",
        )


def workshop_behavior(firm, orders, mi, market):
    """工坊：消耗食物 → 产出工具 → 卖工具、买食物"""
    if firm.inventory[FOOD] >= 2.0:
        firm.inventory[FOOD] -= 2.0
        firm.inventory[TOOL] += 3.0

    tool_qty = firm.inventory[TOOL]
    if tool_qty > 2.0:
        sell_qty = min(tool_qty - 2.0, 5.0)
        orders.new(
            good_id=TOOL,
            quantity=sell_qty,
            price=TOOL_PRICE,
            side=OrderSide.SUPPLY,
            description="工坊卖工具",
        )

    if firm.cash > 50.0 and firm.inventory[FOOD] < 10.0:
        orders.new(
            good_id=FOOD,
            quantity=3.0,
            price=FOOD_PRICE,
            side=OrderSide.DEMAND,
            description="工坊买食物",
        )


def household_behavior(hh, orders, mi, market):
    """家庭消费：每 tick 拿 20% 现金买东西，70% 买食物、30% 买工具"""
    budget = hh.cash * 0.2
    if budget < 0.5:
        return

    food_budget = budget * 0.7
    if food_budget > 0.5:
        qty = food_budget / FOOD_PRICE
        if qty > 0.1:
            orders.new(
                good_id=FOOD,
                quantity=qty,
                price=FOOD_PRICE,
                side=OrderSide.DEMAND,
                description="家庭买食物",
            )

    tool_budget = budget * 0.3
    if tool_budget > 0.5:
        qty = tool_budget / TOOL_PRICE
        if qty > 0.1:
            orders.new(
                good_id=TOOL,
                quantity=qty,
                price=TOOL_PRICE,
                side=OrderSide.DEMAND,
                description="家庭买工具",
            )


# ============================================================
# 宏函数：企业
# ============================================================


@ese.firm
def firm_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
    """企业宏函数：按 labels 分发到行为函数"""
    ese.firm.apply("farm", farm_behavior)
    ese.firm.apply("workshop", workshop_behavior)


# ============================================================
# 宏函数：家庭
# ============================================================


@ese.household
def hh_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
    """家庭宏函数：所有家庭走同一个消费逻辑"""
    ese.household.apply("default", household_behavior)


# ============================================================
# 宏函数：政府
# ============================================================


@ese.government
def gov_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
    """政府宏函数：税率和失业金在种子数据库中已设定，这里不做额外操作"""
    pass
