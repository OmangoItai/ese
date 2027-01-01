"""Unit conversion is inside the existing permission, edit and submission boundaries."""
from fractions import Fraction
from inspect import getsource
import json
from textwrap import dedent

import pytest

from ese.compiler import CompileError
from ese.compiler.adapter import generate_native
from ese.units import UnitError, snapshot
from driver.ese_driver import decide, interrupt, kernel
from ese_fixtures.failure_fixture import assert_failed
from tools.fixtures.interchange import MARKET_CHECKPOINT, admit, hot, market, market_world
from ese_fixtures.native import compile_strategies, execute
from driver.tick_runner import Fill, TickRunner, TransferAsset, WriteOff, build_world


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return tmp_path_factory.mktemp("u1-callbacks")


@decide(labels=[7], mode="once")
def offers(subjects, plan):
    p = kernel.mi[2]
    plan.goods_orders[1].add(seller_id=6, good_id=2, qty=1, price_min=p, price_max=p, deleted_at=7)
    plan.loan_orders[1].add(seller_id=3, good_id=0, qty=100, price_min=0.0001, price_max=0.0001,
                            duration=10, deleted_at=7)
    plan.labor_orders[1].add(seller_id=3, good_id=1, qty=3, price_min=2.5, price_max=2.5,
                             deleted_at=7)
    plan.labor_orders[1].add(buyer_id=5, good_id=1, qty=3, deleted_at=7)
    return plan, 30


def distribute():
    ask, = kernel.orders.goods
    loan, = kernel.orders.loans
    person, firm = kernel.orders.labor
    if ask["quantity"] != 1 or ask["min_price"] != kernel.mi[2] or ask["max_price"] != kernel.mi[2]:
        return 0
    if loan["principal"] != 100 or loan["min_rate"] * 10000 != 1 or loan["max_rate"] * 10000 != 1:
        return 0
    if person["headcount"] != 3 or person["min_wage"] != 2.5 or firm["max_wage"] != 2:
        return 0
    kernel.plan.goods[1].add(seller_id=6, buyer_id=4, good_id=2, qty=0.6, price=2.5)
    if kernel.mi[3] == 11:
        kernel.orders.clear()
        if kernel.orders.goods[0]["quantity"] != 1:
            return 0
    return 30


@decide(labels=[7], mode="once")
def storage_offers(subjects, plan):
    p = kernel.mi[2]
    plan.goods_orders[1].add(seller_id=6, good_id=2, qty=100, price_min=p, price_max=p, deleted_at=7)
    plan.loan_orders[1].add(seller_id=3, good_id=0, qty=10000, price_min=100, price_max=100,
                            duration=10, deleted_at=7)
    plan.labor_orders[1].add(seller_id=3, good_id=1, qty=3, price_min=250, price_max=250, deleted_at=7)
    plan.labor_orders[1].add(buyer_id=5, good_id=1, qty=3, deleted_at=7)
    return plan, 30


def storage_distribute():
    kernel.plan.goods[1].add(seller_id=6, buyer_id=4, good_id=2, qty=60, price=250)
    if kernel.mi[3] == 1100:
        kernel.orders.clear()
    return 30


