"""场景 3。只通过用户 market、准入观察和轮末状态验收。"""
import json

import pytest

if __name__ == "__main__":
    import sys
    from pathlib import Path

    # 直接计时时只有当前脚本目录在搜索路径上。
    here = Path(__file__).resolve()
    sys.path[:0] = [str(here.parents[1]), str(here.parents[3])]

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide as scope, kernel
from ese_fixtures.market_fixture import switch_engine
from ese_fixtures.business import ask, bid, orders
from tools.fixtures.business import world
from driver.tick_runner import Fill, Listing, TickRunner


def forbidden(*args):
    pytest.fail("不应自动定价、定息或提前送审")


@pytest.mark.parametrize("bad", [{}, {"market": None}, {"market": 1}])
def test_required_market_at_start_restore_and_failed_replacement(bad, tmp_path):
    with pytest.raises(ValueError, match="market"):
        TickRunner(world(), bad, mode="market", runtime="hot", reports=True)

    seen = []

    def decide(c, plan):
        if c.self_["entity_id"] == 3:
            plan.goods_orders[2].append(ask(3, 2, 1, 7))
        return plan, 30

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        seen.append((kernel.tick, [o["quantity"] for o in goods]))
        return [], [], []

    runner = TickRunner(world(), dict(market=market, decide=decide), mode="market", runtime="hot", reports=True)
    runner.step()
    with pytest.raises(ValueError, match="market"):
        TickRunner.load(runner.save(1, tmp_path / "checkpoint"), bad)
    original, before = runner.policy, runner.engine.snapshot()
    with pytest.raises(ValueError, match="market"):
        runner.mount(bad, "bad")
    assert runner.policy is original and runner.engine.snapshot() == before
    runner.step()
    assert seen == [(1, []), (2, [1])]


@pytest.mark.parametrize("bad", [{}, {"market": None}])
def test_failed_switch_back_keeps_allocate_schedule(bad):
    calls = []

    def allocate():
        plan = kernel.plan
        calls.append(kernel.tick)
        plan.goods[2].append(Fill(3, 4, 2, 1, 7))
        return 30

    runner = TickRunner(world(holdings=[(3, 2, 1), (4, 0, 7)]),
                        dict(allocate=allocate, admit=lambda f: True), mode="allocate", runtime="hot", reports=True)
    runner.step()
    original, before = runner.policy, runner.engine.snapshot()
    with pytest.raises(ValueError, match="market"):
        switch_engine(runner, bad, "bad", allocate_mode=False)
    assert runner.policy is original and runner.engine.snapshot() == before
    assert runner.step()["accepted"][0]["price"] == 7 and calls == [1]


def test_expired_cancelled_new_and_live_orders_only():
    seen = []

    def decide(c, plan):
        if c.self_["entity_id"] == 3:
            if c.t == 1:
                for expires in (2, 5, 3):
                    plan.goods_orders[1].append(Listing(2, 1, 2, 3, expires, seller_id=3))
            if c.t == 2:
                assert [o["order_id"] for o in c.self_["orders"]] == [1, 2]
                plan.goods_orders[2].append(Listing(2, 1, 2, 3, 3, seller_id=3))
                plan.cancels[2].append(entity_id=3, order_id=1)
        return plan, 1

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        assert loans == labor == ()
        seen.append((kernel.tick, [(o["order_id"], o["created_at"]) for o in goods]))
        for o in goods:
            assert set(o) == {"order_id", "seller_id", "buyer_id", "good_id", "quantity",
                              "min_price", "max_price", "created_at", "deleted_at", "status"}
            assert o["status"] == "挂单" and o["deleted_at"] > kernel.tick
        return (), (), ()

    runner = TickRunner(world(), dict(decide=decide, market=market), mode="market", runtime="hot", reports=True)
    assert [r["expired"] for r in runner.run(3)] == [0, 1, 2]
    assert seen == [(1, [(0, 1), (1, 1), (2, 1)]), (2, [(2, 1), (3, 2)]), (3, [])]


