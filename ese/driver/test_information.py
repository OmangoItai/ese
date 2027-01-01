"""15a。通过策略读取三类市场的全部字段，按实际成交和存量分别核对。"""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from failure_fixture import assert_failed

from ese_driver import decide, kernel
from market_fixture import sample_market
from test_business import ask, bid, state, world
from test_world import definition
from tick_runner import Fill, RegulateDecl, TickRunner, build_world


BOOK = ("demand", "supply", "unfilled_demand", "unfilled_supply")
COMMON = ("volume", "trades", *BOOK)
GOODS = (*COMMON, "price_avg", "price_high", "price_low", "turnover")
LOANS = (*COMMON, "rate_avg", "rate_high", "rate_low", "duration_avg",
         "due_amount", "default_amount", "defaults")
LABOR = (*COMMON, "wage_avg", "wage_high", "wage_low", "layoffs")


def read(mi, good):
    # 只取值，离开策略后不再使用通道句柄。
    def copy(row, names):
        return SimpleNamespace(**{name: getattr(row, name) for name in names})

    return (copy(mi.goods[good], GOODS), copy(mi.loans, LOANS), copy(mi.labor, LABOR))


def book(row):
    return tuple(getattr(row, key) for key in BOOK)


def prices(row):
    return row.volume, row.trades, row.turnover, row.price_avg, row.price_low, row.price_high


def start(w, *, mode="allocate", good=2, period=None, **hooks):
    seen = {}

    def regulate():
        seen[kernel.tick] = read(kernel.mi, good)
        assert read(kernel.mi, good) == seen[kernel.tick]
        return RegulateDecl()

    policy = dict(regulate=regulate, market=sample_market, allocate=lambda: 1, admit=lambda f: True)
    policy.update(hooks)
    options = {} if period is None else {"mi_period": period}
    return TickRunner(w, policy, runtime="hot", mode=mode, reports=True, **options), seen


def test_readonly_published_fields():
    def guard():
        for row, name in ((kernel.mi, "goods"), (kernel.mi.goods[71], "price_avg"),
                          (kernel.mi.loans, "rate_avg"), (kernel.mi.labor, "wage_avg"),
                          (kernel.gi, "tick"), (kernel.gi, "entities")):
            original = getattr(row, name)
            with pytest.raises(AttributeError, match=name + ".*只读"):
                setattr(row, name, None)
            with pytest.raises(AttributeError, match=name + ".*只读"):
                delattr(row, name)
            assert getattr(row, name) == original
        return RegulateDecl()

    runner, _ = start(definition(), good=71, regulate=guard)
    runner.run(1)


@pytest.mark.parametrize("mode", ["market", "allocate"])
@pytest.mark.parametrize("from_file", [False, True])
def test_startup_prices_nulls_empty_market_and_default_period(tmp_path, mode, from_file):
    w = definition()
    if from_file:
        path = tmp_path / "world.bin"
        build_world(w).write(str(path))
        w = {"path": path}
    with pytest.raises(ValueError):
        start(w, good=71, mode=mode, period=0)
    runner, seen = start(w, good=71, mode=mode)
    explicit, other = start(w, good=71, mode=mode, period=1)
    assert state(runner)["seq"] == 0
    runner.run(2)
    explicit.run(2)
    assert seen == other and state(runner)["seq"] == 0
    for row in seen[1]:
        for key, value in vars(row).items():
            assert value == (10 if key == "price_avg" else None)
    goods, loans, labor = seen[2]
    for row in seen[2]:
        assert (row.trades, row.volume) == (0, 0)
        assert book(row) == ((0,) * 4 if mode == "market" else (None,) * 4)
    assert prices(goods) == (0, 0, 0, None, None, None)
    assert loans.rate_avg is loans.rate_high is loans.rate_low is loans.duration_avg is None
    assert loans.defaults == loans.default_amount == loans.due_amount == 0
    assert labor.wage_avg is labor.wage_low is labor.wage_high is None
    assert labor.layoffs == 0


