"""小镇经济示例：价格出清（allocation）与定价（pricing），纯函数。"""

import ese
from typing import Dict, List, Tuple

from ese import Good, MarketIntelligence, Order


@ese.allocation
def town_allocation(
    mi: MarketIntelligence,
    supply: List[Order],
    demand: List[Order],
    goods: Dict[int, Good],
    market,
    pricing=None,
) -> Tuple[List[Order], List[Order], List[Order]]:
    """价格优先匹配：卖价低者优先，买价高者优先，同商品配对。"""
    matched = []
    matched_sids = set()
    matched_dids = set()

    sorted_supply = sorted(
        [(i, o) for i, o in enumerate(supply) if o.quantity > 0],
        key=lambda x: x[1].price,
    )
    sorted_demand = sorted(
        [(i, o) for i, o in enumerate(demand) if o.quantity > 0],
        key=lambda x: -x[1].price,
    )

    for si, s in sorted_supply:
        if si in matched_sids:
            continue
        for di, d in sorted_demand:
            if di in matched_dids:
                continue
            if s.good_id != d.good_id:
                continue
            if s.price > d.price:
                continue

            qty = min(s.quantity, d.quantity)
            price = pricing(s, d, {}, market) if pricing else (s.price + d.price) / 2.0
            matched_order = Order(
                order_id=f"town_match_{s.good_id}_{s.seller_id}_{d.buyer_id}_{mi.tick}_{len(matched)}",
                seller_id=s.seller_id,
                buyer_id=d.buyer_id,
                good_id=s.good_id,
                quantity=qty,
                price=price,
                side=s.side,
                description=s.description,
            )
            matched.append(matched_order)

            s.quantity -= qty
            d.quantity -= qty
            if s.quantity <= 0:
                matched_sids.add(si)
            if d.quantity <= 0:
                matched_dids.add(di)
            break

    remaining_supply = [o for i, o in enumerate(supply) if i not in matched_sids]
    remaining_demand = [o for i, o in enumerate(demand) if i not in matched_dids]
    return matched, remaining_supply, remaining_demand


@ese.allocation.pricing
def mid_pricing(supply: Order, demand: Order, config: dict, market) -> float:
    """取买卖双方报价的中间价"""
    return (supply.price + demand.price) / 2.0
