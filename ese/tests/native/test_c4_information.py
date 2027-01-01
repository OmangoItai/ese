"""C4 §7。用同一个原生程序复核发布窗口，并逐轮从存档恢复。"""
from inspect import getsource
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from ese.compiler.adapter import build_native
from driver.ese_driver import decide, kernel
from tools.fixtures.business import world
from ese_fixtures.information import BOOK
from ese_fixtures.native import execute
from driver.tick_runner import Fill, RegulateDecl, TickRunner, build_world


def scenario():
    # 用商品 3 的初始报价区分样本，后续由政府公告保留编号。
    return kernel.mi[3] if kernel.tick == 1 else kernel.gov["scenario"]


def books(plan):
    for quantity, price in [(6, 3), (7, 10)]:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=quantity, price_min=price,
                                 price_max=price, deleted_at=10)
        plan.loan_orders[1].add(seller_id=3, good_id=0, qty=quantity, price_min=price,
                                price_max=price, duration=10, deleted_at=10)
    for quantity, wage in [(6, 5), (7, 10)]:
        plan.labor_orders[1].add(seller_id=6, good_id=1, qty=quantity, price_min=wage,
                                 price_max=wage, deleted_at=10)
    for t, qty in [(1, 2), (2, 3)]:
        plan.goods_orders[t].add(buyer_id=4, good_id=2, qty=qty, price_min=3, price_max=3, deleted_at=10)
        plan.loan_orders[t].add(buyer_id=4, good_id=0, qty=qty, price_min=3, price_max=3,
                                duration=1, deleted_at=10)
        plan.labor_orders[t].add(buyer_id=4, good_id=1, qty=qty, price_min=5, price_max=5, deleted_at=10)
    plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=3)
    plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=1, price=3, duration=2)
    plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)


def schedule(plan):
    n = scenario()
    if n == 2 or n == 3:
        plan.goods_orders[n].add(seller_id=3, good_id=2, qty=1, price_min=8, price_max=8, deleted_at=10)
        plan.goods_orders[n].add(buyer_id=4, good_id=2, qty=1, price_min=8, price_max=8, deleted_at=10)
        plan.goods[8].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=99)
        plan.goods[8].add(seller_id=3, buyer_id=4, good_id=2, qty=4, price=1)
        plan.goods[9].add(seller_id=3, buyer_id=4, good_id=2, qty=3, price=12)
    elif n == 4 or n == 5:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=10000, duration=2 if n == 4 else 1)
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=300 if n == 4 else 100,
                          price=30000, duration=6 if n == 4 else 2)
    elif n == 6:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=20, price=0, duration=1)
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=25000, duration=2)
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)
    elif n == 7:
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=4)
        plan.employment[1].add(seller_id=7, buyer_id=5, good_id=1, qty=3, price=8)
        plan.production[1].add(entity_id=5, recipe=8, batches=1)
        plan.layoffs[2].add(entity_id=4, count=10)
    elif n == 8:
        books(plan)
    elif n == 9:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=2, price_min=8, price_max=8, deleted_at=10)
        plan.goods_orders[1].add(buyer_id=4, good_id=2, qty=1, price_min=8, price_max=8, deleted_at=10)
    elif n == 10:
        plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=8)
        plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=2, price=12)
    elif n == 11:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=0, duration=1)
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=3, price=5)
        plan.goods_orders[1].add(seller_id=5, good_id=3, qty=1, price_min=10, price_max=10, deleted_at=10)
        plan.goods_orders[1].add(buyer_id=4, good_id=3, qty=1, price_min=10, price_max=10, deleted_at=10)
    elif n == 12:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=1000000, price=10000, duration=4)
        plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=100000, price=10)
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mode == "allocate":
        if scenario() in [9, 12]:
            t = kernel.tick
            plan.goods_orders[t].add(seller_id=3, good_id=2, qty=100, price_min=0, price_max=12, deleted_at=10)
            plan.loan_orders[t].add(buyer_id=4, good_id=0, qty=20, price_min=0, price_max=3,
                                    duration=1, deleted_at=10)
            plan.labor_orders[t].add(seller_id=6, good_id=1, qty=1, price_min=5, price_max=8, deleted_at=10)
        return plan, 30
    if kernel.tick == 1:
        schedule(plan)
        return plan, 1 if scenario() == 8 else 30
    if kernel.tick == 2 and scenario() == 8:
        for entity in [3, 6]:
            for row in subjects[entity]["orders"]:
                field = ["principal", "headcount", "quantity"][row["good_id"]]
                if row[field] == 7:
                    plan.cancels[2].add(entity_id=entity, order_id=row["order_id"])
    return plan, 30