@pytest.mark.parametrize("inventory,cash,approved,executed", [
    (2, 20, False, False), (1, 20, True, False),
    (2, 19, True, False), (2, 20, True, True),
])
def test_only_successes_enter_flow(inventory, cash, approved, executed):
    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 2, 10))
        return 10

    w = world(holdings=[(3, 2, inventory), (4, 0, cash)])
    runner, seen = start(w, allocate=allocate, admit=lambda f: approved)
    runner.run(3)
    empty = (0, 0, 0, None, None, None)
    assert prices(seen[2][0]) == ((2, 1, 20, 10, 10, 10) if executed else empty)
    assert prices(seen[3][0]) == empty


@pytest.mark.parametrize("precision,pair,turnover,avg", [
    (0, (8, 12), 20, 10), (1, (15, 16), 4, 16), (1, (16, 17), 4, 16),
])
def test_round_each_gross_but_average_only_once(precision, pair, turnover, avg):
    def allocate():
        for price in (*pair, 99):
            kernel.plan.goods[1].add(Fill(3, 4, 2, 1, price))
        return 10

    w = world(precision=precision, holdings=[(3, 2, 3), (4, 0, 200)], tax_ratio=(1, 2))
    runner, seen = start(w, allocate=allocate, admit=lambda f: f["price"] != 99)
    runner.run(2)
    assert prices(seen[2][0]) == (2, 2, turnover, avg, *pair)


@pytest.mark.parametrize("first,expected", [
    (2, (3, 1, 36, 12, 12, 12)), (3, (4, 2, 44, 11, 8, 12)),
])
def test_window_boundary_market_and_direct(first, expected):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        with pytest.raises((AttributeError, TypeError)):
            kernel.mi.goods[2].volume = 99
        assert kernel.mi.goods[2].price_avg == (1 if kernel.tick == 1 else 8)
        if kernel.tick == 1:
            plan.goods_orders[first].add(ask(3, 2, 1, 8))
            plan.goods_orders[first].add(bid(4, 2, 1, 8))
            plan.goods[8].add(Fill(3, 4, 2, 1, 99))
            plan.goods[8].add(Fill(3, 4, 2, 4, 1))
            plan.goods[9].add(Fill(3, 4, 2, 3, 12))
        return plan, 8

    w = world(labels={3: [1], 4: [1]}, holdings=[(3, 2, 4), (4, 0, 200)])
    runner, seen = start(w, mode="market", period=7, decide=group, admit=lambda f: f["price"] != 99)
    runner.run(10)
    assert prices(seen[9][0]) == (1, 1, 8, 8, 8, 8)
    assert prices(seen[10][0]) == expected


@pytest.mark.parametrize("amounts,terms,avg,term", [
    ((100, 300), (2, 6), 25_000, (5, 1)), ((100, 100), (1, 2), 20_000, (3, 2)),
])
def test_loans_weight_rates_and_reduce_terms(amounts, terms, avg, term):
    def allocate():
        for amount, rate, duration in zip(amounts, (10_000, 30_000), terms):
            kernel.plan.loans[1].add(Fill(3, 4, 0, amount, rate, duration))
        return 10

    runner, seen = start(world(holdings=[(3, 0, 400)]), allocate=allocate)
    runner.run(2)
    loans = seen[2][1]
    assert (loans.volume, loans.trades, loans.duration_avg) == (sum(amounts), 2, term)
    assert (loans.rate_low, loans.rate_high, loans.rate_avg) == (10_000, 30_000, avg)


