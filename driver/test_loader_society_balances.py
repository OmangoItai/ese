"""Independent M6 ledgers from loader-templates §§1–2, 4–6, in actual units.

Opening is also closing. Intermediate and final uses cover all six cycles,
so their sum is the required output. Prices alone are quoted in cents.
"""
from collections import Counter
from typing import NamedTuple

import pytest

from ese.loader import World
from ese.loader.industry_checks import Capacity, Flow, Output, Scale, meets_benchmark


class Good(NamedTuple):
    industry: str
    price: int
    opening: int
    intermediate: int
    final: int
    paths: tuple[tuple[int, int], ...]  # (firms, workers per firm) in batch order


class Benchmark(NamedTuple):
    prefix: str
    households: int
    population: int
    enterprises: int
    gross: int
    materials: int
    wages: int
    first_pay: int
    cash: int
    goods: dict[str, Good]


CASES = {
    "agrarian": Benchmark("A", 100, 300, 20, 5460, 2460, 3000, 2400, 14460, {
        "原木": Good("林业", 100, 120, 720, 0, ((2, 6),)),
        "农具": Good("农具制造", 500, 48, 288, 0, ((1, 12),)),
        "稻谷": Good("种植", 450, 400, 2400, 0, ((10, 16),)),
        "棉花": Good("种植", 300, 100, 600, 0, ((2, 13),)),
        "大米": Good("碾米", 800, 0, 0, 1800, ((4, 15),)),
        "棉布": Good("纺织", 600, 0, 0, 600, ((1, 30),)),
    }),
    "industrial": Benchmark("I", 1000, 3000, 100, 55550, 25550, 30000, 24000, 145550, {
        "燃料": Good("能源", 100, 4000, 24000, 0, ((10, 30),)),
        "铁矿": Good("采矿", 200, 750, 4500, 0, ((5, 15),)),
        "钢材": Good("冶金", 500, 750, 4500, 0, ((5, 25),)),
        "备件": Good("机械", 1000, 550, 3300, 0, ((10, 30),)),
        "粮食": Good("农业", 200, 3600, 21600, 0, ((20, 28),)),
        "棉花": Good("农业", 300, 1200, 7200, 0, ((10, 28),)),
        "食品": Good("食品", 500, 0, 0, 18000, ((20, 31),)),
        "纺织品": Good("纺织", 700, 0, 0, 6000, ((10, 26),)),
        "日用品": Good("日用品", 800, 0, 0, 6000, ((10, 48),)),
    }),
    "modern-industrial": Benchmark("D", 10000, 30000, 1000, 835000, 535000,
                                   300000, 240000, 1735000, {
        "天然气": Good("采气", 100, 33000, 198000, 0, ((25, 104),)),
        "电能包": Good("发电", 100, 75000, 450000, 0, ((50, 42), (25, 60))),
        "原油": Good("采油", 100, 12000, 72000, 0, ((25, 20),)),
        "原料油": Good("炼油", 200, 9000, 54000, 0, ((20, 15),)),
        "铁矿": Good("铁矿采选", 100, 10000, 60000, 0, ((25, 16),)),
        "钢材": Good("炼钢", 200, 14000, 84000, 0, ((25, 44),)),
        "铜矿": Good("铜矿采选", 100, 8000, 48000, 0, ((20, 20),)),
        "铜材": Good("炼铜", 200, 7500, 45000, 0, ((20, 10),)),
        "石英砂": Good("砂矿采选", 100, 7000, 42000, 0, ((10, 50),)),
        "玻璃": Good("玻璃", 200, 7000, 42000, 0, ((25, 16),)),
        "硅片": Good("硅材料", 200, 4000, 24000, 0, ((10, 20),)),
        "芯片": Good("芯片制造", 400, 4000, 24000, 0, ((20, 15),)),
        "电路板": Good("电子装配", 400, 7500, 45000, 0, ((25, 16),)),
        "备件": Good("机械", 200, 24500, 147000, 0, ((50, 46),)),
        "试剂": Good("基础化工", 200, 10000, 60000, 0, ((20, 35),)),
        "塑料": Good("塑料", 200, 9000, 54000, 0, ((25, 16),)),
        "化肥": Good("化肥", 200, 7500, 45000, 0, ((20, 30),)),
        "粮食": Good("粮食种植", 100, 64000, 384000, 0, ((100, 43),)),
        "棉花": Good("棉花种植", 100, 10000, 60000, 0, ((25, 16),)),
        "棉纱": Good("纺纱", 200, 8000, 48000, 0, ((25, 12),)),
        "布料": Good("织造", 200, 12000, 72000, 0, ((25, 16),)),
        "原木": Good("林业", 100, 9000, 54000, 0, ((20, 30),)),
        "纸浆": Good("制浆", 200, 9500, 57000, 0, ((25, 24),)),
        "纸箱": Good("包装", 200, 8500, 51000, 0, ((20, 30),)),
        "食品": Good("食品", 400, 0, 0, 180000, ((100, 40),)),
        "成衣": Good("服装", 400, 0, 0, 60000, ((50, 22),)),
        "清洁剂": Good("日化", 300, 0, 0, 60000, ((40, 20),)),
        "家电": Good("家电", 600, 0, 0, 60000, ((50, 12),)),
        "生活用纸": Good("生活用纸", 200, 0, 0, 60000, ((40, 15),)),
        "餐具": Good("餐具", 300, 0, 0, 60000, ((40, 20),)),
    }),
}


