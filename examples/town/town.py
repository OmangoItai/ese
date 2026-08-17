from typing import Dict

from ese import Engine, Good, MarketIntelligence

from strategies import farm_behavior, workshop_behavior, household_behavior
from allocation import town_allocation, mid_pricing

# ============================================================
# 引擎初始化
# ============================================================

ese = Engine(
    "config/default.yaml",
    "examples/town/town_world.db",
    output_dir="./examples/town/results",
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


# ============================================================
# 分配与定价：直接注册纯函数
# ============================================================

ese.allocation(town_allocation)
ese.allocation.pricing(mid_pricing)


# ============================================================
# 运行
# ============================================================

if __name__ == "__main__":
    ese.save(ese.run(n_ticks=50), prefix="town")
