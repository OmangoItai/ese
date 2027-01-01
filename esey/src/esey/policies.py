"""热替换策略与 ESE 公共通道的适配。"""
from collections import ChainMap
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite

from driver.declarations import (
    AssignClaim, Auction, RegulateDecl, SettleInKind, TransferAsset, WriteOff,
)
from driver.tick_runner import decide as mount, kernel
from ese.readonly import readonly_attributes

from . import decisions
from .results import Row

_active = ContextVar("esey_callback", default=None)


def external_only():
    if _active.get() is not None:
        raise RuntimeError("策略回调中禁止从外部控制实验")


@contextmanager
def context(resolve, *, global_info=True):
    ctx = Context(resolve, global_info)
    token = _active.set(ctx)
    try:
        yield ctx
    finally:
        _active.reset(token)


@readonly_attributes(name="ctx.mi")
@dataclass(frozen=True, slots=True)
class MarketInfo:
    _mi: object
    _resolve: object

    def __getitem__(self, good):
        return self._mi.goods[self._resolve("good", good)]

    @property
    def loans(self):
        return self._mi.loans

    @property
    def labor(self):
        return self._mi.labor


@readonly_attributes(name="ctx")
@dataclass(frozen=True, slots=True)
class Context:
    _resolve: object
    _global: bool = True

    def check(self):
        if _active.get() is not self:
            raise PermissionError("只能在当前策略回调中访问")

    @property
    def tick(self):
        self.check()
        return kernel.tick

    @property
    def mode(self):
        self.check()
        return "central" if kernel.mode == "allocate" else "market"

    @property
    def mi(self):
        self.check()
        return MarketInfo(kernel.mi, self._resolve)

    @property
    def gi(self):
        self.check()
        if not self._global:
            raise PermissionError("主体决策不能读取 gi")
        return kernel.gi

    @property
    def gov(self):
        self.check()
        return kernel.gov

    @property
    def goods(self):
        self.check()
        return kernel.good


class Government(Mapping):
    __slots__ = ("_ctx", "_values", "_tax")

    def __init__(self, ctx):
        self._ctx = ctx
        self._values = dict(kernel.gov)
        self._tax = tuple(self._values.pop("tax_ratio"))

    @property
    def tax(self):
        self._ctx.check()
        return self._tax

    @tax.setter
    def tax(self, value):
        self._ctx.check()
        if type(value) is int or (type(value) is float and isfinite(value)):
            ratio = Fraction(str(value))
        elif (type(value) is tuple and len(value) == 2
              and all(type(x) is int for x in value) and value[1] > 0):
            ratio = Fraction(*value)
        else:
            raise ValueError("税率须为有限数或分母为正的整数对")
        if not 0 <= ratio <= 1 or ratio.denominator >= 2**63:
            raise ValueError("税率须在 [0,1] 内，约分后须在 i64 范围内")
        self._tax = ratio.as_integer_ratio()

    def __getitem__(self, name):
        self._ctx.check()
        return self._values[name]

    def __iter__(self):
        self._ctx.check()
        return iter(self._values)

    def __len__(self):
        self._ctx.check()
        return len(self._values)

    def __setitem__(self, name, value):
        self._ctx.check()
        if (not isinstance(name, str) or name == "tax_ratio"
                or type(value) is not int or not -(2**63) <= value < 2**63):
            raise ValueError("政策参数须使用字符串键和 i64 值，税率请用 gov.tax")
        self._values[name] = value


@readonly_attributes(name="claim")
@dataclass(frozen=True, slots=True)
class Claim(Row):
    _owner: object
    _role: str