def published():
    g = kernel.gi
    cash = 0
    stock = 0
    for e in g.entities:
        cash += g.entities[e].cash
        stock += g.entities[e].inventory[2]
    if (g.tick != kernel.tick - 1 or cash != g.total("cash")
            or stock != g.total("inventory", good_id=2)):
        return False
    if scenario() != 11 or kernel.tick == 1:
        return True
    if kernel.tick == 2:
        return (g.entities[4].cash == 190 and not g.enterprises[5].bankrupt
                and g.enterprises[4].capacity[8] == 2 and 3 in g.enterprises[4].products
                and g.recipes[8].inputs[2] == 2 and g.debts[0].due_tick == 2
                and g.debts[0].outstanding == 100 and len(g.transit) == 1
                and kernel.mi.goods[3].price_avg == 10 and kernel.mi.goods[2].volume == 0)
    return (not g.transit and not g.debts and g.entities[4].cash == 80
            and g.enterprises[5].bankrupt and g.entities[4].inventory[3] == 1
            and g.enterprises[4].occupied == 3 and g.production[4][0].due_tick == 5
            and kernel.mi.goods[2].turnover == 10)


def regulate():
    return RegulateDecl(gov_next={"scenario": scenario() if published() else -1})


def pair(rows, field, price, duration):
    fills = []
    for ask in rows:
        for bid in rows:
            if ask["seller_id"] and bid["buyer_id"] and ask[price] == bid[price]:
                fills.append(Fill(ask["seller_id"], bid["buyer_id"], ask["good_id"], bid[field],
                                  ask[price], duration, ask_order=ask["order_id"], bid_order=bid["order_id"]))
    return fills


def market():
    if not published():
        return None
    if kernel.tick == 1 and scenario() in [9, 11]:
        kernel.switch("allocate", pending="keep")
    return (pair(kernel.orders.goods, "quantity", "min_price", None),
            pair(kernel.orders.loans, "principal", "min_rate", 1),
            pair(kernel.orders.labor, "headcount", "min_wage", None))


def allocate():
    if not published():
        return 0
    if scenario() in [9, 12]:
        if (kernel.orders.goods[0]["quantity"] != 100 or kernel.orders.loans[0]["principal"] != 20
                or kernel.orders.labor[0]["headcount"] != 1):
            return 0
    if kernel.tick == 1:
        schedule(kernel.plan)
    elif scenario() in [9, 11]:
        if scenario() == 9:
            kernel.plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=12)
        else:
            kernel.plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=2, price=5)
            kernel.plan.production[2].add(entity_id=4, recipe=8, batches=3)
        kernel.switch("market", pending="keep")
    return 30


def admit(fill):
    return published() and fill["price"] != 99


def declare_bankruptcy(cases):
    if published() and kernel.tick == 2 and scenario() in [7, 11]:
        return [5]
    return []


def order_due(orders):
    ids = []
    for order in orders:
        ids.append(order.order_id)
    if "reject" in kernel.gov and ids and ids[0] not in kernel.gi.transit:
        return []
    return ids if published() else []


def order_debts(debts):
    payments = []
    if published():
        for debt in debts:
            amount = debt.outstanding
            if scenario() == 6 and kernel.tick < 4:
                amount = 60 if amount == 105 else 0
            payments.append((debt.id, min(amount, debt.cash)))
    return payments


POLICY = dict(decide=group, market=market, allocate=allocate, regulate=regulate, admit=admit,
              declare_bankruptcy=declare_bankruptcy, order_due=order_due, order_debts=order_debts)
SOURCE = "from ese import decide, kernel, RegulateDecl, Fill\n" + "\n".join(
    getsource(fn) for fn in (scenario, books, schedule, published, pair, *POLICY.values()))


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_native(SOURCE, tmp_path_factory.mktemp("c4-information"))


