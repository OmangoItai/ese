"""M4 hand calculations. Quantities are in storage units throughout."""
from dataclasses import replace
from fractions import Fraction

import pytest

from ese.loader import (FirmPlan, ValidationError, World, configure_industry,
                        industry_inputs, solve_industry)
from ese.loader.industry_checks import Capacity, FinalUse, IndustryInputs, Recipe, Start


def chain(**changes):
    return replace(IndustryInputs(
        goods=(2, 3), period=(1, 6), population=4,
        recipes={0: Recipe({}, {2: 3}, 1, 1), 1: Recipe({2: 3}, {3: 2}, 2, 2)},
        opening={2: 3, 3: 0}, closing_on_hand={2: 3, 3: 0},
    ), **changes)


def test_demand_and_stock_changes_balance_per_good_without_mutating_inputs():
    # Draw down 1 raw unit and retain 2 finished units after serving 4.
    data = chain(closing_on_hand={2: 2, 3: 2})
    demand = {2: 0, 3: 4}
    result = solve_industry(data, final_demand=demand)
    assert result.status == "solved" and result.industry is None
    assert result.output == {2: 8, 3: 6}
    assert result.consumption == {2: 9, 3: 0}
    assert result.multiples == {0: Fraction(8, 3), 1: 3}
    assert data.opening == {2: 3, 3: 0} and data.targets is None
    assert demand == {2: 0, 3: 4}
    demand[3] = 9
    assert result.final_demand == {2: 0, 3: 4}
    for values in (result.output, result.consumption, result.final_demand, result.multiples):
        with pytest.raises(TypeError):
            values[0] = 0


def test_population_times_fractional_demand_is_exact():
    result = solve_industry(chain(), per_capita={2: 0, 3: Fraction(1, 3)})
    assert result.status == "solved"
    assert result.final_demand == {2: 0, 3: Fraction(4, 3)}
    assert result.output == {2: 2, 3: Fraction(4, 3)}
    assert result.multiples == {0: Fraction(2, 3), 1: Fraction(2, 3)}


def test_fractional_stocks_only_apply_to_period_balance():
    data = chain(opening={2: Fraction(1, 2), 3: 0},
                 closing_on_hand={2: Fraction(1, 4), 3: 0})
    result = solve_industry(data, final_demand={2: 1, 3: 0})
    assert result.output[2] == Fraction(3, 4)
    assert result.multiples[0] == Fraction(1, 4)
    assert result.model.opening == data.opening
    with pytest.raises(ValidationError, match="汇总量须为非负整数"):
        solve_industry(replace(data, schedule=()), final_demand={2: 1, 3: 0})
    with pytest.raises(ValidationError, match="汇总量须为非负整数"):
        configure_industry(None, result, schedule=())
    with pytest.raises(ValidationError, match=r"opening\[2\]"):
        solve_industry(replace(data, opening={2: Fraction(-1, 2)}))
    with pytest.raises(ValidationError, match="4096"):
        solve_industry(replace(data, opening={2: Fraction(1, 10**4096)}))


def test_cycle_of_two_intermediate_goods():
    # x2 = 4 + x3 / 4, x3 = 2 + x2 / 2.
    data = chain(recipes={0: Recipe({3: 1}, {2: 2}, 1, 1),
                          1: Recipe({2: 1}, {3: 4}, 1, 1)})
    result = solve_industry(data, final_demand={2: 4, 3: 2})
    assert result.status == "solved"
    assert result.output == {2: Fraction(36, 7), 3: Fraction(32, 7)}
    assert result.consumption == {2: Fraction(8, 7), 3: Fraction(18, 7)}


def _balance_world(*goods):
    base = World(seed=42, precision=0, rate_precision=6, pay_period=1,
                 tax_ratio=(0, 1), initial_mi=dict.fromkeys(goods, 1))
    base.bank(money=0, stock={})
    base.government(money=0, stock={})
    for good in goods:
        base.good(good, delivery=0)
    return base


def _check_diagnosis(base, result, conflict, status, expected):
    assert result.status == "infeasible" and result.conflicts == (conflict,)
    assert result.output == result.consumption == result.multiples == {}
    assert result.signed_status == status
    assert list(result.signed_output.items()) == list(expected.items())
    assert all(isinstance(q, Fraction) for q in result.signed_output.values())
    with pytest.raises(TypeError):
        result.signed_output[2] = 0
    with pytest.raises(AttributeError):
        result.signed_status = "not_run"
    firms = {r: FirmPlan(str(r), 1, 1, 0, {}, 0, ()) for r in result.paths.values()}
    candidate = configure_industry(base, result, firms=firms, schedule=(), rounding="ceil")
    assert candidate.status == "infeasible" and candidate.conflicts == result.conflicts
    assert candidate.world is None and not candidate.batches


