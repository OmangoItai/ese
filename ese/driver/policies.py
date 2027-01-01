"""只读策略输入、主体策略选择与回调适配。"""
from collections import namedtuple
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from inspect import signature
from types import MappingProxyType

import ese_kernel as k
from ese.readonly import readonly_attributes, readonly_property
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


@readonly_attributes(name="self")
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


_DueOrder = namedtuple("DueOrder", "order_id seller_id buyer_id good_id qty price_min price_max "
                       "created_at duration deleted_at status")
_DueDebt = namedtuple("DueDebt", "id debtor_id creditor_id due_tick is_wage outstanding cash")


@readonly_attributes(name="银行回调记录")
class _BankRow:
    __slots__ = ("_batch", "_index")

    def __init__(self, batch, index):
        object.__setattr__(self, "_batch", batch)
        object.__setattr__(self, "_index", index)

    def __getattr__(self, name):
        row = self._batch._active()[self._index]
        if name not in row._fields:
            raise AttributeError(name)
        return getattr(row, name)


class _BankBatch(Sequence):
    """Only scalar values may outlive the bank callback."""
    __slots__ = ("_rows", "_units", "_record")

    def __init__(self, rows, row_type, units, record):
        self._rows = tuple(row_type(**row) if isinstance(row, dict) else row_type(*row) for row in rows)
        self._units = units
        self._record = record

    def _active(self):
        if self._rows is None:
            raise RuntimeError("银行回调已结束")
        return self._rows

    def __len__(self):
        return len(self._active())

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(self[i] for i in range(*index.indices(len(self))))
        row = _BankRow(self, range(len(self))[index])
        if self._units is None:
            return row
        good = row.good_id if self._record == "Order" else None
        return self._units._view(self._record, row, good=good)

    def invoke(self, fn):
        try:
            return fn(self)
        finally:
            self._rows = None


class Policies:
    def __init__(self, strategies, *, allocate_mode=False, units=None):
        self._units = units
        self.functions = dict(strategies)
        unknown = self.functions.keys() - {
            "priority", "roster",
            "decide", "regulate", "order_debts", "declare_bankruptcy", "admit", "order_due",
            "allocate", "market", "pricing", "lending", "kind"}
        if unknown:
            raise ValueError(f"未知策略入口 {unknown}")

        if "order_debts" in self.functions:
            try:
                params = signature(self.functions["order_debts"])
                params.bind(())
                if sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                       for p in params.parameters.values()) > 1:
                    raise TypeError("旧双参数入口已移除")
            except (TypeError, ValueError) as exc:
                raise ValueError("order_debts(debts) 需要一个只读债务序列") from exc

        self.decisions = DecisionTable(self.functions.get("decide"),
                                       self.functions.get("priority", {}),
                                       self.functions.get("roster"))
        self.allocate_mode = allocate_mode
        if (allocate_mode or "allocate" in self.functions) and not callable(self.functions.get("allocate")):
            raise ValueError("allocate 必须是可调用函数")

        self.allocate = self.functions.get("allocate")
        if not self.allocate_mode and not callable(self.market):
            raise ValueError("market 模式必须挂载可调用的 market")

        self._regulate_ctx = "regulate" in self.functions and _requires_argument(self.functions["regulate"])

    def same_decision(self, previous, slot, previous_slot):
        if slot is None:
            return self.functions["allocate"] is previous.functions["allocate"]
        mode, fn = self.decisions.entries[slot]
        old_mode, old = previous.decisions.entries[previous_slot]
        return mode == old_mode and fn is old

    def decision_scopes(self, count, labels):
        return self.decisions.scopes(count, labels)

    @readonly_property
    def market(self):
        fn = self.functions.get("market")
        return self._matches if self._units is not None and callable(fn) else fn

    def _matches(self):
        groups = self.functions["market"]()
        if not isinstance(groups, (tuple, list)) or len(groups) != 3:
            raise ValueError("market 必须返回商品、借贷、雇佣三组拟成交")
        return tuple([self._units._store("Fill", row, f"market[{i}][{j}]")
                      for j, row in enumerate(rows)] for i, rows in enumerate(groups))

    def _plan_type(self, handle):
        return Plan(handle, self._units)

    def _project(self, name, value):
        return value if self._units is None else self._units._view(name, value)

    def _market(self, prices, data):
        return self._project("mi", market_view(prices, data))

    def _global(self, data):
        return self._project("gi", Global(data))

    def _view(self, data):
        return self._project("Subject", _Subject(*data))

    def decide(self, slot, subjects, handle):
        mode, fn = self.decisions.entries[slot]
        if mode == "once":
            argument = MappingProxyType({row[0]: self._view(row) for row in subjects})
        else:
            row, = subjects
            view = self._view(row)
            argument = DecisionCtx(view) if mode == "context" else view
        # 主体只用本次决策的域内句柄。全局 kernel.plan 仍由通道按需创建。
        plan = Plan(handle, self._units)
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
        result = _BankBatch(debts, _DueDebt, self._units, "Debt").invoke(fn)
        if self._units is not None and isinstance(result, (tuple, list)):
            result = [(pair[0], self._units.encode("Debt.payment", pair[1]))
                      if isinstance(pair, (tuple, list)) and len(pair) == 2 else pair
                      for pair in result]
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
        result = fn(self._project("Cases", readonly(cases)))
        if isinstance(result, (tuple, list)):
            # 兼容只返回新增破产 ID 的旧策略，含恰好两个 ID 的元组。
            if all(type(e) is int for e in result):
                return result, []
            if len(result) == 2 and all(isinstance(part, (tuple, list)) for part in result):
                ids, actions = result
                if all(type(e) is int for e in ids) and all(isinstance(a, dict) for a in actions):
                    if self._units is not None:
                        actions = [self._units._store(a.get("kind", ""), a, f"liquidation[{i}]")
                                   for i, a in enumerate(actions)]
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
        return self.functions["admit"](self._project("Fill", readonly(fill)))

    def order_due(self, orders):
        fn = self.functions.get("order_due")
        if fn is None:
            return [order["order_id"] for order in orders]
        result = _BankBatch(orders, _DueOrder, self._units, "Order").invoke(fn)
        if not isinstance(result, (tuple, list)) or any(type(i) is not int for i in result):
            raise ValueError("order_due 必须返回 ID 排列")
        return result
