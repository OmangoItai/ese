"""Y09。银行读取当期待偿债务和本批到期成交单。"""
from fractions import Fraction

import pytest
from ese.loader import World
from esey import Experiment


def _assert_readonly(row, field):
    before = getattr(row, field)
    with pytest.raises(AttributeError, match=rf"{field}.*只读"):
        setattr(row, field, 0)
    with pytest.raises(AttributeError, match=rf"{field}.*只读"):
        delattr(row, field)
    assert getattr(row, field) == before


def firms(cash, goods=(0,), inventory=None):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1, tax_ratio=(0, 1),
              initial_mi={f"G{i}": 1 for i in range(len(goods))})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for i, delivery in enumerate(goods):
        w.good(f"G{i}", delivery=delivery)
    for i, money in enumerate(cash, 3):
        w.enterprise(f"E{i}", products=[], stock=(inventory or {}).get(i, {}),
                     money=money, wage=0, labels=["企业"])
    return Experiment(w, mode="central")


def test_policy_preserves_unmodified_fields_and_reduces_ratios():
    x = firms([0])
    read = {}

    @x.allocate
    def see(orders, plan, ctx):
        read[ctx.tick] = dict(ctx.gov)

    @x.regulate
    def change(gov, ctx):
        if ctx.tick == 1:
            gov.tax = 0.10
            gov["补贴"] = 500
        elif ctx.tick == 10:
            gov.tax = 0.05
        elif ctx.tick == 11:
            gov.tax = (2, 10)
    x.run(12, seed=42)
    for i, ratio in [(2, (1, 10)), (11, (1, 20)), (12, (1, 5))]:
        assert read[i]["tax_ratio"] == ratio and read[i]["补贴"] == 500


@pytest.mark.parametrize("bad", [(1, 0), (1, -2), (True, 1), True, 1.1, -0.1,
                                  float("inf"), (1, 2**63)])
def test_policy_rejects_invalid_ratio(bad):
    x = firms([0])
    x.allocate(lambda orders, plan, ctx: None)

    @x.regulate
    def change(gov, ctx):
        gov.tax = bad
    with pytest.raises(ValueError):
        x.run(1)


def test_d1_cash_order_and_defaults():
    def run(custom):
        x = firms([0, 41, 80, 70, 0], inventory={7: {"G0": 1}})

        @x.allocate(every=30)
        def lend(orders, plan, ctx):
            for i in range(43):
                if i == 17:
                    plan[5, 3].loan(80, rate=0, duration=1)
                elif i == 42:
                    plan[6, 3].loan(70, rate=0, duration=1)
                else:
                    plan[4, 7].loan(1, rate=0, duration=5)
            plan[7, 3].goods(2, 1, price=50)

        if custom:
            @x.order_debts
            def repay(debts, ctx):
                if not debts:
                    return []
                a, b = debts
                _assert_readonly(a, "outstanding")
                assert [(d.id, d.debtor_id, d.creditor_id, d.cash, d.outstanding)
                        for d in debts] == [(17, 3, 5, 100, 80), (42, 3, 6, 100, 70)]
                return [(b.id, 70), (a.id, 30)]

        result = x.run(2, seed=42, reports=True)
        return [(d.debt_id, d.default_amount) for r in result.reports for d in r.defaults]
    assert run(False) == [(42, 50)]
    assert run(True) == [(17, 50)]


def test_d2_separate_old_and_new_batches(tmp_path):
    x = firms([0, 1000, 50], (1, 1, 3, 0),
              {3: {"G0": 2, "G1": 2, "G2": 64, "G3": 4}})
    seen = []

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
            _assert_readonly(orders[0], "qty")
            seen.append([o.order_id for o in orders])
            assert all(o.qty == 2 and o.price_min == Fraction(25, 2) for o in orders)
        return orders[::-1]

    result = x.run(2, seed=42, log=tmp_path / "delivery")
    assert seen == [[17, 42], [51, 52]]
    assert [(r["good_id"], r["dst"][0]) for r in result.moves(kind="t3_settle")
            if r["good_id"] >= 2] == [(3, 4), (2, 4), (5, 5), (5, 4)]


def test_partial_payment_and_liquidation():
    x = firms([100, 0, 0], inventory={4: {"G0": 7}})
    observed = []
    stale = []

    @x.allocate(every=30)
    def lend(orders, plan, ctx):
        plan[3, 4].loan(100, rate=0, duration=1)

    @x.order_debts
    def pay(debts, ctx):
        return [(debt.id, 40) for debt in debts]

    @x.declare_bankruptcy
    def declare(enterprises, ctx):
        firms = {e.id: e for e in enterprises}
        if ctx.tick == 2:
            e = firms[4]
            stale.append(e)
            debt, = e.debts
            _assert_readonly(e, "cash")
            _assert_readonly(debt, "outstanding")
            assert e.cash == 60 and debt.id == 0 and debt.outstanding == 60
            assert firms[3].claims[0].creditor_id == 3
            e.declare_bankruptcy()
            e.settle_in_kind(debt, "G0", 7, amount=35)
            e.write_off(debt, 25)
        if ctx.tick == 3:
            with pytest.raises(PermissionError):
                stale[0].declare_bankruptcy()
            assert not firms[4].debts and firms[4].bankrupt
            firms[4].transfer(0, 60, to=5)
        if ctx.tick == 4:
            observed.append((4 not in firms, firms[5].cash))
    x.run(4, seed=42)
    assert observed == [(True, 60)]