def test_allocate_requests_and_direct_fills_have_independent_quantities(tmp_path, project):
    policies = [dict(decide=storage_offers, allocate=storage_distribute, admit=admit),
                dict(decide=offers, allocate=distribute, admit=admit)]
    references = {}
    for units, policy in zip(("storage", "actual"), policies):
        binary = compile_strategies(project, policy)
        for price in (0, 250):
            for clear in (False, True):
                definition = dict(market_world(), initial_mi={2: price, 3: 1100 if clear else 1000})
                initial = tmp_path / f"{units}-{price}-{clear}"
                build_world(definition).write(str(initial))
                runner = hot(definition, policy, mode="allocate", units=units, reports=True)
                report = runner.step()
                assert [fill["qty"] for fill in report["accepted"]] == [60]
                first = runner.save(1, initial.with_suffix(".json"))
                orders = json.loads(first.read_bytes())["book"]["orders"]
                assert [(r["qty"], r["price_min"]) for r in orders if r["status"] == "Filled"] == [(60, 250)]
                raw = [r for r in orders if r["status"] == "Open"]
                assert [r["qty"] for r in raw] == ([] if clear else [100, 10000, 3, 3])
                if not clear:
                    assert [r["price_min"] for r in raw] == [price, 100, 250, 200]
                    assert raw[1]["duration"] == 10
                runner.step()
                last = runner.engine.snapshot().encode()
                assert (first.read_bytes(), last) == references.setdefault((price, clear), (first.read_bytes(), last))
                assert TickRunner.resume(first, 2, policy, units=units).engine.snapshot().encode() == last
                saved = tmp_path / "native"
                execute(binary, "--world", initial, "--mode", "allocate", "--units", units,
                        "--seed", 42, "--ticks", 1, "--save", saved)
                assert saved.read_bytes() == first.read_bytes()
                execute(binary, "--load", first, "--units", units, "--ticks", 1, "--save", saved)
                assert saved.read_bytes() == last


def test_allocate_cannot_omit_quote_or_borrow_permissions(tmp_path):
    @decide(entity_id=6)
    def missing(me, plan):
        plan.goods_orders[1].add(seller_id=6, good_id=2, qty=1, deleted_at=5)
        return plan, 30

    def noop():
        return 30

    runner = hot(market_world(), dict(decide=missing, allocate=noop), mode="allocate")
    with pytest.raises(TypeError, match=r"tick=1 P2.1 .*price_min"):
        runner.step()
    assert_failed(runner)
    with pytest.raises(CompileError, match="缺少字段"):
        generate_native("from ese import decide\n" + dedent(getsource(missing)),
                        tmp_path / "missing")

    @decide(entity_id=6)
    def forbidden(me, plan):
        assert me["ledger"][2]["hold"] == 12
        plan.goods[1].update({"price": 3.5}, qty=1)
        return plan, 30

    def trial():
        ask = kernel.orders.goods[0]
        assert ask["quantity"] == 1
        kernel.pricing(ask, ask)
        return 30

    for policy in [dict(decide=forbidden, allocate=noop), dict(decide=offers, allocate=trial)]:
        runner = hot(market_world(), policy, mode="allocate")
        with pytest.raises(PermissionError):
            runner.step()
        assert_failed(runner)

    handles = []
    def stale():
        handles.append(kernel.orders)
        if kernel.tick == 2:
            assert handles[0].goods[0]["quantity"] == 1
            handles[0].clear()
        return 1
    runner = hot(market_world(), dict(decide=offers, allocate=stale), mode="allocate", hashes=True)
    runner.step()
    with pytest.raises(PermissionError):
        runner.step()
    assert runner.completed == 1 and len(runner.state_hash) == 2
    assert_failed(runner)


@decide(labels=[7], mode="once")
def bids(subjects, plan):
    if subjects[6]["ledger"][2]["hold"] != 12 or subjects[5]["wage_per_tick"] != 2:
        return plan, 0
    batch = plan.goods_orders[1]
    batch.add(seller_id=6, good_id=2, qty=2, price_min=2, price_max=3, deleted_at=7)
    batch.add(buyer_id=4, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=7)
    if batch.update({"qty": 1.5}, price_min=2, seller_id=6) != 1:
        return plan, 0
    ask, = batch.find(qty=1.5, seller_id=6)
    if ask["price_max"] != 3 or ask["qty"] + 0.5 != 2:
        return plan, 0
    batch.add(buyer_id=4, good_id=2, qty=0.25, price_min=1, price_max=2, deleted_at=7)
    if batch.delete(qty=0.25) != 1:
        return plan, 0
    plan.loan_orders[1].add(seller_id=3, good_id=0, qty=5, price_min=0.01, price_max=0.03,
                            duration=3, deleted_at=7)
    plan.loan_orders[1].add(buyer_id=5, good_id=0, qty=5, price_min=0.01, price_max=0.03,
                            duration=3, deleted_at=7)
    return plan, 30


