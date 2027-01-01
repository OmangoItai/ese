"""M5. A three-run ore/steel chain at precision 2, checked by hand."""
from dataclasses import replace
from fractions import Fraction

import pytest

from ese.loader import (FirmPlan, Payroll, Trade, ValidationError, World,
                        configure_industry, industry_inputs, solve_industry)
from ese.loader.industry_checks import Capacity, FinalUse, Start


def factory(population=5):
    base = World(seed=42, precision=2, rate_precision=6, pay_period=3,
                 tax_ratio=(0, 1), initial_mi={"ore": 2, "steel": 5})
    base.bank(money=0, stock={})
    base.government(money=0, stock={})
    base.good("ore", delivery=1)
    base.good("steel", delivery=0)
    base.recipe({}, {"ore": 3}, workers=1, duration=1)
    base.recipe({"ore": 3}, {"steel": 2}, workers=2, duration=2)
    base.households(1, people_per_household=population, money=50, key="home")
    data = industry_inputs(base, period=(1, 6), population=population,
                           opening={2: 300, 3: 0}, closing_on_hand={2: 300, 3: 0})
    solution = solve_industry(data, final_demand={2: 0, 3: 600})
    assert solution.output == {2: 900, 3: 600}
    return base, solution


def candidate(base, solution, *, rounding="ceil", arrival=3, stock="required",
              money="required", receipt=5, mill_capacity=3):
    schedule = (Start(1, 0, 3, None if arrival is None else {2: arrival}), Start(1, 1, 1, {3: 3}),
                Start(3, 1, 2, {3: 5}), FinalUse(5, 3, 600))
    # 4 x 0.6 gives two complete starts per mine. The mill employs two
    # workers from tick 1 and two more from tick 3, its first payday.
    firms = {
        0: FirmPlan("mines", 4, Fraction(3, 5), 200, {}, 1001,
                    (Trade(2, "sale", 2, 900, 200), Payroll(3, 3, 2))),
        1: FirmPlan("mill", mill_capacity, 1, 200, stock, money,
                    (Trade(2, "purchase", 2, 900, 200), Payroll(3, 2, 2),
                     Trade(receipt, "sale", 3, 600, 500))),
    }
    return configure_industry(base, solution, firms=firms, schedule=schedule,
                              rounding=rounding)


def test_rounded_capacity_startup_requirements_and_editable_copy():
    base, solution = factory()
    old, revision = base.build(), base.revision
    result = candidate(base, solution)
    assert result.status == "solved" and result.world is not base
    assert result.capacity == {0: Capacity(2, 2), 1: Capacity(1, 3)}
    assert result.available == {2: 1200, 3: 600}
    assert result.required_stock[1] == {2: 300}
    assert result.labor_peak == 5 and result.industry.labor_gap == 0
    assert result.industry.labor == ((1, 5, 5), (2, 2, 2), (3, 4, 4), (5, 0, 0))
    assert result.cash[1].opening == result.cash[1].required == 2600
    assert [row.balance for row in result.cash[1].entries] == [800, 0, 3000]

    world = result.world
    assert world.validate().ok and world.preview().industry == result.industry
    original = world.build()
    assert world.last_industry == result.industry
    ids = {b.key: b.ids for b in original.batches}
    assert sorted(dict(original.world.holdings(i))[0] for i in ids["mines"]) == [500, 501]
    (mill,) = ids["mill"]
    assert original.world.enterprise(mill) == ([3], 200)
    assert dict(original.world.holdings(mill)) == {0: 2600, 2: 300}

    result.batches[1].set(stock={"ore": "2.99"}, money="26.01")
    assert world.preview().industry.flows[0].before_first_arrival_gap == 1
    updated = world.build()
    assert dict(updated.world.holdings(mill)) == {0: 2601, 2: 299}
    assert world.last_industry.flows[0].before_first_arrival_gap == 1
    assert dict(original.world.holdings(mill)) == {0: 2600, 2: 300}
    assert old.world.n_entities == 4 and base.revision == revision and base.build() is old
    assert solution.model.opening == {2: 300, 3: 0}


