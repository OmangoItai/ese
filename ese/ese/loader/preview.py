"""Summarize a resolved plan without building a world or drawing formal samples.

Values use economic units, after per-object storage rounding. Each histogram is
an ordered tuple of (value, count). Cash is grouped by kind, inventory by good
across all non-sink entities. Wages are the unweighted mean of enterprise rates.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Protocol

from ..readonly import readonly_attributes
from .errors import fail
from .plan import Decimal, ExpansionPlan, U64, _uint
from .rules import SamplePlan

if TYPE_CHECKING:
    from . import ResourceEstimate
    from .industry_checks import IndustryReport

Number = int | Fraction


class _Baseline(Protocol):
    """Native nonzero histograms, excluding institutions and rows rebuilt in the plan."""
    households: int
    enterprises: int
    household_cash: Mapping[int, int]
    enterprise_cash: Mapping[int, int]
    populations: Mapping[int, int]
    wages: Mapping[int, int]
    stock: Mapping[int, Mapping[int, int]]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Sample:
    """Aggregate estimate and interval from a bounded preview-only sampler."""
    value: Number
    sample_size: int
    interval: tuple[Number, Number]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Metric:
    value: Number | None
    unit: str
    status: Literal["exact", "estimated", "missing"] = "exact"
    histogram: tuple[tuple[Number, int], ...] | None = None
    sample_size: int | None = None
    seed: int | None = None
    interval: tuple[Number, Number] | None = None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class PreviewReport:
    revision: int
    sample_size: int
    seed: int
    scale: Mapping[str, Metric]
    money: Mapping[str, Metric]
    wages: Metric
    stock: Mapping[int, Metric]
    initial_mi: Mapping[int, Metric]
    industry: IndustryReport | None
    estimate: ResourceEstimate

    @property
    def industry_status(self):
        return "not_run" if self.industry is None else "checked"


def _runs(field, count):
    """Include the base rule only where it has not been overridden."""
    cursor = 0
    for segment in field.segments:
        if cursor < segment.start:
            yield segment.start, field.base
        yield segment.stop, segment.rule
        cursor = segment.stop
    if cursor < count:
        yield count, field.base


def _spans(count, *fields):
    """Walk one or more sorted interval lists, advancing at shared boundaries."""
    if not count:
        return
    streams = [iter(_runs(field, count)) for field in fields]
    runs = [next(stream) for stream in streams]
    start = 0
    while True:
        stop = min(end for end, _ in runs)
        yield stop - start, *(rule for _, rule in runs)
        if stop == count:
            return
        for index, (end, _) in enumerate(runs):
            if end == stop:
                runs[index] = next(streams[index])
        start = stop


def _rounded(rule, precision):
    if not isinstance(rule, Decimal):
        return None
    coefficient = int(rule.digits)
    shift = rule.exponent + precision
    scaled = (coefficient * 10 ** shift if shift >= 0
              else round(Fraction(coefficient, 10 ** -shift)))
    return Fraction(-scaled if rule.negative else scaled, 10 ** precision)


class _Histogram:
    def __init__(self):
        self.bins = Counter()
        self.missing = False

    def add(self, rule, precision, count=1):
        value = _rounded(rule, precision)
        if value is None:
            self.missing = True
        elif value:
            # Implicit and explicit zeros are counted once when finalizing.
            self.bins[value] += count

    def field(self, field, precision, count):
        for size, rule in _spans(count, field):
            self.add(rule, precision, size)

    def merge_stored(self, frequencies, precision):
        # Loaded values have already been rounded by the kernel.
        scale = 10 ** precision
        for stored, n in frequencies.items():
            if stored:
                self.bins[Fraction(stored, scale)] += n


def plan_sampler(plan: ExpansionPlan, baseline: _Baseline | None = None):
    """Project a bounded native sample onto the groups in this plan.

    Intervals project the observed sample minimum and maximum. This sample range
    carries no statistical confidence level. Unchanged rows and institutions
    contribute their exact amounts to both endpoints and the estimate.
    """
    from . import _call, _native

    def subtotal(bins):
        return sum(value * n for value, n in bins.items())

    def sampler(snapshot, sample_size):
        rows = _call(_native.preview_sample, replace(plan, seed=snapshot.seed),
                     min(sample_size, 2**32 - 1))
        counts = Counter()
        for batch in plan.batches:
            counts[batch.kind] += batch.count
        enterprises = counts["Enterprise"]
        scale = 10 ** plan.precision
        # Keep known totals in storage units until the final division.
        known = Counter()
        if baseline is not None:
            known["population"] = subtotal(baseline.populations)
            known["money:Household"] = subtotal(baseline.household_cash)
            known["money:Enterprise"] = subtotal(baseline.enterprise_cash)
            known["wages"] = subtotal(baseline.wages)
            for good, bins in baseline.stock.items():
                known[f"stock:{good}"] = subtotal(bins)
        for institution in plan.institutions:
            for holding in institution.stock:
                amount = _rounded(holding.qty, plan.precision)
                known[f"stock:{holding.good_id}"] += int(amount * scale)

        result = {}
        for key, (total, n, low, high) in rows.items():
            if not n:
                continue
            if key in ("population", "money:Household"):
                size = counts["Household"]
            elif key.startswith("initial_mi:"):
                size = 1
            elif key in ("money:Enterprise", "wages") or key.startswith("stock:"):
                size = enterprises
            else:
                fail("INTERNAL", "未知预览指标", field_path=key)
            divisor = 1 if key == "population" else scale
            if key == "wages":
                divisor *= enterprises + (baseline.enterprises if baseline is not None else 0)
            offset = Fraction(known[key], divisor)
            factor = Fraction(size, divisor)
            result[key] = Sample(offset + factor * Fraction(total, n), n,
                                 (offset + factor * low, offset + factor * high))
        return result

    return sampler


def preview(plan: ExpansionPlan, *, estimate: ResourceEstimate, sample_size=10_000, seed=0,
            industry: IndustryReport | None = None, baseline: _Baseline | None = None,
            sampler: Callable[[ExpansionPlan, int], Mapping[str, Sample]] | None = None
            ) -> PreviewReport:
    """Optional sampling runs once on a plan copy with the preview seed.

    Its result keys are population, wages, money:<kind>, stock:<good_id> and
    initial_mi:<good_id>. Absent estimates stay missing, with no zero fallback.
    """
    if type(sample_size) is not int or sample_size <= 0:
        fail("SCHEMA", "预览样本量须为正整数", field_path="sample_size")
    _uint(seed, "seed", U64)
    samples = None

    def unknown(key, unit):
        nonlocal samples
        if samples is None:
            samples = {} if sampler is None else sampler(replace(plan, seed=seed), sample_size)
        item = samples.get(key)
        if item is None:
            return Metric(None, unit, "missing")
        _uint(item.sample_size, "sample_size", sample_size, 1)
        low, high = item.interval
        if (any(type(x) not in (int, Fraction) for x in (low, item.value, high))
                or not low <= item.value <= high):
            fail("NUMERIC", "估算值或区间无效", field_path=key)
        return Metric(item.value, unit, "estimated", sample_size=item.sample_size,
                      seed=seed, interval=(low, high))

    def distribution(hist, key, unit, count, *, mean=False):
        if mean and not count:
            return Metric(None, unit, "missing")
        if hist.missing:
            return unknown(key, unit)
        zeros = count - sum(hist.bins.values())
        if zeros < 0:
            fail("INTERNAL", "预览频数超过对应主体数", field_path=key)
        if zeros:
            hist.bins[0] = zeros
        total = sum(value * n for value, n in hist.bins.items())
        value = Fraction(total, count) if mean else total
        return Metric(value, unit, histogram=tuple(sorted(hist.bins.items())))

    p = plan.precision
    counts = Counter({"Household": 0, "Enterprise": 0})
    cash = {kind: _Histogram() for kind in ("Bank", "Government", "Household", "Enterprise")}
    stock = {good.good_id: _Histogram() for good in plan.goods}
    population, wages = _Histogram(), _Histogram()
    if baseline is not None:
        counts["Household"] = baseline.households
        counts["Enterprise"] = baseline.enterprises
        cash["Household"].merge_stored(baseline.household_cash, p)
        cash["Enterprise"].merge_stored(baseline.enterprise_cash, p)
        population.merge_stored(baseline.populations, 0)
        wages.merge_stored(baseline.wages, p)
        for good, frequencies in baseline.stock.items():
            if good not in stock:
                fail("REFERENCE", "加载库存引用未登记商品", field_path="stock", actual=str(good))
            stock[good].merge_stored(frequencies, p)
    for institution in plan.institutions:
        counts[institution.kind] += 1
        cash[institution.kind].add(institution.money, p)
        for item in institution.stock:
            stock[item.good_id].add(item.qty, p)
    for batch in plan.batches:
        n, fields = batch.count, batch.fields
        counts[batch.kind] += n
        cash[batch.kind].field(fields.money, p, n)
        if batch.kind == "Household":
            population.field(fields.people_per_household, 0, n)
            continue
        wages.field(fields.wage, p, n)
        for item in fields.stock:
            stock[item.good_id].field(item.rule, p, n)
        if fields.stock_per_product is not None:
            for size, products, rule in _spans(n, fields.products, fields.stock_per_product):
                if isinstance(products, SamplePlan):
                    if not products.k or _rounded(rule, p) == 0:
                        continue
                    candidates = tuple(c.good_id for c in products.candidates)
                    if products.k != len(candidates):
                        for good in candidates:
                            stock[good].missing = True
                        continue
                    products = candidates
                for good in products:
                    stock[good].add(rule, p, size)

    scale = {
        "institutions": Metric(len(plan.institutions), "家"),
        "households": Metric(counts["Household"], "户"),
        "enterprises": Metric(counts["Enterprise"], "家"),
        "population": distribution(population, "population", "人", counts["Household"]),
        "goods": Metric(len(plan.goods), "种"),
        "recipes": Metric(len(plan.recipes), "条"),
    }
    money = {kind: distribution(hist, f"money:{kind}", "货币", counts[kind])
             for kind, hist in cash.items()}
    rates = distribution(wages, "wages", "货币/人/tick", counts["Enterprise"], mean=True)
    amounts = {}
    for good, hist in stock.items():
        amounts[good] = distribution(hist, f"stock:{good}", f"商品 {good}", counts.total())
    prices = {}
    for price in plan.initial_mi:
        unit = f"货币/商品 {price.good_id}"
        value = _rounded(price.rule, p)
        prices[price.good_id] = (unknown(f"initial_mi:{price.good_id}", unit)
                                 if value is None else Metric(value, unit))
    return PreviewReport(plan.revision, sample_size, seed, MappingProxyType(scale),
                         MappingProxyType(money), rates, MappingProxyType(amounts),
                         MappingProxyType(prices), industry, estimate)
