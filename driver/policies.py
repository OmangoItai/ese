"""只读策略输入、主体策略选择与回调适配。"""
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from inspect import signature
from types import MappingProxyType

import ese_kernel as k
from ese_kernel import kernel

if __package__:
    from .information import Global, market_view
    from .declarations import DecisionCtx, RegulateDecl
    from .plan import Plan
    from .scopes import DecisionTable
else:
    from information import Global, market_view
    from declarations import DecisionCtx, RegulateDecl
    from plan import Plan
    from scopes import DecisionTable


def readonly(obj):
    if isinstance(obj, dict):
        return MappingProxyType({key: readonly(v) for key, v in obj.items()})
    if isinstance(obj, (tuple, list)):
        return tuple(map(readonly, obj))
    return obj


def _requires_argument(fn):
    """在挂载时区分参数数量，不捕获策略内部的 TypeError。"""
    try:
        params = signature(fn)
    except (ValueError, TypeError):
        return True
    try:
        params.bind()
    except TypeError:
        return True
    return False


def _submit(entry, plan, result):
    if type(result) is not tuple or len(result) != 2 or result[0] is not plan:
        raise ValueError(f"{entry} 必须返回 (本次 plan, next_tick)")
    if type(result[1]) is not int:
        raise ValueError("next_tick 必须是正整数")
    return result[1]


def pricing_default(self_b, self_s):
    return Fraction(1, 2)


def lending_default(self_b, self_s, buy_order, sell_order):
    return Fraction(1, 2)


def _price(lo, hi, ratio):
    if ratio is None:
        return None
    if isinstance(ratio, (tuple, list)) and len(ratio) == 2 and all(type(x) is int for x in ratio) and ratio[1] > 0:
        ratio = Fraction(*ratio)
    elif type(ratio) in (int, Fraction) or (type(ratio) is Decimal and ratio.is_finite()):
        ratio = Fraction(ratio)
    else:
        raise ValueError("试算比例必须是精确数值或整数分子、正分母")
    if not 0 <= ratio <= 1:
        raise ValueError("试算比例超出 [0, 1]")
    # 输入已按价格或利率精度缩放。完整表达式仅在写回时取一次最近偶数。
    return round(lo + (hi - lo) * ratio)


@dataclass(frozen=True, slots=True, eq=False)
class _Subject(Mapping):
    _id: int
    _data: object

    def __iter__(self):
        yield "entity_id"
        yield from self._data.keys()

    def __len__(self):
        return 1 + len(self._data.keys())

    def __getitem__(self, name):
        if not isinstance(name, str):
            raise KeyError(name)
        return self._id if name == "entity_id" else readonly(self._data[name])


class Policies:
    _plan_type = Plan
    _market = staticmethod(market_view)
    _global = Global

    def __init__(self, strategies, *, central=False):
        self.functions = dict(strategies)
        unknown = self.functions.keys() - {
            "priority", "roster",
            "decide", "regulate", "order_debts", "declare_bankruptcy", "admit", "order_due",
            "allocate", "market", "pricing", "lending", "kind"}
        if unknown:
            raise ValueError(f"未知策略入口 {unknown}")

        self.decisions = DecisionTable(self.functions.get("decide"),
                                       self.functions.get("priority", {}),
                                       self.functions.get("roster"))
        self.custom = central
        if (central or "allocate" in self.functions) and not callable(self.functions.get("allocate")):
            raise ValueError("allocate 必须是可调用函数")

        self.allocate = self.functions.get("allocate")
        self.market = self.functions.get("market")
        if not self.custom and not callable(self.market):
            raise ValueError("默认市场必须挂载可调用的 market")

        self._regulate_ctx = "regulate" in self.functions and _requires_argument(self.functions["regulate"])

    def same_decision(self, previous, slot, previous_slot):
        if slot is None:
            return self.functions["allocate"] is previous.functions["allocate"]
        mode, fn = self.decisions.entries[slot]
        old_mode, old = previous.decisions.entries[previous_slot]
        return mode == old_mode and fn is old

    def decision_scopes(self, count, labels):
        return self.decisions.scopes(count, labels)

    @staticmethod
    def _view(data):
        return _Subject(*data)

    def decide(self, slot, subjects, handle):
        mode, fn = self.decisions.entries[slot]
        if mode == "once":
            argument = MappingProxyType({row[0]: self._view(row) for row in subjects})
        else:
            row, = subjects
            view = self._view(row)
            argument = DecisionCtx(view) if mode == "context" else view
        plan = Plan(handle)
        return _submit("decide", plan, fn(argument, plan))

    def regulate(self):
        fn = self.functions.get("regulate")
        if fn is None:
            gov = dict(kernel.gov)
            return RegulateDecl(gov.pop("tax_ratio"), gov)
        return fn(DecisionCtx(None)) if self._regulate_ctx else fn()

    def order_debts(self, debts):
        fn = self.functions.get("order_debts")
        if fn is None:
            return None
        view = {i: dict(outstanding=balance, cash=cash) for i, (balance, cash) in debts.items()}
        result = fn(tuple(debts), readonly(view))
        if not isinstance(result, (tuple, list)) or any(
            not isinstance(pair, (tuple, list)) or len(pair) != 2
            or any(type(value) is not int for value in pair) for pair in result
        ):
            raise ValueError("order_debts 必须返回 (债务 ID, 实付额) 序列")
        return [tuple(pair) for pair in result]

    def declare_bankruptcy(self, cases):
        fn = self.functions.get("declare_bankruptcy")
        if fn is None:
            return [], []
        result = fn(readonly(cases))
        if isinstance(result, (tuple, list)):
            # 兼容只返回新增破产 ID 的旧策略，含恰好两个 ID 的元组。
            if all(type(e) is int for e in result):
                return result, []
            if len(result) == 2 and all(isinstance(part, (tuple, list)) for part in result):
                ids, actions = result
                if all(type(e) is int for e in ids) and all(isinstance(a, dict) for a in actions):
                    return ids, actions
        raise ValueError("declare_bankruptcy 必须返回 (新增破产企业 ID 序列, 清算处置序列)")

    def _quote(self, name, buyer, seller, buy_order, sell_order, lo, hi):
        pair = self._view(buyer), self._view(seller)
        if name == "pricing":
            ratio = self.functions.get(name, pricing_default)(*pair)
        else:
            ratio = self.functions.get(name, lending_default)(*pair, buy_order, sell_order)
        return _price(lo, hi, ratio)

    def admit(self, fill):
        return self.functions["admit"](readonly(fill))

    def order_due(self, ids):
        fn = self.functions.get("order_due")
        if fn is None:
            return sorted(ids)
        result = fn(tuple(ids))
        if not isinstance(result, (tuple, list)) or any(type(i) is not int for i in result):
            raise ValueError("order_due 必须返回 ID 排列")
        return result
