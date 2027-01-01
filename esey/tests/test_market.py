"""Y06、Y07 和 Y14。挂单生命周期使用真实 ESE，查找路径另逐对比对。"""
from fractions import Fraction
from random import Random

import pytest

from ese.loader import World
from esey import Experiment
from esey import market as matching


def world(*, households=False):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=10, tax_ratio=(0, 1),
              initial_mi={"钢": 10, "粮": 10})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("钢", delivery=0)
    w.good("粮", delivery=0)
    if households:
        w.household("家庭", people_per_household=3, money=0)
    for name, wage in [("卖方", 0), ("甲", 6), ("乙", 9)]:
        w.enterprise(name, products=[], money=2000, wage=wage, labels=["企业"],
                     stock={"钢": 100, "粮": 100} if name == "卖方" else {})
    return w


def offers(*, expires=2):
    ex = Experiment(world())

    @ex.decide(label="企业", together=True, every=3)
    def decide(firms, ctx):
        seller, a, b = firms
        seller.sell("钢", 100, price=10, expires_at=expires)
        a.buy("钢", 60, price=10, expires_at=expires)
        b.buy("钢", 41, price=10, expires_at=expires)

    return ex


@pytest.mark.parametrize("first", ["buy", "sell"])
@pytest.mark.parametrize("path", ["custom", "custom_first", "builtin_first"])
def test_remaining_mixed_calls_and_rejected_approval(first, path):
    # 标准 Y07 在第 2 轮即过期。另延长一轮直接读取银行拒绝后的订单剩余量。
    ex = offers(expires=3 if path == "custom" else 2)
    proposed, old = [], []

    @ex.market.goods
    def pair(goods, ctx, pos):
        book = goods("钢")
        sell, = book.sells
        a, b = book.buys
        assert sell.quantity == 100
        assert (sell.remaining, a.remaining, b.remaining) == [
            (100, 60, 41), (40, 0, 41), (0, 0, 1)
        ][pos]
        with pytest.raises(AttributeError, match="remaining.*只读"):
            sell.remaining = 10
        with pytest.raises(AttributeError, match="remaining.*只读"):
            del sell.remaining
        old.append(lambda: sell.remaining)
        if pos == 2:
            return []
        trades = [(a if pos == 0 else b, sell, 60 if pos == 0 else 40, 10)]
        assert sell.remaining == (100 if pos == 0 else 40)
        return trades

    def first_only(buyer, seller):
        assert seller.stock["钢"] == 100
        assert buyer.money == 2000
        with pytest.raises(PermissionError):
            seller.sell("钢", 1, price=10)
        old.append(lambda: buyer.money)
        return None if buyer.id == 5 else (1, 2)

    @ex.market
    def market(orders, ctx):
        if ctx.tick == 2:
            if path == "custom":
                assert orders.goods("钢").sells[0].quantity == 60
            else:
                assert not orders.goods
            return
        if path == "builtin_first":
            orders.goods.match(first=first, pricing=first_only)
        else:
            orders.goods.pair(0)
        if path == "custom_first":
            orders.goods.match(first=first)
        else:
            orders.goods.pair(1)
        orders.goods.pair(2)

    @ex.admit
    def admit(fill, ctx):
        proposed.append((fill.buyer_id, fill.quantity))
        return fill.buyer_id == 5

    results = ex.run(2, reports=True, seed=42)
    assert proposed == [(4, 60), (5, 40)]
    assert [f.quantity for row in results.reports for f in row.accepted] == [40]
    for read in old:
        with pytest.raises(PermissionError):
            read()


@pytest.mark.parametrize("invalid", ["over", "same_call", "fake", "side", "price", "zero",
                                     "other_world"])
def test_bad_source_or_cumulative_overflow_never_reaches_admission(invalid):
    ex = offers()
    seen = []
    foreign = []
    if invalid == "other_world":
        other = offers()

        @other.market.goods
        def remember(goods, ctx):
            foreign.append(goods.sells[0])
            return []

        @other.market
        def store(orders, ctx):
            orders.goods.remember()

        other.run(1, seed=42)

    @ex.market.goods
    def propose(goods, ctx, index):
        a, b = goods.buys
        sell, = goods.sells
        if invalid == "same_call":
            return [(a, sell, 60, 10), (b, sell, 41, 10)]
        if index == 0:
            return [(a, sell, 60, 10)]
        assert sell.remaining == 40
        if invalid == "fake":
            return [(b, {"order_id": sell.order_id}, 40, 10)]
        if invalid == "other_world":
            return [(b, foreign[0], 40, 10)]
        if invalid == "side":
            return [(sell, b, 40, 10)]
        if invalid == "price":
            return [(b, sell, 40, 11)]
        return [(b, sell, 0 if invalid == "zero" else 41, 10)]

    @ex.market
    def market(orders, ctx):
        orders.goods.propose(0)
        orders.goods.propose(1)

    @ex.admit
    def admit(fill, ctx):
        seen.append(fill.quantity)
        return True

    with pytest.raises(ValueError):
        ex.run(1, seed=42)
    assert not seen


def test_product_priority_stable_weights_and_closed_intersection():
    ex = Experiment(world())

    @ex.decide(label="企业", together=True)
    def orders(firms, ctx):
        seller, a, b = firms
        seller.sell("钢", 2, price=(10, 20))
        seller.sell("粮", 1, price=(1, 1.03))
        a.buy("钢", 1, price=(5, 10))
        b.buy("钢", 2, price=(10, 11))
        b.buy("粮", 1, price=(1, 1.03))

    @ex.market
    def match(orders, ctx):
        orders.goods.match(goods=lambda g: int(g.name == "粮"), buys=lambda q: 1)

    @ex.admit
    def admit(fill, ctx):
        seen.append((fill.good_id, fill.buyer_id, fill.quantity, fill.price))
        return True

    seen = []
    ex.run(1, seed=42)
    assert seen == [(3, 5, 1, Fraction(102, 100)), (2, 4, 1, 10), (2, 5, 1, Fraction(21, 2))]


