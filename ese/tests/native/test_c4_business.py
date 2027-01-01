"""C4 §§4–5. Exercise the same declarations on both sides of the native bridge."""
from inspect import getsource
import json
import warnings

import pytest

from driver.ese_driver import decide, kernel
from tools.fixtures.business import world
from ese_fixtures.native import build_debug_native, execute
from driver.tick_runner import Auction, Fill, RegulateDecl, TickRunner, build_world


def credit_market(plan):
    plan.loan_orders[1].add(seller_id=3, good_id=0, qty=10000, price_min=0, price_max=0,
                            duration=10, deleted_at=4)
    for t, borrower, amount in [(1, 4, 2000), (1, 5, 5000), (2, 4, 3000)]:
        plan.loan_orders[t].add(buyer_id=borrower, good_id=0, qty=amount, price_min=0,
                                price_max=0, duration=10, deleted_at=4)
    # Neither seller alone can lend 5000. The next bid exceeds both term limits.
    for seller in [4, 5]:
        plan.loan_orders[3].add(seller_id=seller, good_id=0, qty=3000, price_min=0,
                                price_max=0, duration=10, deleted_at=4)
    for amount, term in [(5000, 10), (100, 11), (50, 10)]:
        plan.loan_orders[3].add(buyer_id=8, good_id=0, qty=amount, price_min=0,
                                price_max=0, duration=term, deleted_at=4)
    plan.employment[3].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)
    plan.loan_orders[1].add(seller_id=3, good_id=0, qty=150, price_min=5000, price_max=5000,
                            duration=10, deleted_at=9)
    plan.loan_orders[7].add(buyer_id=8, good_id=0, qty=100, price_min=5000, price_max=5000,
                            duration=10, deleted_at=9)


def market():
    loans = []
    used = []
    for ask in kernel.orders.loans:
        if not ask["seller_id"]:
            continue
        left = ask["principal"]
        for bid in kernel.orders.loans:
            if (bid["buyer_id"] and bid["order_id"] not in used and bid["principal"] <= left
                    and bid["duration"] <= ask["duration"] and bid["max_rate"] == ask["min_rate"]):
                loans.append(Fill(ask["seller_id"], bid["buyer_id"], 0, bid["principal"],
                                  ask["min_rate"], bid["duration"], ask_order=ask["order_id"],
                                  bid_order=bid["order_id"]))
                used.append(bid["order_id"])
                left -= bid["principal"]
    return [], loans, []


def admit(fill):
    return fill["good_id"] != 0 or fill["qty"] != 50


def mixed(plan):
    plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=0, duration=1)
    plan.loans[1].add(seller_id=3, buyer_id=5, good_id=0, qty=100, price=0, duration=1)
    plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)
    plan.goods[1].add(seller_id=8, buyer_id=4, good_id=2, qty=2, price=50)
    plan.goods[1].add(seller_id=4, buyer_id=5, good_id=3, qty=1, price=72)
    plan.production[1].add(entity_id=4, recipe=8, batches=3)


def payroll(plan):
    plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=0, duration=3)
    plan.goods[1].add(seller_id=8, buyer_id=4, good_id=2, qty=5, price=20)
    plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=7)
    plan.employment[1].add(seller_id=6, buyer_id=5, good_id=1, qty=1, price=12)
    for tick in [2, 3]:
        plan.employment[tick].add(seller_id=6, buyer_id=4, good_id=1, qty=2, price=7)
    plan.layoffs[3].add(entity_id=5, count=1)
    plan.goods[3].add(seller_id=4, buyer_id=8, good_id=2, qty=1, price=20)
    plan.goods[4].add(seller_id=4, buyer_id=8, good_id=2, qty=4, price=40)


def schedule(plan):
    # Each scenario starts with a distinct reference price. Submit once at tick 1.
    if kernel.mi[2] == 1:
        credit_market(plan)
    elif kernel.mi[2] == 50:
        mixed(plan)
    elif kernel.mi[2] == 20:
        payroll(plan)
    else:
        for home in [6, 7]:
            plan.employment[1].add(seller_id=home, buyer_id=4, good_id=1, qty=50, price=5)
        plan.production[1].add(entity_id=4, recipe=8, batches=1)
        for count in [100, 7]:
            plan.layoffs[2].add(entity_id=4, count=count)


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mode == "market":
        schedule(plan)
    return plan, 30