def lending(buyer, seller, buy, sell):
    if buy["max_rate"] * 100 != 3 or sell["min_rate"] * 100 != 1 or seller["ledger"][0]["hold"] != 60:
        return None
    return 1, 2


def trades():
    if kernel.tick == 1:
        ask, bid = kernel.orders.goods
        lender, borrower = kernel.orders.loans
        price = kernel.pricing(bid, ask)
        rate = kernel.lending(borrower, lender)
        if price != 2.5 or rate * 100 != 2 or ask["quantity"] != 1.5:
            return None
        return [Fill(6, 4, 2, bid["quantity"], price, ask_order=ask["order_id"], bid_order=bid["order_id"])], [
            Fill(3, 5, 0, 5, rate, 3, ask_order=lender["order_id"], bid_order=borrower["order_id"])], []
    return [], [], []


def payments(debts):
    result = []
    for debt in debts:
        result.append((debt.id, min(debt.outstanding, debt.cash, 1.25)))
    return result


def liquidation(cases):
    if kernel.tick == 4:
        if cases[5]["debts"][0]["outstanding"] * 100 != 405 or cases[5]["cash"] != 33.75:
            return [], []
        return [5], [WriteOff(5, 0, 0.5), TransferAsset(5, 4, 0, 1.25)]
    return [], []


def test_quotes_fills_debt_service_and_liquidation(project, tmp_path):
    policy = dict(decide=bids, market=trades, admit=admit, lending=lending,
                  order_debts=payments, declare_bankruptcy=liquidation)
    initial, saved = tmp_path / "world", tmp_path / "native"
    build_world(market_world()).write(str(initial))
    binary = compile_strategies(project, policy)
    runner = hot(market_world(), policy, reports=True, hashes=True)
    reports = runner.run(4)
    assert {f["price"] for f in reports[0]["accepted"]} == {250, 20000}
    assert runner.defaults[0]["default_amount"] == 405
    state = snapshot(runner.engine.snapshot())
    assert state["business"]["debts"]["0"]["outstanding"] == Fraction(355, 100)
    assert runner.ledger_of(5)[0]["hold"] == Fraction(65, 2)
    result = execute(binary, "--world", initial, "--mode", "market", "--seed", 42,
                     "--units", "actual", "--ticks", 4, "--save", saved, "--hashes", "on")
    assert result["state_hash"] == runner.state_hash
    assert saved.read_bytes() == runner.engine.snapshot().encode()


@interrupt(when=lambda: kernel.tick == 2)
def edit():
    state = kernel.state
    if state["business"]["debts"]["0"]["outstanding"] * 100 != 515:
        return
    goods = state["schedule"]["queues"]["4"]["goods"]
    goods[0]["price"] = 2.675
    goods[0]["qty"] = goods[0]["qty"] / 2
    state["schedule"]["queues"]["4"]["goods"] = goods
    state["gov"]["price"] = 250
    if kernel.gi.entities[3].cash == 55 and kernel.mi.loans.rate_avg * 100 == 1:
        kernel.run()