def test_singular_balance_distinguishes_a_feasible_family_from_a_contradiction():
    base = _balance_world("a", "b")
    base.recipe({"b": 1}, {"a": 1}, workers=1, duration=1)
    base.recipe({"a": 1}, {"b": 1}, workers=1, duration=1)
    data = industry_inputs(base, period=(1, 6), opening={2: 3, 3: 0},
                           closing_on_hand={2: 1, 3: 0})
    result = solve_industry(data, final_demand={2: 0, 3: 2})
    assert result.status == "solved" and result.output == {2: 0, 3: 2}
    assert result.signed_status == "not_run" and result.signed_output == {}
    impossible = solve_industry(data, final_demand={2: 0, 3: 3})
    _check_diagnosis(base, impossible, "balance[3]", "inconsistent", {})


def test_signed_family_zeroes_free_variables_in_good_id_order():
    base = _balance_world("a", "b", "c")
    base.recipe({"b": 1}, {"a": 1}, workers=1, duration=1)
    base.recipe({"a": 1}, {"b": 1}, workers=1, duration=1)
    base.recipe({}, {"c": 1}, workers=1, duration=1)
    data = industry_inputs(base, period=(1, 6), opening={2: 3, 3: 0, 4: 1},
                           closing_on_hand={2: 1, 3: 0, 4: 0})
    result = solve_industry(replace(data, goods=(4, 3, 2)), final_demand={4: 0, 3: 2, 2: 0})
    _check_diagnosis(base, result, "balance[4]", "multiple", {2: -2, 3: 0, 4: -1})
    x = result.signed_output
    assert (x[2] - x[3], x[3] - x[2], x[4]) == (-2, 2, -1)


def test_signed_solution_swaps_rows_when_first_coefficient_is_zero():
    base = _balance_world("a", "b")
    base.recipe({"a": 1, "b": 1}, {"a": 1}, workers=1, duration=1)
    base.recipe({"a": 1}, {"b": 2}, workers=1, duration=1)
    data = industry_inputs(base, period=(1, 6), opening={2: 1, 3: 0},
                           closing_on_hand={2: 0, 3: 0})
    result = solve_industry(data, final_demand={2: 0, 3: 3})
    _check_diagnosis(base, result, "balance[3]", "unique", {2: -1, 3: 2})
    x = result.signed_output
    assert (x[2] - x[2] - x[3] / 2, x[3] - x[2]) == (-1, 3)


def test_signed_grain_solution_is_exact_and_cleared_after_demand_change():
    base = _balance_world("grain")
    base.recipe({"grain": 1}, {"grain": 5}, workers=1, duration=1)
    data = industry_inputs(base, period=(1, 6), opening={2: 100}, closing_on_hand={2: 20})
    for demand, expected in [(60, -25), (79, Fraction(-5, 4))]:
        result = solve_industry(data, final_demand={2: demand})
        _check_diagnosis(base, result, "balance[2]", "unique", {2: expected})
        x = result.signed_output[2]
        assert 100 + x - x / 5 - demand == 20
    adjusted = solve_industry(data, final_demand={2: 80})
    assert adjusted.status == "solved" and adjusted.output == {2: 0}
    assert adjusted.signed_status == "not_run" and adjusted.signed_output == {}


def test_signed_solution_enforces_digit_limit_after_division():
    data = IndustryInputs((2,), {0: Recipe({2: 1}, {2: 5}, 1, 1)}, period=(1, 6),
                          precision=0, opening={2: 1}, closing_on_hand={2: 0})
    # Both demand and RHS fit. Dividing the negative RHS by 4/5 exceeds the limit.
    with pytest.raises(ValidationError, match="NUMERIC balance"):
        solve_industry(data, final_demand={2: Fraction(1, 10**4096 - 1)})


def test_negative_output_cannot_be_clamped_to_zero():
    data = chain(closing_on_hand={2: 0, 3: 0})
    assert solve_industry(data, final_demand={2: 0, 3: 1}).status == "infeasible"


def test_explicit_path_required_for_alternatives():
    data = chain(recipes={**chain().recipes, 2: Recipe({2: 1}, {3: 2}, 1, 2)})
    demand = {2: 0, 3: 4}
    result = solve_industry(data, final_demand=demand)
    assert result.status == "missing" and result.missing
    selected = solve_industry(data, final_demand=demand, paths={3: 2})
    assert selected.output == {2: 2, 3: 4}


def test_resolved_world_uses_rounded_coefficients_and_does_not_publish_or_edit():
    w = World(seed=42, precision=2, rate_precision=6, pay_period=5,
              tax_ratio=(0, 1), initial_mi={"wheat": 2.5, "bread": 10})
    w.bank(money=60, stock={})
    w.government(money=0, stock={})
    w.good("wheat", delivery=1)
    w.good("bread", delivery=1)
    w.recipe({}, {"wheat": "12.005"}, workers=3, duration=3)
    w.recipe({"wheat": "11.995"}, {"bread": 6}, workers=3, duration=3)
    revision = w.revision
    opening = {2: 1200, 3: 0}
    data = industry_inputs(w, period=(1, 31), opening=opening,
                           closing_on_hand=opening, population=6)
    result = solve_industry(data, per_capita={2: 0, 3: 600})
    assert result.output == {2: 7200, 3: 3600}
    assert result.multiples == {0: 6, 1: 6}
    assert w.revision == revision and w._cache is None and w.last_industry is None
    data.recipes[0].outputs[2] = opening[2] = 0
    assert result.model.opening[2] == result.model.recipes[0].outputs[2] == 1200


