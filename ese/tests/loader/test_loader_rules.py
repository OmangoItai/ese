"""M1 declarations resolve into typed rules. Sampling itself belongs to Rust."""
from dataclasses import FrozenInstanceError

import pytest

from ese.loader import (ValidationError, choice, lognormal, maximum, minimum,
                        normal, ref, sample, uniform)
from ese.loader.plan import Draft
from ese.loader.rules import Binary, Choice, Decimal, Ref, SamplePlan, Uniform, ZERO


def draft():
    w = Draft(seed=42, precision=2, rate_precision=6, pay_period=10,
              tax_ratio=(0, 1), initial_mi={"oil": 2, "iron": uniform(1, 5), "auto": 100})
    w.bank(money=1, stock={})
    w.government(money=1, stock={})
    oil = w.good("oil", delivery=1)
    iron = w.good("iron", delivery=1)
    auto = w.good("auto", delivery=2)
    w.recipe({oil: 1}, {iron: 1, auto: 1}, workers=1, duration=1)
    return w, oil, iron, auto


def test_typed_rules_preserve_tree_order_and_sample_candidates():
    w, oil, iron, auto = draft()
    values = [10, 100]
    weights = [9, 1]
    variables = {
        "tier": choice(values, weights),
        "size": maximum(1, minimum(ref("tier"), ref("offset") + 1)),
        "offset": normal(3, 0),
        "w": lognormal(8, 1),
    }
    firms = w.enterprises(
        1_000_000, key="producers", variables=variables, products=sample(2),
        wage=200 - ref("w") / 100, money=100 * ref("size"),
        stock={oil: uniform(0, 10)}, stock_per_product=2 * ref("size"),
        bounds={"v:offset": (-1, 10), "wage": (0, None), "stock:good:0": (1, 3)},
    )
    values.clear()
    weights.clear()
    variables.clear()
    firms[10:100][2:5].set(products=sample(1, [auto, iron, auto]), wage=1)
    firms[13].set(wage=uniform(2, 3))
    result = w._plan()
    assert isinstance(result.initial_mi[1].rule, Uniform)
    plan, = result.batches
    assert plan.count == 1_000_000 and plan.key == "producers"
    assert [v.key for v in plan.variables] == ["offset", "tier", "size", "w"]
    offset, tier, size, wage = plan.variables
    assert offset.bounds.low.negative and offset.rule.log is False and wage.rule.log is True
    assert isinstance(tier.rule, Choice)
    assert [n.digits for n in tier.rule.weights] == ["9", "1"]
    assert [n.digits for n in tier.rule.values] == ["10", "100"]
    assert size.rule.op == "Max" and size.rule.right.op == "Min"
    assert size.rule.right.right.op == "Add"
    assert plan.fields.wage.base == Binary("Sub", Decimal(False, "200", 0),
                                           Binary("Div", Ref("w"), Decimal(False, "100", 0)))
    assert plan.fields.wage.bounds.low == ZERO
    assert [(s.start, s.stop) for s in plan.fields.wage.segments] == [
        (12, 13), (13, 14), (14, 15)]
    field, = plan.fields.stock
    assert field.good_key == "good:0" and field.rule.bounds.high.digits == "3"
    default = plan.fields.products.base
    assert isinstance(default, SamplePlan)
    assert default.k == 2 and [c.good_id for c in default.candidates] == [3, 4]
    segment, = plan.fields.products.segments
    assert segment.rule.k == 1 and segment.rule.candidates == default.candidates
    with pytest.raises(FrozenInstanceError, match=r"SamplePlan\.k.*只读"):
        default.k = 1


def test_batch_reproducible_plan_for_variable_and_mapping_orders():
    def resolved(inverted):
        w, oil, iron, auto = draft()
        pairs = [("first", ref("z") * "0.1"), ("mid", ref("first") / 3),
                 ("z", choice([1, 3])), ("a", 20)]
        w.enterprises(10, variables=dict(reversed(pairs) if inverted else pairs),
                      products=sample(2, [auto, iron] if inverted else [iron, auto]),
                      wage=ref("a"), money=ref("mid"), stock={oil: ref("first")})
        return w._plan()
    left, right = resolved(False), resolved(True)
    assert left.batches == right.batches
    assert [v.key for v in left.batches[0].variables] == ["a", "z", "first", "mid"]


def test_failed_override_keeps_bounds_cache_and_revision():
    w, oil, iron, _ = draft()
    group = w.enterprises(12, products=sample(1), stock_per_product=2,
                          wage=uniform(1, 9), money=0, bounds={"wage": (2, 8)})
    plan = w._plan()
    for changes in [dict(products=sample(3)), dict(wage=10), dict(money=ref("missing")),
                    dict(stock={oil: ref("absent")}), dict(stock={iron: 0}),
                    dict(products=sample(1, [oil])), dict(bounds={"wage": (1, 9)})]:
        with pytest.raises(ValidationError):
            group[1:9].set(**changes)
        assert w._plan() is plan and w.revision == plan.revision
    group[:8].set(wage=normal(0, 1))
    assert w._plan().batches[0].fields.wage.bounds == plan.batches[0].fields.wage.bounds