def test_p0_nested_edit_and_pause_only_persist_storage(project, tmp_path):
    from tools.fixtures.interchange import actual_schedule
    policy = dict(decide=actual_schedule, market=market, admit=admit)
    runner = TickRunner.load(MARKET_CHECKPOINT, policy, units="actual", macros=[edit])
    runner.step()
    end = runner.engine.snapshot()
    assert json.loads(end)["schedule"]["queues"]["4"]["goods"][0]["price"] == 267
    assert snapshot(end)["schedule"]["queues"]["4"]["goods"][0]["qty"] == Fraction(1, 2)
    assert snapshot(end)["gov"]["price"] == 250
    binary = compile_strategies(project, policy, extra=getsource(edit.body))
    saved = tmp_path / "end"
    execute(binary, "--load", MARKET_CHECKPOINT, "--ticks", 1, "--units", "actual", "--save", saved)
    assert saved.read_bytes() == end.encode()

    paused = TickRunner.load(MARKET_CHECKPOINT, policy, units="actual")
    paused.interrupt()
    assert paused.step() is None
    paused.state["book"]["orders"][0]["qty"] = 0.5
    control = paused.save_as(tmp_path / "paused")
    assert snapshot(control)["book"]["orders"][0]["qty"] == Fraction(1, 2)
    assert json.loads(control.read_bytes())["state"]["book"]["orders"][0]["qty"] == 50
    other = TickRunner.load(control, policy, units="actual")
    assert other.state["book"]["orders"][0]["qty"] == Fraction(1, 2)
    paused.step()
    other.step()
    assert other.engine.snapshot() == paused.engine.snapshot()


@interrupt(when=lambda: kernel.tick == 1)
def change_precision():
    state = kernel.state
    prices = state["mi"]
    state["business"]["definition"]["precision"] = 3
    prices["2"] = 2.675
    if kernel.mi[2] * 1000 == 2675 and kernel.gi.entities[6].cash == 6:
        state["gov"]["marker"] = 1


def test_p0_uses_edited_precision_even_through_an_earlier_reference(project, tmp_path):
    path, saved = tmp_path / "world", tmp_path / "native"
    build_world(market_world()).write(str(path))
    policy = dict(market=market)
    runner = hot(market_world(), policy, macros=[change_precision])
    assert runner.step() is None
    assert runner.state["mi"]["2"] == Fraction(2675, 1000)
    paused = runner.save_as(tmp_path / "paused")
    binary = compile_strategies(project, policy, extra=getsource(change_precision.body))
    execute(binary, "--world", path, "--mode", "market", "--seed", 42,
            "--units", "actual", "--ticks", 1, "--save", saved)
    for file in (paused, saved):
        state = json.loads(file.read_bytes())["state"]
        assert state["mi"]["2"] == 2675 and state["gov"]["marker"] == 1


def numeric():
    batch = kernel.plan.goods[2]
    n = kernel.fixed(2.675, precision="p")
    if n != 267:
        return 0
    batch.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=2.675)
    batch.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=n)
    for p in ["1.245", "1.255", "90071992547409.93", "92233720368547758.07", "2.675"]:
        batch.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=p)
    rows = batch.find(qty=1)
    if len(rows) != 7 or rows[4]["price"] * 100 != 9007199254740993:
        return 0
    if rows[5]["price"] - rows[4]["price"] <= 0:
        return 0
    batch.update({"price": rows[5]["price"]}, price=rows[5]["price"])
    return 30


def too_large():
    kernel.plan.goods[2].add(seller_id=6, buyer_id=4, good_id=2, qty=1, price="92233720368547758.08")
    return 30


def test_fixed_once_exact_readback_and_overflow_location(project, tmp_path):
    initial, saved = tmp_path / "world", tmp_path / "native"
    build_world(market_world()).write(str(initial))
    args = ["--world", initial, "--mode", "allocate", "--seed", 42, "--ticks", 1, "--units", "actual"]
    policy = dict(allocate=numeric, admit=admit)
    runner = hot(market_world(), policy, mode="allocate")
    runner.step()
    orders = json.loads(runner.engine.snapshot())["schedule"]["queues"]["2"]["goods"]
    assert [row["price"] for row in orders] == [267, 267, 124, 126, 2**53 + 1, 2**63 - 1, 268]
    binary = compile_strategies(project, policy)
    execute(binary, *args, "--save", saved)
    assert saved.read_bytes() == runner.engine.snapshot().encode()
    policy = dict(allocate=too_large, admit=admit)
    failed = hot(market_world(), policy, mode="allocate")
    with pytest.raises(UnitError, match=r"tick=1 .*plan.goods\[2\]\[price\].*i64"):
        failed.step()
    assert_failed(failed)
    message = execute(compile_strategies(project, policy), *args, fail=True)
    assert "tick=1" in message and "units_policy.py:" in message
    assert "plan.goods[2][price]" in message and "i64" in message


