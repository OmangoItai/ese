"""Y13. The same callbacks pass through ESE's Python and native paths."""
from fractions import Fraction
import inspect
from pathlib import Path

import pytest

from ese.compiler import CompileError
from ese.loader import World
from esey import Experiment
from esey_fixtures.bank import firms as bank_experiment
from esey_fixtures.decisions import _experiment as state_experiment


def _world(*, precision=2, stock=1):
    w = World(seed=42, precision=precision, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"粮": 2.5 if precision else 2})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("粮", delivery=1)
    w.recipe({}, {"粮": 1}, workers=0, duration=1)
    w.enterprise("农场", products=["粮"], money=0, wage=0,
                 stock={"粮": stock}, labels=["供需"])
    w.enterprise("买家", products=[], money=100, wage=0, stock={}, labels=["供需"])
    return w


def _market(orders, ctx):
    orders.goods.match()


def test_native_actual_values_and_deliveries(tmp_path):
    experiment = Experiment(_world())
    experiment.market(_market)

    @experiment.decide(label="供需", together=True)
    def submit(group, ctx):
        seller, buyer = group
        if ctx.tick == 1:
            seller.sell("粮", seller.stock["粮"], price=(2, 3))
            buyer.buy("粮", 1, price=2.5)

    def evidence(runtime):
        result = experiment.run(2, runtime=runtime, seed=42, reports=True,
                                log=tmp_path / f"{runtime}.jsonl")
        return ([(report.tick, row.quantity, row.price)
                 for report in result.reports for row in report.accepted],
                [(row["tick"], row["qty"]) for row in result.deliveries("粮")])

    assert evidence("hot") == evidence("compiled") == ([(1, 1, Fraction(5, 2))], [(2, 1)])


@pytest.mark.parametrize("together", [False, True])
def test_y21_single_quote_and_projected_views(tmp_path, monkeypatch, together):
    from esey import compiled

    x = Experiment(_world())

    def mark(events, i, value):
        events.append(i)
        return value

    def quote(events):
        events.append(2)
        return 2.5

    if together:
        @x.decide(label="供需", together=True)
        def submit(group, ctx):
            seller, buyer = group
            if ctx.tick == 1 and seller.id == 3 and buyer.id == 4:
                _ey_quote_0 = 1  # A user local must not capture the generated constant.
                seller.sell("粮", seller.stock["粮"], price=(2, 3))
                buyer.buy("粮", _ey_quote_0, price=2.5)
    else:
        @x.decide(label="供需")
        def submit(self, ctx):
            if ctx.tick == 1:
                events = [0]
                if ctx.tick == 0 and self.buy("粮", 1, price=quote(events)):
                    return
                if self.id == 3:
                    self.sell("粮", self.stock["粮"], expires_at=mark(events, 1, 2),
                              price=(mark(events, 2, 2), mark(events, 3, 3))).at(mark(events, 4, 1))
                elif self.money == 100 and self.stock["粮"] == 0:
                    self.buy("粮", mark(events, 1, 1), price=quote(events),
                             expires_at=mark(events, 3, 2)).at(mark(events, 4, 1))
                if events != [0, 1, 2, 3, 4]:
                    # Unexecuted unless a quote is duplicated or arguments are reordered.
                    1 // (ctx.tick - 1)

    @x.market
    def match(orders, ctx):
        if ctx.tick == 1:
            buy, = orders.goods.buys
            sell, = orders.goods.sells
            if (buy.min_price * 100 == buy.max_price * 100 == 250
                    and sell.min_price * 100 == 200 and sell.max_price * 100 == 300):
                orders.goods.match()

    build = compiled._build_native
    generated = []

    def capture(source, directory, *, debug):
        binary = build(source, directory, debug=debug)
        assert not debug and binary.parent.name == "release"
        assert source.count("2.5") == 1
        generated.append((Path(directory) / "src/program.rs").read_text(encoding="utf8"))
        return binary

    monkeypatch.setattr(compiled, "_build_native", capture)
    for runtime in ("hot", "compiled"):
        result = x.run(2, seed=42, runtime=runtime, reports=True, log=tmp_path / runtime)
        assert [(r.tick, row.quantity, row.price) for r in result.reports
                for row in r.accepted] == [(1, 1, Fraction(5, 2))]
        assert [(row["tick"], row["qty"]) for row in result.deliveries("粮")] == [(2, 1)]
    rust, = generated
    assert '("_ey_decide_0",0)=>Some(&["entity_id","ledger"])' in rust
    assert rust.count("Value::Float(2.5f64)") == 1


