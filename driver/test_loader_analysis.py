"""M7. Hand-calculated schedule, record and rendering checks."""
from fractions import Fraction
from xml.etree import ElementTree

import pytest

from ese.loader import World, sample, uniform
from ese.loader.industry_checks import Capacity, FinalUse, Start


def small(**overrides):
    return World.preset("小型社会", version=1, seed=42, precision=2, rate_precision=6, **overrides)


def labels(report):
    root = ElementTree.fromstring(report.network_svg())
    return [node.text for node in root.findall("{http://www.w3.org/2000/svg}text")]


def test_small_accounts_and_rendered_numbers_are_in_economic_units():
    w = small()
    draft = w.analyze()
    built = w.build()
    report = w.analyze()
    assert report.template == ("small", 1) and report.period == (1, 31)
    assert report.source == "generated" and report.fingerprint == built.fingerprint
    assert report.missing == () and report.industry == w.last_industry
    assert draft.source == "preview" and draft.input_output == report.input_output
    assert {key: m.value for key, m in report.totals.items()} == {
        "cash": 270, "gross_output": 540, "intermediate": 180, "final_use": 360, "labor_peak": 6}
    assert [(row.name, row.opening.value, row.produced, row.consumed, row.final_use,
             row.in_transit, row.on_hand, row.closing_target, row.balance_error)
            for row in report.input_output.values()] == [
        ("小麦", 12, 72, 72, 0, 0, 12, 12, 0), ("面包", 0, 36, 0, 36, 0, 0, 0, 0)]
    grow, bake = report.paths.values()
    assert grow.outputs == bake.inputs == {2: 12} and bake.outputs == {3: 6}
    assert grow.starts == bake.completions == 6
    assert grow.industries == ("farming",) and bake.industries == ("baking",)
    assert grow.suppliers == (range(5, 6),) and bake.suppliers == (range(6, 7),)
    text = labels(report)
    assert text.count("G2 · 小麦") == 1 and text.count("12") == 2 and "6" in text
    assert "baking · 候选企业 1 家" in text and "G3 · 面包" in text
    page = report.to_html()
    assert "正式生成记录" in page and "计划产出" in page and "期间计划金额" in page
    assert "期初现金分布" in page and "计划并发用工" in page and "缺项" not in page
    assert "G2 · 小麦</th><td>2.5</td><td>12</td><td>72</td><td>72</td>" in page
    assert all(f"<b>{amount}</b>" in page for amount in (120, 90, 60, 540, 180, 360))
    assert report.network_svg() in page and report.to_html() == page
    with pytest.raises(TypeError):
        bake.inputs[2] = 1


def test_schedule_and_actual_supply_do_not_substitute_for_each_other():
    base = small()
    late = small(first_wheat_arrival=7)
    assert base.build().fingerprint == late.build().fingerprint
    a, b = base.analyze(), late.analyze()
    assert a.input_output[2].balance_error == b.input_output[2].balance_error == 0
    assert "第 6 轮 · G2 · 小麦 缺 12 份" in b.to_html()
    assert "缺 12 份" not in a.to_html()
    removed = small(batches={"S01": {"count": 0}})
    removed.build()
    r = removed.analyze()
    assert r.input_output[2].produced == 72 and r.paths[0].suppliers == ()
    assert "候选企业 0 家" in labels(r)
    assert "目标产量缺口 72 份" in r.to_html()


def custom():
    w = World(seed=7, precision=1, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"raw": "1.4", "out": "2.7"})
    w.bank(money=1, stock={})
    w.government(money=0, stock={})
    raw = w.good("<原料&>", key="raw", delivery=0)
    product = w.good("成品", key="out", delivery=1)
    w.recipe({raw: "0.5"}, {product: "1.2"}, workers=1, duration=1, name="<script>改</script>")
    w.enterprises(2, products=[product], money=4, stock={raw: "0.5"}, wage=3)
    return w


