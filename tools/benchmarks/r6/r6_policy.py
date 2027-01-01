"""R6.1 的 Python 热替换策略，与 Rust 原生策略共用初态和主体顺序。"""
from array import array
from threading import Lock

from driver.tick_runner import Fill, Listing, decide, kernel

FIRST = 3  # 汇点、银行和政府不在决策标签 1 中。
PRODUCT = 3
MAX_TICK = 2**32 - 1
FIELDS = {
    PRODUCT: ("goods", "quantity", "min_price", "max_price"),
    0: ("loan", "principal", "min_rate", "max_rate"),
    1: ("labor", "headcount", "min_wage", "max_wage"),
}
ADMITTED = {PRODUCT: "goods_admitted", 0: "loans_admitted", 1: "labor_admitted"}


class Strategy:
    def __init__(self, n):
        if n < 14 or n % 6 != 2:
            raise ValueError("R6.1 至少两家企业，家庭数须为企业数的 5 倍加 2")
        self.n = n
        self.h = n - n // 6
        self.lock = Lock()
        self.begin(1)

    def strategies(self):
        return dict(decide=[decide(labels=[1], mode="each")(self._decide)],
                    market=self._market, admit=self._admit)

    def begin(self, tick):
        if not 1 <= tick < MAX_TICK:
            raise OverflowError("挂单到期轮次溢出")
        self.tick = tick
        self._counts = dict(decisions=0, cancellations=0, goods_admitted=0,
                            loans_admitted=0, labor_admitted=0)

    def counts(self):
        if "goods_matches" not in self._counts:
            raise ValueError("本轮未执行 market")
        return self._counts.copy()

    def _workers(self, firm):
        return 24 if firm < FIRST + self.h + 2 else 20

    def _buyer(self, good, seller):
        i = seller - FIRST
        if good == 1:
            return FIRST + self.h + (i // 6 if i < 12 else 2 + (i - 12) // 5)
        return FIRST + (i + (1 if good == PRODUCT else -1)) % self.n

    def _decide(self, subject, plan):
        t = self.tick
        e = subject["entity_id"]
        firm = e >= FIRST + self.h
        if (kernel.tick != t or not FIRST <= e < FIRST + self.n
                or firm != ("production_goods" in subject)
                or subject["debts"] or subject["production"]):
            raise ValueError(f"主体 {e} 的轮次、身份、偿债或完工状态不符")
        old = subject["orders"]
        if len(old) != int(t > 1):
            raise ValueError(f"主体 {e} 的上轮余单数不符")
        if old:
            o = old[0]
            if (o["status"] != "挂单" or o["created_at"] != t - 1
                    or o["deleted_at"] != MAX_TICK or o["good_id"] != PRODUCT
                    or o["seller_id"] != e or o["buyer_id"] or o["quantity"] != 1):
                raise ValueError(f"主体 {e} 的待撤卖单不符 {o}")
            plan.cancels[t].add(entity_id=e, order_id=o["order_id"])
        goods, loans, labor = plan.goods_orders[t], plan.loan_orders[t], plan.labor_orders[t]
        goods.add(Listing(PRODUCT, 2, 0, 0, MAX_TICK, seller_id=e))
        goods.add(Listing(PRODUCT, 1, 0, 0, t + 1, buyer_id=e))
        loans.add(Listing(0, 1, 0, 0, t + 1, seller_id=e, duration=1))
        loans.add(Listing(0, 1, 0, 0, t + 1, buyer_id=e, duration=1))
        if firm:
            workers = self._workers(e)
            labor.add(Listing(1, workers, 0, 0, t + 1, buyer_id=e))
            if t > 1:
                plan.layoffs[t].add(entity_id=e, count=workers)
            plan.production[t].add(entity_id=e, recipe=0, batches=1)
        else:
            labor.add(Listing(1, 4, 0, 0, t + 1, seller_id=e))
        # 内核可在不同工作线程调用各主体。计数不影响决策或提交顺序。
        with self.lock:
            self._counts["decisions"] += 1
            if old:
                self._counts["cancellations"] += 1
        return plan, 1

    def _match_group(self, rows, good):
        group, amount, low, high = FIELDS[good]
        stride = 1 if good == 1 else 2
        if len(rows) != self.n * stride:
            raise ValueError(f"标的 {good} 的有效挂单数不符，实有 {len(rows)}")
        ids = array("Q")
        for index, order in enumerate(rows):
            e = FIRST + index // stride
            if good == 1:
                sell = e < FIRST + self.h
                quantity = 4 if sell else self._workers(e)
            else:
                sell = index % 2 == 0
                quantity = 2 if good == PRODUCT and sell else 1
            expires = MAX_TICK if good == PRODUCT and sell else self.tick + 1
            if (order["status"] != "挂单" or order["created_at"] != self.tick
                    or order["deleted_at"] != expires or order["good_id"] != good
                    or order["seller_id"] != (e if sell else 0)
                    or order["buyer_id"] != (0 if sell else e)
                    or order[low] != 0 or order[high] != 0 or order[amount] != quantity
                    or order.get("duration") != (1 if good == 0 else None)):
                raise ValueError(f"主体 {e} 标的 {good} 的实际挂单不符 {order}")
            ids.append(order["order_id"])
        # 逐单核对后，按主体 ID 索引当轮实际挂单号。只留当前组的 ID 数组。
        fills = []
        for i in range(self.h if good == 1 else self.n):
            seller = FIRST + i
            buyer = self._buyer(good, seller)
            fills.append(Fill(seller, buyer, good, 4 if good == 1 else 1, 0,
                              1 if good == 0 else None, ask_order=ids[i * stride],
                              bid_order=ids[(buyer - FIRST) * stride + stride - 1]))
        self._counts[group + "_orders"] = len(ids)
        self._counts[group + "_matches"] = len(fills)
        return fills

    def _market(self):
        if "goods_matches" in self._counts:
            raise ValueError("本轮重复 market")
        orders = kernel.orders
        return (self._match_group(orders.goods, PRODUCT),
                self._match_group(orders.loans, 0),
                self._match_group(orders.labor, 1))

    def _admit(self, fill):
        # 各队内部 FIFO，商品和用工可并行，两队分别计数。
        good = fill["good_id"]
        key = ADMITTED[good]
        index = self._counts[key]
        if (index >= (self.h if good == 1 else self.n)
                or "ask_order" not in fill or "bid_order" not in fill
                or fill["seller_id"] != FIRST + index or fill["seller_id"] == fill["buyer_id"]
                or fill["buyer_id"] != self._buyer(good, fill["seller_id"])
                or fill["qty"] != (4 if good == 1 else 1)
                or fill["price"] != 0 or fill.get("duration") != (1 if good == 0 else None)):
            raise ValueError(f"标的 {good} 第 {index + 1} 笔送审数据不符")
        self._counts[key] += 1
        return True
