"""市场挂单只读视图，按队列顺序合并本轮拟成交。"""
from __future__ import annotations

from collections.abc import Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from heapq import heappop, heappush
from typing import NamedTuple

from driver.declarations import Fill
from ese.readonly import readonly_attributes, readonly_property
from ese_kernel import kernel


_FIELDS = {
    "goods": ("quantity", "min_price", "max_price"),
    "loans": ("principal", "min_rate", "max_rate"),
    "labor": ("headcount", "min_wage", "max_wage"),
}
_active = ContextVar("esey_order_scope", default=None)
_trial = ContextVar("esey_trial")


@contextmanager
def _scope():
    # 市场、各次自定义撮合和试算的授权互相独立。嵌套实验退栈后恢复原调用。
    key = object()
    token = _active.set(key)
    try:
        yield key
    finally:
        _active.reset(token)


def _check(key):
    if _active.get() is not key:
        raise PermissionError("只能在所属世界的本次回调中使用挂单")


@readonly_attributes(name="order")
class _Order:
    __slots__ = ("_key", "_row", "_queue")

    def __init__(self, key, row, queue=None):
        object.__setattr__(self, "_key", key)
        object.__setattr__(self, "_row", row)
        object.__setattr__(self, "_queue", queue)

    def __getattr__(self, name):
        _check(self._key)
        if name == "remaining" and self._queue is not None:
            return self._queue._remaining(self._row)
        try:
            return self._row[name]
        except KeyError:
            raise AttributeError(name) from None


class _View(Sequence):
    """未筛选时按下标访问 ESE 原序列，不预先投影所有挂单。"""
    __slots__ = ("_key", "_rows", "_resolve", "_queue")

    def __init__(self, key, rows, resolve, queue=None):
        self._key, self._rows, self._resolve, self._queue = key, rows, resolve, queue

    def __len__(self):
        _check(self._key)
        return len(self._rows)

    def __getitem__(self, index):
        _check(self._key)
        if isinstance(index, slice):
            return tuple(_Order(self._key, row, self._queue) for row in self._rows[index])
        return _Order(self._key, self._rows[index], self._queue)

    def _select(self, field, value=None):
        _check(self._key)
        if value is None:
            rows = tuple(row for row in self._rows if row[field])
        else:
            rows = tuple(row for row in self._rows if row[field] == value)
        return _View(self._key, rows, self._resolve, self._queue)

    def __call__(self, good):
        _check(self._key)
        return self._select("good_id", self._resolve("good", good))

    @readonly_property
    def buys(self):
        return self._select("buyer_id")

    @readonly_property
    def sells(self):
        return self._select("seller_id")


@readonly_attributes(name="orders")
@dataclass(frozen=True, slots=True)
class _Orders:
    goods: _View
    loans: _View
    labor: _View


@readonly_attributes(name="orders")
@dataclass(frozen=True, slots=True)
class _Declarations(_Orders):
    _source: object

    def clear(self):
        _check(self.goods._key)
        self._source.clear()


@contextmanager
def allocation_orders(orders, resolve):
    """自定义分配只读申报和显式清空，不能试算或撮合。"""
    with _scope() as key:
        yield _Declarations(*(_View(key, getattr(orders, k), resolve) for k in _FIELDS), orders)


def _quote(buyer, seller, *orders):
    from .decisions import trial_subjects

    rule, resolve = _trial.get()
    with _scope() as key, trial_subjects(buyer, seller, resolve) as subjects:
        return rule(*subjects, *(_Order(key, raw) for raw in orders))


def pricing(buyer, seller):
    return _quote(buyer, seller)


def lending(buyer, seller, buy, sell):
    return _quote(buyer, seller, buy, sell)


@readonly_attributes(name="good")
class _Good(NamedTuple):
    id: int
    name: str | None


@dataclass(slots=True)
class _Candidate:
    raw: object
    left: int
    lo: Fraction
    hi: Fraction