@pytest.mark.parametrize("together", [False, True])
def test_y21_order_read_projects_orders_only(tmp_path, together):
    from ese.compiler.adapter import generate_native
    from esey.compiled import _Program

    x = Experiment(_world())
    if together:
        @x.decide(label="供需", together=True)
        def inspect_orders(group, ctx):
            for row in group:
                len(row.orders)
    else:
        @x.decide(label="供需")
        def inspect_orders(self, ctx):
            len(self.orders)

    x.market(_market)
    program = _Program(x._custom, x._names)
    source, _ = program.source(x._groups, x._policies, x._controls, x._priority)
    project = generate_native(source, tmp_path)
    rust = (project / "src/program.rs").read_text(encoding="utf8")
    assert '("_ey_decide_0",0)=>Some(&["orders"])' in rust


@pytest.mark.parametrize("method", ["loop", "sum"])
def test_compiled_expression_preserves_production(tmp_path, method):
    experiment = Experiment(_world())
    experiment.market(_market)

    @experiment.decide(entity="农场")
    def produce(self, ctx):
        if ctx.tick == 1:
            if method == "loop":
                output = 0
                for n in [1, 2]:
                    output += n
            else:
                output = sum([1, 2])
            self.produce(0, output)

    result = experiment.run(2, seed=42, runtime="compiled", log=tmp_path / "made.jsonl")
    assert [row["qty"] for row in result.moves(tick=2, kind="production")
            if row["src"] is None] == [3]


def _generator(self, ctx):
    self.produce(0, sum(x for x in [1, 2]))


def _quote_generator(self, ctx):
    self.sell("粮", 1, price=sum(x for x in [1, 2]))


def _comprehension(self, ctx):
    表 = {x: x for x in [1, 2]}


def _import(self, ctx):
    名称 = __import__("math")


def _sort(self, ctx):
    批数 = sorted([2, 1], key=lambda x: x)[0]
    self.produce(0, 批数)


@pytest.mark.parametrize("fn,marker,reason", [
    (_generator, "(x for", "GeneratorExp"),
    (_quote_generator, "(x for", "GeneratorExp"),
    (_comprehension, "{x:", "DictComp"),
    (_import, "__import__", "动态导入"),
    (_sort, "sorted", "sorted"),
])
def test_source_locations_and_no_fallback(tmp_path, fn, marker, reason):
    experiment = Experiment(_world())
    experiment.market(_market)
    experiment.decide(entity="农场")(fn)
    reports, moves = tmp_path / "reports", tmp_path / "moves"
    with pytest.raises(CompileError) as exc:
        experiment.run(1, seed=42, runtime="compiled", reports=reports, log=moves)
    lines, first = inspect.getsourcelines(fn)
    row = next(i for i, line in enumerate(lines) if marker in line)
    diagnostic = exc.value
    assert Path(diagnostic.filename).resolve() == Path(__file__).resolve()
    assert diagnostic.function == fn.__name__
    assert diagnostic.line == first + row
    assert diagnostic.column == lines[row].index(marker) + 1
    assert reason in diagnostic.reason
    assert not reports.exists() and not moves.exists()


