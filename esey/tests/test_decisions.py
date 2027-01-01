"""跨 ESE 真实回调检查主体计划、申报和分配，固定世界种子与运行种子。"""

from fractions import Fraction

import pytest
from driver.scopes import DecisionTable
from ese.loader import World

import esey
from esey.decisions import Registration


def _experiment(mode="market"):
    world = World(seed=42, precision=2, rate_precision=6, pay_period=20,
                  tax_ratio=(0, 1), initial_mi={"钢材": 10})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("钢材", delivery=0)
    world.recipe({}, {"钢材": 1}, workers=0, duration=2, name="炼钢")
    world.household("家庭", people_per_household=4, money=100, labels=["全部"])
    for name, inventory, wage in (("甲", 100, 6), ("乙", 60, 9), ("丙", 80, 6)):
        world.enterprise(name, products=["钢材"], money=10000, wage=wage,
                         stock={"钢材": inventory}, labels=["全部", "钢厂"])
    return esey.Experiment(world, mode=mode)


def _empty(orders, ctx):
    pass


def test_registration_defers_scope_creation_until_run(monkeypatch):
    exp = _experiment()
    exp.market(_empty)
    seen = []

    def inspect(self, ctx):
        seen.append(self.id)

    def unexpected(*args):
        pytest.fail("挂载策略不应逐次创建全体决策域")

    with monkeypatch.context() as patch:
        patch.setattr(DecisionTable, "scopes", unexpected)
        for name in ("家庭", "甲", "乙", "丙"):
            assert exp.decide(entity=name)(inspect) is inspect
        with pytest.raises(ValueError, match="重复"):
            exp.decide(entity=4)(inspect)
        # 专属挂载排除全部竞争，不需填写标签优先级。
        exp.decide(label="全部")(inspect)
        exp.decide(label="钢厂")(inspect)

    exp.run(1, seed=42)
    assert sorted(seen) == [3, 4, 5, 6]


def test_registration_indexes_once_and_rolls_back_every_affected_member():
    class Labels(dict):
        scans = 0

        def items(self):
            self.scans += 1
            return super().items()

    labels = Labels({3: (0, 1, 2), 4: (1, 2, 3), 5: (2, 3)})
    index = Registration(labels, {0: 1, 1: 2, 2: 2, 3: 3})
    for entity in range(6, 1006):
        index.add(entity, None)
    assert labels.scans == 0
    index.add(None, 0)
    index.add(None, 2)
    with pytest.raises(ValueError, match="并列"):
        index.add(None, 1)
    index.add(3, None)
    index.add(None, 3)
    index.add(None, 1)
    assert labels.scans == 1

    # 主体 3 可接受新项，但主体 4 拒绝。先前通过的成员不能留下半次挂载。
    index = Registration(labels, {0: 1, 1: 2, 2: 2, 3: 2})
    index.add(None, 0)
    index.add(None, 3)
    with pytest.raises(ValueError, match="主体 4"):
        index.add(None, 1)
    index.add(4, None)
    index.add(None, 1)


def test_y04_separate_entity_and_sorted_joint_scope():
    exp = _experiment()
    calls = []

    @exp.decide(entity="甲")
    def first(self, ctx):
        assert self.stock["钢材"] == 100
        self.produce("炼钢", 100)

    @exp.decide(label="钢厂", together=True)
    def rest(mills, ctx):
        assert len(mills) == 2 and mills[0].id < mills[1].id
        left = 100
        for firm in mills:
            qty = min(left, firm.stock[2])
            firm.sell(2, qty, price=50)
            left -= qty

    @exp.market
    def observe(orders, ctx):
        calls.append([o.quantity for o in orders.goods("钢材").sells])

    exp.run(1, seed=42)
    assert calls == [[60, 40]]


def test_y04_independent_schedule_registration_and_expiry():
    exp = _experiment("central")
    decisions, allocations = [], []

    @exp.decide(entity="乙", every=3)
    def seller(self, ctx):
        decisions.append(ctx.tick)
        if ctx.tick == 1:
            self.sell("钢材", 60, expires_at=7).at(2)
            self.sell("钢材", 1).at(4)
            assert self.plan.at(4).goods_orders[0].deleted_at == 5

    @exp.allocate(every=5)
    def distribute(orders, plan, ctx):
        allocations.append((ctx.tick, [o.quantity for o in orders.goods]))

    exp.run(11, seed=42)
    assert decisions == [1, 4, 7, 10]
    assert allocations == [(1, []), (6, [60]), (11, [])]