class _PriceIndex:
    """把内层报价区间分解到压缩端点的线段树上，权值为排序后的名次。

    每个节点记录覆盖整段的名次小根堆和子树最小名次。查询还须考虑
    查询区间的祖先。试算拒绝只在当前外层单内跳过，下张单前恢复。
    """

    def __init__(self, outer, inner):
        self._inner = inner
        ends = {p for side in (outer, inner) for x in side if x.left for p in (x.lo, x.hi)}
        size = 1 << (len(ends) - 1).bit_length()
        self._rank = {p: i for i, p in enumerate(sorted(ends), size)}
        self._heaps = [[] for _ in range(2 * size)]
        self._least = [len(inner)] * (2 * size)
        self._rejected = set()
        self._popped = []
        for i, row in enumerate(inner):
            if row.left:
                for node in self._cover(row):
                    self._heaps[node].append(i)  # 名次递增，已满足堆序。
        for node in range(2 * size - 1, 0, -1):
            self._refresh(node)

    def _cover(self, row):
        a, b = self._rank[row.lo], self._rank[row.hi] + 1
        while a < b:
            if a & 1:
                yield a
                a += 1
            if b & 1:
                b -= 1
                yield b
            a //= 2
            b //= 2

    def _refresh(self, node):
        heap = self._heaps[node]
        best = heap[0] if heap else len(self._inner)
        if 2 * node < len(self._least):
            best = min(best, self._least[2 * node], self._least[2 * node + 1])
        self._least[node] = best

    def _update(self, node):
        while node:
            old = self._least[node]
            self._refresh(node)
            if old == self._least[node]:
                break
            node //= 2

    def first(self, row):
        best = len(self._inner)
        for node in self._cover(row):
            best = min(best, self._least[node])
            node //= 2
            while node:
                heap = self._heaps[node]
                if heap:
                    best = min(best, heap[0])
                node //= 2
        return best

    def skip(self, index):
        row = self._inner[index]
        if row.left:
            self._rejected.add(index)
        for node in self._cover(row):
            heap = self._heaps[node]
            while heap and (not self._inner[heap[0]].left or heap[0] in self._rejected):
                pos = heappop(heap)
                if pos in self._rejected:
                    self._popped.append((node, pos))
            self._update(node)

    def restore(self):
        for node, pos in self._popped:
            heappush(self._heaps[node], pos)
            self._update(node)
        self._rejected.clear()
        self._popped.clear()


def _pairs(outer, inner, good, indexed):
    """每次 yield 后调用方已决定本对是否扣量。切换只能发生在外层单之间。"""
    n, m = len(outer), len(inner)
    can_index = good >= 2 and good not in indexed and min(n, m) >= 512
    threshold = 32 * (n + m)
    live = sum(row.left > 0 for row in inner)
    skipped = start = 0
    tree = None
    for i, row in enumerate(outer):
        if not live:
            break
        if not row.left:
            continue
        if tree is None:
            while start < m and not inner[start].left:
                start += 1
            for j in range(start, m):
                other = inner[j]
                if not other.left:
                    continue
                if row.lo > other.hi or row.hi < other.lo:
                    skipped += 1
                    continue
                yield row, other
                if not other.left:
                    live -= 1
                if not row.left:
                    break
            if can_index and skipped >= threshold and (n - i - 1) * live > threshold:
                tree = _PriceIndex(outer[i + 1:], inner)
                indexed.add(good)
        else:
            while row.left:
                j = tree.first(row)
                if j == m:
                    break
                yield row, inner[j]
                if not inner[j].left:
                    live -= 1
                if not inner[j].left or row.left:
                    tree.skip(j)
            tree.restore()


