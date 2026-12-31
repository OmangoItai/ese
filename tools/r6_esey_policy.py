"""R6.1 第 5 场。只用 esey 的逐主体决策、市场和银行策略接口。"""
from collections.abc import Sequence
from threading import Lock


FIRST = 3  # 汇点、银行和政府不参与决策。
PRODUCT = 3
MAX_TICK = 2**32 - 1
# 计数键前缀、数量和报价字段、每主体五张挂单中卖单和买单的偏移。
FIELDS = {
    PRODUCT: ("goods", "quantity", "min_price", "max_price", 0, 1),
    0: ("loan", "principal", "min_rate", "max_rate", 2, 3),
    1: ("labor", "headcount", "min_wage", "max_wage", 4, 4),
}
ADMITTED = {PRODUCT: "goods_admitted", 0: "loans_admitted", 1: "labor_admitted"}


class _Pairs(Sequence):
    """esey 在本次回调中逐笔消费原单，不额外保留买卖两侧和拟成交列表。"""

    def __init__(self, policy, rows, good):
        self.policy = policy
        self.rows = rows
        self.good = good

    def __len__(self):
        return self.policy.h if self.good == 1 else self.policy.n

    def __getitem__(self, i):
        if isinstance(i, slice):
            return tuple(self[k] for k in range(*i.indices(len(self))))
        if i < 0:
            i += len(self)
        if not 0 <= i < len(self):
            raise IndexError(i)
        # P3.1 按主体 ID 合并。商品和借贷每主体先卖后买，用工每主体仅一张。
        j = self.policy._buyer(self.good, i)
        if self.good == 1:
            return self.rows[j], self.rows[i], 4
        buy, sell = self.rows[2 * j + 1], self.rows[2 * i]
        return (buy, sell, 1, 0) if self.good == PRODUCT else (buy, sell, 0)


