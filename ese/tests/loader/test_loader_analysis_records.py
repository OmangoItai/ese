"""Check M7 against generated records, including edits to a sparse catalogue."""
from collections import Counter
from fractions import Fraction

from ese.loader import World, sample, uniform
from driver.tick_runner import build_world


def random_world():
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={g: uniform(1, 8) for g in "abc"})
    w.bank(money="1.235", stock={"a": "1.005"})
    w.government(money=2, stock={"b": "2.015"})
    for good in "abc":
        w.good(good, delivery=1)
    w.recipe({}, {"a": 1, "b": 2}, workers=1, duration=1)
    w.recipe({"b": 1}, {"c": 3}, workers=1, duration=1)
    w.households(11, people_per_household=uniform(1, 4), money=uniform(0, 100))
    w.enterprises(21, products=sample(2, list("abc")), stock_per_product=uniform(1, 10),
                  wage=uniform(2, 4), money=uniform(10, 90))
    w.enable_industry_checks()
    return w


def test_analysis_before_build_keeps_estimates_separate_from_formal_draws(tmp_path):
    w = random_world()
    revision = w.revision
    for seed in (7, 8, 7):
        report = w.analyze(sample_size=5, seed=seed)
        assert report.source == "preview" and report.fingerprint is None
        assert report.revision == w.revision == revision and w._cache is None
        assert report.paths[0].suppliers is None and "suppliers" in report.industry.missing
        assert report.money["Bank"].value == Fraction("1.24")
        for metric, size in ((report.scale["population"], 5), (report.money["Household"], 5),
                             (report.wages, 5), (report.stock[2], 5), (report.initial_mi[2], 1)):
            assert metric.status == "estimated" and metric.seed == seed
            assert metric.sample_size == size
            assert metric.interval[0] <= metric.value <= metric.interval[1]
    control = random_world().export(tmp_path / "control.bin")
    assert w.export(tmp_path / "analyzed.bin").read_bytes() == control.read_bytes()


def test_generated_metrics_and_joint_suppliers_match_individual_records():
    w = random_world()
    built = w.build()
    native = built.world
    report = w.analyze(sample_size=1, seed=99)
    assert report.source == "generated" and report.fingerprint == built.fingerprint
    assert report.industry == w.last_industry and w.build() is built
    homes, firms = (b.ids for b in built.batches)
    balances = {i: dict(native.holdings(i)) for i in range(1, native.n_entities)}
    assert report.scale["population"].value == sum(native.household(i)[0] for i in homes)
    for kind, ids in (("Bank", [1]), ("Government", [2]), ("Household", homes),
                      ("Enterprise", firms)):
        assert report.money[kind].value * 100 == sum(balances[i].get(0, 0) for i in ids)
    assert report.wages.value * 100 * len(firms) == sum(native.enterprise(i)[1] for i in firms)
    for good, price in native.initial_mi.items():
        assert report.initial_mi[good].value * 100 == price
        stock = report.stock[good]
        expected = Counter(Fraction(row.get(good, 0), 100) for row in balances.values())
        assert stock.histogram == tuple(sorted(expected.items()))
        assert stock.status == "exact"
        assert stock.interval is stock.seed is stock.sample_size is None
    for recipe, products in ((0, {2, 3}), (1, {4})):
        expected = [i for i in firms if products.issubset(native.enterprise(i)[0])]
        assert [i for span in report.paths[recipe].suppliers for i in span] == expected


def test_loaded_analysis_tracks_sparse_ids_and_discards_stale_build(tmp_path):
    from ese_fixtures.worlds import definition
    path = tmp_path / "sparse.bin"
    raw = dict(definition(), recipes={81: ({}, {71: 2}, 1, 0)},
               holdings=[(1, 71, 1), (3, 71, 2), (4, 71, 7)])
    build_world(raw).write(str(path))
    original = path.read_bytes()
    w = World.load(path)
    before = w.analyze()
    assert before.source == "generated" and before.industry_status == "not_run"
    w.get_good(71).rename("原料")
    w.get_entity(1).set(money=50, stock={71: 5})
    w.get_entity(4).set(people_per_household=5)
    product = w.good("成品", delivery=1, initial_price=17)
    w.recipe({71: 1}, {product: 1}, workers=0, duration=0)
    w.enterprise(products=[product], wage=4, money=1, stock={product: 5})
    pending = w.analyze()
    assert pending.source == "preview" and pending.fingerprint is None
    updated = w.build()
    after = w.analyze()
    assert after.fingerprint == updated.fingerprint != before.fingerprint
    assert after.input_output[71].name == "原料" and after.input_output[72].name == "成品"
    assert after.stock == pending.stock and after.stock[71].value == 14
    assert after.scale["population"].value == after.stock[72].value == 5
    assert after.money["Bank"].value == 50 and after.initial_mi[72].value == 17
    assert after.paths[81].suppliers == (range(3, 4),)
    assert after.paths[82].suppliers == (range(5, 6),)
    assert before.stock[71].value == 10 and path.read_bytes() == original
