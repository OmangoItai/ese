"""M4 hand calculations. Quantities are in storage units throughout."""
from dataclasses import replace
from fractions import Fraction

import pytest

from ese.loader import ValidationError, World
from ese.loader.industry_checks import Capacity, FinalUse, IndustryInputs, Recipe, Start
from ese.loader.solver import industry_inputs, solve_industry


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


def test_cycle_of_two_intermediate_goods():
    # x2 = 4 + x3 / 4, x3 = 2 + x2 / 2.
    data = chain(recipes={0: Recipe({3: 1}, {2: 2}, 1, 1),
                          1: Recipe({2: 1}, {3: 4}, 1, 1)})
    result = solve_industry(data, final_demand={2: 4, 3: 2})
    assert result.status == "solved"
    assert result.output == {2: Fraction(36, 7), 3: Fraction(32, 7)}
    assert result.consumption == {2: Fraction(8, 7), 3: Fraction(18, 7)}


def test_singular_balance_distinguishes_a_feasible_family_from_a_contradiction():
    data = chain(recipes={0: Recipe({3: 1}, {2: 1}, 1, 1),
                          1: Recipe({2: 1}, {3: 1}, 1, 1)},
                 closing_on_hand={2: 1, 3: 0})
    result = solve_industry(data, final_demand={2: 0, 3: 2})
    assert result.status == "solved"
    assert result.output[3] == result.output[2] + 2 and result.output[2] >= 0
    assert solve_industry(data, final_demand={2: 0, 3: 3}).status == "infeasible"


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


def test_capacity_gap_preserves_unconstrained_demand_and_output():
    data = chain(capacity={0: Capacity(1, 1), 1: Capacity(1, 2)})
    result = solve_industry(data, final_demand={2: 0, 3: 4})
    assert result.status == "resource_gap"
    assert result.output == {2: 6, 3: 4} and result.capacity_gaps == {2: 3}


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
