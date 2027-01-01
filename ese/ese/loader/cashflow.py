"""Check one enterprise batch's explicit cash movements in storage integers.

The tick is the payment or receipt time. Employment periods, credit terms and
settlement decisions are caller assumptions, independent of production starts.
"""
from dataclasses import dataclass
from fractions import Fraction
from itertools import accumulate
from typing import Literal

from ..readonly import readonly_attributes
from .errors import fail
from .rules import I64, U32, U64, _uint


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Trade:
    tick: int
    kind: Literal["purchase", "sale"]
    good_id: int
    qty: int
    price: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Payroll:
    """Assume payment for this many workers and elapsed wage ticks."""
    tick: int
    workers: int
    ticks: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class CashEntry:
    event_index: int
    tick: int
    amount: int
    balance: int
    gap: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class CashReport:
    opening: int
    required: int
    gap: int
    entries: tuple[CashEntry, ...]


def _amount(event, path, goods, wage, unit, tax):
    if isinstance(event, Payroll):
        workers = _uint(event.workers, f"{path}.workers", I64, 1)
        ticks = _uint(event.ticks, f"{path}.ticks", U64, 1)
        return -_uint(workers * ticks * wage, f"{path}.amount", I64)

    if event.kind not in ("purchase", "sale"):
        fail("SCHEMA", "交易须为采购或销售", field_path=f"{path}.kind")
    if _uint(event.good_id, f"{path}.good_id") not in goods:
        fail("REFERENCE", "未登记的商品", field_path=f"{path}.good_id",
             actual=str(event.good_id))
    qty = _uint(event.qty, f"{path}.qty", I64, 1)
    price = _uint(event.price, f"{path}.price", I64)
    # The kernel rounds the gross and the tax independently on each trade.
    value = Fraction(qty * price, unit)
    gross = _uint(round(value), f"{path}.amount", I64)
    return -gross if event.kind == "purchase" else gross - round(value * tax)


def cash_flow(events, *, period, goods, wage, money, precision, tax_ratio) -> CashReport:
    """Preserve same-tick order and deficits. Only 'required' funds the minimum."""
    if not isinstance(period, tuple) or len(period) != 2:
        fail("SCHEMA", "统计期须指定起点和终点", field_path="period")
    first = _uint(period[0], "period", U64)
    stop = _uint(period[1], "period", U64, first + 1)
    if not isinstance(goods, tuple):
        fail("SCHEMA", "商品 ID 须为元组", field_path="goods")
    ids = {_uint(g, "goods", low=2) for g in goods}
    if len(ids) != len(goods):
        fail("SCHEMA", "重复商品", field_path="goods")
    unit = 10 ** _uint(precision, "precision", 38)
    _uint(wage, "wage", I64)
    if money != "required":
        # An aggregate balance can span many individual i64 accounts.
        _uint(money, "money", U32 * I64)
    if not isinstance(tax_ratio, (tuple, list)) or len(tax_ratio) != 2:
        fail("SCHEMA", "税率须为一对整数", field_path="tax_ratio")
    den = _uint(tax_ratio[1], "tax_ratio.denominator", I64, 1)
    tax = Fraction(_uint(tax_ratio[0], "tax_ratio.numerator", den), den)

    if not isinstance(events, (list, tuple)):
        fail("SCHEMA", "须提供有序收付款排程", field_path="events")
    payments = []
    for i, event in enumerate(events):
        path = f"events[{i}]"
        if not isinstance(event, (Trade, Payroll)):
            fail("SCHEMA", "未知收付款事件", field_path=path)
        tick = _uint(event.tick, f"{path}.tick", U64)
        if not first <= tick < stop:
            fail("SCHEMA", "事件超出统计期", field_path=f"{path}.tick", actual=str(tick))
        payments.append((tick, i, _amount(event, path, ids, wage, unit, tax)))
    payments.sort()
    required = -min(accumulate((q for _, _, q in payments), initial=0))
    opening = required if money == "required" else money
    balance = opening
    entries = []
    for tick, index, amount in payments:
        balance += amount
        entries.append(CashEntry(index, tick, amount, balance, max(0, -balance)))
    return CashReport(opening, required, max(0, required - opening), tuple(entries))
