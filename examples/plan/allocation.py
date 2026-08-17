"""计划经济示例：计划调配（allocation）与定价（pricing），纯函数。"""

import ese
from typing import Dict, List, Tuple

from ese import Good, MarketIntelligence, Order
from leontief import GOOD_IDS, V


@ese.allocation
def planned_allocation(
    mi: MarketIntelligence,
    supply: List[Order],
    demand: List[Order],
    goods: Dict[int, Good],
    market,
    pricing=None,
) -> Tuple[List[Order], List[Order], List[Order]]:
    """(设计选择) 计划调配: 按商品优先级依次匹配。

    GOOD_IDS 的顺序即优先级——能源 → 钢铁 → 机器，中间品先于最终品，
    体现计划者决定资源配置顺序的意志。
    """
    matched = []
    matched_sids = set()
    matched_dids = set()

    for gid in GOOD_IDS:
        s_orders = [
            (i, o) for i, o in enumerate(supply)
            if o.good_id == gid and i not in matched_sids and o.quantity > 0
        ]
        d_orders = [
            (i, o) for i, o in enumerate(demand)
            if o.good_id == gid and i not in matched_dids and o.quantity > 0
        ]

        for si, s in s_orders:
            if si in matched_sids:
                continue
            remaining = s.quantity
            for di, d in d_orders:
                if di in matched_dids or remaining <= 0:
                    break
                qty = min(remaining, d.quantity)
                price = pricing(s, d, {}, market) if pricing else s.price

                matched.append(
                    Order(
                        order_id=f"plan_{gid}_{s.seller_id}_{d.buyer_id}_{len(matched)}",
                        seller_id=s.seller_id,
                        buyer_id=d.buyer_id,
                        good_id=gid,
                        quantity=qty,
                        price=price,
                        side=s.side,
                    )
                )
                remaining -= qty
                d.quantity -= qty
                if d.quantity <= 0:
                    matched_dids.add(di)

            if remaining <= 0:
                matched_sids.add(si)
            else:
                s.quantity = remaining

    remaining_supply = [o for i, o in enumerate(supply) if i not in matched_sids]
    remaining_demand = [o for i, o in enumerate(demand) if i not in matched_dids]
    return matched, remaining_supply, remaining_demand


@ese.allocation.pricing
def labor_value_pricing(supply: Order, demand: Order, config: dict, market) -> float:
    """(设计选择) 以劳动含量价成交；可替换为行政定价、影子价格、供需中间价等。"""
    return V[supply.good_id - 1]
