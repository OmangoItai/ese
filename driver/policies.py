"""只读策略输入、主体策略选择与回调适配。"""
from types import MappingProxyType

import ese_kernel as k

if __package__:
    from .declarations import DecideDecl, DecisionCtx, RegulateDecl
else:
    from declarations import DecideDecl, DecisionCtx, RegulateDecl


def readonly(obj):
    if isinstance(obj, dict):
        return MappingProxyType({key: readonly(v) for key, v in obj.items()})
    if isinstance(obj, (tuple, list)):
        return tuple(map(readonly, obj))
    return obj


class Policies:
    def __init__(self, strategies, labels):
        self.functions = dict(strategies)
        self.labels = {int(e): tuple(ids) for e, ids in labels.items()}
        self.width = {}
        for ids in self.labels.values():
            for tag in set(ids):
                self.width[tag] = self.width.get(tag, 0) + 1
        unknown = self.functions.keys() - {
            "decide", "regulate", "order_debts", "declare_bankruptcy", "admit", "order_due",
            "allocate", "rank_orders", "pricing", "lending", "kind"}
        if unknown:
            raise ValueError(f"未知策略入口 {unknown}")

        self.custom = "allocate" in self.functions
        if self.custom and not callable(self.functions["allocate"]):
            raise ValueError("allocate 必须是可调用函数")

    def allocate(self, mi):
        return self.functions["allocate"](readonly(mi))

    def _subject(self, e):
        fn = self.functions.get("decide")
        if isinstance(fn, dict):
            candidates = fn.get("labels", {})
            tags = [t for t in self.labels.get(e, ()) if t in candidates]
            default = candidates[min(tags, key=lambda t: (self.width[t], t))] if tags else fn.get("default")
            fn = fn.get("entities", {}).get(e, default)
        return fn

    def _view(self, data):
        e, rows, orders, business = data
        ledger = {g: dict(zip(k.STATE_NAMES, values)) for g, values in rows.items()}
        return readonly(dict(entity_id=e, ledger=ledger, orders=orders, **business,
                             labels=self.labels.get(e, ())))

    def decide(self, tick, mi, gov, tax, data):
        fn = self._subject(data[0])
        if fn is None:
            return DecideDecl()
        return fn(DecisionCtx(tick, self._view(data), readonly(mi), readonly(dict(gov, tax_ratio=tax))))

    def regulate(self, tick, mi, gov, tax):
        fn = self.functions.get("regulate")
        if fn is None:
            return RegulateDecl(tax, gov)
        return fn(DecisionCtx(tick, None, readonly(mi), readonly(dict(gov, tax_ratio=tax))))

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