def test_disabled_missing_and_declared_zero_are_distinct():
    w = custom()
    report = w.analyze()
    assert report.industry_status == "not_run" and report.industry is None
    assert report.input_output[3].produced is None and report.paths[0].starts is None
    assert report.paths[0].suppliers == (range(3, 5),)
    assert "产业检查未执行" in report.to_html()
    assert "<script>" not in report.to_html() and "&lt;原料&amp;&gt;" in report.to_html()
    assert "G2 · <原料&>" in labels(report)
    w.enable_industry_checks(period=(2, 5))
    incomplete = w.analyze()
    assert incomplete.industry_status == "checked" and "schedule" in incomplete.missing
    assert incomplete.totals["gross_output"].status == "missing"
    assert "缺项" in incomplete.to_html() and incomplete.input_output[2].consumed is None
    w.enable_industry_checks(period=(2, 5), schedule=())
    zero = w.analyze()
    assert zero.totals["gross_output"].value == zero.paths[0].starts == 0
    assert zero.input_output[2].on_hand == 1 and zero.input_output[2].balance_error is None


def test_incomplete_delivery_and_unfinished_lots_preserve_known_quantities():
    w = custom()
    events = (Start(2, 0, 1), Start(4, 0, 1), FinalUse(4, 3, 2))
    w.enable_industry_checks(period=(2, 5), schedule=events)
    a = w.analyze()
    assert "schedule[0].arrivals[3]" in a.missing
    assert a.input_output[3].in_transit is a.input_output[3].on_hand is None
    assert a.input_output[2].consumed == 1 and a.input_output[3].produced == Fraction("1.2")
    w.enable_industry_checks(period=(2, 5), schedule=(Start(2, 0, 1, {3: 5}), *events[1:]),
                             capacity={0: Capacity(2, 1)}, targets={3: 12},
                             closing_on_hand={2: 0, 3: 0})
    w.build()
    b = w.analyze()
    assert b.paths[0].starts == 2 and b.paths[0].completions == 1
    assert b.input_output[3].in_transit == Fraction("1.2")
    assert b.input_output[3].on_hand == b.input_output[3].balance_error == Fraction("-0.2")
    assert b.totals["gross_output"].value == Fraction("3.24")
    assert b.totals["intermediate"].value == Fraction("1.4")
    assert b.totals["final_use"].value == Fraction("0.54")
    assert "缺 0.2 份" in b.to_html()


def test_estimated_prices_and_opening_do_not_become_exact_schedule_evidence():
    w = small(initial_mi={"wheat": uniform(1, 4)}, batches={
        "S02": {"stock": {"wheat": uniform(8, 12)}}, "households": {"money": uniform(45, 75)}})
    r = w.analyze(seed=99, sample_size=2)
    assert r.input_output[2].opening.status == "estimated" and "opening[2]" in r.missing
    assert r.input_output[2].produced == 72 and r.input_output[2].on_hand is None
    assert r.totals["final_use"].status == "exact"
    for key in ("cash", "gross_output", "intermediate"):
        m = r.totals[key]
        assert m.status == "estimated" and m.seed == 99 and m.interval[0] <= m.value <= m.interval[1]
    page = r.to_html()
    # Two households give one actual observation even with a requested limit of two.
    assert r.money["Household"].sample_size == 1
    assert "估算 · 样本 2 · 种子 99" not in page and "估算 · 样本 1 · 种子 99" in page
    assert "区间 [" in page and "声明预览" in page
    w.build()
    a = w.analyze()
    assert not a.missing and a.input_output[2].on_hand == a.stock[2].value
    assert a.totals["gross_output"].value == 72 * a.initial_mi[2].value + 360
    assert "估算 · 样本" not in a.to_html()


def test_analysis_is_sparse_without_firms_goods_or_schedules():
    w = World(seed=7, precision=0, rate_precision=0, pay_period=1, tax_ratio=(0, 1), initial_mi={})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.households(4_000_000_000, money=2, people_per_household=3)
    report = w.analyze()
    assert w._cache is None and report.totals["cash"].value == 8_000_000_000
    assert "wages" in report.missing and report.wages.value is None
    assert "未声明生产配方" in labels(report)
    assert report.totals["intermediate"].value is None
    assert "没有登记一般商品" in report.to_html()


def test_sampling_an_empty_or_full_candidate_set_has_known_suppliers():
    w = custom()
    w.enterprise(products=sample(0, ["out"]), money=1, wage=1)
    w.enterprise(products=sample(1, ["out"]), money=1, wage=1)
    planned = w.analyze()
    w.build()
    assert planned.paths[0].suppliers == w.analyze().paths[0].suppliers == (range(3, 5), range(6, 7))