@pytest.mark.parametrize("change", [
    {"ask_order": 99}, {"bid_order": 99}, {"ask_order": 1}, {"bid_order": 0},
    {"ask_order": 1, "bid_order": 0}, {"good_id": 72}, {"seller_id": 5}, {"buyer_id": 3},
    {"seller_id": 0}, {"buyer_id": 0}, {"qty": 0}, {"qty": -1}, {"qty": 7},
    {"price": 9}, {"price": 21}, {"price": None}, {"price": True}, {"price": 10.0},
    {"ask_order": False}, {"bid_order": 2**64}, {"qty": 2**63}, {"duration": 1},
    {"exempt": True}, "price", "ask_order", "bid_order",
])
def test_invalid_last_fill_never_reaches_admission_and_fresh_run_reproduces_ids(make, change):
    attempts = []

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        attempts.append([o["order_id"] for o in goods])
        first = Fill(3, 4, 71, 4, 10, ask_order=0, bid_order=1)
        last = dict(first, qty=6, price=20)
        if len(attempts) == 1:
            if isinstance(change, str):
                del last[change]
            else:
                last.update(change)
        return [first, last], [], []

    runner = make(market=market, admit=lambda f: len(attempts) == 2 or forbidden())
    with pytest.raises(ValueError):
        runner.step()
    assert_failed(runner)
    runner = make(market=market, admit=lambda f: len(attempts) == 2 or forbidden())
    assert [f["price"] for f in runner.step()["accepted"]] == [10, 20]
    assert attempts == [[0, 1], [0, 1]]


@pytest.mark.parametrize("case", ["category", "other_good", "same_side", "disjoint",
                                  "ask_total", "bid_total", "last_group"])
def test_source_and_running_totals(case):
    decide = orders({3: [ask(3, 2, 4, 5), ask(3, 3, 4, 5), ask(3, 2, 4, 5)],
                     4: [bid(4, 2, 4, 5), bid(4, 2, 4, 6), bid(4, 2, 4, 5)]})
    first = Fill(3, 4, 2, 3, 5, ask_order=0, bid_order=3)
    last = dict(first, qty=2)
    last.update({"other_good": dict(ask_order=1, bid_order=5),
                 "same_side": dict(ask_order=2, bid_order=0),
                 "disjoint": dict(ask_order=2, bid_order=4),
                 "ask_total": dict(bid_order=5), "bid_total": dict(ask_order=2)}.get(case, {}))
    output = {"category": ([], [first], []), "last_group": ([first], [], [first])}.get(
        case, ([first, last], [], []))
    runner = TickRunner(world(), dict(decide=decide, market=lambda *_: output, admit=forbidden), mode="market", runtime="hot", reports=True)
    with pytest.raises(ValueError):
        runner.step()
    assert_failed(runner)


@pytest.mark.parametrize("change", [{"qty": 3}, {"duration": 2}, {"duration": 0},
                                     {"price": 9}, {"price": 13}, "missing", "too_long"])
def test_cash_requires_entire_principal_term_and_rate_intersection(change):
    decide = orders({3: [Listing(0, 5, 8, 12, 3, seller_id=3, duration=3)],
                     4: [Listing(0, 4, 10, 14, 5, buyer_id=4, duration=4 if change == "too_long" else 3)]})
    loan = Fill(3, 4, 0, 4, 10, 3, ask_order=0, bid_order=1)
    if change == "missing":
        del loan["duration"]
    elif change == "too_long":
        loan["duration"] = 4
    else:
        loan.update(change)
    runner = TickRunner(world(), dict(decide=decide, market=lambda *_: ([], [loan], []), admit=forbidden), mode="market", runtime="hot", reports=True)
    with pytest.raises(ValueError):
        runner.step()
    assert_failed(runner)


