import os
import sys

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

import numpy as np
from typing import Dict

from ese import Engine, Good, MarketIntelligence

from leontief import A, SECTORS, GOOD_IDS, POPULATION, PER_CAPITA, compute_targets
from strategies import survey, execute, household_consume, adjust_tax
from allocation import planned_allocation, labor_value_pricing

# ============================================================
# 引擎初始化
# ============================================================

ese = Engine(
    "config/default.yaml",
    "examples/plan/planned_world.db",
    output_dir="./examples/plan/results",
)


# ============================================================
# 宏函数：企业（= 计划者）
# ============================================================


@ese.firm
def plan_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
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
    # 若改为从 ledger 交易记录估计 A，见 README「扩展实验」。
    for label, gid in SECTORS.items():
        inputs = {i: A[i - 1, gid - 1] for i in GOOD_IDS if A[i - 1, gid - 1] > 0}
        ese.firm.apply(label, execute, target=targets, output_gid=gid, inputs=inputs)


# ============================================================
# 宏函数：家庭
# ============================================================


@ese.household
def hh_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
    ese.household.apply("default", household_consume)


# ============================================================
# 宏函数：政府
# ============================================================


@ese.government
def gov_macro(mi: MarketIntelligence, goods: Dict[int, Good], market):
    ese.government.apply("default", adjust_tax)


# ============================================================
# 分配与定价：直接注册纯函数
# ============================================================

ese.allocation(planned_allocation)
ese.allocation.pricing(labor_value_pricing)


# ============================================================
# 运行
# ============================================================

if __name__ == "__main__":
    ese.save(ese.run(n_ticks=24), prefix="planned_economy")
