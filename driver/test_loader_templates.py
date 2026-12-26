"""M2 presets resolve to the same declarations regardless of display alias."""
import pytest

from ese.loader import ValidationError, World
from ese.loader.templates import Parameter, TemplateCatalog, TemplateInfo


OPTIONS = dict(seed=42, precision=2, rate_precision=6)


def base():
    return dict(
        pay_period=30, tax_ratio=(1, 10), initial_mi={"grain": 2, "meal": 4},
        bank=dict(money=0, stock={}), government=dict(money=0, stock={"grain": 1}),
        goods={"grain": dict(name="稻谷", delivery=1), "meal": dict(delivery=2)},
        recipes={"mill": dict(inputs={"grain": 2}, outputs={"meal": 1}, workers=1, duration=1)},
        batches={"homes": dict(kind="Household", count=Parameter("households"),
                               people_per_household=2, money=500, labels=["A", "B"])},
    )


@pytest.fixture
def presets():
    class PresetWorld(World):
        templates = TemplateCatalog()

    registry = PresetWorld.templates
    registry.register("farm", 1, base(), aliases=("农业",))
    registry.register("farm", 2, {**base(), "pay_period": 60}, default=True)
    registry.register(
        "food", 3,
        dict(batches={"homes": dict(money=600, labels=["C"])},
             government=dict(stock={"meal": 4}),
             append={"batches": {"mills": dict(kind="Enterprise", count=2,
                                               wage=5, money=100, products=["meal"])}}),
        aliases=("食品", "Food"), parent=("农业", 1), default=True,
    )
    return PresetWorld


def test_alias_version_and_validation_produce_identical_plan_and_file(presets, tmp_path):
    a = presets.preset("食品", households=3, **OPTIONS)
    b = presets.preset("Food", version=3, households=3, **OPTIONS)
    assert presets.preset("农业", households=3, **OPTIONS).pay_period == 60
    assert a.pay_period == 30
    report = a.validate()
    assert report.ok and a._cache is None
    plan = a._plan()
    assert report.template == TemplateInfo("food", 3, "farm", 1, plan.generator_version, 42)
    assert plan == b._plan()
    assert [g.key for g in plan.goods] == ["grain", "meal"]
    assert [r.key for r in plan.recipes] == ["mill"]
    assert [row.key for row in plan.batches] == ["homes", "mills"]
    assert {s.origin for s in plan.sources} == {"food@3"}
    a.export(tmp_path / "a.bin")
    b.export(tmp_path / "b.bin")
    assert (tmp_path / "a.bin").read_bytes() == (tmp_path / "b.bin").read_bytes()
    assert a.build().fingerprint == b.build().fingerprint
    a.households(2, people_per_household=2, money=20)
    assert a.build().world.n_entities == 10
    assert b.build().world.n_entities == 8


def test_merge_order_and_whole_item_replacement(presets):
    registry = presets.templates
    recipe = dict(inputs={}, outputs={"meal": 2}, workers=2, duration=2)
    resolved = registry.resolve("食品", households=10, initial_mi={"meal": 6},
                                recipes={"mill": recipe}, batches={"homes": {"money": 720}})
    data = resolved.data
    assert data["batches"]["homes"] == dict(kind="Household", count=10, labels=["C"],
                                           money=720, people_per_household=2)
    assert data["government"] == dict(money=0, stock={"grain": 1, "meal": 4})
    assert data["initial_mi"] == {"grain": 2, "meal": 6}
    assert data["recipes"]["mill"] == recipe
    with pytest.raises(ValidationError, match="TEMPLATE"):
        presets.preset("food", households=1, recipes={"mill": {"duration": 4}}, **OPTIONS)


def test_templates_and_outputs_are_snapshots(presets):
    registry = presets.templates
    data = base()
    registry.register("other", "v1", data, default=True)
    data["goods"]["meal"]["delivery"] = 99
    registry.resolve("other", households=2).data["goods"]["meal"]["delivery"] = 98
    assert registry.resolve("other", households=2).data["goods"]["meal"]["delivery"] == 2
    with pytest.raises(ValidationError, match="VERSION"):
        registry.register("other", "v1", {})
    with pytest.raises(ValidationError, match="TEMPLATE"):
        registry.register("taken", 1, {}, aliases=["Food"])
    registry.register("taken", 1, {})
    with pytest.raises(ValidationError, match="VERSION"):
        registry.resolve("taken")


def test_cycle_unpinned_missing_version_and_alias_conflict(presets):
    registry = presets.templates
    registry.register("x", 1, {}, aliases=["X"], parent=("y", 1))
    registry.register("y", 1, {}, parent=("X", 1))
    with pytest.raises(ValidationError, match="成环"):
        registry.resolve("x", version=1)
    with pytest.raises(ValidationError, match="VERSION"):
        registry.register("z", 1, {}, parent=("x", None))
    registry.register("z", 1, {}, parent=("x", 2))
    with pytest.raises(ValidationError, match="VERSION"):
        registry.resolve("z", version=1)
    with pytest.raises(ValidationError, match="VERSION"):
        registry.resolve("食品", version=0)


@pytest.mark.parametrize("patch", [
    dict(batches={"other": {"money": 10}}),
    dict(append={"batches": {"homes": {"money": 10}}}),
    dict(append={"batches": {"": {"count": 10}}}),
    dict(append={"batches": [{"count": 1}]}),
    dict(append={"bank": {"money": 10}}),
    dict(batches={"homes": {"key": "other"}}),
    dict(unknown_parameter=1),
])
def test_no_implicit_append_or_key_replacement(presets, patch):
    with pytest.raises(ValidationError, match="TEMPLATE"):
        presets.preset("food", households=5, **patch, **OPTIONS)


def test_required_template_values_and_precision(presets):
    with pytest.raises(ValidationError, match="TEMPLATE") as exc:
        presets.preset("food", **OPTIONS)
    error, = exc.value.report.errors
    assert error.field_path == "batches.homes.count" and error.expected == "households"
    with pytest.raises(ValidationError, match="TEMPLATE"):
        presets.templates.register("invalid", 1, {"precision": 0})
    with pytest.raises(TypeError):
        presets.preset("food", seed=42, households=2)


def test_named_singleton_uses_existing_object_declaration(presets):
    world = presets.preset("food", households=1, batches={"homes": {"name": "张家"}}, **OPTIONS)
    assert world._groups["Household"][0].name == "张家"
    assert world._groups["Enterprise"][0].name is None
    assert [batch.key for batch in world._plan().batches] == ["homes", "mills"]
    with pytest.raises(ValidationError, match="TEMPLATE"):
        presets.preset("food", households=3, batches={"homes": {"name": "张家"}}, **OPTIONS)


def test_rule_replacement_and_industry_stay_at_the_declaration_boundary(presets):
    registry = presets.templates
    registry.register("jobs", 1, dict(batches={
        "mills": dict(industry="food", variables={"x": {"low": 1, "high": 3}, "y": 1}),
    }), parent=("food", 3))
    resolved = registry.resolve("jobs", version=1, households=4,
                                batches={"mills": dict(variables={"x": {"constant": 2}})})
    fields = resolved.data["batches"]["mills"]
    assert fields["industry"] == "food"
    assert fields["variables"] == {"x": {"constant": 2}, "y": 1}
