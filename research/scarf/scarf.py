"""Scarf 交换经济。试探和拍卖都由 esey 把策略编译成 Rust。"""
from decimal import Decimal
from fractions import Fraction

import esey

from .scarf_native import EXTENSIONS, begin_tick, clear_books, household, scale


def world(case):
    """先登记总量。每场首轮前按禀赋表开账，不产生交易或流水。"""
    precision = 8 if case.h else 4
    names = "ABC" if case.h else "AB"
    prices = {g: str(Decimal(p).scaleb(-precision)) for g, p in zip(names, case.prices)}
    initial = case.initial()
    stock = {g: sum(row[j] for row in initial.values()) // 10**precision
             for j, g in enumerate(names)}
    w = esey.World(seed=case.seed, precision=precision, rate_precision=6, pay_period=1,
                   tax_ratio=(0, 1), initial_mi=prices)
    w.bank(money=0, stock=stock, labels=["custodian"])
    w.government(money=0, stock={})
    for name in names:
        w.good(name, delivery=0)
    for row in initial.values():
        money = 0 if case.h else row[2] // 10000
        w.household(people_per_household=1, money=money, labels=["scarf"])
    return w


def distribute(w, case):
    """只在首轮业务前操作。恢复时由内核再检查资产守恒。"""
    unit = 10**(8 if case.h else 4)
    for e, assets in case.initial().items():
        owner = w.households[e]
        for good, n in zip(case.goods, assets):
            amount = Fraction(n, unit)
            if good and n:
                w.bank.stock[good] -= amount
                owner.stock[good] = amount
            if (owner.stock[good] if good else owner.money) != amount:
                raise ValueError(f"期初账不符 {e} {good}")
    if any(w.bank.stock[g] for g in case.goods if g):
        raise ValueError("未分配完期初库存")


def encode(value, unit):
    # 正常行情非负。-1 单列尚无行情，零供需仍为 0。
    return -1 if value is None else (value * unit) // 1


def attach(x):
    @x.ese
    def opening(ese, ctx):
        if ctx.tick == 1:
            ese.pause()

    @x.ese
    def prepare(ese, ctx):
        # 每期从 opening 后的同一份初态开始。最后一轮完成后停在下轮业务前。
        if begin_tick(ctx.tick) != 0:
            ese.pause()

    @x.decide(label="scarf")
    def order(self, ctx):
        unit = scale()
        count = 3 if unit == 100000000 else 2
        a = self.stock[2]
        b = self.stock[3]
        c = self.stock[4] if count == 3 else self.money
        row = [self.id, len(self.orders), encode(a, unit), encode(b, unit), encode(c, unit)]
        for g in range(2, 5):
            if g < count + 2:
                info = ctx.mi[g]
                row.append(encode(info.price_avg, unit))
                row.append(encode(info.demand, unit))
                row.append(encode(info.supply, unit))
            else:
                row.append(-1)
                row.append(-1)
                row.append(-1)
        # 每品三个返回值。带符号数量、下限、上限均与实验的定点格一致。
        quotes = household(row)
        one = a + b + c + 1
        step = (one / one) / unit
        for j in range(count):
            qty = quotes[3*j] * step
            low = quotes[3*j + 1] * step
            high = quotes[3*j + 2] * step
            if qty > 0:
                self.buy(j + 2, qty, price=(low, high))
            elif qty < 0:
                self.sell(j + 2, -qty, price=(low, high))

    @x.market.goods
    def arrival_order(goods, ctx):
        unit = scale()
        # 首位预留给成交笔数。试探同样核对订单，但不返回成交。
        book = [0]
        for o in goods:
            book.append(o.order_id)
            book.append(o.buyer_id)
            book.append(o.seller_id)
            book.append(o.good_id)
            book.append(encode(o.quantity, unit))
            book.append(encode(o.min_price, unit))
            book.append(encode(o.max_price, unit))
            book.append(o.created_at)
            book.append(o.deleted_at)
        pairs = clear_books(book)
        trades = []
        for i in range(pairs[0]):
            bid = goods[pairs[4*i + 1]]
            ask = goods[pairs[4*i + 2]]
            step = (bid.quantity / bid.quantity) / unit
            trades.append((bid, ask, pairs[4*i + 3] * step, pairs[4*i + 4] * step))
        return trades

    @x.market
    def market(orders, ctx):
        orders.goods.arrival_order()


def initialize(case, path):
    w = world(case)
    x = esey.Experiment(w)
    attach(x)
    result = x.run(1, seed=case.seed, runtime="compiled", debug=False, extensions=EXTENSIONS,
                   reuse_build=True)
    if result.status != "paused" or result.ticks != 0:
        raise ValueError("未停在首轮开账点")
    try:
        distribute(x.world, case)
        x.save(path)
    finally:
        x.stop()
    return w.roster(), result.build_seconds


def play(case, path, roster, folder):
    x = esey.Experiment.from_snapshot(path, roster=roster)
    attach(x)
    result = x.run(case.ticks + 1, runtime="compiled", debug=False, extensions=EXTENSIONS,
                   reuse_build=True, reports=folder / "ticks.jsonl", log=folder / "moves.jsonl")
    if result.status != "paused":
        raise ValueError(f"未停在期末 {result.status}")
    try:
        if result.ticks != case.ticks:
            raise ValueError(f"执行轮数不符 {result.ticks} != {case.ticks}")
        x.save(folder / "final.json")
    finally:
        x.stop()
    return result


def run(root, cases, batch="test"):
    from .recording import run_batch
    run_batch(root, cases, batch, initialize, play)


if __name__ == "__main__":
    from .recording import main
    main(run)