@readonly_attributes(name="case")
@dataclass(frozen=True, slots=True)
class Case:
    id: int
    _case: object
    _ctx: Context
    _declared: list
    _actions: list

    def __getattr__(self, key):
        self._ctx.check()
        if key in ("debts", "claims"):
            return tuple(Claim(ChainMap({"id": i, "is_wage": row["wage"]}, row), self, key)
                         for i, row in self._case[key].items())
        try:
            return self._case[key]
        except KeyError:
            raise AttributeError(key) from None

    def declare_bankruptcy(self):
        self._ctx.check()
        self._declared.append(self.id)

    def _resolve(self, kind, key):
        self._ctx.check()
        return self._ctx._resolve(kind, key)

    def _debt(self, debt, role="debts"):
        self._ctx.check()
        if not isinstance(debt, Claim) or debt._owner is not self or debt._role != role:
            raise ValueError("处置须引用本次裁决中本企业的原始债务或债权")
        return debt.id

    def settle_in_kind(self, debt, good, quantity, *, amount):
        self._actions.append(SettleInKind(self.id, self._debt(debt), self._resolve("good", good),
                                         quantity, amount))

    def sell(self, good, quantity, *, buyer, price):
        self._actions.append(Auction(self.id, self._resolve("entity", buyer),
                                     self._resolve("good", good), quantity, price))

    def write_off(self, debt, amount):
        self._actions.append(WriteOff(self.id, self._debt(debt), amount))

    def transfer(self, good, quantity, *, to):
        self._actions.append(TransferAsset(self.id, self._resolve("entity", to),
                                          self._resolve("good", good), quantity))

    def assign_claim(self, claim, *, to):
        self._actions.append(AssignClaim(self.id, self._resolve("entity", to),
                                         self._debt(claim, "claims")))


def decision(group, resolve):
    entity, label, together, fn, every = group

    @mount(entity_id=entity, labels=() if label is None else (label,),
           mode="once" if together else "each")
    def dispatch(subjects, plan):
        with context(resolve, global_info=False) as ctx:
            decisions.decide(subjects, plan, ctx, fn, resolve)
        return plan, every

    return dispatch


def strategies(groups, policies, custom, resolve, priority):
    def allocate():
        policy, every = policies["allocate"]
        with context(resolve) as ctx:
            decisions.allocate(kernel.orders, kernel.plan, ctx, policy, resolve)
        return every

    def regulate():
        with context(resolve) as ctx:
            gov = Government(ctx)
            policies["regulate"](gov, ctx)
            return RegulateDecl(gov.tax, gov._values)

    def order_due(orders):
        batch = tuple(orders)
        with context(resolve) as ctx:
            returned = tuple(policies["order_deliveries"](batch, ctx))
        allowed = {id(order) for order in batch}
        ids = []
        for order in returned:
            if id(order) not in allowed:
                raise ValueError("须返回本批到期成交单的完整排列")
            allowed.remove(id(order))
            ids.append(order.order_id)
        if allowed:
            raise ValueError("交付排序漏单")
        return ids

    def liquidate(cases):
        declared, actions = [], []
        with context(resolve) as ctx:
            firms = tuple(Case(e, cases[e], ctx, declared, actions) for e in cases)
            policies["declare_bankruptcy"](firms, ctx)
        return declared, actions

    def admit(fill):
        with context(resolve) as ctx:
            return policies["admit"](Row(fill), ctx)

    def order_debts(debts):
        with context(resolve) as ctx:
            return list(policies["order_debts"](debts, ctx))

    result = dict(priority=priority, decide=[decision(group, resolve) for group in groups],
                  admit=admit if "admit" in policies else lambda fill: True,
                  kind=lambda template: template)
    if "market" in policies:
        from .market import match_market, pricing, lending

        def market():
            with context(resolve) as ctx:
                return match_market(kernel.orders, ctx, policies["market"], custom, resolve)

        result.update(market=market, pricing=pricing, lending=lending)
    if "allocate" in policies:
        result["allocate"] = allocate
    if "regulate" in policies:
        result["regulate"] = regulate
    if "order_deliveries" in policies:
        result["order_due"] = order_due
    if "order_debts" in policies:
        result["order_debts"] = order_debts
    if "declare_bankruptcy" in policies:
        result["declare_bankruptcy"] = liquidate
    return result