# D1b/d. Only debts 17 and 42 mature at tick 2. The other loans involve
# unrelated firms and keep the IDs sparse in the callback.
def bank_loans(plan):
    unit = kernel.mi[2]
    for i in range(43):
        if i == 17:
            plan.loans[1].add(seller_id=5, buyer_id=3, good_id=0, qty=80 * unit, price=0, duration=1)
        elif i == 42:
            plan.loans[1].add(seller_id=6, buyer_id=3, good_id=0, qty=70 * unit, price=0, duration=1)
        else:
            plan.loans[1].add(seller_id=4, buyer_id=7, good_id=0, qty=unit, price=0, duration=5)
    plan.goods[1].add(seller_id=7, buyer_id=3, good_id=2, qty=unit, price=50 * unit)


@decide(labels=[1], mode="once")
def bank_group(subjects, plan):
    if kernel.mode == "market":
        bank_loans(plan)
    return plan, 30


def bank_allocate():
    bank_loans(kernel.plan)
    return 30


def bank_market():
    return [], [], []


def bank_admit(fill):
    return True


def bank_pay(debts):
    if not debts:
        return []
    a, b = debts
    if a.id != 17 or b.id != 42 or a.creditor_id != 5 or b.creditor_id != 6:
        return []
    for debt in debts:
        if debt.debtor_id != 3 or debt.due_tick != 2 or debt.is_wage or debt.cash != a.cash:
            return []
    if a.outstanding * 10 != a.cash * 8 or b.outstanding * 10 != b.cash * 7:
        return []
    if a.cash != 100 and a.cash != 10000:
        return []
    return [(b.id, b.outstanding), (a.id, a.cash - b.outstanding)]


def bank_world():
    return dict(n_entities=8, bank_id=1, government_id=2, goods=[(2, [], 0)],
                entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 5,
                enterprises={e: ([], 0) for e in range(3, 8)}, household_count=0, households={},
                labels={e: [1] for e in range(3, 8)}, holdings=[(4, 0, 4100), (5, 0, 8000),
                (6, 0, 7000), (7, 2, 100)], initial_mi={2: 100}, precision=2, rate_precision=6,
                pay_period=1, tax_ratio=(0, 1), recipes={})


def test_bank_debt_records_and_cash_limit(project, tmp_path):
    base = dict(decide=bank_group, allocate=bank_allocate, market=bank_market, admit=bank_admit)
    policy = dict(base, order_debts=bank_pay)
    binary = compile_strategies(project, policy, getsource(bank_loans))
    world = bank_world()
    path = tmp_path / "world"
    build_world(world).write(str(path))
    for mode in ("market", "allocate"):
        default = hot(world, base, mode, "storage", reports=True)
        default.run(2)
        assert [(d["debt_id"], d["default_amount"]) for d in default.defaults] == [(42, 5000)]
        states = []
        for units in ("storage", "actual"):
            r = hot(world, policy, mode, units, reports=True)
            r.step()
            first = r.save(1, tmp_path / "first")
            r.step()
            states.append(r.engine.snapshot().encode())
            assert [(d["debt_id"], d["default_amount"]) for d in r.defaults] == [(17, 5000)]
            assert 0 not in r.ledger_of(3)  # Sparse ledger drops zero balances.
            assert json.loads(states[-1])["gi"]["entities"]["3"]["cash"] == 0
            saved = tmp_path / "second"
            result = execute(binary, "--load", first, "--units", units, "--ticks", 1, "--save", saved)
            assert saved.read_bytes() == states[-1]
            assert result["defaults"] == r.defaults
            execute(binary, "--world", path, "--mode", mode, "--seed", 42, "--units", units,
                    "--ticks", 1, "--save", saved)
            assert saved.read_bytes() == first.read_bytes()
            assert TickRunner.resume(saved, 2, policy, units=units).engine.snapshot().encode() == states[-1]
        assert states[0] == states[1]