class Strategy:
    def __init__(self, n):
        if type(n) is not int or n < 14 or n % 6 != 2:
            raise ValueError("R6.1 至少两家企业，家庭数须为企业数的 5 倍加 2")
        self.n = n
        self.h = n - n // 6
        self._lock = Lock()
        self.begin(1)

    def experiment(self, world):
        from esey import Experiment

        if world.build().world.n_entities != FIRST + self.n:
            raise ValueError("R6.1 世界与决策主体数不符")
        exp = Experiment(world, mode="market")
        exp.decide(label=1)(self._decide)
        exp.market.goods(self.pair)
        exp.market.loans(self.pair)
        exp.market.labor(self.pair)
        exp.market(self._market)
        exp.admit(self._admit)
        return exp

    def begin(self, tick):
        if type(tick) is not int or not 1 <= tick < MAX_TICK:
            raise OverflowError("挂单到期轮次溢出")
        self.tick = tick
        # 仅用作断言。每个完整轮分配 5N 张挂单、N 张商品成交单。
        # 撮合交回本次收到的原单，撤单由主体持有的原单执行。
        self._base = (tick - 1) * 6 * self.n
        self._counts = dict(decisions=0, cancellations=0, goods_admitted=0,
                            loans_admitted=0, labor_admitted=0)

    def counts(self):
        if "labor_matches" not in self._counts:
            raise ValueError("本轮未完成 market")
        return self._counts.copy()

    def _workers(self, i):
        return 24 if i < self.h + 2 else 20

    def _buyer(self, good, i):
        # i、返回值都是从 FIRST 开始的主体下标。
        if good == 1:
            return self.h + (i // 6 if i < 12 else 2 + (i - 12) // 5)
        return (i + (1 if good == PRODUCT else -1)) % self.n

    def _decide(self, subject, ctx):
        t, e = self.tick, subject.id
        i = e - FIRST
        if (ctx.tick != t or not 0 <= i < self.n or subject.labels != (1,)
                or subject.debts or subject.claims):
            raise ValueError(f"主体 {e} 的轮次、标签或偿债状态不符")
        firm = i >= self.h
        if (firm and (subject.wage != 0 or subject.production)
                or not firm and subject.population != 4):
            raise ValueError(f"主体 {e} 的工资、在制任务或人口不符")
        old = subject.orders
        if len(old) != int(t > 1):
            raise ValueError(f"主体 {e} 的上轮余单数不符")
        if old:
            order = old[0]
            if (order.order_id != self._base - 6 * self.n + 5 * i
                    or order.created_at != t - 1 or order.deleted_at != MAX_TICK
                    or order.good_id != PRODUCT or order.seller_id != e
                    or order.buyer_id != 0 or order.quantity != 1):
                raise ValueError(f"主体 {e} 的待撤卖单不符")
            order.cancel()
        subject.sell(PRODUCT, 2, price=0, expires_at=MAX_TICK)
        subject.buy(PRODUCT, 1, price=0, expires_at=t + 1)
        subject.lend(1, rate=0, duration=1, expires_at=t + 1)
        subject.borrow(1, rate=0, duration=1, expires_at=t + 1)
        if firm:
            workers = self._workers(i)
            subject.hire(workers, expires_at=t + 1)
            if t > 1:
                subject.fire(workers)
            subject.produce(0, 1)
        else:
            subject.offer_labor(4, wage=0, expires_at=t + 1)
        with self._lock:
            self._counts["decisions"] += 1
            if old:
                self._counts["cancellations"] += 1

    def pair(self, rows, ctx, good):
        group, quantity, low, high, ask, bid = FIELDS[good]
        stride = 1 if good == 1 else 2
        if ctx.tick != self.tick or len(rows) != self.n * stride:
            raise ValueError(f"标的 {good} 轮次或有效挂单数不符，实有 {len(rows)}")
        for pos, row in enumerate(rows):
            i = pos // stride
            e = FIRST + i
            if good == 1:
                sell = i < self.h
                qty = 4 if sell else self._workers(i)
            else:
                sell = pos % 2 == 0
                qty = 2 if good == PRODUCT and sell else 1
            expiry = MAX_TICK if good == PRODUCT and sell else self.tick + 1
            if (row.status != "挂单" or row.good_id != good or row.created_at != self.tick
                    or row.order_id != self._base + 5 * i + (ask if sell else bid)
                    or row.deleted_at != expiry or row.seller_id != (e if sell else 0)
                    or row.buyer_id != (0 if sell else e) or getattr(row, quantity) != qty
                    or getattr(row, low) != 0 or getattr(row, high) != 0
                    or (good == 0 and row.duration != 1)):
                raise ValueError(f"主体 {e} 标的 {good} 的实际挂单不符，单号 {row.order_id}")
        pairs = _Pairs(self, rows, good)
        self._counts[group + "_orders"] = len(rows)
        self._counts[group + "_matches"] = len(pairs)
        return pairs

    def _market(self, orders, ctx):
        if "goods_matches" in self._counts:
            raise ValueError("本轮重复 market")
        orders.goods.pair(PRODUCT)
        orders.loans.pair(0)
        orders.labor.pair(1)

    def _admit(self, fill, ctx):
        # 各市场独立 FIFO。雇佣和商品并行时只更新本队计数。
        good = fill["good_id"]
        if good not in ADMITTED:
            raise ValueError(f"未知送审标的 {good}")
        key = ADMITTED[good]
        i = self._counts[key]
        j = self._buyer(good, i)
        ask, bid = FIELDS[good][-2:]
        if (ctx.tick != self.tick or i >= (self.h if good == 1 else self.n) or i == j
                or fill["seller_id"] != FIRST + i or fill["buyer_id"] != FIRST + j
                or fill.get("ask_order") != self._base + 5 * i + ask
                or fill.get("bid_order") != self._base + 5 * j + bid
                or fill["qty"] != (4 if good == 1 else 1) or fill["price"] != 0
                or fill.get("duration") != (1 if good == 0 else None)):
            raise ValueError(f"标的 {good} 第 {i + 1} 笔送审数据不符")
        self._counts[key] = i + 1
        return True