def retry_from_failure(binary, initial, mode, path):
    # 只给失败分支加一轮公告，使旧货交付正常而当轮新货交付失败。
    def reject():
        return RegulateDecl(gov_next={"scenario": scenario(), "reject": 1})

    first = TickRunner({"path": initial}, dict(POLICY, regulate=reject), mode=mode, runtime="hot", seed=42)
    first.step()
    saved = first.save(1, path / "rejected")
    before = saved.read_bytes()
    hot = TickRunner.load(saved, POLICY)
    with pytest.raises(ValueError, match="order_due"):
        hot.step()
    assert_failed(hot)
    output = path / "failed"
    error = execute(binary, "--load", saved, "--ticks", 1, "--save", output, fail=True)
    assert "order_due" in error and not output.exists() and saved.read_bytes() == before
    # 从同一份存档替换错误的交付策略。公告在第二轮末被正常发布覆盖。
    fixed = TickRunner.load(saved, dict(POLICY, order_due=lambda orders: [o.order_id for o in orders]))
    fixed.step()
    return fixed.engine.snapshot().encode()


def compare(binary, path, mode, number, ticks, *, period=1, mi=0, gi=0, retry=False, **options):
    definition = world(labels={e: [1] for e in range(3, 9)}, initial_mi={2: 1, 3: number}, **options)
    initial = path / "initial.bin"
    build_world(definition).write(str(initial))
    hot = TickRunner({"path": initial}, POLICY, mode=mode, runtime="hot", mi_period=period,
                     mi_noise=mi, gi_noise=gi, seed=42, check=True)
    initial_cash = json.loads(hot.engine.snapshot())["gi"]["entities"]["3"]["cash"]
    start = ["--world", initial, "--mode", mode, "--seed", 42, "--mi-period", period,
             "--mi-noise", mi, "--gi-noise", gi]
    states = []
    for t in range(1, ticks + 1):
        hot.step()
        end = path / str(t)
        execute(binary, *start, "--ticks", 1, "--save", end)
        assert end.read_bytes() == hot.engine.snapshot().encode()
        if retry and t == 2:
            assert retry_from_failure(binary, initial, mode, path) == end.read_bytes()
        state = json.loads(end.read_bytes())
        assert state["gov"]["scenario"] == number
        states.append(state)
        start = ["--load", end]
    if gi:
        # 3 先放款再收同额货款。余额没有净变动，噪声沿用初始发布值。
        assert states[0]["gi"]["entities"]["3"]["cash"] == initial_cash
    return states


def flow(s):
    row = s["market"]["goods"]["2"]
    return tuple(row[k] for k in ("volume", "trades", "turnover", "price_avg", "price_low", "price_high"))


@pytest.mark.parametrize("first,expected", [(2, (3, 1, 36, 12, 12, 12)), (3, (4, 2, 44, 11, 8, 12))])
def test_window_boundary(binary, tmp_path, first, expected):
    states = compare(binary, tmp_path, "market", first, 9, period=7, holdings=[(3, 2, 4), (4, 0, 200)])
    assert flow(states[0]) == (0, 0, 0, None, None, None)
    assert flow(states[7]) == (1, 1, 8, 8, 8, 8)
    assert flow(states[8]) == expected


@pytest.mark.parametrize("mode", ["market", "allocate"])
@pytest.mark.parametrize("number,volume,rate,term", [(4, 400, 25000, [5, 1]), (5, 200, 20000, [3, 2])])
def test_weighted_loans(binary, tmp_path, mode, number, volume, rate, term):
    state, = compare(binary, tmp_path, mode, number, 1, holdings=[(3, 0, 400)])
    row = state["market"]["loans"]
    assert (row["volume"], row["trades"], row["duration_avg"]) == (volume, 2, term)
    assert (row["rate_low"], row["rate_high"], row["rate_avg"]) == (10000, 30000, rate)


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_original_maturity_and_payroll(binary, tmp_path, mode):
    states = compare(binary, tmp_path, mode, 6, 4, holdings=[(3, 0, 120), (4, 0, 100)])
    rows = [s["market"]["loans"] for s in states]
    assert [(r["due_amount"], r["default_amount"], r["defaults"]) for r in rows] == [
        (0, 0, 0), (20, 20, 1), (105, 45, 1), (0, 0, 0)]


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_wages_and_releases(binary, tmp_path, mode):
    states = compare(binary, tmp_path, mode, 7, 4, enterprises={4: ([3], 4), 5: ([3], 8)},
                     households={6: (1, 0), 7: (3, 0)}, recipes={8: ({}, {3: 1}, 1, 2)})
    rows = [s["market"]["labor"] for s in states]
    assert tuple(rows[0][k] for k in ("trades", "wage_avg", "wage_low", "wage_high")) == (2, 7, 4, 8)
    assert [(r["volume"], r["layoffs"]) for r in rows] == [(4, 0), (0, 3), (0, 1), (0, 0)]