def bank_goods(plan):
    # Keep 32 invoices in transit past tick 2.
    for i in range(17, 51):
        good = 2 if i == 17 else (3 if i == 42 else 4)
        plan.goods[1].add(seller_id=3, buyer_id=4, good_id=good, qty=kernel.mi[3], price=kernel.mi[2])
    for buyer in [4, 5]:
        plan.goods[2].add(seller_id=3, buyer_id=buyer, good_id=5, qty=kernel.mi[3], price=kernel.mi[2])


@decide(labels=[1], mode="once")
def invoice_group(subjects, plan):
    for i in range(17):
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=kernel.mi[3], price_min=0,
                                 price_max=0, deleted_at=5)
    if kernel.mode == "market":
        bank_goods(plan)
    return plan, 30


def invoice_allocate():
    bank_goods(kernel.plan)
    return 30


def bank_deliver(orders):
    if not orders:
        return []
    a, b = orders
    for o in orders:
        if (o.seller_id != 3 or o.price_min != o.price_max or o.status != "成交"
                or o.deleted_at != 2 or o.created_at + o.duration != 2
                or not ((o.qty == 200 and o.price_min == 1250) or (o.qty == 2 and o.price_min == 12.5))):
            return []
    if a.good_id == 2 and b.good_id == 3 and a.order_id == 17 and b.order_id == 42:
        return [b.order_id, a.order_id]
    if a.good_id == 5 and b.good_id == 5 and a.order_id == 51 and b.order_id == 52:
        return [b.order_id, a.order_id]
    return []


def test_bank_invoices_interchange_and_units(project, tmp_path):
    base = dict(decide=invoice_group, allocate=invoice_allocate, market=bank_market, admit=bank_admit)
    policy = dict(base, order_due=bank_deliver)
    binary = compile_strategies(project, policy, getsource(bank_goods))
    world = dict(bank_world(), goods=[(2, [], 1), (3, [], 1), (4, [], 3), (5, [], 0)],
                 initial_mi={2: 1250, 3: 200, 4: 1250, 5: 1250}, tax_ratio=(1, 10),
                 holdings=[(3, 2, 200), (3, 3, 200), (3, 4, 6400), (3, 5, 400),
                           (4, 0, 100000), (5, 0, 5000)])
    path = tmp_path / "world"
    build_world(world).write(str(path))
    for mode in ("market", "allocate"):
        default = hot(world, base, mode, "storage", reports=True)
        assert default.run(2)[1]["cleared_past"] == [17, 42]
        for units in ("storage", "actual"):
            r = hot(world, policy, mode, units, reports=True)
            r.step()
            first = r.save(1, tmp_path / "first")
            report = r.engine.run_tick()
            assert report["cleared_past"] == [42, 17] and report["cleared_now"] == [52, 51]
            assert r.ledger_of(3)[0]["hold"] == (9000 if units == "storage" else 90)
            assert r.ledger_of(4)[3]["hold"] == (200 if units == "storage" else 2)
            assert r.engine.snapshot() == default.engine.snapshot()
            saved = tmp_path / "second"
            out = execute(binary, "--load", first, "--units", units, "--ticks", 1, "--save", saved,
                          "--reports", "on")
            assert out["reports"] == json.loads(json.dumps([report]))
            assert saved.read_bytes() == r.engine.snapshot().encode()
            execute(binary, "--world", path, "--mode", mode, "--seed", 42, "--units", units,
                    "--ticks", 1, "--save", saved)
            assert saved.read_bytes() == first.read_bytes()
            assert TickRunner.resume(saved, 2, policy, units=units).engine.snapshot() == r.engine.snapshot()