@pytest.mark.parametrize("employer,price", [(4, 6), (4, 7), (5, 9)])
def test_labor_fixed_wage_and_household_range(employer, price):
    decide = orders({4: [bid(4, 1, 2, 0)], 5: [bid(5, 1, 2, 0)],
                     6: [Listing(1, 2, 5, 8, 5, seller_id=6)]})

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        assert [(o["min_wage"], o["max_wage"]) for o in labor] == [(6, 6), (9, 9), (5, 8)]
        assert all("duration" not in o for o in labor)
        return [], [], [Fill(6, employer, 1, 1, price, ask_order=2, bid_order=employer - 4)]

    w = world(enterprises={4: ([3], 6), 5: ([3], 9)})
    valid = employer == 4 and price == 6
    runner = TickRunner(w, dict(decide=decide, market=market, admit=lambda _: valid or forbidden()), mode="market", runtime="hot", reports=True)
    if valid:
        assert runner.step()["accepted"][0]["price"] == 6
        assert json.loads(runner.engine.snapshot())["business"]["employment"] == {"4": {"6": 1}}
    else:
        with pytest.raises(ValueError):
            runner.step()
        assert_failed(runner)


def test_only_requested_fills_in_user_order_no_repricing_or_reservations(make):
    seen = []

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        seen.append((kernel.tick, dict(kernel.mi), [o["quantity"] for o in goods]))
        if kernel.tick == 1:
            return [Fill(3, 4, 71, q, p, ask_order=0, bid_order=1)
                    for q, p in [(2, 19), (3, 11), (4, 13)]], [], []
        return [], [], []

    runner = make(market=market, pricing=forbidden, lending=forbidden,
                  admit=lambda f: f["price"] != 11)
    first, second = runner.run(2)
    assert [f["price"] for f in first["accepted"]] == [19, 13]
    assert first["proposed"] == 3 and second["proposed"] == 0
    # 成交均价按数量加权，(2 × 19 + 4 × 13) / 6 = 15。
    assert seen == [(1, {71: 1}, [10, 10]), (2, {71: 15}, [4, 4])]
    assert runner.ledger_of(3)[71]["hold"] == 14
    assert runner.ledger_of(4)[0]["hold"] == 110


def test_direct_trade_keeps_priority_and_does_not_enter_market():
    @scope(labels=[1], mode="once")
    def group(subjects, plan):
        plan.goods[1].append(Fill(3, 4, 2, 1, 5))
        plan.goods_orders[1].append(ask(3, 2, 1, 6))
        plan.goods_orders[1].append(bid(4, 2, 1, 6))
        return plan, 30

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        assert [o["order_id"] for o in goods] == [0, 1] and not loans and not labor
        return [Fill(3, 4, 2, 1, 6, ask_order=0, bid_order=1)], [], []

    w = world(labels={3: [1], 4: [1]}, holdings=[(3, 2, 1), (4, 0, 11)])
    runner = TickRunner(w, dict(decide=group, market=market, admit=lambda f: True), mode="market", runtime="hot", reports=True)
    report = runner.step()
    assert report["proposed"] == 2 and [f["price"] for f in report["accepted"]] == [5]
    assert [o["qty"] for o in json.loads(runner.engine.snapshot())["book"]["orders"]] == [1, 1]


def test_binding_rejects_missing_entry_even_without_driver(make):
    class Invalid:
        allocate_mode = False

    runner = make()
    before = runner.engine.snapshot()
    with pytest.raises(ValueError, match="market"):
        runner.engine.mount(Invalid(), "bad")
    assert runner.engine.snapshot() == before
    assert runner.step()["proposed"] == 1


def test_cannot_reuse_filled_source_even_while_invoice_is_pending(make):
    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        if kernel.tick == 2:
            assert goods == ()
        return [Fill(3, 4, 71, 10, 15, ask_order=0, bid_order=1)], [], []

    runner = make(duration=3, market=market)
    assert runner.step()["accepted"][0]["order_id"] == 2
    with pytest.raises(ValueError, match="market"):
        runner.step()
    assert_failed(runner)


