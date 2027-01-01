"""Economic accounts for one Loader revision. Never run or initialize an Engine.

Opening balances and prices describe the initial world. Flows are always the
declared schedule, even when the starting records have been generated.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Literal

from ..readonly import readonly_attributes
from .industry import _inputs, _placed_plan, _suppliers
from .industry_checks import IndustryReport, Start, recipe_sources
from .plan import Decimal, StaticHolding
from .preview import Metric, preview


@readonly_attributes
@dataclass(frozen=True, slots=True)
class InputOutput:
    """One physical good in its own units. Closing stock excludes goods in transit."""
    name: str
    opening: Metric
    produced: Fraction | None
    consumed: Fraction | None
    final_use: Fraction | None
    in_transit: Fraction | None
    on_hand: Fraction | None
    closing_target: Fraction | None
    balance_error: Fraction | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ProductionPath:
    """Per-multiple recipe coefficients and eligible firms, never inferred trades."""
    name: str
    inputs: Mapping[int, Fraction]
    outputs: Mapping[int, Fraction]
    suppliers: tuple[range, ...] | None
    industries: tuple[str, ...]
    starts: int | None
    completions: int | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class EconomicAnalysis:
    source: Literal["preview", "generated"]
    revision: int
    fingerprint: str | None
    loaded: bool
    template: tuple[str, str | int] | None
    seed: int | None
    precision: int
    period: tuple[int, int] | None
    scale: Mapping[str, Metric]
    money: Mapping[str, Metric]
    wages: Metric
    stock: Mapping[int, Metric]
    initial_mi: Mapping[int, Metric]
    totals: Mapping[str, Metric]
    input_output: Mapping[int, InputOutput]
    paths: Mapping[int, ProductionPath]
    industry: IndustryReport | None
    missing: tuple[str, ...]

    @property
    def industry_status(self):
        return "not_run" if self.industry is None else "checked"

    def network_svg(self) -> str:
        from .network import network_svg
        return network_svg(self)

    def to_html(self) -> str:
        """Self-contained tables and charts, suitable for saving as UTF-8."""
        from .analysis_view import render
        return render(self)


def _generated_data(world, built):
    """Reuse the histogram reducer, replacing *all* stochastic inputs with records."""
    from . import _call, _native

    plan = world._plan() if world._loaded is None else _placed_plan(*world._edit_plan())
    initial = built.world
    stats = _call(_native.statistics, initial, [], True)

    def stored(qty):
        return Decimal(False, str(qty), -plan.precision)

    # The native histograms exclude institutions. Read those two rows separately.
    ids = (world._edit.institutions if world._loaded is not None else
           tuple(i.entity_id for i in plan.institutions))
    institutions = []
    for row, entity in zip(plan.institutions, ids, strict=True):
        assets = dict(initial.holdings(entity))
        money = stored(assets.pop(0, 0))
        stock = tuple(StaticHolding(g, stored(q)) for g, q in assets.items())
        institutions.append(replace(row, entity_id=entity, money=money, stock=stock))
    prices = initial.initial_mi
    records = replace(plan, batches=(), institutions=tuple(institutions),
                      initial_mi=tuple(replace(p, rule=stored(prices[p.good_id]))
                                       for p in plan.initial_mi))
    summary = preview(records, estimate=built.estimate, baseline=stats, industry=world.last_industry)
    data = _inputs(plan, world._checks or {}, _suppliers((), stats), stats.population, stats.opening)
    return plan, data, summary


def _paths(world, data, industry, roster, plan):
    if industry is None:
        sources = recipe_sources(data.recipes, data.suppliers)
    else:
        sources = None if industry.sources is None else dict(industry.sources)
    sectors = [(b.first_entity_id, b.first_entity_id + b.count, world._sectors[b.key])
               for b in plan.batches if b.key in world._sectors and b.count]
    starts, completions = Counter(), Counter()
    scheduled = data.period is not None and data.schedule is not None
    if scheduled:
        for event in data.schedule:
            if isinstance(event, Start):
                r = event.recipe_id
                starts[r] += event.multiples
                if event.tick + data.recipes[r].duration < data.period[1]:
                    completions[r] += event.multiples

    def units(basket):
        return MappingProxyType({g: Fraction(q, 10 ** plan.precision) for g, q in basket.items()})

    paths = {}
    for spec in plan.recipes:
        r = spec.recipe_id
        recipe = data.recipes[r]
        firms = None if sources is None else sources[r]
        # Industry is a label on eligible batches, not a rule for joining recipes.
        labels = tuple(dict.fromkeys(label for first, stop, label in sectors
                                     if any(first < ids.stop and ids.start < stop
                                            for ids in firms or ())))
        paths[r] = ProductionPath(roster.name("recipe", r) or spec.key,
                                  units(recipe.inputs), units(recipe.outputs), firms, labels,
                                  starts[r] if scheduled else None,
                                  completions[r] if scheduled else None)
    return MappingProxyType(paths)


def _amount(terms):
    """Linear monetary total. Count draws from each sampled input once."""
    total = low = high = n = 0
    seed = None
    for qty, metric in terms:
        if qty is None or (qty and metric.status == "missing"):
            return Metric(None, "货币", "missing")
        if not qty:
            continue
        value = qty * metric.value
        total += value
        if metric.status == "estimated":
            a, b = metric.interval
            low += min(qty * a, qty * b)
            high += max(qty * a, qty * b)
            n += metric.sample_size
            seed = metric.seed
        else:
            low += value
            high += value
    if n:
        return Metric(total, "货币", "estimated", sample_size=n, seed=seed, interval=(low, high))
    return Metric(total, "货币")


def _totals(summary, rows):
    industry = summary.industry
    labor = industry.labor if industry else None
    peak = max((p for _, p, _ in labor), default=0) if labor is not None else None
    totals = {
        "cash": _amount((1, m) for m in summary.money.values()),
        "labor_peak": Metric(peak, "人", "missing" if peak is None else "exact"),
    }
    for key, field in (("gross_output", "produced"), ("intermediate", "consumed"),
                       ("final_use", "final_use")):
        if industry is None or industry.flows is None:
            totals[key] = Metric(None, "货币", "missing")
        else:
            totals[key] = _amount((getattr(row, field), summary.initial_mi[g])
                                  for g, row in rows.items())
    return MappingProxyType(totals)


def analyze(world, *, sample_size, seed) -> EconomicAnalysis:
    built = world._cache
    if built is None:
        plan, data, summary = world._preview_data(sample_size, seed, analysis=True)
    else:
        plan, data, summary = _generated_data(world, built)
    roster = world.roster()
    industry = summary.industry
    paths = _paths(world, data, industry, roster, plan)
    flows = {f.good_id: f for f in industry.flows or ()} if industry else {}
    missing = set(industry.missing if industry else ("period", "schedule"))
    if data.suppliers is None:
        missing.add("suppliers")
    if summary.wages.status == "missing":
        missing.add("wages")

    def units(value):
        return None if value is None else Fraction(value, 10 ** plan.precision)

    rows = {}
    for good in plan.goods:
        g = good.good_id
        flow = flows.get(g)
        rows[g] = InputOutput(
            roster.name("good", g) or good.key, summary.stock[g],
            units(flow.produced) if flow else None, units(flow.consumed) if flow else None,
            units(flow.final_use) if flow else None, units(flow.in_transit) if flow else None,
            units(flow.on_hand) if flow else None, units((data.closing_on_hand or {}).get(g)),
            units(flow.balance_error) if flow else None,
        )
    for field in ("scale", "money", "stock", "initial_mi"):
        for key, metric in getattr(summary, field).items():
            if metric.status == "missing":
                missing.add(f"{field}[{key}]")
    return EconomicAnalysis(
        "preview" if built is None else "generated", plan.revision,
        None if built is None else built.fingerprint, world._loaded is not None,
        world._template[:2] if world._template else None, world.seed, plan.precision, data.period,
        summary.scale, summary.money, summary.wages, summary.stock, summary.initial_mi,
        _totals(summary, rows), MappingProxyType(rows), paths, industry, tuple(sorted(missing)),
    )
