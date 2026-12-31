"""Schedule examples in integer storage units, independent of formal expansion."""
from dataclasses import replace

import pytest

from ese.loader.errors import ValidationError
from ese.loader.industry_checks import (
    Capacity, FinalUse, IndustryInputs, Recipe, Scale, Start, check_industry,
    meets_benchmark,
)


SCALE = Scale(42, 2, 3)


def chain():
    # Two producers make 6 units. One arrives in time for the second run,
    # the other stays in transit. Each run uses 3 units and makes 2.
    return IndustryInputs(
        goods=(2, 3),
        recipes={0: Recipe({}, {2: 3}, 1, 1), 1: Recipe({2: 3}, {3: 2}, 2, 2)},
        suppliers={2: (range(3, 5),), 3: (range(5, 6),)},
        period=(1, 6),
        schedule=(Start(1, 0, 1, {2: 3}), Start(1, 0, 1, {2: 7}),
                  Start(1, 1, 1, {3: 3}), Start(3, 1, 1, {3: 5}),
                  FinalUse(5, 3, 4)),
        opening={2: 3, 3: 0}, closing_on_hand={2: 0, 3: 0}, population=4,
        capacity={0: Capacity(2, 1), 1: Capacity(1, 2)}, targets={2: 6, 3: 4},
    )


def test_complete_schedule_checks_scale_seed_balance_and_concurrency():
    data = chain()
    report = check_industry(data)
    assert not report.missing
    assert report.unserved_inputs == ()
    assert report.labor == ((1, 4, 4), (2, 2, 2), (3, 2, 2), (5, 0, 0))
    assert report.labor_gap == 0
    raw, finished = report.flows
    assert (raw.produced, raw.consumed, raw.in_transit, raw.on_hand) == (6, 6, 3, 0)
    assert (finished.produced, finished.final_use, finished.in_transit) == (4, 4, 0)
    assert raw.balance_error == finished.balance_error == 0
    assert meets_benchmark(report, SCALE, SCALE)
    for field in ("seed", "households", "enterprises"):
        assert not meets_benchmark(report, SCALE, replace(SCALE, **{field: 9}))
    changed = check_industry(replace(data, closing_on_hand={2: 3, 3: 0}))
    assert changed.flows[0].balance_error == -3
    assert not meets_benchmark(changed, SCALE, SCALE)


def test_late_arrival_cannot_erase_an_earlier_shortage_or_count_twice():
    data = chain()
    delayed = replace(data.schedule[0], arrivals={2: 4})
    report = check_industry(replace(data, schedule=(delayed, *data.schedule[1:])))
    assert report.startable[-1] == (3, 0)
    assert (3, 2, -3) in report.inventory
    assert (4, 2, 0) in report.inventory
    raw = report.flows[0]
    assert raw.before_first_arrival_gap == 3
    assert raw.material_gap == raw.balance_error == 0
    assert not meets_benchmark(report, SCALE, SCALE)
    assert data.schedule[0].arrivals == {2: 3}
    no_stock = check_industry(replace(data, opening={2: 0, 3: 0}))
    assert no_stock.flows[0].material_gap == 3
    assert no_stock.startable[2:] == ((2, 0), (3, 0))
    assert no_stock.flows[0].on_hand == -3


def test_absent_upstream_and_capacity_are_economic_gaps():
    data = chain()
    removed = check_industry(replace(data, suppliers={3: (range(5, 6),)}))
    assert removed.unserved_inputs == (2,)
    assert removed.outputs[0].available == 0
    assert removed.outputs[0].gap == 6
    assert not meets_benchmark(removed, SCALE, SCALE)
    reduced = replace(data, capacity={0: Capacity(1, 1), 1: Capacity(1, 1)})
    report = check_industry(replace(reduced, population=3))
    assert report.over_capacity == ((0, 1), (1, 1))
    assert [out.gap for out in report.outputs] == [3, 2]
    assert report.labor_gap == 1
    assert report.flows[0].produced == 6  # Preserve the stated assumptions.


def test_zero_duration_releases_immediately_and_same_tick_order_is_preserved():
    data = chain()
    report = check_industry(replace(
        data, recipes={0: Recipe({}, {2: 3}, 4, 0), 1: Recipe({2: 3}, {3: 2}, 2, 0)},
        schedule=(Start(1, 0, 2, {2: 1}), Start(1, 1, 2, {3: 1}), FinalUse(1, 3, 4)),
        opening={2: 0, 3: 0}, population=8,
    ))
    assert report.labor == ((1, 8, 0),)
    assert report.startable == ((0, 2), (1, 2))
    assert meets_benchmark(report, SCALE, SCALE)


