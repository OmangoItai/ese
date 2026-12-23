"""策略声明和主体决策上下文。"""
from __future__ import annotations

from dataclasses import dataclass


class Listing(dict):
    def __init__(self, good_id, qty, price_min, price_max, listed_until, *,
                 seller_id=None, buyer_id=None):
        if bool(seller_id) == bool(buyer_id):
            raise ValueError("挂单只填自己一方")
        super().__init__(good_id=good_id, qty=qty, price_min=price_min,
                         price_max=price_max, listed_until=listed_until)
        if seller_id:
            self["seller_id"] = seller_id
        else:
            self["buyer_id"] = buyer_id


class Fill(dict):
    """自定义分配的拟成交记录，价格为单价。"""
    def __init__(self, seller_id, buyer_id, good_id, qty, price):
        super().__init__(seller_id=seller_id, buyer_id=buyer_id,
                         good_id=good_id, qty=qty, price=price)


class DecideDecl(dict):
    """layoffs 每项为 (家庭 ID, 人数)，production 为 (配方 ID, 实际批量, 占用总人数)。"""

    def __init__(self, listings=(), cancels=(), layoffs=(), production=()):
        super().__init__(listings=list(listings), cancels=list(cancels),
                         layoffs=list(layoffs), production=list(production))


class RegulateDecl(dict):
    def __init__(self, tax_ratio=(0, 1), gov_next=None):
        super().__init__(tax_ratio=tax_ratio, gov_next=dict(gov_next or {}))


@dataclass(frozen=True)
class DecisionCtx:
    t: int
    self_: object
    mi: object
    gov: object
    noise: int | None = None
