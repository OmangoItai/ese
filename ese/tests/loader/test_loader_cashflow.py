"""Hand-calculated batch cash requirements in integer storage units."""
import pytest

from ese.loader.cashflow import Payroll, Trade, cash_flow
from ese.loader.errors import ValidationError
from ese.loader.rules import I64, U64


def report(events=(), **changes):
    settings = dict(period=(1, 11), goods=(2, 3), wage=200, money=4000,
                    precision=2, tax_ratio=(0, 1))
    return cash_flow(events, **{**settings, **changes})


def test_late_receipt_does_not_cancel_payroll_shortfall():
    # Hiring three workers at tick 1 leaves four elapsed ticks to payday 5.
    events = [Trade(6, "sale", 3, 600, 1000), Payroll(5, 3, 4),
              Trade(4, "purchase", 2, 1200, 250), Payroll(10, 3, 5)]
    actual = report(events)
    assert (actual.opening, actual.required, actual.gap) == (4000, 5400, 1400)
    assert [(e.tick, e.amount, e.balance, e.gap) for e in actual.entries] == [
        (4, -3000, 1000, 0), (5, -2400, -1400, 1400),
        (6, 6000, 4600, 0), (10, -3000, 1600, 0),
    ]
    assert [e.event_index for e in actual.entries] == [2, 1, 0, 3]
    funded = report(events, money="required")
    assert (funded.opening, funded.required, funded.gap) == (5400, 5400, 0)
    assert min(e.balance for e in funded.entries) == 0
    assert report(events, money=5399).gap == 1


def test_same_tick_order_changes_peak_need_even_when_closing_cash_matches():
    receipt, payment = Trade(5, "sale", 3, 300, 1000), Payroll(5, 3, 4)
    early = report((receipt, payment), money=0)
    late = report((payment, receipt), money=0)
    assert early.gap == 0 and late.gap == 2400
    assert early.entries[-1].balance == late.entries[-1].balance == 600


@pytest.mark.parametrize("price,gross,tax", [
    (0, 0, 0), (50, 0, 0), (51, 1, 0), (150, 2, 1), (250, 2, 1),
    (299, 3, 1), (300, 3, 2),
])
def test_gross_and_tax_round_independently_per_trade(price, gross, tax):
    events = (Trade(1, "purchase", 2, 1, price), Trade(1, "purchase", 2, 1, price),
              Trade(2, "sale", 3, 1, price))
    result = report(events, money="required", tax_ratio=(1, 2))
    assert result.required == 2 * gross
    assert [e.amount for e in result.entries] == [-gross, -gross, gross - tax]


def test_sparse_period_and_aggregate_cash_exceeding_one_account():
    assert report(money="required").opening == 0
    assert report().entries == ()
    events = (Payroll(1, 1, 1), Payroll(U64 - 1, 1, 1))
    result = report(events, period=(1, U64), wage=I64, money=2 * I64 - 1)
    assert result.required == 2 * I64 and result.gap == 1
    assert len(result.entries) == 2


@pytest.mark.parametrize("event,field", [
    (None, ""), (Payroll(0, 1, 1), ".tick"), (Payroll(11, 1, 1), ".tick"),
    (Payroll(1, False, 2), ".workers"), (Payroll(1, 1, 0), ".ticks"),
    (Payroll(1, I64, 2), ".amount"), (Trade(1, "return", 2, 1, 1), ".kind"),
    (Trade(1, "sale", 4, 1, 1), ".good_id"), (Trade(1, "sale", 2, 0, 1), ".qty"),
    (Trade(1, "sale", 2, 1, -1), ".price"), (Trade(1, "sale", 2, I64, 101), ".amount"),
])
def test_invalid_event_identifies_the_original_position(event, field):
    with pytest.raises(ValidationError) as exc:
        report((Payroll(2, 1, 1), event))
    assert exc.value.report.errors[0].field_path == "events[1]" + field


@pytest.mark.parametrize("change", [
    dict(period=None), dict(period=(2, 2)), dict(goods=(1,)), dict(goods=(2, 2)),
    dict(goods=None), dict(wage=True), dict(money=-1), dict(money="auto"),
    dict(precision=39), dict(tax_ratio=None), dict(tax_ratio=(1, 0)),
    dict(tax_ratio=(3, 2)), dict(events=None), dict(events=set()),
])
def test_invalid_assumptions_are_rejected_even_without_movements(change):
    with pytest.raises(ValidationError):
        report(**change)