def test_original_maturity_excludes_arrears_and_payroll():
    def allocate():
        kernel.plan.loans[1].add(Fill(3, 4, 0, 20, 0, 1))
        kernel.plan.loans[1].add(Fill(3, 4, 0, 100, 25_000, 2))
        kernel.plan.employment[1].add(Fill(6, 4, 1, 1, 5))
        return 10

    def repay(debts):
        if kernel.tick == 3:
            assert sorted(d.outstanding for d in debts) == [5, 5, 20, 105]
            return [(d.id, 60 if d.outstanding == 105 else 0) for d in debts]
        return [(d.id, d.outstanding if kernel.tick >= 4 else 0) for d in debts]

    w = world(holdings=[(3, 0, 120), (4, 0, 100)])
    runner, seen = start(w, allocate=allocate, order_debts=repay)
    runner.run(5)
    assert [(s.due_amount, s.default_amount, s.defaults) for _, s, _ in seen.values()] == [
        (None, None, None), (0, 0, 0), (20, 20, 1), (105, 45, 1), (0, 0, 0)]
    assert [d["default_amount"] for d in runner.defaults] == [20, 45]


def test_wage_weight_and_actual_releases_including_completion():
    def allocate():
        plan = kernel.plan
        plan.employment[1].add(Fill(6, 4, 1, 1, 4))
        plan.employment[1].add(Fill(7, 5, 1, 3, 8))
        plan.production[1].add(entity_id=5, recipe=8, batches=1)
        plan.layoffs[2].add(entity_id=4, count=10)
        return 10

    w = world(enterprises={4: ([3], 4), 5: ([3], 8)}, households={6: (1, 0), 7: (3, 0)},
              recipes={8: ({}, {3: 1}, 1, 2)})
    runner, seen = start(w, allocate=allocate, declare_bankruptcy=lambda _: [5] if kernel.tick == 2 else [])
    runner.run(5)
    labor = seen[2][2]
    assert (labor.volume, labor.trades, labor.wage_avg, labor.wage_low, labor.wage_high) == (4, 2, 7, 4, 8)
    assert [(l.volume, l.layoffs) for _, _, l in list(seen.values())[1:]] == [
        (4, 0), (0, 3), (0, 1), (0, 0)]


def test_books_sample_actual_remainders_once_in_all_markets():
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        t = kernel.tick
        markets = [(plan.loan_orders, 0, 3, 3), (plan.labor_orders, 1, 6, 5), (plan.goods_orders, 2, 3, 3)]
        if t == 1:
            for queue, g, e, price in markets:
                queue[t].add(ask(e, g, 6, price))
                queue[t].add(ask(e, g, 7, 10))
                queue[t].add(bid(4, g, 2, price))
            plan.goods[t].add(Fill(3, 4, 2, 1, 3))
            plan.loans[t].add(Fill(3, 4, 0, 1, 3, 2))
            plan.employment[t].add(Fill(6, 4, 1, 1, 5))
        elif t == 2:
            for queue, g, e, price in markets:
                unit = ("principal", "headcount", "quantity")[g]
                cancel, = (o for o in subjects[e]["orders"] if o["good_id"] == g and o[unit] == 7)
                plan.cancels[t].add(entity_id=e, order_id=cancel["order_id"])
                queue[t].add(bid(4, g, 3, price))
        return plan, 1

    w = world(labels={e: [1] for e in (3, 4, 6)}, holdings=[(3, 0, 6), (3, 2, 6), (4, 0, 20)],
              households={6: (6, 0), 7: (1, 0)}, pay_period=10)
    runner, seen = start(w, mode="market", period=7, decide=group)
    runner.run(4)
    for row in seen[2]:
        assert book(row) == (2, 13, 0, 11) and (row.volume, row.trades) == (3, 2)
    for row in seen[3]:
        assert book(row) == (3, 4, 0, 1) and (row.volume, row.trades) == (6, 3)
    for row in seen[4]:
        assert book(row) == (0, 1, 0, 1)