def test_native_runtime_error_keeps_stage(tmp_path):
    experiment = Experiment(_world())
    experiment.market(_market)

    @experiment.decide(entity=3)
    def produce(self, ctx):
        self.produce(0, 3 // (ctx.tick - 1))

    log = tmp_path / "reports"
    log.write_bytes(b"before\n")
    with pytest.raises(ValueError) as exc:
        experiment.run(1, seed=42, runtime="compiled", reports=log)
    message = str(exc.value)
    assert "tick=1 P2.1" in message and "除零" in message
    assert "test_compiled.py" in message and "produce" in message
    assert log.read_bytes() == b"before\n"


def test_native_pause_returns_a_live_world_before_first_tick(tmp_path):
    experiment = Experiment(_world())
    experiment.market(_market)

    @experiment.ese
    def pause(ese, ctx):
        if ctx.tick == 1:
            ese.pause()
            return ese.pause()

    reports = tmp_path / "empty"
    first = experiment.run(2, runtime="compiled", reports=reports)
    assert (first.status, first.ticks, first.tick) == ("paused", 0, 1)
    assert not list(first.reports)
    assert experiment.world["农场"].stock["粮"] == 1
    final = experiment.resume()
    assert (final.status, final.ticks, final.tick) == ("completed", 2, 3)
    assert [r.tick for r in final.reports] == [1, 2]
    assert not list(first.reports)


def test_native_mixed_matching_and_admission():
    world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"钢": 10})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("钢", delivery=0)
    for name in ("工厂", "甲", "乙"):
        world.enterprise(name, products=[], money=2000, wage=0, labels=["企业"],
                         stock={"钢": 100} if name == "工厂" else {})
    x = Experiment(world)

    @x.decide(label="企业", together=True)
    def quote(firms, ctx):
        factory, a, b = firms
        factory.sell("钢", 100, price=10)
        a.buy("钢", 60, price=10)
        b.buy("钢", 41, price=10)

    def first_only(buyer, seller):
        return None if buyer.id == 5 else (1, 2)

    @x.market.goods
    def rest(goods, ctx):
        sell, = goods.sells
        a, b = goods.buys
        if a.remaining == 0 and b.remaining == 41 and sell.quantity == 100:
            return [(b, sell, sell.remaining, 10)]
        return []

    @x.market.goods
    def check(goods, ctx):
        sell, = goods.sells
        if sell.remaining != 0 or goods.buys[1].remaining != 1:
            return [(goods.buys[1], sell, 1, 10)]
        return []

    @x.market
    def clear(orders, ctx):
        orders.goods.match(pricing=first_only)
        orders.goods.rest()
        orders.goods.check()

    @x.admit
    def approve(fill, ctx):
        return fill.quantity == 40

    for runtime in ("hot", "compiled"):
        result = x.run(1, seed=42, runtime=runtime, reports=True)
        assert [r.quantity for row in result.reports for r in row.accepted] == [40]


@pytest.mark.parametrize("over", [False, True])
def test_y07_native_custom_first_and_actual_balance(tmp_path, over):
    from esey_fixtures.market import offers

    x = offers(expires=2)

    @x.market.goods
    def first(goods, ctx):
        a, b = goods.buys
        sell, = goods.sells
        trades = [(a, sell, 60, 10)]
        if sell.remaining != 100 or sell.quantity != 100:
            return []
        return trades

    @x.market.goods
    def extra(goods, ctx):
        sell, = goods.sells
        if sell.remaining == 40:
            return [(goods.buys[1], sell, 41, 10)]
        return []

    @x.market
    def clear(orders, ctx):
        if ctx.tick == 1:
            orders.goods.first()
            if over:
                orders.goods.extra()
            else:
                orders.goods.match(first="sell")

    @x.admit
    def approve(fill, ctx):
        return fill.quantity != 60

    path = tmp_path / "state"

    @x.ese
    def save(ese, ctx):
        if ctx.tick == 2:
            ese.save(path)

    if over:
        with pytest.raises(ValueError, match="匹配剩余量"):
            x.run(2, seed=42, runtime="compiled", reports=tmp_path / "reports")
        assert not path.exists()
        return
    import json

    r = x.run(2, seed=42, runtime="compiled", reports=True)
    assert [f.quantity for row in r.reports for f in row.accepted] == [40]
    orders = json.loads(path.read_bytes())["state"]["book"]["orders"]
    seller, = (row for row in orders if row["seller_id"] == 3 and row["status"] == "Open")
    assert seller["qty"] == 6000