def test_variable_and_field_bounds_in_separate_namespaces():
    w, *_ = draft()
    w.households(4, variables={"money": uniform(1, 9)},
                 bounds={"v:money": (0, 9), "f:money": (0, 100)},
                 money=ref("money") * 10, people_per_household=uniform(0, 4))
    batch, = w._plan().batches
    assert batch.fields.money.bounds.high.digits == "100"
    assert batch.variables[0].bounds.high.digits == "9"


def test_implicit_symbols_survive_rename_and_sample_conflicts_rejected():
    w, _, iron, auto = draft()
    w.enterprise(products=sample(1, ["iron", auto]), wage=0, money=0)
    expected = w._plan()
    iron.rename("steel")
    assert w._plan().batches == expected.batches
    w.enterprise(products=sample(2), wage=0, money=0, stock_per_product=1, stock={iron: 3})
    with pytest.raises(ValidationError, match="stock"):
        w._plan()


@pytest.mark.parametrize("make_invalid", [
    lambda: uniform(2, 1), lambda: normal(1, -1), lambda: lognormal("inf", 1),
    lambda: choice([]), lambda: choice([1], []), lambda: choice([1], [0]),
    lambda: choice([1, 2], [-1, 2]), lambda: choice({1, 2}),
    lambda: ref("x") / 0, lambda: uniform(0, 3) * 2,
    lambda: maximum(normal(0, 2), ref("a")), lambda: sample(-1),
])
def test_rule_errors_at_the_expression_boundary(make_invalid):
    with pytest.raises(ValidationError):
        make_invalid()


@pytest.mark.parametrize("options", [
    dict(money=ref("unknown")),
    dict(variables={"a": ref("b"), "b": ref("a")}),
    dict(variables={"a": ref("a")}),
    dict(variables={"a": ref("b")}),
    dict(variables={"a": 2}, bounds={"a": (0, 1)}),
    dict(variables={"money": 2}, bounds={"money": (0, 5)}),
    dict(bounds={"unknown": (1, 3)}),
    dict(bounds={"money": (3, 2)}),
    dict(bounds={"people_per_household": (1.5, 3)}),
    dict(bounds={"money": ("0.001", 5)}),
    dict(bounds={"money": (-1, 5)}),
    dict(people_per_household=normal(2, 1)),
    dict(variables={"a": normal(1, 0), "b": ref("a") + 1}, people_per_household=ref("b")),
    dict(people_per_household=choice([1, 2.5])),
    dict(people_per_household=uniform(0, 1.5)),
    dict(people_per_household=uniform(0, 2**64)),
])
def test_bad_batches_leave_the_draft_unchanged(options):
    w, *_ = draft()
    before = w._plan()
    with pytest.raises(ValidationError):
        w.households(12, **(dict(people_per_household=2, money=1) | options))
    assert w._plan() is before


def test_loaded_draft_requires_explicit_seed_for_new_random_rules():
    w = Draft(seed=0, precision=0, rate_precision=0, pay_period=1, tax_ratio=(0, 1),
              initial_mi={})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    # Same unset-seed sentinel that the native load wrapper preserves.
    w._settings["seed"] = None
    household = w.household(people_per_household=1, money=10)
    before = w._plan()
    for add in [
        lambda: w.enterprise(products=sample(0), wage=0, money=0),
        lambda: w.household(people_per_household=1, money=1, variables={"a": choice([1])}),
        lambda: household.set(money=uniform(1, 5)),
    ]:
        with pytest.raises(ValidationError, match="seed"):
            add()
        assert w._plan() is before


def sparse_file(tmp_path):
    from driver.tick_runner import build_world

    path = tmp_path / "source.bin"
    build_world(dict(
        n_entities=4, bank_id=1, government_id=2,
        entity_kinds=["Sink", "Bank", "Government", "Household"],
        household_count=1, households={3: (2, 123)}, enterprises={}, labels={},
        goods=[(71, [], 1), (81, [], 1), (91, [], 1)], holdings=[],
        recipes={19: ({71: 2}, {81: 1, 91: 1}, 1, 1)},
        initial_mi={71: 102, 81: 203, 91: 304}, precision=2, rate_precision=6,
        tax_ratio=(0, 1), pay_period=1,
    )).write(str(path))
    return path