def test_switch_preserves_window_and_publishes_sampling_mode_one_tick_later():
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].add(ask(3, 2, 2, 8))
            plan.goods_orders[1].add(bid(4, 2, 1, 8))
        elif kernel.tick == 2:
            assert kernel.mode == "allocate" and book(kernel.mi.goods[2]) == (1, 2, 0, 1)
            plan.goods_orders[2].add(ask(3, 2, 100, 12))
        return plan, 1

    def market():
        if kernel.tick == 1:
            kernel.switch("allocate", pending="keep")
        return sample_market()

    def allocate():
        assert [o["quantity"] for o in kernel.orders.goods] == [100]
        kernel.switch("market", pending="keep")
        kernel.plan.goods[2].add(Fill(3, 4, 2, 1, 12))
        return 1

    w = world(labels={3: [1], 4: [1]}, holdings=[(3, 2, 2), (4, 0, 20)])
    runner, seen = start(w, mode="market", period=7, decide=group, market=market, allocate=allocate)
    runner.run(4)
    assert book(seen[2][0]) == (1, 2, 0, 1)
    assert prices(seen[2][0]) == (1, 1, 8, 8, 8, 8)
    assert prices(seen[3][0]) == prices(seen[4][0]) == (2, 2, 20, 10, 8, 12)
    assert all(book(row) == (None,) * 4 for row in seen[3])
    assert all(book(row) == (0,) * 4 for row in seen[4])


@pytest.mark.parametrize("noise", [0, "0.05"])
@pytest.mark.parametrize("approved", [True, False])
def test_allocate_clear_keeps_public_values_and_random_streams(noise, approved):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        plan.goods_orders[1].add(ask(3, 2, 100, 10))
        plan.loan_orders[1].add(bid(4, 0, 20, 0))
        plan.labor_orders[1].add(ask(6, 1, 1, 5))
        return plan, 30

    def trace(clear):
        def allocate():
            kernel.plan.goods[1].add(Fill(3, 4, 2, 60, 10))
            if clear:
                kernel.orders.clear()
            return 30

        data = world(labels={3: [1], 4: [1], 6: [1]}, holdings=[(3, 2, 100), (4, 0, 600)])
        policy = dict(decide=group, allocate=allocate, admit=lambda fill: approved)
        runner = TickRunner(data, policy, mode="allocate", runtime="hot", seed=1, mi_noise=noise, gi_noise=noise)
        versions = []
        for t in (1, 2):
            runner.step()
            snapshot = state(runner)
            assert len(snapshot["book"]["orders"]) == (0 if clear else 3)
            market = snapshot["market"]
            for row in (market["goods"]["2"], market["loans"], market["labor"]):
                assert all(row[key] is None for key in BOOK)
            if not noise:
                assert market["goods"]["2"]["volume"] == (60 if approved and t == 1 else 0)
            versions.append((market, snapshot["gi"], snapshot["seq"]))
        return versions

    assert trace(False) == trace(True)


def test_seven_tick_window_across_three_checkpoints(tmp_path):
    def allocate():
        plan = kernel.plan
        for t in range(1, 10):
            plan.goods[t].add(Fill(3, 4, 2, t, t))
            plan.loans[t].add(Fill(3, 4, 0, t, t * 10_000, 10 + t))
            plan.employment[t].add(Fill(6, 4 if t % 2 else 5, 1, t, 4 if t % 2 else 8))
        return 30

    w = world(holdings=[(3, 0, 45), (3, 2, 45), (4, 0, 300)], pay_period=20,
              households={6: (45, 0), 7: (1, 0)}, enterprises={4: ([3], 4), 5: ([3], 8)})
    runner, expected = start(w, period=7, allocate=allocate)
    restored, actual = start(w, period=7, allocate=allocate)
    for completed in range(1, 11):
        runner.step()
        restored.step()
        if completed in (4, 7, 9):
            saved = restored.save(completed, tmp_path / str(completed))
            restored = TickRunner.load(saved, restored.policy.functions)
        assert runner.engine.snapshot() == restored.engine.snapshot()
        assert expected[completed] == actual[completed]
        if completed == 1:
            continue
        ticks = range(max(1, completed - 7), completed)
        total, weighted = sum(ticks), sum(t * t for t in ticks)
        goods, loans, labor = actual[completed]
        for row in (goods, loans, labor):
            assert (row.volume, row.trades) == (total, len(ticks))
        assert prices(goods) == (total, len(ticks), weighted, round(Fraction(weighted, total)),
                                 min(ticks), max(ticks))
        assert (loans.rate_avg, loans.rate_low, loans.rate_high) == (
            round(Fraction(10_000 * weighted, total)), 10_000 * min(ticks), 10_000 * max(ticks))
        assert loans.duration_avg == Fraction(10 * total + weighted, total).as_integer_ratio()
        wages = [4 if t % 2 else 8 for t in ticks]
        assert labor.wage_avg == round(Fraction(sum(t * w for t, w in zip(ticks, wages)), total))
        assert (labor.wage_low, labor.wage_high) == (min(wages), max(wages))