def test_missing_producer_is_not_an_infinite_supply():
    result = solve_industry(chain(suppliers={3: (range(3, 4),)}), final_demand={2: 0, 3: 4})
    assert result.status == "resource_gap" and result.capacity_gaps == {2: 6}


def test_no_implicit_allocation_of_co_products():
    data = chain(recipes={0: Recipe({}, {2: 3, 3: 2}, 1, 1)})
    with pytest.raises(ValidationError, match="联产"):
        solve_industry(data, final_demand={2: 3, 3: 2})


@pytest.mark.parametrize("changes,options", [
    ({"period": None}, {"final_demand": {2: 0, 3: 4}}),
    ({"opening": {3: 0}}, {"final_demand": {2: 0, 3: 4}}),
    ({"closing_on_hand": None}, {"final_demand": {2: 0, 3: 4}}),
    ({"population": None}, {"per_capita": {2: 0, 3: 1}}),
    ({}, {"final_demand": {3: 4}}),
    ({}, {}),
])
def test_missing_is_not_zero_or_infeasible(changes, options):
    result = solve_industry(chain(**changes), **options)
    assert result.status == "missing" and result.missing
    assert result.signed_status == "not_run" and result.signed_output == {}


def test_capacity_gap_preserves_unconstrained_demand_and_output():
    data = chain(capacity={0: Capacity(1, 1), 1: Capacity(1, 2)})
    result = solve_industry(data, final_demand={2: 0, 3: 4})
    assert result.status == "resource_gap"
    assert result.output == {2: 6, 3: 4} and result.capacity_gaps == {2: 3}
    assert result.signed_status == "not_run" and result.signed_output == {}


@pytest.mark.parametrize("arrival,status", [(3, "solved"), (4, "resource_gap")])
def test_late_arrival_is_a_timing_gap_even_when_period_totals_balance(arrival, status):
    data = chain(
        suppliers={2: (range(3, 5),), 3: (range(5, 6),)},
        capacity={0: Capacity(2, 1), 1: Capacity(1, 2)},
        schedule=(Start(1, 0, 2, {2: arrival}), Start(1, 1, 1, {3: 3}),
                  Start(3, 1, 1, {3: 5}), FinalUse(5, 3, 4)),
    )
    result = solve_industry(data, final_demand={2: 0, 3: 4})
    assert result.status == status
    assert result.output == {2: 6, 3: 4} and not result.capacity_gaps
    assert all(row.balance_error == 0 for row in result.industry.flows)
    assert ((3, 2, -3) in result.industry.inventory) == (arrival == 4)
    assert data.targets is None

    priced = replace(data, precision=2, targets={2: 6, 3: 4})
    view = priced.actual
    assert view.targets[3] == Fraction(1, 25)
    assert view.schedule[0].multiples == 2 and view.schedule[0].arrivals[2] == arrival
    assert view.schedule[-1].qty == Fraction(1, 25) and view.schedule[-1].tick == 5
    solved = solve_industry(priced, final_demand={2: 0, 3: "0.04"}, units="actual")
    report = solved.actual.industry
    assert report.flows[0].produced == Fraction(3, 50)
    assert report.flows[0].consumed == Fraction(3, 50)
    assert solved.industry.actual.flows[1].final_use == Fraction(1, 25)
    assert report.outputs[1].target == report.outputs[1].available == Fraction(1, 25)
    assert ((3, 2, Fraction(-3, 100)) in report.inventory) == (arrival == 4)
    assert report.labor == solved.industry.labor
    assert solved.industry.flows[1].final_use == 4


@pytest.mark.parametrize("options", [
    {"final_demand": {2: 0, 3: -1}},
    {"final_demand": {2: 0, 3: True}},
    {"per_capita": {2: 0, 3: float("nan")}},
    {"final_demand": {2: 0, 3: Fraction(1, 10**4096)}},
    {"final_demand": {2: 0, 3: 4, 99: 1}},
    {"final_demand": {2: 0, 3: 4}, "paths": {3: 0}},
    {"final_demand": {2: 0, 3: 4}, "paths": {3: 99}},
    {"final_demand": {2: 0, 3: 4}, "per_capita": {2: 0, 3: 1}},
])
def test_malformed_assumptions_are_validation_errors(options):
    with pytest.raises(ValidationError):
        solve_industry(chain(), **options)


@pytest.mark.parametrize("changes", [
    {"opening": [(2, 0)]}, {"capacity": {0: 1}},
    {"schedule": (Start(1, 0, 1, ((2, 3),)),)},
    {"schedule": (Start(1, 99, 1),)}, {"schedule": {FinalUse(3, 3, 1)}},
])
def test_structural_errors_are_not_hidden_by_missing_demand(changes):
    with pytest.raises(ValidationError):
        solve_industry(chain(**changes))