# Purchases per cycle by downstream batch. Aggregate balances alone can hide
# a swap of equally priced inputs between customers.
DESTINATIONS = {
    "A": {"农具": {"A03": 40, "A04": 8}, "稻谷": {"A05": 400}, "棉花": {"A06": 100}},
    "I": {
        "钢材": {"I04": 300, "I09": 450},
        "备件": {"I01": 100, "I02": 50, "I03": 50, "I05": 100,
                 "I06": 50, "I07": 100, "I08": 50, "I09": 50},
    },
    "D": {
        "天然气": {"D02": 24000, "D16": 3000, "D18": 6000},
        "硅片": {"D13": 4000}, "芯片": {"D14": 4000}, "电路板": {"D29": 7500},
        "纸箱": {"D26": 3000, "D27": 1000, "D28": 1000,
                 "D29": 1500, "D30": 1000, "D31": 1000},
    },
}


@pytest.fixture(params=CASES)
def reference(request):
    name = request.param
    draft = World.preset(name, version=1, seed=42, precision=2, rate_precision=6)
    return CASES[name], draft, draft.build()


def test_initial_assets_and_production_paths(reference, tmp_path):
    case, draft, result = reference
    world = result.world
    # The offline reader exposes the actual encoded recipes and delivery durations.
    catalogue = World.load(draft.export(tmp_path / "initial.bin"))._edit
    goods = dict(enumerate(case.goods.values(), 2))
    plan = draft._plan()
    assert [g.key for g in plan.goods] == list(case.goods)
    assert [r.key for r in plan.recipes] == [b.key for b in result.batches[1:]]
    assert [(g, t) for g, _, t in catalogue.goods] == [(g, 1) for g in goods]
    prices = world.initial_mi
    assert prices == {g: row.price for g, row in goods.items()}
    assert world.parameters == (2, 6, 5, (0, 1))
    assert world.n_entities == 3 + case.households + case.enterprises
    assert [world.kind(i) for i in range(3)] == ["Sink", "Bank", "Government"]
    assert world.holdings(1) == [(0, case.wages * 100)]
    assert world.holdings(2) == []
    households, *firms = result.batches
    assert households.key == "households" and len(households) == case.households
    for i in households.ids:
        assert world.household(i) == (3, 6000)
        assert world.holdings(i) == [(0, 6000)]

    recipes = catalogue.recipes
    assert len(recipes) == len(firms) == sum(len(row.paths) for row in goods.values())
    assert sum(row.final * row.price for row in goods.values()) == 6 * case.wages * 100
    for name, purchases in DESTINATIONS[case.prefix].items():
        good = next(g.good_id for g in plan.goods if g.key == name)
        assert {b.key: len(b) * recipes[r][0][good] for r, b in enumerate(firms)
                if good in recipes[r][0]} == {k: q * 100 for k, q in purchases.items()}

    counts, stock = Counter(), Counter()
    gross = materials = wages = first_pay = 0
    paths = ((g, row, n, workers) for g, row in goods.items() for n, workers in row.paths)
    for rid, (g, row, n, workers) in enumerate(paths):
        # The two electricity paths both yield 1,000 packs per firm.
        count = sum(size for size, _ in row.paths)
        batch = firms[rid]
        assert batch.key == f"{case.prefix}{rid + 1:02}" and len(batch) == n
        assert draft.last_industry.sources[rid] == (rid, (batch.ids,))
        inputs, outputs, staff, duration = recipes[rid]
        assert (staff, duration) == (workers, 3)
        assert list(outputs) == [g]
        assert outputs[g] * count * 6 == (row.intermediate + row.final) * 100
        costs, remainder = divmod(sum(q * prices[k] for k, q in inputs.items()), 100)
        assert remainder == 0
        cash = costs + staff * 200 * 5
        assert cash * 100 == outputs[g] * prices[g]
        for i in batch.ids:
            assert world.enterprise(i) == ([g], 200)
            assets = dict(world.holdings(i))
            assert assets.pop(0) == cash
            assert assets == inputs
            stock.update(assets)
        gross += cash * n
        materials += costs * n
        wages += staff * n * 200 * 5
        first_pay += staff * n * 200 * 4
        counts[row.industry] += n

    assert sum(counts.values()) == case.enterprises
    assert {row.key: row.count for row in draft.industry_composition()} == counts
    assert stock == Counter({g: row.opening * 100 for g, row in goods.items()})
    assert gross == case.gross * 100
    assert materials == case.materials * 100
    assert wages == case.wages * 100 == case.households * 3000
    assert first_pay == case.first_pay * 100
    assert case.households * 6000 + gross + wages == case.cash * 100