def test_native_remaining_is_readonly_and_cannot_escape():
    from esey_fixtures.market import offers

    def change(goods, ctx):
        goods.sells[0].remaining = 0
        return []

    previous = None

    def retain(goods, ctx):
        nonlocal previous
        if ctx.tick == 1:
            previous = goods.sells[0]
        elif previous.remaining == 0:
            return []
        return []

    for fn in (change, retain):
        x = offers()
        x.market.goods(fn)
        if fn is change:
            @x.market
            def clear(orders, ctx):
                orders.goods.change()
        else:
            @x.market
            def clear(orders, ctx):
                orders.goods.retain()
        with pytest.raises(CompileError) as error:
            x.run(2, seed=42, runtime="compiled")
        assert ("只读" if fn is change else "nonlocal") in error.value.reason.lower()


@pytest.mark.parametrize("custom", [False, True])
def test_y07_single_market_call(custom):
    from esey_fixtures.market import offers

    x = offers()

    @x.market.goods
    def both(goods, ctx):
        a, b = goods.buys
        sell, = goods.sells
        return [(a, sell, 60, 10), (b, sell, 40, 10)]

    @x.market
    def clear(orders, ctx):
        if custom:
            orders.goods.both()
        else:
            orders.goods.match()
            orders.loans.match()
            orders.labor.match()

    for mode in ("hot", "compiled"):
        result = x.run(1, runtime=mode, reports=True, seed=42)
        assert [r.quantity for row in result.reports for r in row.accepted] == [60, 40]


@pytest.mark.parametrize("precision,amount,exact,stored", [
    (0, 1.5, False, 2),
    (2, 0.125, False, 12),
    (2, 0.025, False, 3),  # binary64 is just above the half-cent
    (2, 0.025, True, 2),   # exactly 1/40, tie goes to even
])
def test_native_remaining_uses_the_encoded_quantity(precision, amount, exact, stored):
    x = Experiment(_world(precision=precision, stock=2))
    scale = 10 ** precision
    expected = 2 * scale - stored

    @x.decide(label="供需", together=True)
    def offer(group, ctx):
        seller, buyer = group
        seller.sell("粮", 2, price=1)
        buyer.buy("粮", 2, price=1)

    @x.market.goods
    def first(goods, ctx, name):
        book = goods(name)
        buy, sell = book.buys[0], book.sells[0]
        qty = buy.quantity / 80 if exact else amount
        return [(buy, sell, qty, 1)]

    @x.market.goods
    def finish(goods, ctx, number):
        book = goods(number)
        buy, sell = book.buys[0], book.sells[0]
        if buy.remaining * scale != expected or sell.remaining * scale != expected:
            return [(buy, sell, 3, 1)]
        if sell.remaining > 0:
            return [(buy, sell, sell.remaining, 1)]
        return []

    @x.market
    def clear(orders, ctx):
        orders.goods.first("粮")
        orders.goods.finish(2)

    for runtime in ("hot", "compiled"):
        result = x.run(1, runtime=runtime, reports=True, seed=42)
        assert [f.quantity * scale for r in result.reports for f in r.accepted] == [
            n for n in (stored, expected) if n]


def test_native_custom_rejects_extra_terms():
    x = Experiment(_world())

    @x.decide(label="供需", together=True)
    def offer(group, ctx):
        seller, buyer = group
        seller.sell(2, 1, price=2)
        buyer.buy(2, 1, price=2)

    @x.market.goods
    def malformed(goods, ctx):
        return [(goods.buys[0], goods.sells[0], 1, 2, 3)]

    @x.market
    def clear(orders, ctx):
        orders.goods.malformed()

    with pytest.raises(ValueError, match="解包长度不符"):
        x.run(1, runtime="compiled", seed=42)


