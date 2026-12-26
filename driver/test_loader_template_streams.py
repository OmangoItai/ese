"""M2 and M3 integration at the M1 random-rule boundary."""
import pytest

from ese.loader import TemplateCatalog, ValidationError, World, sample, uniform


class RandomWorld(World):
    templates = TemplateCatalog()


RandomWorld.templates.register("example", 1, dict(
    pay_period=2, tax_ratio=(0, 1), initial_mi={"a": 12, "b": 15},
    bank=dict(money=0, stock={}), government=dict(money=0, stock={}),
    goods={"a": dict(name="甲", delivery=1), "b": dict(name="乙", delivery=2)},
    recipes={"make_a": dict(inputs={}, outputs={"a": 1}, workers=0, duration=1),
             "make_b": dict(inputs={}, outputs={"b": 1}, workers=0, duration=1)},
    industries={"both": dict(products=["a", "b"])},
    batches={"plants": dict(kind="Enterprise", count=40, industry="both",
                            products=sample(1), wage=uniform(1, 100),
                            money=uniform(20, 500), stock_per_product=uniform(1, 5))},
), aliases=["示例"], default=True)


def test_alias_and_preview_do_not_change_actual_random_draws(tmp_path):
    outputs = []
    for index, name in enumerate(("示例", "example", "示例")):
        w = RandomWorld.preset(name, seed=42, precision=2, rate_precision=6,
                               batch_size=(1, 13, 100)[index])
        initial = w.revision
        for seed in range(index):
            report = w.preview(sample_size=10, seed=seed)
            assert w.preview(sample_size=10, seed=seed) == report
            for metric in (report.wages, report.money["Enterprise"], report.stock[2]):
                assert metric.status == "estimated" and metric.seed == seed
                assert metric.sample_size == 10
                assert metric.interval[0] <= metric.value <= metric.interval[1]
            assert report.scale["enterprises"].status == "exact"
        assert w.revision == initial and w._cache is None
        w.export_roster(tmp_path / f"{index}.csv")
        f = w.export(tmp_path / f"{index}.bin")
        data = w.build().world
        assert len({data.enterprise(n)[1] for n in range(3, 43)}) > 1
        assert {data.enterprise(n)[0][0] for n in range(3, 43)} == {2, 3}
        outputs.append(f.read_bytes())
    assert outputs[0] == outputs[1] == outputs[2]


def test_load_seed_only_applies_to_new_rules(tmp_path):
    original = RandomWorld.preset("示例", seed=42, precision=2, rate_precision=6)
    path = original.export(tmp_path / "original.bin")
    w = World.load(path)
    with pytest.raises(ValidationError, match="seed"):
        w.households(10, people_per_household=1, money=uniform(10, 100))
    assert w.revision == 0
    deposits = []
    for seed in (8, 9, 8):
        w = World.load(path, seed=seed)
        w.households(10, people_per_household=1, money=uniform(10, 100))
        updated = w.build().world
        for n in range(3, 43):
            assert updated.enterprise(n) == original.build().world.enterprise(n)
            assert updated.holdings(n) == original.build().world.holdings(n)
        deposits.append(tuple(updated.household(n) for n in range(43, 53)))
    assert deposits[0] == deposits[2] != deposits[1]


def test_sampled_stock_and_population_include_fixed_records(tmp_path):
    draft = World(seed=9, precision=2, rate_precision=6, pay_period=2,
                  tax_ratio=(0, 1), initial_mi={"a": uniform(1, 3), "b": 5})
    draft.bank(money=0, stock={"a": 20})
    draft.government(money=0, stock={})
    draft.good("a", delivery=1)
    draft.good("b", delivery=2)
    draft.recipe({}, {"a": 1}, workers=1, duration=1)
    draft.enterprise(money=100, wage=5, products=["a"], stock={"a": 10})
    draft.household(people_per_household=7, money=50)
    price = draft.preview(seed=3).initial_mi[2]
    assert price.status == "estimated" and 1 <= price.value <= 3
    w = World.load(draft.export(tmp_path / "base.bin"), seed=9)
    w.enterprises(3, money=uniform(4, 4), wage=uniform(1, 1), products=sample(1),
                  stock_per_product=uniform(2, 2))
    w.households(3, people_per_household=uniform(2, 2), money=uniform(1, 1))
    p = w.preview(sample_size=2)
    assert p.stock[2].value == 36 and p.stock[3].status == "exact"
    assert p.scale["population"].value == 13 and p.money["Household"].value == 53
    assert p.wages.value == 2 and p.money["Enterprise"].value == 112
    assert p.initial_mi[2].status == "exact"
    assert w.build().world.n_entities == 11


def test_preview_work_is_bounded_by_sample_size():
    w = RandomWorld.preset("示例", seed=42, precision=2, rate_precision=6,
                           batches={"plants": {"count": 4_000_000_000}})
    a = w.preview(sample_size=16, seed=12)
    b = w.preview(sample_size=16, seed=13)
    assert a.wages.sample_size == b.wages.sample_size == 16
    assert a.wages.value != b.wages.value
    assert w.revision == a.revision == b.revision and w._cache is None