def test_six_cycles_at_full_capacity(reference):
    case, draft, result = reference
    report = draft.last_industry
    households, *firms = result.batches
    declared = Scale(42, case.households, case.enterprises)
    actual = Scale(draft.seed, len(households), sum(map(len, firms)))
    assert draft._checks["period"] == (1, 31)
    assert draft._checks["capacity"] == {rid: Capacity(len(b), 6) for rid, b in enumerate(firms)}
    assert meets_benchmark(report, declared, actual)
    assert not report.unserved_inputs and not report.over_capacity
    assert report.labor == tuple(
        (tick, workers, workers)
        for start in (1, 6, 11, 16, 21, 26)
        for tick, workers in ((start, case.population), (start + 3, 0), (start + 4, 0))
    )
    width = len(firms) + sum(row.final > 0 for row in case.goods.values())
    assert report.startable == tuple(
        (cycle * width + rid, len(batch))
        for cycle in range(6) for rid, batch in enumerate(firms)
    )
    assert len(report.flows) == len(report.outputs) == len(case.goods)
    balances = {(t, g): q for t, g, q in report.inventory}
    assert {t for t, g in balances} == {t for t in range(1, 31) if t % 5 in (0, 1)}
    for i, row in enumerate(case.goods.values()):
        g = i + 2
        output = (row.intermediate + row.final) * 100
        assert report.flows[i] == Flow(g, output, row.intermediate * 100, row.final * 100,
                                      0, row.opening * 100, 0, 0, 0)
        assert report.outputs[i] == Output(g, output, output, 0)
        for tick in (5, 10, 15, 20, 25, 30):
            if row.opening:
                assert balances[tick - 4, g] == 0
            else:
                assert [q for t, k, q in report.inventory if (t, k) == (tick, g)] == [
                    row.final * 100 // 6, 0]
            assert balances[tick, g] == row.opening * 100