def test_native_dynamic_missing_name_cannot_look_like_an_empty_book():
    x = Experiment(_world())

    @x.market.goods
    def lookup(goods, ctx, name):
        book = goods(name)
        return []

    @x.market
    def clear(orders, ctx):
        orders.goods.lookup("不存在的商品")

    with pytest.raises(ValueError, match="P3.2"):
        x.run(1, runtime="compiled", seed=42)


def test_native_dynamic_first_is_checked_even_for_an_empty_book():
    x = Experiment(_world())

    @x.market
    def clear(orders, ctx):
        side = "invalid" if ctx.tick == 1 else "buy"
        orders.goods.match(first=side)

    with pytest.raises(ValueError, match="first 必须为 buy 或 sell"):
        x.run(1, runtime="compiled", seed=42)


@pytest.mark.parametrize("forged", [True, False])
def test_native_custom_checks_original_and_cumulative_qty(forged):
    x = Experiment(_world())

    @x.decide(label="供需", together=True)
    def offer(group, ctx):
        seller, buyer = group
        seller.sell(2, 1, price=2)
        buyer.buy(2, 1, price=2)

    @x.market.goods
    def submit(goods, ctx):
        buy, sell = goods.buys[0], goods.sells[0]
        if forged:
            copy = {"order_id": sell.order_id, "seller_id": sell.seller_id,
                    "buyer_id": sell.buyer_id, "good_id": sell.good_id,
                    "quantity": sell.quantity, "min_price": sell.min_price,
                    "max_price": sell.max_price}
            return [(buy, copy, 1, 2)]
        return [(buy, sell, 0.75, 2), (buy, sell, 0.5, 2)]

    @x.market
    def clear(orders, ctx):
        orders.goods.submit()

    with pytest.raises(ValueError, match="原单.*匹配剩余量"):
        x.run(1, runtime="compiled", seed=42)


def test_native_plan_read_after_update_and_delete(tmp_path):
    x = Experiment(_world())
    x.market(_market)

    @x.decide(entity="农场")
    def schedule(farm, ctx):
        if ctx.tick == 1:
            farm.produce(0, 10).at(3)
            farm.produce(0, 11).at(4)
        elif ctx.tick == 2:
            jobs = farm.plan.at(3).production(0)
            if jobs[0].batches == 10:
                jobs.update(batches=20)
            if jobs[0].batches == 20:
                farm.plan.at(4).production.delete()

    result = x.run(5, runtime="compiled", seed=42, log=tmp_path / "moves")
    assert [(r["tick"], r["qty"]) for r in result.moves(good=2, kind="production")
            if r["src"] is None] == [(4, 20)]


def test_native_direct_trades_debt_ids_and_work_in_progress(tmp_path):
    x = state_experiment()
    x.market(_market)

    @x.decide(label="全部", together=True)
    def decide(group, ctx):
        family, firm, receiver, other = group
        if ctx.tick == 1:
            firm.goods(2, 5, price=2).to(receiver)
            firm.to(receiver).loan(10, rate=0, duration=4)
            family.labor(2).to(firm)
            firm.produce(0, 3)
        elif ctx.tick == 2:
            debt, = receiver.debts
            claim, = firm.claims
            task, = firm.production("炼钢")
            if (debt.id == claim.id == 0 and not receiver.claims and not firm.debts
                    and debt.creditor_id == firm.id and debt.debtor_id == receiver.id
                    and debt.outstanding == 10 and debt.due_tick == 5 and not debt.is_wage
                    and (task.recipe, task.batches, task.workers, task.due_tick) == (0, 3, 0, 3)
                    and firm.production[0].due_tick == 3 and firm.stock[2] == 95
                    and family.employed == firm.employed == firm.available == 2):
                firm.fire(1).at(3)
        elif ctx.tick == 4:
            employee, = firm.employees
            employer, = family.employers
            if (not firm.production and firm.stock[2] == 98
                    and employee.count == employer.count == firm.employed == 1
                    and employee.household_id == family.id and employer.enterprise_id == firm.id
                    and employee.earned == employer.earned == 24):
                firm.produce(0, 1)

    for runtime in ("hot", "compiled"):
        result = x.run(6, runtime=runtime, seed=42, log=tmp_path / runtime)
        assert [(m["tick"], m["qty"]) for m in result.moves(good=2, kind="production")
                if m["src"] is None] == [(3, 3), (6, 1)]