def test_unseeded_load_allows_static_edits_but_no_new_draws(tmp_path):
    from ese.loader import World

    path = sparse_file(tmp_path)
    world = World.load(path)
    initial = world.build()
    for change in (
        lambda: world.get_entity(3).set(money=choice([1, 3])),
        lambda: world.good(delivery=0, initial_price=uniform(1, 2)),
        lambda: world.households(10, people_per_household=1, money=ref("x"),
                                 variables={"x": normal(1, 0)}),
        lambda: world.enterprise(products=sample(1), wage=0, money=0),
    ):
        with pytest.raises(ValidationError, match="seed"):
            change()
        assert world.revision == 0 and world.build() is initial

    world.get_entity(3).set(money=4)
    assert world.build().world.household(3) == (2, 400)
    assert World.load(path).build().world.household(3) == (2, 123)


def test_seeded_load_remaps_sparse_candidate_ids_and_new_draws(tmp_path):
    from ese.loader import World

    path = sparse_file(tmp_path)
    data = path.read_bytes()
    results = []
    for chunks in (1, 7):
        world = World.load(path, seed=0, batch_size=chunks)
        old = world.build()
        new = world.good("new", delivery=0, initial_price=uniform(4, 4))
        world.recipe({}, {new: 2}, workers=1, duration=1)
        firms = world.enterprises(9, products=sample(2), wage=ref("factor") * 2,
                                  variables={"factor": choice([1, 4])},
                                  money=0, stock={71: uniform(5, 5)},
                                  stock_per_product=ref("factor"))
        firms[2:4].set(products=sample(1, [91, world.get_good(91)]))
        plan, targets = world._edit_plan()
        assert targets == (4,)
        products = plan.batches[0].fields.products
        assert [c.good_id for c in products.base.candidates] == [81, 91, 92]
        assert [c.good_id for c in products.segments[0].rule.candidates] == [91]
        result = world.build()
        assert old.world.n_entities == 4 and result.world.n_entities == 13
        assert result.world.initial_mi == {71: 102, 81: 203, 91: 304, 92: 400}
        assert result.world.household(3) == old.world.household(3) == (2, 123)
        for i in result.batches[0].ids:
            goods, wage = result.world.enterprise(i)
            if i in (6, 7):
                assert goods == [91]
            else:
                assert len(goods) == 2 and set(goods) <= {81, 91, 92}
            assert wage in (200, 800)
            assert dict(result.world.holdings(i)) == {71: 500} | {g: wage // 2 for g in goods}
        results.append(world.export(tmp_path / f"output-{chunks}.bin").read_bytes())
    assert results[0] == results[1] and path.read_bytes() == data


def test_industry_sample_inherits_only_sector_candidates_and_validates_slices():
    from ese.loader import World

    w = World(seed=42, precision=0, rate_precision=6, pay_period=2,
              tax_ratio=(0, 1), initial_mi={"a": 1, "b": 1, "c": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    a, b, c = (w.good(name, delivery=1) for name in "abc")
    w.recipe({}, {a: 1, b: 1, c: 1}, workers=0, duration=1)
    w.industry("pair", products=[a, b])
    firms = w.enterprises(8, products=sample(1), industry="pair", wage=0, money=0)
    firms[:2].set(products=sample(1, [a]))
    firms[2:4].set(products=sample(2))
    current = w._plan()
    for invalid in (sample(1, [b, c]), sample(3)):
        with pytest.raises(ValidationError):
            firms[4:].set(products=invalid)
        assert w._plan() is current
    result = w.build()
    for i, eid in enumerate(result.batches[0].ids):
        ids, _ = result.world.enterprise(eid)
        if i < 2:
            assert ids == [2]
        elif i < 4:
            assert ids == [2, 3]
        else:
            assert ids in ([2], [3])


def test_replacing_industry_rebinds_inherited_sample_without_changing_k():
    from ese.loader import World

    w = World(seed=4, precision=0, rate_precision=1, pay_period=1, tax_ratio=(0, 1),
              initial_mi={"a": 1, "b": 1, "c": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    a, b, c = (w.good(name, delivery=1) for name in "abc")
    w.recipe({}, {a: 1, b: 1, c: 1}, workers=0, duration=1)
    w.industry("ab", products=[a, b])
    w.industry("bc", products=[b, c])
    w.industry("b", products=[b])
    w.industry("ac", products=[a, c])
    group = w.enterprises(8, products=sample(1), industry="ab", wage=0, money=0)
    group[1:3].set(products=sample(2))
    group[3].set(products=sample(1, [b]))
    before = w.build()
    for incompatible in ("b", "ac"):
        with pytest.raises(ValidationError):
            group.replace_industry(incompatible)
        assert w.build() is before
    group.replace_industry("bc")
    after = w.build()
    assert after.world.enterprise(4)[0] == [3, 4]
    assert after.world.enterprise(5)[0] == [3, 4]
    assert after.world.enterprise(6)[0] == [3]
    for i in (3, 7, 8, 9, 10):
        assert after.world.enterprise(i)[0] in ([3], [4])
    assert before.world.enterprise(4)[0] == [2, 3]