def test_replay_after_failed_fills_restores_outgoing_window(tmp_path):
    attempts = []

    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 1, 8))
        kernel.plan.goods[2].add(Fill(3, 4, 2, 2, 12))
        return 10

    def order_due(orders):
        ids = [o.order_id for o in orders]
        if kernel.tick == 2 and ids:
            attempts.append(prices(kernel.mi.goods[2]))
            if len(attempts) == 1:
                raise RuntimeError("收尾失败")
        return ids

    w = world(holdings=[(3, 2, 3), (4, 0, 32)])
    runner, seen = start(w, allocate=allocate, order_due=order_due)
    runner.step()
    checkpoint = runner.save(1, tmp_path / "before-fill")
    with pytest.raises(RuntimeError, match="收尾失败"):
        runner.step()
    assert_failed(runner)
    runner = TickRunner.load(checkpoint, runner.policy.functions, reports=True)
    runner.run(2)
    assert attempts == [(1, 1, 8, 8, 8, 8)] * 2
    assert prices(seen[3][0]) == (2, 1, 24, 12, 12, 12)


def test_distinct_goods_and_deferred_delivery_do_not_recount():
    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 1, 8))
        kernel.plan.goods[1].add(Fill(3, 4, 3, 2, 12))
        return 10

    def due(orders):
        ids = [o.order_id for o in orders]
        mi = kernel.mi
        if kernel.tick == 2:
            assert prices(mi.goods[2]) == (1, 1, 8, 8, 8, 8)
            assert prices(mi.goods[3]) == (2, 1, 24, 12, 12, 12)
        return ids

    w = world(holdings=[(3, 2, 1), (3, 3, 2), (4, 0, 32)])
    runner, seen = start(w, good=3, allocate=allocate, order_due=due)
    reports = runner.run(6)
    assert len(reports[4]["cleared_past"]) == 1
    assert prices(seen[6][0]) == (0, 0, 0, None, None, None)


def test_wide_window_uses_checked_i128_and_stops_on_overflow():
    n = 2**63 - 1

    def allocate():
        for tick, (seller, buyer) in enumerate([(3, 4), (5, 6), (8, 7)], 1):
            kernel.plan.goods[tick].add(Fill(seller, buyer, 2, n, n))
        return 10

    w = world(precision=19, holdings=[(3, 2, n), (5, 2, n), (8, 2, n), (4, 0, n)],
              households={6: (1, n), 7: (1, n)})
    runner, seen = start(w, period=3, allocate=allocate)
    runner.run(2)
    # 两笔的加权分子仍在 i128 内，第三笔加入后溢出。
    with pytest.raises((ValueError, OverflowError), match="溢出"):
        runner.step()
    assert_failed(runner)
    assert prices(seen[3][0]) == (2 * n, 2, 2 * round(Fraction(n * n, 10**19)), n, n, n)