def test_y05_production_edit_delete_and_stale_handles():
    exp = _experiment()
    exp.market(_empty)
    kept = []

    @exp.decide(entity="甲")
    def mill(self, ctx):
        if ctx.tick == 1:
            action = self.produce("炼钢", 10).at(8)
            jobs = self.plan.at(8).production("炼钢")
            assert len(jobs) == 1
            assert not self.plan.at(1).production
            kept.extend([action, jobs, jobs[0], self])
        elif ctx.tick == 2:
            for expired in (lambda: kept[0].at(9), lambda: kept[1].delete(),
                            lambda: kept[2].batches, lambda: kept[3].money):
                with pytest.raises(PermissionError):
                    expired()
            jobs = self.plan.at(8).production("炼钢")
            job, = jobs
            with pytest.raises(AttributeError, match="batches.*只读"):
                job.batches = 30
            with pytest.raises(AttributeError, match="batches.*只读"):
                del job.batches
            assert jobs[0].batches == 10 and jobs.update(batches=20) == 1
            assert [job.batches for job in jobs] == [20]
        elif ctx.tick == 3:
            jobs = self.plan.at(8).production("炼钢")
            assert jobs.delete() == 1
            assert jobs.update(batches=1) == jobs.delete() == 0
        elif ctx.tick == 8:
            assert not self.plan.at(8).production
        elif ctx.tick == 9:
            assert not self.production and self.stock[2] == 100

    exp.run(9, seed=42)


def test_y05_cancel_actual_remainder_and_delete_future_request():
    exp = _experiment()
    visible = []

    @exp.decide(entity="乙")
    def buyer(self, ctx):
        if ctx.tick == 1:
            self.buy("钢材", 100, price=10, expires_at=13).at(8)
            self.buy(2, 5, price=1).at(9)
        elif ctx.tick == 5:
            assert self.plan.at(9).goods_orders(2).delete() == 1
        elif ctx.tick == 9:
            order, = self.orders
            assert order.quantity == 60
            order.cancel().at(12)
            cancels = self.plan.at(12).cancels(order)
            assert cancels[0].order_id == order.order_id
            assert cancels.delete() == 1
            order.cancel()
            assert self.stock[2] == 100

    @exp.decide(entity="甲")
    def seller(self, ctx):
        if ctx.tick == 8:
            self.sell(2, 40, price=10)

    @exp.market
    def trade(orders, ctx):
        visible.append(len(orders.goods))
        orders.goods.match()

    reports = list(exp.run(12, seed=42, reports=True).reports)
    assert visible == [0] * 7 + [2] + [0] * 4
    assert reports[7].accepted[0].quantity == 40


def test_y06_job_seekers_use_household_quote_and_enterprise_wage():
    exp = _experiment()
    wages = []

    @exp.decide(entity="家庭")
    def household(self, ctx):
        if ctx.tick == 1:
            assert self.population == self.available == 4
            self.offer_labor(3, wage=(5, 8), expires_at=10).at(6)
            listing, = self.plan.at(6).labor_orders
            assert (listing.qty, listing.price_min, listing.price_max) == (3, 5, 8)
        elif ctx.tick == 7:
            assert (self.employed, self.available) == (3, 1)
            assert self.employers[0].count == 3

    @exp.decide(entity="甲")
    def hire(self, ctx):
        if ctx.tick == 6:
            self.hire(3)
        elif ctx.tick == 7:
            assert self.wage == 6
            assert (self.employed, self.occupied, self.available) == (3, 0, 3)
            assert self.employees[0].count == 3

    @exp.decide(entity="乙")
    def high(self, ctx):
        if ctx.tick == 6:
            self.hire(3)
        elif ctx.tick == 7:
            assert not self.employed

    @exp.market
    def hiring(orders, ctx):
        wages.extend(order.min_wage for order in orders.labor.buys)
        orders.labor.match()

    exp.run(7, seed=42)
    assert wages == [6, 9]


@pytest.mark.parametrize("mode", ["market", "central"])
def test_y06_y14_invalid_quotes_and_scope(mode):
    exp = _experiment(mode)

    @exp.decide(entity="家庭")
    def household(self, ctx):
        with pytest.raises(TypeError):
            self.offer_labor(1)
        for n in (True, 0, -1, 1.2):
            with pytest.raises(ValueError):
                self.offer_labor(n, wage=3)
        with pytest.raises(PermissionError):
            self.hire(3)
        with pytest.raises(ValueError):
            self.buy(2, 1, price=None)
        if mode == "market":
            with pytest.raises(ValueError):
                self.sell(2, 1)

    @exp.decide(entity="乙")
    def firm(self, ctx):
        with pytest.raises(PermissionError):
            self.offer_labor(1, wage=5)
        if mode == "central":
            for forbidden in (lambda: self.produce(0, 1), lambda: self.fire(1),
                              lambda: self.goods(2, 1, price=1),
                              lambda: self.plan.at(3).production.delete(),
                              lambda: self.plan.at(3).goods.update(qty=3)):
                with pytest.raises(PermissionError):
                    forbidden()

    if mode == "market":
        exp.market(_empty)
    else:
        exp.allocate(lambda orders, plan, ctx: None)
    exp.run(1, seed=42)