def test_native_household_population_and_workers_in_use(tmp_path):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=20,
              tax_ratio=(0, 1), initial_mi={"粮": 2})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("粮", delivery=0)
    w.recipe({}, {"粮": 1}, workers=1, duration=2)
    w.household("家庭", people_per_household=4, money=0)
    w.enterprise("农场", products=["粮"], money=1000, wage=6)
    x = Experiment(w)

    @x.decide(entity="家庭")
    def work(family, ctx):
        if ctx.tick == 1 and family.population == family.available == 4:
            family.offer_labor(3, wage=6)
        if ctx.tick == 2 and family.employed == family.employers[0].count == 3:
            family.offer_labor(family.available, wage=6)

    @x.decide(entity="农场")
    def farm(firm, ctx):
        if ctx.tick == 1:
            firm.hire(3)
        elif ctx.tick == 2:
            firm.hire(1)
            firm.produce(0, 2)
        elif ctx.tick == 3:
            if (firm.employed == firm.employees[0].count == 4
                    and firm.production[0].workers == firm.occupied == firm.available == 2):
                firm.produce(0, 1)

    @x.market
    def clear(orders, ctx):
        orders.labor.match()

    for runtime in ("hot", "compiled"):
        result = x.run(5, runtime=runtime, seed=42, gi_noise=1, log=tmp_path / runtime)
        assert [(m["tick"], m["qty"]) for m in result.moves(good=2, kind="production")
                if m["src"] is None] == [(4, 2), (5, 1)]


def test_native_declarations_and_cash_loop():
    x = Experiment(_world(), mode="central")

    @x.decide(label="供需", together=True, every=7)
    def offer(firms, ctx):
        farm, consumer = firms
        farm.sell(2, 1)
        consumer.buy(2, 2, price=5)

    @x.allocate(every=5)
    def allocate(orders, plan, ctx):
        book = orders.goods("粮")
        demand = 0
        supply = 0
        for order in book.buys:
            demand += order.quantity
        for order in book.sells:
            if order.min_price == 0:
                supply += order.quantity
        plan["农场", "买家"].goods(2, min(demand, supply), price=2.5)
        orders.clear()

    @x.order_debts
    def pay(debts, ctx):
        balances = {}
        for debt in debts:
            balances[debt.debtor_id] = debt.cash
        payments = []
        for debt in debts:
            amount = min(debt.outstanding, balances[debt.debtor_id])
            payments.append((debt.id, amount))
            balances[debt.debtor_id] -= amount
            if debt.creditor_id in balances:
                balances[debt.creditor_id] += amount
        return payments

    result = x.run(2, runtime="compiled", seed=42, reports=True)
    assert [r.quantity for row in result.reports for r in row.accepted] == [1]