def allocate():
    schedule(kernel.plan)
    return 30


def regulate():
    return RegulateDecl((1, 5))


def order_debts(debts):
    ids = []
    for debt in debts:
        ids.append(debt.id)
    if kernel.tick == 2 and 0 in ids:
        if debts[0].cash == 65 and debts[1].outstanding == 5:
            return [(1, 5), (0, 60)]
        return []
    if kernel.tick == 4 and 3 in ids:
        return [(1, 7), (3, 9), (0, 0), (4, 12)]
    payments = []
    for debt in debts:
        payments.append((debt.id, min(debt.cash, debt.outstanding)))
    return payments


def declare_bankruptcy(cases):
    if kernel.tick == 2 and 0 in cases[4]["debts"]:
        firm = cases[4]
        if (firm["cash"] == 0 and firm["debts"][0]["outstanding"] == 40
                and firm["inventory"][3] == 3 and not firm["pending_orders"]):
            return [4], [Auction(4, 5, 2, 1, 50)]
    return [], []


STRATEGIES = dict(decide=group, market=market, allocate=allocate, admit=admit,
                  regulate=regulate, order_debts=order_debts, declare_bankruptcy=declare_bankruptcy)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    source = "from ese import Auction, Fill, RegulateDecl, decide, kernel\n"
    source += "\n".join(getsource(fn) for fn in (
        credit_market, mixed, payroll, schedule, *STRATEGIES.values()))
    return build_debug_native(source, tmp_path_factory.mktemp("c4-business"))


def compare(binary, tmp_path, mode, ticks, price, **options):
    definition = world(labels={e: [1] for e in range(3, 9)}, initial_mi={2: price, 3: 72},
                       tax_ratio=(1, 10), **options)
    path = tmp_path / "world.bin"
    build_world(definition).write(str(path))
    hot = TickRunner({"path": path}, STRATEGIES, runtime="hot", mode=mode, seed=42, check=True)
    start = ["--world", path, "--mode", mode, "--seed", 42]
    snapshots, reports = {}, {}
    for tick in range(1, ticks + 1):
        end = tmp_path / f"day{tick}"
        result = execute(binary, *start, "--ticks", 1, "--save", end)
        report, = result["reports"]
        assert report == json.loads(json.dumps(hot.engine.run_tick()))
        assert end.read_bytes() == hot.engine.snapshot().encode()
        snapshots[tick] = json.loads(end.read_bytes())
        reports[tick] = report
        start = ["--load", end]
    return snapshots, reports