def test_y08_independent_allocation_does_not_consume_orders():
    exp = _experiment("central")
    seen = []

    @exp.decide(entity="甲")
    def buyer(self, ctx):
        if ctx.tick == 1:
            self.buy(2, 100, price=12, expires_at=3)

    @exp.decide(entity="乙")
    def supplier(self, ctx):
        if ctx.tick == 1:
            self.sell(2, 60, expires_at=3)
        elif ctx.tick == 2:
            assert self.stock[2] == 0 and self.money == 10600

    @exp.allocate
    def distribute(orders, plan, ctx):
        if ctx.tick == 3:
            assert not orders.goods
            return
        book = orders.goods("钢材")
        buy, sell = book.buys[0], book.sells[0]
        seen.append((buy.quantity, sell.quantity))
        assert (buy.min_price, buy.max_price) == (12, 12)
        assert (sell.min_price, sell.max_price) == (0, 0)
        if ctx.tick == 1:
            plan["乙", "甲"].goods(2, min(buy.quantity, sell.quantity), price=10)
            assert plan["甲"].at(1).goods[0].qty == plan["乙"].at(1).goods[0].qty == 60

    reports = list(exp.run(3, seed=42, reports=True).reports)
    assert seen == [(100, 60), (100, 60)]
    assert [len(r.accepted) for r in reports] == [1, 0, 0]


def test_y08_clear_three_books_and_pending_cancels_but_keep_future_requests():
    exp = _experiment("central")

    @exp.decide(entity="家庭")
    def household(self, ctx):
        if ctx.tick == 1:
            self.buy(2, 1, expires_at=6)
            self.lend(10, rate=0.01, duration=5, expires_at=6)
            self.offer_labor(1, wage=6, expires_at=6)
            self.buy(2, 2).at(3)
            assert self.plan.at(1).loan_orders[0].price_min == Fraction(1, 100)
        elif ctx.tick == 2:
            for order in self.orders:
                order.cancel().at(4)
            assert len(self.plan.at(4).cancels) == 3
        elif ctx.tick == 3:
            assert not self.plan.at(4).cancels

    @exp.allocate
    def distribute(orders, plan, ctx):
        with pytest.raises(PermissionError):
            _ = plan.at(ctx.tick).goods_orders
        if ctx.tick == 2:
            orders.clear()
            assert len(orders.goods) == len(orders.loans) == len(orders.labor) == 1
        elif ctx.tick == 3:
            assert not orders.loans and not orders.labor
            assert [order.quantity for order in orders.goods] == [2]
        elif ctx.tick == 4:
            assert not orders.goods

    exp.run(4, seed=42)


@pytest.mark.parametrize("mode", ["market", "central"])
def test_direct_transactions_state_and_five_queues(mode):
    exp = _experiment(mode)

    @exp.decide(label="全部", together=True)
    def group(subjects, ctx):
        family, company, receiver, other = subjects
        if ctx.tick == 1 and mode == "market":
            company.goods(2, 5, price=2).to(receiver)
            company.to(receiver).loan(10, rate=0, duration=4)
            family.labor(2).to(company)
            company.produce(0, 3)
            company.fire(1).at(3)
            assert len(receiver.plan.at(1).goods) == 1
            assert not other.plan.at(1).goods
            assert company.plan.at(1).employment[0].price == 6
        elif ctx.tick == 2:
            assert (company.employed, family.employed) == (2, 2)
            debt, = receiver.debts
            claim, = company.claims
            assert claim.id == debt.id
            assert (debt.creditor_id, debt.debtor_id) == (company.id, receiver.id)
            assert debt.outstanding == 10 and debt.due_tick == 5 and not debt.is_wage
            task, = company.production("炼钢")
            assert (task.recipe, task.batches, task.workers, task.due_tick) == (0, 3, 0, 3)
            assert company.stock[2] == 95
        elif ctx.tick == 4:
            assert company.stock[2] == 98 and company.employed == 1
            assert not company.production

    if mode == "market":
        exp.market(_empty)
    else:
        @exp.allocate
        def central(orders, plan, ctx):
            if ctx.tick != 1:
                return
            assert len(plan.label("钢厂")) == 3
            plan["甲", "乙"].goods(2, 5, price=2)
            plan["甲", "乙"].loan(10, rate=0, duration=4)
            plan["家庭", "甲"].labor(2)
            plan["甲"].produce(0, 3)
            plan["甲"].fire(1).at(3)
            assert plan.at(1).employment[0].price == 6
            assert plan["甲"].at(3).layoffs[0].count == 1

    exp.run(4, seed=42)


def test_bad_expiry_prevents_first_market_call():
    exp = _experiment()
    calls = []

    @exp.decide(entity="甲")
    def bad(self, ctx):
        self.sell(2, 1, price=10)
        self.buy(2, 1, price=10, expires_at=3).at(3)

    @exp.market
    def observe(orders, ctx):
        calls.append(ctx.tick)

    with pytest.raises((ValueError, RuntimeError), match="expires_at"):
        exp.run(1, seed=42)
    assert not calls