def test_native_weight_order_and_stability():
    world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"钢": 10, "粮": 10})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("钢", delivery=0)
    world.good("粮", delivery=0)
    world.enterprise("卖方", products=[], money=0, wage=0, labels=["企业"],
                     stock={"钢": 5, "粮": 4})
    world.enterprise("买方", products=[], money=2000, wage=0, stock={}, labels=["企业"])
    x = Experiment(world)

    @x.decide(label="企业", together=True)
    def bid(firms, ctx):
        seller, buyer = firms
        seller.sell("钢", 5, price=(1, 10))
        seller.sell("粮", 4, price=(1, 10))
        buyer.buy("钢", 1, price=8)
        buyer.buy("钢", 2, price=10)
        buyer.buy("钢", 2, price=9)
        buyer.buy("粮", 4, price=7)

    @x.market
    def clear(orders, ctx):
        orders.goods.match(goods=lambda g: 1 if g.name == "粮" else 0,
                           buys=lambda b: b.quantity, first="sell")

    for runtime in ("hot", "compiled"):
        result = x.run(1, seed=42, runtime=runtime, reports=True)
        assert [(f.quantity, f.price) for row in result.reports for f in row.accepted] == [
            (4, 7), (2, 10), (2, 9), (1, 8)]


def test_native_government_and_bank_entries():
    x = Experiment(_world())
    x.market(_market)

    @x.regulate
    def government(gov, ctx):
        if ctx.tick == 1:
            gov.tax = 0.10
            gov["补贴"] = 500
        if ctx.tick == 10:
            gov.tax = 0.05

    @x.decide(label="供需", together=True)
    def offer(firms, ctx):
        seller, buyer = firms
        if ctx.tick == 2 or ctx.tick == 11:
            denominator = 10 if ctx.tick == 2 else 20
            if ctx.gov["补贴"] == 500 and ctx.gov["tax_ratio"][1] == denominator:
                seller.sell(2, 0.5, price=10)
                buyer.buy(2, 0.5, price=10)

    @x.order_deliveries
    def deliver(orders, ctx):
        return orders

    @x.declare_bankruptcy
    def bankrupt(enterprises, ctx):
        for firm in enterprises:
            if not firm.bankrupt and firm.cash == 0 and firm.debts:
                firm.declare_bankruptcy()

    result = x.run(12, runtime="compiled", seed=42, reports=True)
    assert [row.tick for row in result.reports if row.accepted] == [2, 11]


def test_native_loan_and_labor_balances():
    w = _world()
    w.household("工人", people_per_household=3, money=0)
    w.enterprise("甲", products=[], money=2000, wage=6)
    w.enterprise("乙", products=[], money=2000, wage=9)
    x = Experiment(w)

    @x.decide(entity="买家")
    def lend(lender, ctx):
        lender.lend(1.25, rate=(0.01, 0.03), duration=3)

    @x.decide(entity="甲")
    def recruit(employer, ctx):
        employer.hire(1)
        employer.borrow(0.5, rate=(0.02, 0.04), duration=3)

    @x.decide(entity="乙")
    def high(employer, ctx):
        employer.hire(3)

    @x.decide(entity="工人")
    def offer(worker, ctx):
        worker.offer_labor(3, wage=(5, 8))

    @x.market.loans
    def verify(books, ctx):
        if books.sells[0].remaining != 0.75 or books.buys[0].remaining != 0:
            return [(books.buys[0], books.sells[0], 0.025)]
        return []

    @x.market.labor
    def verify(books, ctx):
        if books.sells[0].remaining != 2 or books.buys[0].remaining != 0:
            return [(books.buys[0], books.sells[0], 1)]
        return []

    @x.market
    def clear(orders, ctx):
        orders.loans.match()
        orders.labor.match(first="sell")
        orders.loans.verify()
        orders.labor.verify()

    result = x.run(1, runtime="compiled", seed=42, reports=True)
    assert [row.quantity for r in result.reports for row in r.accepted] == [Fraction(1, 2), 1]


