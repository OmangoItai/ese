"""策略声明和主体决策上下文。"""
from __future__ import annotations

from dataclasses import dataclass

from ese.readonly import readonly_attributes
from ese_kernel import kernel


class Listing(dict):
    """挂单声明；劳动力期限忽略，其余期限规则由内核校验。"""
    def __init__(self, good_id, qty, price_min, price_max, deleted_at, *,
                 seller_id=None, buyer_id=None, duration=None):
        if bool(seller_id) == bool(buyer_id):
            raise ValueError("挂单只填自己一方")
        super().__init__(good_id=good_id, qty=qty, price_min=price_min,
                         price_max=price_max, deleted_at=deleted_at)
        if duration is not None and good_id != 1:
            self["duration"] = duration
        if seller_id:
            self["seller_id"] = seller_id
        else:
            self["buyer_id"] = buyer_id


class Fill(dict):
    """市场拟成交须填写两张来源挂单 ID。现金另填借款期限，价格为每轮利率。"""
    def __init__(self, seller_id, buyer_id, good_id, qty, price, duration=None, *,
                 ask_order=None, bid_order=None):
        super().__init__(seller_id=seller_id, buyer_id=buyer_id,
                         good_id=good_id, qty=qty, price=price)
        if ask_order is not None:
            self["ask_order"] = ask_order
        if bid_order is not None:
            self["bid_order"] = bid_order
        if duration is not None:
            self["duration"] = duration


class SettleInKind(dict):
    """将一般商品转给原债权人，按指定金额冲减未偿额。"""
    def __init__(self, e, debt_id, good_id, qty, amount):
        super().__init__(kind="SettleInKind", e=e, debt_id=debt_id, good_id=good_id, qty=qty, amount=amount)


class Auction(dict):
    """安排当轮清算拍卖，实际成交须经过准入。"""
    def __init__(self, e, buyer_id, good_id, qty, price):
        super().__init__(kind="Auction", e=e, buyer_id=buyer_id, good_id=good_id, qty=qty, price=price)


class WriteOff(dict):
    def __init__(self, e, debt_id, amount):
        super().__init__(kind="WriteOff", e=e, debt_id=debt_id, amount=amount)


class TransferAsset(dict):
    def __init__(self, e, recipient_id, good_id, qty):
        super().__init__(kind="TransferAsset", e=e, recipient_id=recipient_id, good_id=good_id, qty=qty)


class AssignClaim(dict):
    def __init__(self, e, recipient_id, debt_id):
        super().__init__(kind="AssignClaim", e=e, recipient_id=recipient_id, debt_id=debt_id)


class RegulateDecl(dict):
    def __init__(self, tax_ratio=(0, 1), gov_next=None):
        super().__init__(tax_ratio=tax_ratio, gov_next=dict(gov_next or {}))


@readonly_attributes(name="ctx")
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