@pytest.mark.parametrize("custom", [False, True])
def test_loans_and_labor_separate_units_durations_and_wages(custom):
    ex = Experiment(world(households=True))
    calls = []

    @ex.decide(label="企业", together=True)
    def companies(firms, ctx):
        lender, a, b = firms
        lender.lend(1.25, rate=(0.01, 0.03), duration=3)
        a.borrow(2, rate=0.02, duration=2)
        a.borrow(0.5, rate=0.02, duration=4)
        a.borrow(0.5, rate=(0.02, 0.04), duration=3)
        a.hire(1)
        b.hire(3)

    @ex.decide(entity="家庭")
    def family(person, ctx):
        person.offer_labor(3, wage=(5, 8))

    def rate(borrower, lender, buy, sell):
        calls.append((buy.duration, sell.duration, borrower.id, lender.id))
        return (1, 2)

    @ex.market.loans
    def lend(loans, ctx):
        return [(loans.buys[-1], loans.sells[0], 0.025)]

    @ex.market.labor
    def hire(labor, ctx):
        return [(labor.buys[0], labor.sells[0], 1)]

    @ex.market.loans
    def check(loans, ctx):
        assert loans.sells[0].principal == Fraction(5, 4)
        assert loans.sells[0].remaining == Fraction(3, 4)
        assert [o.remaining for o in loans.buys] == [2, Fraction(1, 2), 0]
        return []

    @ex.market.labor
    def check(labor, ctx):
        assert [o.min_wage for o in labor.buys] == [6, 9]
        assert labor.sells[0].headcount == 3
        left = labor.sells[0].remaining
        assert type(left) is int and left == 2
        return []

    @ex.market
    def market(orders, ctx):
        if custom:
            orders.loans.lend()
            orders.labor.hire()
        else:
            orders.loans.match(lending=rate)
            orders.labor.match(first="sell")
        orders.loans.check()
        orders.labor.check()

    ex.run(1, seed=42)
    assert calls == ([] if custom else [(3, 3, 5, 4)])


def test_sparse_reuse_and_release(monkeypatch):
    """共享表独立于 ESE 自己的市场复核表。内存单独见 bench_market.py。"""
    ex = Experiment(world())
    queues = []
    original = matching._Queue._begin

    def observe(queue):
        original(queue)
        queues.append(queue)

    monkeypatch.setattr(matching._Queue, "_begin", observe)

    @ex.decide(label="企业", together=True)
    def orders(firms, ctx):
        seller, a, _ = firms
        seller.sell(2, 100, price=10)
        a.buy(2, 60, price=10)
        for _ in range(998):
            seller.sell(2, 1, price=11)

    @ex.market.goods
    def check(goods, ctx):
        assert len(goods) == 1000
        assert goods.buys[0].remaining == 0
        first, *others = goods.sells
        assert first.remaining == 40 and all(o.remaining == 1 for o in others)
        return []

    @ex.market
    def market(orders, ctx):
        orders.goods.match()
        orders.loans.match()
        orders.labor.match()
        assert all(queue._spent is None for queue in queues)
        orders.goods.check()
        shared = queues[0]._spent
        assert len(shared) == 2
        orders.goods.check()
        assert queues[0]._spent is shared and len(shared) == 2

    ex.run(1, seed=42)
    assert all(q._spent is None for q in queues)


def _candidate(i, lo, hi, qty=1):
    return matching._Candidate(i, qty, lo, hi)


@pytest.mark.parametrize("n, overlap, start", [(511, False, []), (512, False, [64]), (512, True, [])])
def test_tree_threshold(n, overlap, start, monkeypatch):
    begins = []
    tree = matching._PriceIndex

    def build(outer, inner):
        begins.append(n - len(outer))
        return tree(outer, inner)

    monkeypatch.setattr(matching, "_PriceIndex", build)
    bids = [_candidate(i, 1, 1) for i in range(n)]
    price = 1 if overlap else 2
    asks = [_candidate(i, price, price) for i in range(n)]
    attempts = []
    for buy, sell in matching._pairs(bids, asks, 2, set()):
        attempts.append((buy.raw, sell.raw))
        buy.left = sell.left = 0
    assert begins == start
    assert attempts == ([(i, i) for i in range(n)] if overlap else [])


def test_tree_preserves_complete_trial_order_after_rejections():
    rng = Random(42)
    ranges = [(rng.randint(1, 10), rng.randint(10, 20), rng.randint(1, 4))
              for _ in range(1024)]

    def run(indexed):
        outer = [_candidate(i, *r) for i, r in enumerate(ranges[:512])]
        inner = [_candidate(i, *r) for i, r in enumerate(ranges[512:])]
        for row in outer[:64]:
            row.lo = row.hi = 0
        for row in inner[::3]:
            row.lo = row.hi = 20
        events = []
        for a, b in matching._pairs(outer, inner, 2, indexed):
            qty = 0 if (a.raw + b.raw) % 3 == 0 else min(a.left, b.left)
            events.append((a.raw, b.raw, qty))
            a.left -= qty
            b.left -= qty
        return events, [r.left for r in outer + inner]

    indexed = set()
    assert run(indexed) == run({2})
    assert indexed == {2}