def test_native_segment_tree_preserves_priority_after_first_64_skips():
    x = Experiment(_world())

    @x.decide(label="供需", together=True)
    def quote(firms, ctx):
        seller, buyer = firms
        for i in range(512):
            seller.sell(2, 0.5, price=3 if i == 1 else 2)
            buyer.buy(2, 0.5, price=2 if i == 64 or i == 65 else 1)

    @x.market.goods
    def verify(goods, ctx):
        sell = goods.sells
        if sell[0].remaining != 0 or sell[1].remaining != 0.5 or sell[2].remaining != 0:
            return [(goods.buys[64], sell[0], 1, 2)]
        return []

    @x.market
    def clear(orders, ctx):
        orders.goods.match()
        orders.goods.verify()

    result = x.run(1, runtime="compiled", seed=42, reports=True)
    assert [(f.price, f.quantity) for row in result.reports for f in row.accepted] == [
        (2, Fraction(1, 2)), (2, Fraction(1, 2))]


def test_native_d1_priority_repayment():
    x = bank_experiment([0, 41, 80, 70, 0], inventory={7: {"G0": 1}})

    @x.allocate(every=30)
    def issue(orders, plan, ctx):
        for i in range(43):
            if i == 17:
                plan[5, 3].loan(80, rate=0, duration=1)
            elif i == 42:
                plan[6, 3].loan(70, rate=0, duration=1)
            else:
                plan[4, 7].loan(1, rate=0, duration=5)
        plan[7, 3].goods(2, 1, price=50)

    @x.order_debts
    def repay(debts, ctx):
        if not debts:
            return []
        first, second = debts
        if first.id != 17 or second.id != 42 or first.cash != second.cash:
            return []
        return [(second.id, second.outstanding), (first.id, first.cash - second.outstanding)]

    result = x.run(2, seed=42, runtime="compiled", reports=True)
    assert [(d.debt_id, d.default_amount) for r in result.reports for d in r.defaults] == [(17, 50)]


def test_native_d2_separate_delivery_batches(tmp_path):
    x = bank_experiment([0, 1000, 50], (1, 1, 3, 0),
                        {3: {"G0": 2, "G1": 2, "G2": 64, "G3": 4}})

    @x.decide(entity=3, every=30)
    def submit(self, ctx):
        for _ in range(17):
            self.sell(2, 2, price=0, expires_at=5)

    @x.allocate(every=30)
    def allocate(orders, plan, ctx):
        for i in range(17, 51):
            plan[3, 4].goods(2 if i == 17 else 3 if i == 42 else 4, 2, price=12.5)
        for buyer in (4, 5):
            plan[3, buyer].goods(5, 2, price=12.5).at(2)

    @x.order_deliveries
    def priority(orders, ctx):
        if orders:
            first, second = orders
            if (first.order_id, second.order_id) in ((17, 42), (51, 52)):
                return [second, first]
        return orders

    result = x.run(2, seed=42, runtime="compiled", log=tmp_path / "delivery")
    assert [(r["good_id"], r["dst"][0]) for r in result.moves(kind="t3_settle")
            if r["good_id"] >= 2] == [(3, 4), (2, 4), (5, 5), (5, 4)]


def test_native_liquidation(tmp_path):
    x = bank_experiment([100, 0, 0], inventory={4: {"G0": 7}})

    @x.allocate(every=30)
    def lend(orders, plan, ctx):
        plan[3, 4].loan(100, rate=0, duration=1)

    @x.order_debts
    def pay(debts, ctx):
        payments = []
        for debt in debts:
            payments.append((debt.id, 40))
        return payments

    @x.declare_bankruptcy
    def declare(enterprises, ctx):
        for firm in enterprises:
            if firm.id == 4 and ctx.tick == 2:
                debt, = firm.debts
                firm.declare_bankruptcy()
                firm.settle_in_kind(debt, "G0", 7, amount=35)
                firm.write_off(debt, 25)
            if firm.id == 4 and ctx.tick == 3:
                firm.transfer(0, 60, to=5)

    result = x.run(4, seed=42, runtime="compiled", log=tmp_path / "liquidation")
    assert [(r["dst"][0], r["qty"]) for r in result.moves(good=0, tick=3)
            if r["dst"] and r["dst"][0] == 5] == [(5, 60)]