def test_lending_splits_term_limits_and_expiry(binary, tmp_path):
    states, reports = compare(binary, tmp_path, "market", 17, 1, pay_period=30,
                              holdings=[(3, 0, 10150), (8, 0, 5)])
    assert [order["qty"] for order in states[1]["book"]["orders"]] == [3000, 150]
    debts = states[2]["business"]["debts"]
    assert [(d["debtor"], d["outstanding"], d["due"]) for d in debts.values()] == [
        (4, 2000, 11), (5, 5000, 11), (4, 3000, 12)]
    assert reports[3]["proposed"] == 2 and len(reports[3]["accepted"]) == 1
    assert states[3]["business"]["employment"] == {"4": {"6": 1}}
    assert states[3]["business"]["debts"] == debts and reports[4]["expired"] == 5
    assert states[6]["gi"]["entities"]["8"]["cash"] == 5
    assert states[7]["gi"]["entities"]["8"]["cash"] == 105
    assert states[7]["book"]["orders"][0]["qty"] == 50
    assert reports[9]["expired"] == 1 and not states[9]["book"]["orders"]
    for t in (7, 9, 16):
        assert states[t]["business"]["debts"]["3"] == dict(
            creditor=3, debtor=8, due=17, outstanding=105, wage=False)
    assert not states[17]["business"]["debts"]
    assert states[17]["gi"]["entities"]["3"]["cash"] == 10155
    assert all(not s["pending"] and s["gi"]["entities"]["2"]["cash"] == 0 for s in states.values())
    assert all(not r["defaults"] for r in reports.values())


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_old_receipt_payroll_default_auction_and_new_tax(binary, tmp_path, mode):
    s, r = compare(binary, tmp_path, mode, 3, 50, goods=[(2, [], 0), (3, [], 1)],
                   holdings=[(3, 0, 100), (4, 3, 1), (5, 0, 122), (8, 2, 2)],
                   pay_period=2, recipes={8: ({2: 1}, {3: 3}, 1, 1)})
    assert len(r[1]["accepted"]) == 4 and r[1]["proposed"] == 5
    assert [(f["tax"], f["due_at"]) for f in r[1]["accepted"][2:]] == [(10, 1), (7, 2)]
    assert r[1]["cleared_now"] == [0] and not r[1]["defaults"]
    assert s[1]["business"]["tasks"][0]["batches"] == 1
    assert r[2]["cleared_past"] == [1] and r[2]["cleared_now"] == [2]
    assert r[2]["accepted"] == [dict(order_id=2, due_at=2, qty=1, price=50, tax=10)]
    assert r[2]["defaults"] == [dict(tick=2, debt_id=0, creditor_id=3, debtor_id=4, default_amount=40)]
    b = s[2]["business"]
    assert b["bankrupt"] == [4] and b["income"] == {"6": 5} and b["next_debt"] == 2
    assert b["debts"]["0"]["outstanding"] == 40 and b["debts"]["0"]["due"] == 2
    assert [s[2]["gi"]["entities"][e]["cash"] for e in ("2", "3", "4", "5")] == [27, 60, 40, 0]
    assert not r[3]["defaults"] and not s[3]["business"]["debts"]
    assert s[3]["gi"]["entities"]["3"]["cash"] == 100


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_cross_firm_capacity_segmented_wages_and_arrears(binary, tmp_path, mode):
    s, r = compare(binary, tmp_path, mode, 5, 20, pay_period=2, households={6: (3, 0), 7: (1, 0)},
                   holdings=[(3, 0, 100), (5, 0, 24), (8, 0, 90), (8, 2, 5)],
                   enterprises={4: ([3], 7), 5: ([3], 12)})
    assert not r[2]["accepted"] and s[2]["business"]["employment"] == {"4": {"6": 1}, "5": {"6": 1}}
    assert s[3]["business"]["employment"] == {"4": {"6": 3}}
    assert s[3]["business"]["debts"]["1"] == dict(creditor=6, debtor=4, due=2, outstanding=7, wage=True)
    b = s[4]["business"]
    assert b["next_debt"] == 5 and b["income"] == {"6": 40}
    assert [(i, d["outstanding"], d["due"]) for i, d in b["debts"].items()] == [
        ("0", 100, 4), ("3", 19, 4)]
    assert [e["default_amount"] for row in r.values() for e in row["defaults"]] == [100]
    assert not s[5]["business"]["debts"] and s[5]["business"]["income"] == {"6": 59}
    assert s[5]["gi"]["entities"]["6"]["cash"] == 59


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_excess_layoffs_preserve_work_in_progress(binary, tmp_path, mode):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        s, r = compare(binary, tmp_path, mode, 4, 2, pay_period=20,
                       households={6: (50, 0), 7: (50, 0)}, recipes={8: ({}, {3: 1}, 40, 3)})
    assert r[2]["layoffs"] == [dict(entity_id=4, requested=q, actual=a) for q, a in [(100, 60), (7, 0)]]
    assert not r[2]["moves"] and not r[3]["layoffs"] and not r[4]["layoffs"]
    assert s[2]["business"]["tasks"][0]["workers"] == 40
    assert sum(s[4]["business"]["employment"]["4"].values()) == 40
    assert s[4]["business"]["outputs"] == {"3": 1}
