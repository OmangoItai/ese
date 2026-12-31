"""Y07 热替换撮合专项。在进程树限额下单独运行，不启动 ESE 世界。

内存仅跟踪每次进入撮合、复用或补建跨次余量表时的 Python 分配。
计时只含候选查找、建树、试算选择和扣量，不含排序、单位换算或 ESE 执行。
"""
from fractions import Fraction
import json
from statistics import median
from time import perf_counter_ns
import tracemalloc
from types import MappingProxyType
from unittest.mock import patch

from ese.units import Units
from esey import market


class MeasuredQueue(market._Queue):
    """首次自定义返回的累计校验表计为既有记录，复用无需再次分配。"""

    def _begin(self):
        previous = self._spent
        tracemalloc.start()
        try:
            market._Queue._begin(self)
            live, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.samples.append(dict(
            registered=len(self._spent or ()),
            new_table=self._spent is not previous,
            begin_live_bytes=live,
            begin_peak_bytes=peak,
        ))


def order(oid, qty, *, buyer=0, price=10):
    return MappingProxyType(dict(order_id=oid, good_id=2, buyer_id=buyer,
                                 seller_id=0 if buyer else 3, quantity=Fraction(qty),
                                 min_price=Fraction(price), max_price=Fraction(price)))


def memory():
    def split(goods, ctx):
        a, b = goods.buys
        seller, = goods.sells
        return [(a, seller, 60, 10), (b, seller, 40, 10)]

    def inspect(goods, ctx):
        if len(goods) == 3:
            assert [o.remaining for o in goods] == [0, 0, 1]
        else:
            assert [o.remaining for o in goods] == [40, 0] + [1] * 998
        return []

    custom = dict(split=split, inspect=inspect)
    units = Units(2, 6)
    for case in ("builtin", "custom", "sparse"):
        rows = [order(0, 100), order(1, 60, buyer=4)]
        if case == "sparse":
            rows.extend(order(i, 1, price=11) for i in range(2, 1000))
        else:
            rows.append(order(2, 41, buyer=5))
        with market._scope() as key:
            queue = MeasuredQueue(key, rows, None, "goods", None, custom, units)
            queue.samples = []
            if case == "custom":
                queue.split()
                assert len(queue._spent) == 3
            else:
                queue.match()
                assert queue._spent is None
            assert [f["qty"] for f in queue._fills] == ([60] if case == "sparse" else [60, 40])
            queue.inspect()
            shared = queue._spent
            assert len(shared) == (2 if case == "sparse" else 3)
            queue.inspect()
            assert queue._spent is shared
            assert [s["new_table"] for s in queue.samples] == [False, case != "custom", False]
            print(json.dumps(dict(case=case, orders=len(rows), calls=queue.samples)))


def lookup(n, case, direct):
    one, two = Fraction(1), Fraction(2)
    bids = [market._Candidate(i, 1, one, two if case == "partial" and i >= 64 else one)
            for i in range(n)]
    price = one if case == "dense" else two
    asks = [market._Candidate(i, 1, price, price) for i in range(n)]
    events, starts = [], []
    indexed = {2} if direct else set()
    tree = market._PriceIndex

    def build(outer, inner):
        starts.append(n - len(outer))
        return tree(outer, inner)

    with patch.object(market, "_PriceIndex", build):
        start = perf_counter_ns()
        for bid, ask in market._pairs(bids, asks, 2, indexed):
            qty = 0 if case == "partial" and (bid.raw + ask.raw) % 7 == 0 else 1
            events.append((bid.raw, ask.raw, qty))
            bid.left -= qty
            ask.left -= qty
        elapsed = perf_counter_ns() - start
    expected = [] if direct or n == 511 or case == "dense" else [64]
    assert starts == expected
    return elapsed, starts, events, [row.left for row in bids + asks]


def timing():
    for n, case in [(511, "disjoint"), (512, "disjoint"), (512, "dense"), (512, "partial")]:
        direct_ns, auto_ns = [], []
        for _ in range(3):
            elapsed, _, baseline, left = lookup(n, case, True)
            direct_ns.append(elapsed)
            elapsed, starts, events, actual = lookup(n, case, False)
            auto_ns.append(elapsed)
            assert (events, actual) == (baseline, left)
        assert sum(qty for _, _, qty in events) == {
            "dense": n, "disjoint": 0, "partial": n - 64,
        }[case]
        print(json.dumps(dict(case=case, each_side=n, indexed_after=starts,
                              trials=len(events), direct_ns=median(direct_ns),
                              auto_ns=median(auto_ns))))


if __name__ == "__main__":
    memory()
    timing()