def test_rounding_down_exposes_capacity_gap_without_cutting_demand():
    base, solution = factory()
    result = candidate(base, solution, rounding="floor")
    assert result.status == "resource_gap"
    assert result.capacity[0] == Capacity(1, 2) and result.available[2] == 600
    assert result.industry.over_capacity == ((0, 1),)
    assert result.industry.outputs[0].gap == 300
    assert result.industry.flows[0].consumed == 900
    assert solution.final_demand[3] == 600


def test_concurrent_labor_not_cumulative_hires():
    result = candidate(*factory(population=4))
    assert result.status == "resource_gap"
    assert result.labor_peak == 5 and result.industry.labor_gap == 1


def test_delayed_ore_with_fixed_opening_exposes_temporary_shortage():
    result = candidate(*factory(), arrival=4, stock={2: 300})
    assert result.status == "resource_gap"
    assert result.required_stock[1] == {2: 900}
    assert (3, 2, -600) in result.industry.inventory
    ore = result.industry.flows[0]
    assert ore.before_first_arrival_gap == 600 and ore.balance_error == 0
    assert ore.on_hand == 300


def test_same_net_income_different_cash_shortfall_with_fixed_opening():
    base, solution = factory()
    late = candidate(base, solution, money=2000)
    assert late.status == "resource_gap"
    cash = late.cash[1]
    assert (cash.opening, cash.required, cash.gap) == (2000, 2600, 600)
    assert [(e.tick, e.balance, e.gap) for e in cash.entries] == [
        (2, 200, 0), (3, -600, 600), (5, 2400, 0)]
    early = candidate(base, solution, money=2000, receipt=2)
    assert early.status == "solved"
    assert early.cash[1].required == 1800 and early.cash[1].gap == 0
    assert early.cash[1].entries[-1].balance == 2400


def test_whole_input_lots_stay_together_and_path_bindings_survive_edits():
    result = candidate(*factory(), mill_capacity=2)
    assert result.status == "solved" and result.capacity[1] == Capacity(2, 2)
    built = result.world.build()
    assert [dict(built.world.holdings(i)).get(2, 0) for i in built.batches[-1].ids] == [300, 0]
    # Swapping the product lists cannot transfer one batch's capacity to another.
    result.batches[0].set(products=["steel"])
    result.batches[1].set(products=["ore"])
    result.world.build()
    assert result.world.last_industry.over_capacity == ((0, 3), (1, 3))


def test_missing_conditions_fractional_starts_and_zero_capacity_do_not_publish():
    base, solution = factory()
    old = base.build()
    result = configure_industry(base, solution)
    assert result.status == "missing" and result.world is None
    assert set(result.missing) == {"firms", "schedule", "rounding"}
    assert candidate(base, solution, arrival=None).missing == ("schedule[0].arrivals[2]",)
    fractional = solve_industry(solution.model, final_demand={2: 0, 3: 301})
    result = candidate(base, fractional)
    assert result.status == "infeasible" and "multiples[1]" in result.conflicts
    assert result.world is None
    assert fractional.status == "solved" and fractional.multiples[1] == Fraction(301, 200)
    assert fractional.signed_status == "not_run" and fractional.signed_output == {}
    result = candidate(base, solution, mill_capacity=0)
    assert result.status == "resource_gap" and result.world is None
    assert "capacity[1]" in result.conflicts
    assert base.build() is old


@pytest.mark.parametrize("change", [
    dict(rounding="nearest"), dict(stock={9: 0}), dict(money=-1),
    dict(mill_capacity=True), dict(arrival=1),
])
def test_failed_candidate_keeps_source_world_and_cached_build(change):
    base, solution = factory()
    revision, built = base.revision, base.build()
    with pytest.raises(ValidationError):
        candidate(base, solution, **change)
    assert base.revision == revision and base.build() is built