def test_order_pool_lazy_views_keep_stage_identity_after_partial_fill(make):
    previous = []

    def market():
        rows = kernel.orders.goods
        assert rows is kernel.orders.goods and rows[-1] is rows[1]
        assert tuple(rows) == rows[:] and tuple(reversed(rows)) == rows[::-1]
        assert len(rows) == 2 and rows[0] is rows[0]
        with pytest.raises(IndexError):
            _ = rows[-3]
        with pytest.raises(IndexError):
            _ = rows[2]
        if previous:
            with pytest.raises(PermissionError):
                kernel.pricing(rows[-1], previous[0][0])
            assert [o["quantity"] for o in previous[0]] == [10, 10]
            assert [o["quantity"] for o in rows] == [6, 6]
            return [], [], []
        previous.append(rows)
        return [Fill(3, 4, 71, 4, 15, ask_order=0, bid_order=1)], [], []

    r = make(market=market)
    r.policy._plan_type = forbidden
    r.run(2)
    assert [o["quantity"] for o in previous[0]] == [10, 10]


def _exercise_default_quotes(pairs):
    from time import perf_counter

    @scope(labels=[1], mode="once")
    def group(subjects, plan):
        for k, good in enumerate((2, 0)):
            batch = (plan.goods_orders if good else plan.loan_orders)[1]
            terms = {} if good else dict(duration=5)
            for _ in range(k, pairs, 2):
                batch.add(good_id=good, qty=1, price_min=8, price_max=13,
                          seller_id=3, deleted_at=8, **terms)
                batch.add(good_id=good, qty=1, price_min=8, price_max=13,
                          buyer_id=4, deleted_at=8, **terms)
        return plan, 30

    trials = []

    def market():
        for rows, quote in [(kernel.orders.goods, kernel.pricing), (kernel.orders.loans, kernel.lending)]:
            for i in range(0, len(rows), 2):
                assert quote(rows[i+1], rows[i]) == 10
            trials.append(len(rows) // 2)
        return [], [], []

    w = world(labels={3: [1], 4: [1]})
    runner = TickRunner(w, dict(decide=group, market=market), seed=42, mode="market",
                        runtime="hot", reports=False, hashes=False)
    # 默认报价必须在构造定价函数参数前短路。
    runner.policy._quote = forbidden
    start = perf_counter()
    runner.step()
    assert sum(trials) == pairs
    return perf_counter() - start


def test_order_pool_default_quotes_do_not_construct_subject_arguments():
    _exercise_default_quotes(8)


@pytest.mark.parametrize("second", [40, 41, 100])
def test_matching_balance_and_executed_order_balance(second):
    decide = orders({3: [ask(3, 2, 100, 1)], 4: [bid(4, 2, 60, 1)], 5: [bid(5, 2, second, 1)]})
    admitted, remaining = [], []

    def market():
        seller, a, b = kernel.orders.goods
        left = seller["quantity"]
        fills = []
        for buyer in (a, b):
            price = kernel.pricing(buyer, seller)
            if price is None:
                continue
            # Intentionally submit 41 in the overflow case. The kernel must
            # check the whole batch before the bank receives the first fill.
            qty = buyer["quantity"]
            fills.append(Fill(3, buyer["buyer_id"], 2, qty, price,
                              ask_order=seller["order_id"], bid_order=buyer["order_id"]))
            left -= qty
            remaining.append((left, seller["quantity"]))
        return fills, [], []

    def admit(fill):
        admitted.append(fill["qty"])
        return fill["buyer_id"] == 5

    def pricing(buyer, seller):
        return None if second == 100 and buyer["entity_id"] == 4 else 0

    data = world(holdings=[(3, 2, 100), (4, 0, 100), (5, 0, 100)])
    policy = dict(decide=decide, market=market, admit=admit, pricing=pricing)
    runner = TickRunner(data, policy, mode="market", runtime="hot", reports=True)
    if second == 41:
        with pytest.raises(ValueError, match="匹配剩余量"):
            runner.step()
        assert not admitted
        assert_failed(runner)
        return
    report = runner.step()
    assert [row["qty"] for row in report["accepted"]] == [second]
    rows = json.loads(runner.engine.snapshot())["book"]["orders"]
    assert [o["qty"] for o in rows if o["order_id"] == 0] == ([60] if second == 40 else [])
    assert remaining == ([(40, 100), (0, 100)] if second == 40 else [(0, 100)])
    assert admitted == ([60, 40] if second == 40 else [100])


if __name__ == "__main__":
    print(f"default_pairs=50000 elapsed={_exercise_default_quotes(50_000):.6f}s")
