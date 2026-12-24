"""策略声明和主体决策上下文。"""
from __future__ import annotations

from dataclasses import dataclass
from ese_kernel import kernel


class Listing(dict):
    def __init__(self, good_id, qty, price_min, price_max, deleted_at, *,
                 seller_id=None, buyer_id=None, duration=None):
        if bool(seller_id) == bool(buyer_id):
            raise ValueError("挂单只填自己一方")
        super().__init__(good_id=good_id, qty=qty, price_min=price_min,
                         price_max=price_max, deleted_at=deleted_at)
        if duration is not None:
            self["duration"] = duration
        if seller_id:
            self["seller_id"] = seller_id
        else:
            self["buyer_id"] = buyer_id


class Fill(dict):
    """自定义分配的拟成交记录，现金另填借款期限，价格为每轮利率。"""
    def __init__(self, seller_id, buyer_id, good_id, qty, price, duration=None):
        super().__init__(seller_id=seller_id, buyer_id=buyer_id,
                         good_id=good_id, qty=qty, price=price)
        if duration is not None:
            self["duration"] = duration


class DecideDecl(dict):
    """layoffs 为裁员人数，production 为 (配方 ID, 计划产线倍数)。"""

    def __init__(self, listings=(), cancels=(), layoffs=0, production=()):
        super().__init__(listings=list(listings), cancels=list(cancels),
                         layoffs=layoffs, production=list(production))


class RegulateDecl(dict):
    def __init__(self, tax_ratio=(0, 1), gov_next=None):
        super().__init__(tax_ratio=tax_ratio, gov_next=dict(gov_next or {}))


@dataclass(frozen=True, slots=True)
class DecisionCtx:
    """旧策略的公开字段转发到当前入口，不携带另一份行情或政策。"""
    self_: object

    @property
    def t(self):
        return kernel.tick

    @property
    def mi(self):
        return kernel.mi

    @property
    def gov(self):
        return kernel.gov