def test_reject_a_different_world_precision_even_if_storage_coefficients_match():
    base, solution = factory()
    other = solve_industry(replace(solution.model, precision=0), final_demand=solution.final_demand)
    with pytest.raises(ValidationError, match="precision"):
        candidate(base, other)


def test_instant_delivery_is_usable_only_after_its_start():
    base = World(seed=42, precision=0, rate_precision=6, pay_period=1,
                 tax_ratio=(0, 1), initial_mi={"a": 1, "b": 1})
    base.bank(money=0, stock={})
    base.government(money=0, stock={})
    base.households(1, people_per_household=2, money=0)
    for good in ("a", "b"):
        base.good(good, delivery=0)
    base.recipe({}, {"a": 1}, workers=2, duration=0)
    base.recipe({"a": 1}, {"b": 1}, workers=2, duration=0)
    model = industry_inputs(base, period=(1, 2), opening={2: 0, 3: 0},
                            closing_on_hand={2: 0, 3: 0})
    solution = solve_industry(model, final_demand={2: 0, 3: 1})
    firms = {r: FirmPlan(str(r), 1, 1, 0, {}, 0, ()) for r in (0, 1)}
    a, b = Start(1, 0, 1, {2: 1}), Start(1, 1, 1, {3: 1})
    for order, needed in [((a, b), {}), ((b, a), {2: 1})]:
        schedule = (*order, FinalUse(1, 3, 1))
        result = configure_industry(base, solution, firms=firms, schedule=schedule, rounding="ceil")
        assert result.required_stock[1] == needed
        assert result.labor_peak == 2
        assert result.status == ("resource_gap" if needed else "solved")


def test_reconstruct_small_template_from_population_and_six_cycles(tmp_path):
    options = dict(seed=42, precision=2, rate_precision=6)
    reference = World.preset("small", **options)
    base = World.preset("small", batches={"S01": {"count": 0}, "S02": {"count": 0}},
                        **options)
    model = industry_inputs(base, period=(1, 31), population=6,
                            opening={2: 1200, 3: 0}, closing_on_hand={2: 1200, 3: 0})
    solution = solve_industry(model, per_capita={2: 0, 3: 600})
    schedule, farm, bakery = [], [], []
    for tick in range(1, 31, 5):
        due = tick + 4
        schedule.extend((Start(tick, 0, 1, {2: due}), Start(tick, 1, 1, {3: due}),
                         FinalUse(due, 3, 600)))
        wages = Payroll(due, 3, 4 if tick == 1 else 5)
        farm.extend((wages, Trade(due, "sale", 2, 1200, 250)))
        bakery.extend((Trade(due - 1, "purchase", 2, 1200, 250), wages,
                       Trade(due, "sale", 3, 600, 1000)))
    firms = {0: FirmPlan("farm", 6, 1, 200, "required", 3000, tuple(farm)),
             1: FirmPlan("bakery", 6, 1, 200, "required", 6000, tuple(bakery))}
    result = configure_industry(base, solution, firms=firms, schedule=schedule, rounding="ceil")
    assert result.status == "solved" and result.labor_peak == 6
    assert result.available == {2: 7200, 3: 3600}
    assert result.cash[0].required == 2400 and result.cash[1].required == 5400
    assert base.preview().scale["enterprises"].value == 0
    assert result.world.export(tmp_path / "candidate.bin").read_bytes() == (
        reference.export(tmp_path / "reference.bin").read_bytes())
    assert result.world.last_industry == reference.last_industry


def test_no_cash_receipts_for_nonexistent_firms():
    base, solution = factory()
    zero = solve_industry(solution.model, final_demand={2: 0, 3: 0})
    firms = {0: FirmPlan("mines", 1, 1, 0, {}, 0, (Trade(1, "sale", 2, 900, 200),)),
             1: FirmPlan("mill", 1, 1, 0, {}, 0, ())}
    result = configure_industry(base, zero, firms=firms, schedule=(), rounding="ceil")
    assert result.status == "resource_gap" and result.world is None
    assert "assets[0]" in result.conflicts