def test_unfinished_production_is_not_available_in_the_period():
    data = chain()
    report = check_industry(replace(data, schedule=(Start(5, 0, 2),)))
    assert report.flows[0].produced == 0
    assert report.outputs[0].gap == 6
    assert report.labor == ((5, 2, 2),)


def test_missing_data_only_suppresses_dependent_indicators():
    data = chain()
    first = replace(data.schedule[0], arrivals=None)
    report = check_industry(replace(
        data, population=None, schedule=(first, *data.schedule[1:]),
        capacity={1: Capacity(1, 2)}, closing_on_hand={2: 0},
    ))
    assert report.missing == ("capacity[0]", "closing_on_hand[3]", "population",
                              "schedule[0].arrivals[2]")
    assert report.labor_gap is None and report.labor[0][1] == 4
    assert report.outputs[0].available is report.outputs[0].gap is None
    assert report.outputs[1].gap == 0
    assert report.flows[0].on_hand is report.flows[0].material_gap is None
    assert report.flows[1].on_hand == 0 and report.flows[1].balance_error is None
    assert report.startable[2:] == ((2, 1), (3, None))
    assert not meets_benchmark(report, SCALE, SCALE)
    partial = check_industry(replace(data, opening={3: 0}, suppliers=None))
    assert partial.flows[0].before_first_arrival_gap is None
    assert partial.unserved_inputs is partial.sources is None
    assert partial.startable[2:] == ((2, None), (3, None))
    for field in ("schedule", "period"):
        incomplete = check_industry(replace(data, **{field: None}))
        assert incomplete.flows is incomplete.labor is None and field in incomplete.missing


def test_joint_output_requires_a_common_firm_without_expanding_ranges():
    data = IndustryInputs(
        goods=(2, 3, 4), recipes={0: Recipe({}, {2: 1, 3: 1}, 0, 0),
                                  1: Recipe({2: 1}, {4: 1}, 0, 0)},
        suppliers={2: (range(3, 999_999_999),), 3: (range(5, 6), range(9, 12))},
    )
    report = check_industry(data)
    assert report.sources[0] == (0, (range(5, 6), range(9, 12)))
    assert report.unserved_inputs == ()
    bound = check_industry(replace(data, recipe_ranges={0: range(4, 10)}))
    assert bound.sources[0] == (0, (range(5, 6), range(9, 10)))
    assert bound.sources[1] == report.sources[1]
    missing = check_industry(replace(data, suppliers={2: (range(3, 5),), 3: (range(5, 6),)}))
    assert missing.unserved_inputs == (2,)


def test_unknown_final_use_tick_keeps_totals_but_cannot_certify_inventory():
    data = chain()
    untimed = (*data.schedule[:-1], FinalUse(None, 3, 4))
    report = check_industry(replace(data, schedule=untimed))
    assert report.missing == ("schedule[4].tick",)
    assert all(q is None for _, g, q in report.inventory if g == 3)
    assert report.flows[1].on_hand == report.flows[1].balance_error == 0
    assert report.flows[1].before_first_arrival_gap is None
    assert not meets_benchmark(report, SCALE, SCALE)


def test_large_period_totals_and_sparse_timeline():
    data = chain()
    amount, end = 10**20, 2**32
    report = check_industry(replace(
        data, period=(0, end), opening={2: amount, 3: amount},
        closing_on_hand={2: amount, 3: 0}, schedule=(FinalUse(end - 1, 3, amount),),
    ))
    assert report.inventory == ((end - 1, 3, 0),)
    assert report.flows[1].balance_error == 0


@pytest.mark.parametrize("changes,code", [
    ({"recipes": {0: Recipe({99: 1}, {2: 1}, 1, 1)}, "period": None}, "REFERENCE"),
    ({"opening": {7: 1}}, "REFERENCE"),
    ({"suppliers": {2: (range(3, 10), range(8, 9))}}, "SCHEMA"),
    ({"recipe_ranges": {0: range(3, 10, 2)}}, "SCHEMA"),
    ({"recipe_ranges": {9: range(3, 10)}}, "REFERENCE"),
    ({"schedule": (Start(1, 0, 1, {2: 1}),)}, "SCHEMA"),
    ({"schedule": (Start(1, 0, 1, {3: 2}),)}, "REFERENCE"),
    ({"schedule": (FinalUse(6, 3, 1),)}, "SCHEMA"),
    ({"schedule": (Start(1, 1, True),)}, "SCHEMA"),
    ({"capacity": {0: Capacity(-1, 1)}}, "SCHEMA"),
])
def test_structural_errors_even_if_other_inputs_are_missing(changes, code):
    with pytest.raises(ValidationError, match=code):
        check_industry(replace(chain(), **changes))