class _Queue(_View):
    """单次内置撮合只用候选自身的余量。跨次共享记录存储整数，按需登记。"""
    def __init__(self, key, rows, resolve, kind, ctx, custom, units):
        super().__init__(key, rows, resolve)
        self._kind, self._ctx, self._custom, self._units = kind, ctx, custom, units
        self._qty, self._lo, self._hi = _FIELDS[kind]
        self._fills = []
        self._spent = None
        self._indexed = set()
        self._failed = False

    def _begin(self):
        _check(self._key)
        if self._failed:
            raise ValueError("本轮拟成交已被拒绝")
        # 首次内置撮合已返回且确有拟成交时，至多按返回序列补一次共享表。
        if self._spent is None and self._fills:
            self._spent = {}
            for f in self._fills:
                qty = self._units.encode("Fill.qty", f["qty"], good_id=f["good_id"])
                self._debit(f, qty)

    def _debit(self, fill, qty):
        for oid in (fill["bid_order"], fill["ask_order"]):
            self._spent[oid] = self._spent.get(oid, 0) + qty

    def _left(self, row):
        qty = self._units.encode("Fill.qty", row[self._qty], good_id=row["good_id"])
        return qty if self._spent is None else qty - self._spent.get(row["order_id"], 0)

    def _remaining(self, row):
        if self._spent is None or row["order_id"] not in self._spent:
            return row[self._qty]
        return self._units.read("Fill.qty", self._left(row), good_id=row["good_id"])

    def _append(self, buy, sell, qty, price):
        good = buy["good_id"]
        fill = Fill(sell["seller_id"], buy["buyer_id"], good,
                    self._units.read("Fill.qty", qty, good_id=good), price,
                    buy["duration"] if good == 0 else None,
                    ask_order=sell["order_id"], bid_order=buy["order_id"])
        self._fills.append(fill)
        if self._spent is not None:
            self._debit(fill, qty)

    def _price(self, good, value):
        stored = self._units.encode("Fill.price", value, good_id=good)
        return self._units.read("Fill.price", stored, good_id=good)

    def _submit(self, key, trade):
        if not isinstance(trade, (tuple, list)) or len(trade) != (4 if self._kind == "goods" else 3):
            raise ValueError("拟成交须提供两张原单和本市场的成交条款")
        buy, sell, *terms = trade
        if any(type(o) is not _Order or o._key is not key or o._queue is not self
               for o in (buy, sell)):
            raise ValueError("拟成交只能引用本次撮合的原单")
        buy, sell = buy._row, sell._row
        good = buy["good_id"]
        if not buy["buyer_id"] or not sell["seller_id"] or good != sell["good_id"]:
            raise ValueError("挂单方向或标的不符")
        if good == 0:
            if buy["duration"] > sell["duration"]:
                raise ValueError("借款期限超过出借期限")
            quantity, price = buy["principal"], terms[0]
        elif good == 1:
            quantity, price = terms[0], buy["min_wage"]
        else:
            quantity, price = terms
        qty = self._units.encode("Fill.qty", quantity, good_id=good)
        if not 0 < qty <= min(self._left(buy), self._left(sell)):
            raise ValueError("拟成交量须为正且不能超过双方匹配剩余量")
        price = self._price(good, price)
        if not (buy[self._lo] <= price <= buy[self._hi] and sell[self._lo] <= price <= sell[self._hi]):
            raise ValueError("拟成交价格或利率不在双方报价交集内")
        if self._spent is None:
            self._spent = {}  # 同一批中一张原单可重复使用，校验结果可直接供后续调用复用。
        self._append(buy, sell, qty, price)

    def __getattr__(self, name):
        if name not in self._custom:
            raise AttributeError(name)
        fn = self._custom[name]

        def invoke(*args, **kwargs):
            self._begin()
            try:
                with _scope() as key:
                    group = _View(key, self._rows, self._resolve, self)
                    trades = fn(group, self._ctx, *args, **kwargs)
                    if not isinstance(trades, Sequence) or isinstance(trades, (str, bytes)):
                        raise ValueError("自定义撮合必须返回拟成交序列")
                    for trade in trades:
                        self._submit(key, trade)
            except Exception:
                self._failed = True
                raise
        return invoke

    def _side(self, rows, weight):
        if weight is not None:
            rows.sort(key=lambda r: weight(_Order(self._key, r)), reverse=True)
        return [_Candidate(r, self._left(r), r[self._lo], r[self._hi]) for r in rows]

    def _try(self, buy, sell, good, rule):
        if good == 0 and (sell.left < buy.left or buy.raw["duration"] > sell.raw["duration"]):
            return
        if good == 1:
            price = buy.lo
        elif rule is None:
            # 缺省中点不请求主体资料。用 ESE 的实际值接口按相应精度只舍入一次。
            mid = Fraction(max(buy.lo, sell.lo) + min(buy.hi, sell.hi), 2)
            price = self._price(good, mid)
        else:
            trial = kernel.lending if good == 0 else kernel.pricing
            price = trial(buy.raw, sell.raw)
            if price is None:
                return
        qty = min(buy.left, sell.left)
        self._append(buy.raw, sell.raw, qty, price)
        buy.left -= qty
        sell.left -= qty

    def match(self, *, first="buy", buys=None, sells=None, goods=None, pricing=None, lending=None):
        self._begin()
        if first not in ("buy", "sell"):
            raise ValueError("first 必须为 buy 或 sell")
        if ((goods is not None or pricing is not None) and self._kind != "goods"
                or lending is not None and self._kind != "loans"):
            raise ValueError("撮合参数与市场类别不符")
        rule = pricing if self._kind == "goods" else lending
        token = _trial.set((rule, self._resolve))
        try:
            groups = {}
            for row in self._rows:
                good = row["good_id"]
                if good not in groups:
                    groups[good] = ([], [])
                sides = groups[good]
                sides[0 if row["buyer_id"] else 1].append(row)
            sequence = groups.keys()
            if goods is not None:
                sequence = sorted(sequence, key=lambda g: goods(_Good(g, self._resolve("good_name", g))),
                                  reverse=True)
            for good in sequence:
                bids, asks = groups[good]
                if not bids or not asks:
                    continue
                left, right = self._side(bids, buys), self._side(asks, sells)
                if first == "sell":
                    left, right = right, left
                for a, b in _pairs(left, right, good, self._indexed):
                    buy, sell = (a, b) if first == "buy" else (b, a)
                    self._try(buy, sell, good, rule)
        except Exception:
            self._failed = True
            raise
        finally:
            _trial.reset(token)


def match_market(orders, ctx, policy, custom, resolve):
    """在 ESE 本轮市场回调中执行策略，保留原始来源和每组的拟成交顺序。"""
    with _scope() as key:
        queues = tuple(_Queue(key, getattr(orders, k), resolve, k, ctx,
                              custom.get(k, {}), kernel.units) for k in _FIELDS)
        try:
            policy(_Orders(*queues), ctx)
            if any(q._failed for q in queues):
                raise ValueError("本轮拟成交已被拒绝")
            return tuple(q._fills for q in queues)
        finally:
            for q in queues:
                q._spent = q._rows = q._ctx = q._fills = None
