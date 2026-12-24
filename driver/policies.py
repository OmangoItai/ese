"""只读策略输入、主体策略选择与回调适配。"""
from inspect import signature
from types import MappingProxyType

import ese_kernel as k
from ese_kernel import kernel

if __package__:
    from .declarations import DecisionCtx, RegulateDecl
    from .plan import Plan
    from .scopes import DecisionTable
else:
    from declarations import DecisionCtx, RegulateDecl
    from plan import Plan
    from scopes import DecisionTable


def readonly(obj):
    if isinstance(obj, dict):
        return MappingProxyType({key: readonly(v) for key, v in obj.items()})
    if isinstance(obj, (tuple, list)):
        return tuple(map(readonly, obj))
    return obj


def _requires_argument(fn, *existing):
    """在挂载时区分参数数量，不捕获策略内部的 TypeError。"""
    try:
        params = signature(fn)
    except (ValueError, TypeError):
        return not existing
    try:
        params.bind(*existing)
    except TypeError:
        return True
    return False


def _submit(entry, plan, result):
    if type(result) is not tuple or len(result) != 2 or result[0] is not plan:
        raise ValueError(f"{entry} 必须返回 (本次 plan, next_tick)")
    if type(result[1]) is not int:
        raise ValueError("next_tick 必须是正整数")
    return result[1]


class Policies:
    def __init__(self, strategies):
        self.functions = dict(strategies)
        unknown = self.functions.keys() - {
            "priority", "roster",
            "decide", "regulate", "order_debts", "declare_bankruptcy", "admit", "order_due",
            "allocate", "rank_orders", "pricing", "lending", "kind"}
        if unknown:
            raise ValueError(f"未知策略入口 {unknown}")

        self.decisions = DecisionTable(self.functions.get("decide"),
                                       self.functions.get("priority", {}),
                                       self.functions.get("roster"))
        self._with_plan = {slot for slot, (_, fn) in enumerate(self.decisions.entries)
                           if _requires_argument(fn, None)}
        self.custom = "allocate" in self.functions
        if self.custom and not callable(self.functions["allocate"]):
            raise ValueError("allocate 必须是可调用函数")

        self._regulate_ctx = "regulate" in self.functions and _requires_argument(self.functions["regulate"])

    def allocate(self, handle):
        plan = Plan(handle)
        return _submit("allocate", plan, self.functions["allocate"](plan))

    def decision_scopes(self, count, labels):
        return self.decisions.scopes(count, labels)

    @staticmethod
    def _view(data):
        e, rows, orders, business = data
        ledger = {g: dict(zip(k.STATE_NAMES, values)) for g, values in rows.items()}
        return readonly(dict(entity_id=e, ledger=ledger, orders=orders, **business))

    def decide(self, slot, subjects, handle):
        mode, fn = self.decisions.entries[slot]
        if mode == "once":
            argument = MappingProxyType({row[0]: self._view(row) for row in subjects})
        else:
            row, = subjects
            view = self._view(row)
            argument = DecisionCtx(view) if mode == "context" else view
        if slot in self._with_plan:
            plan = Plan(handle)
            return _submit("decide", plan, fn(argument, plan))
        result = fn(argument)
        return result if mode == "once" else {subjects[0][0]: result}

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

    def declare_bankruptcy(self, states):
        fn = self.functions.get("declare_bankruptcy")
        if fn is None:
            return []
        result = fn(readonly(states))
        if not isinstance(result, (list, tuple)) or any(type(e) is not int for e in result):
            raise ValueError("declare_bankruptcy 必须返回企业 ID 序列")
        return result

    def admit(self, fill):
        return self.functions["admit"](readonly(fill))

    def lending(self, buyer, seller):
        if "lending" not in self.functions:
            return (1, 2)
        return self._ratio(self.functions["lending"](readonly(buyer), readonly(seller)))

    def pricing(self, buyer, seller):
        if "pricing" not in self.functions:
            return (1, 2)
        return self._ratio(self.functions["pricing"](self._view(buyer), self._view(seller)))

    @staticmethod
    def _ratio(value):
        if not isinstance(value, (tuple, list)) or len(value) != 2 or any(type(x) is not int for x in value):
            raise ValueError("定价比例必须是整数分子、分母")
        return tuple(value)

    def rank_orders(self, goods):
        """rank_orders(ids, goods) 可按订单 ID 查询 good_id。"""
        fn = self.functions.get("rank_orders")
        if fn is None:
            return None
        result = fn(tuple(goods), MappingProxyType(goods))
        if not isinstance(result, (list, tuple)) or len(result) != 3 or any(
            not isinstance(group, (list, tuple))
            or any(type(i) is not int or not 0 <= i < 2**64 for i in group)
            for group in result
        ):
            raise ValueError("rank_orders 必须返回现金、劳动力、一般商品三个 ID 数组")
        return tuple(result)

    def order_due(self, ids):
        fn = self.functions.get("order_due")
        if fn is None:
            return sorted(ids)
        result = fn(tuple(ids))
        if not isinstance(result, (tuple, list)) or any(type(i) is not int for i in result):
            raise ValueError("order_due 必须返回 ID 排列")
        return result