def rows(s):
    m = s["market"]
    return m["goods"]["2"], m["loans"], m["labor"]


def book(row):
    return tuple(row[k] for k in BOOK)


def test_book_samplings(binary, tmp_path):
    a, b, c = compare(binary, tmp_path, "market", 8, 3, period=7, pay_period=10,
                      holdings=[(3, 0, 6), (3, 2, 6), (4, 0, 20)], households={6: (6, 0), 7: (1, 0)})
    for first, second, last in zip(rows(a), rows(b), rows(c)):
        assert (book(first), first["volume"], first["trades"]) == ((2, 13, 0, 11), 3, 2)
        assert (book(second), second["volume"], second["trades"]) == ((3, 4, 0, 1), 6, 3)
        assert book(last) == (0, 1, 0, 1)


def test_sampling_after_switch(binary, tmp_path):
    a, b, c = compare(binary, tmp_path, "market", 9, 3, period=7, holdings=[(3, 2, 2), (4, 0, 20)])
    assert book(rows(a)[0]) == (1, 2, 0, 1)
    assert flow(a) == (1, 1, 8, 8, 8, 8)
    assert flow(b) == flow(c) == (2, 2, 20, 10, 8, 12)
    assert all(book(row) == (None,) * 4 for row in rows(b))
    assert all(book(row) == (0,) * 4 for row in rows(c))
    assert [o["qty"] for o in b["book"]["orders"]] == [100, 20, 1]
    assert not c["book"]["orders"]


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_outgoing_after_retry(binary, tmp_path, mode):
    a, b = compare(binary, tmp_path, mode, 10, 2, holdings=[(3, 2, 3), (4, 0, 32)], retry=True)
    assert flow(a) == (1, 1, 8, 8, 8, 8) and flow(b) == (2, 1, 24, 12, 12, 12)


def test_same_publication_across_callbacks(binary, tmp_path):
    a, b, _ = compare(binary, tmp_path, "market", 11, 3, retry=True, goods=[(2, [], 0), (3, [], 1)],
                      holdings=[(3, 0, 100), (3, 2, 2), (4, 2, 4), (4, 0, 100), (5, 0, 10), (5, 3, 3)],
                      households={6: (4, 0), 7: (1, 0)}, pay_period=10)
    assert a["gi"]["entities"]["4"]["cash"] == 190
    assert b["gi"]["entities"]["4"]["cash"] == 80 and b["gi"]["enterprises"]["5"]["bankrupt"]
    assert flow(b) == (2, 1, 10, 5, 5, 5)


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_independent_noise_and_retained_contributions(binary, tmp_path, mode):
    def trace(mi, gi):
        return compare(binary, tmp_path, mode, 12, 3, period=2, pay_period=10, mi=mi, gi=gi,
                       holdings=[(3, 0, 1000000), (3, 2, 100000), (4, 0, 2000000)])

    exact = trace(0, 0)
    noisy = trace("0.05", "0.05")
    for mi, gi, expected_mi, expected_gi in [("0.05", 0, noisy, exact), (0, "0.05", exact, noisy)]:
        for actual, m, g in zip(trace(mi, gi), expected_mi, expected_gi):
            assert actual["market"] == m["market"] and actual["gi"] == g["gi"]
    a, b, c = noisy
    assert a["gi"] != exact[0]["gi"] and a["market"] != exact[0]["market"]
    assert a["market"] == b["market"] and flow(c) == (0, 0, 0, None, None, None)
    assert 95000 <= flow(a)[0] <= 105000 and 9500 <= rows(a)[1]["rate_avg"] <= 10500
    assert rows(a)[2]["trades"] == 1 and rows(a)[2]["volume"] >= 1
    assert a["gi"]["entities"] == b["gi"]["entities"]
