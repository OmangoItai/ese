"""Turn an explicit production model into a separate, editable World draft."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import copy, deepcopy
from dataclasses import dataclass, field, replace
from fractions import Fraction
from math import ceil, floor
from typing import TYPE_CHECKING, Literal

from ..readonly import readonly_attributes
from .cashflow import CashReport, Payroll, Trade, cash_flow
from .errors import Report, ValidationError, fail
from .industry_checks import Capacity, FinalUse, IndustryReport, Start, _validate
from .plan import Batch
from .rules import I64, U32, U64, _text, _uint
from .solver import (IndustrySolution, _bounded, _freeze, _quantity, _schedule_conflicts,
                     industry_inputs)

if TYPE_CHECKING:
    from . import World


@readonly_attributes
@dataclass(frozen=True, slots=True)
class FirmPlan:
    """Capacity per firm, wage per worker per tick, assets and events per batch."""
    key: str
    per_firm: int
    utilization: int | float | str | Fraction
    wage: int
    stock: Mapping[int, int] | Literal["required"]
    money: int | Literal["required"]
    events: tuple[Trade | Payroll, ...]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Configuration:
    status: Literal["missing", "infeasible", "solved", "resource_gap"]
    missing: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    world: World | None = None
    batches: Mapping[int, Batch] = field(default_factory=_freeze)
    capacity: Mapping[int, Capacity] = field(default_factory=_freeze)
    available: Mapping[int, int] = field(default_factory=_freeze)
    cash: Mapping[int, CashReport] = field(default_factory=_freeze)
    required_stock: Mapping[int, Mapping[int, int]] = field(default_factory=_freeze)
    industry: IndustryReport | None = None
    labor_peak: int | None = None


def _branch(base):
    # Copy the declaration graph as a unit so groups and ordinals continue to
    # reference the same declarations. Never clone a native build or its cache.
    if base._loaded is not None or any(b.count for b in base._groups["Enterprise"]):
        fail("SCHEMA", "请从尚无企业的新建或模板声明配置", field_path="base")
    world = copy(base)
    transient = {"_cache", "_validated", "_checks", "last_report", "last_export", "last_industry"}
    state = {k: v for k, v in vars(base).items() if k not in transient}
    world.__dict__ = deepcopy(state, {id(base): world, id(base.initial_mi): base.initial_mi})
    world._cache = world._validated = None
    return world


def _before_arrival(model, schedule):
    """Per-path inputs needed before the first usable lot of each good."""
    arrivals = {}
    for i, event in enumerate(schedule):
        if isinstance(event, Start):
            for g, tick in (event.arrivals or {}).items():
                # Earlier starts deliver before this tick's actions. A zero
                # duration start delivers only after consuming its own inputs.
                position = (tick, i if tick == event.tick else -1)
                if g not in arrivals or position < arrivals[g]:
                    arrivals[g] = position
    required = {r: Counter() for r in model.recipes}
    for i, event in enumerate(schedule):
        if isinstance(event, Start):
            r = event.recipe_id
            for g, qty in model.recipes[r].inputs.items():
                if g not in arrivals or (event.tick, i) <= arrivals[g]:
                    required[r][g] += qty * event.multiples
    return {r: _freeze(stock) for r, stock in required.items()}


def _assets(plan, required, goods):
    if plan.stock == "required":
        return required
    if not isinstance(plan.stock, Mapping):
        fail("SCHEMA", "库存须按商品登记或指定 required", field_path="stock")
    for g, qty in plan.stock.items():
        if _uint(g, "stock") not in goods:
            fail("REFERENCE", "未登记的库存商品", field_path="stock", actual=str(g))
        _uint(qty, f"stock[{g}]", U32 * I64)
    return plan.stock


def _batch(world, plan, good, count, stock, money, keys, recipe, required):
    # Keep whole input lots together on the same firms. Splitting 3 units
    # equally across two firms would strand a recipe that needs all 3.
    def decimal(q):
        return f"{q}e-{world.precision}"

    base, extras = {}, {}
    for g, q in stock.items():
        if not q:
            continue
        unit = recipe.inputs.get(g, 1)
        lots = min(q, required.get(g, 0)) // unit
        whole, extra_lots = divmod(lots, count)
        rest, extra_units = divmod(q - lots * unit, count)
        base[keys[g]] = whole * unit + rest
        for stop, increment in ((extra_lots, unit), (extra_units, 1)):
            if stop:
                extras.setdefault(stop, Counter())[keys[g]] += increment
    each, extra_money = divmod(money, count) if count else (0, 0)
    batch = world.enterprises(count, key=plan.key, products=[keys[good]],
                              wage=decimal(plan.wage), money=decimal(each),
                              stock={k: decimal(v) for k, v in base.items()})
    if extra_money:
        batch[:extra_money].set(money=decimal(each + 1))
    # A stock override replaces the whole basket. Sweep the sparse breakpoints.
    for stop in sorted(extras, reverse=True):
        for k, extra in extras[stop].items():
            base[k] += extra
        batch[:stop].set(stock={k: decimal(v) for k, v in base.items()})
    return batch


def _missing(model, schedule, firms, rounding):
    missing = set()
    if rounding is None:
        missing.add("rounding")
    elif rounding not in ("ceil", "floor"):
        fail("SCHEMA", "企业数须选择 ceil 或 floor", field_path="rounding")
    if schedule is None:
        missing.add("schedule")
    else:
        _validate(replace(model, schedule=schedule))
        for i, event in enumerate(schedule):
            if isinstance(event, FinalUse):
                if event.tick is None:
                    missing.add(f"schedule[{i}].tick")
            elif event.tick + model.recipes[event.recipe_id].duration < model.period[1]:
                for g in model.recipes[event.recipe_id].outputs:
                    if g not in (event.arrivals or {}):
                        missing.add(f"schedule[{i}].arrivals[{g}]")
    if firms is None:
        missing.add("firms")
    else:
        if not isinstance(firms, Mapping):
            fail("SCHEMA", "企业配置须按配方登记", field_path="firms")
        for r, plan in firms.items():
            if _uint(r, "firms") not in model.recipes:
                fail("REFERENCE", "企业引用未选用的配方", field_path="firms", actual=str(r))
            if not isinstance(plan, FirmPlan):
                fail("SCHEMA", "需要 FirmPlan", field_path=f"firms[{r}]")
            for name in ("key", "per_firm", "utilization", "wage", "stock", "money", "events"):
                if getattr(plan, name) is None:
                    missing.add(f"firms[{r}].{name}")
        missing.update(f"firms[{r}]" for r in model.recipes.keys() - firms.keys())
    return tuple(sorted(missing))


def configure_industry(base: World, solution: IndustrySolution, *, firms=None,
                       schedule=None, rounding=None) -> Configuration:
    """Size one dedicated batch per selected recipe. Never edit or build base.

    The base provides institutions, technology, household supply and world
    settings. A new schedule and firm assumptions are evaluated independently
    of any resource scenario checked while solving the aggregate balance.
    """
    model = solution.model
    if model is None:
        return Configuration(solution.status, solution.missing, solution.conflicts)
    missing = _missing(model, schedule, firms, rounding)
    if missing:
        return Configuration("missing", missing)
    fractional = tuple(f"multiples[{r}]" for r, n in solution.multiples.items()
                       if n.denominator != 1)
    if fractional:
        return Configuration("infeasible", conflicts=fractional)

    world = _branch(base)
    resolved = industry_inputs(world)
    if model.precision is not None and world.precision != model.precision:
        fail("REFERENCE", "候选世界与求解的定点精度不一致", field_path="precision")
    if set(resolved.goods) != set(model.goods) or any(
            resolved.recipes.get(r) != recipe for r, recipe in model.recipes.items()):
        fail("REFERENCE", "候选世界与求解的商品或配方不一致", field_path="base")
    keys = {g.good_id: g.key for g in world._plan().goods}
    required = _before_arrival(model, schedule)
    capacity, available, stocks, cash = {}, {}, {}, {}
    problems, blocked = [], []
    for g, r in solution.paths.items():
        plan = firms[r]
        _text(plan.key, "key")
        per_firm = _uint(plan.per_firm, "per_firm", U64)
        rate = _quantity(plan.utilization, f"firms[{r}].utilization")
        if rate > 1:
            fail("NUMERIC", "开工率不能超过 1", field_path=f"firms[{r}].utilization")
        effective = floor(_bounded(per_firm * rate))
        n = solution.multiples[r]
        if not effective and n:
            blocked.append(f"capacity[{r}]")
        count = (ceil if rounding == "ceil" else floor)(n / effective) if effective else 0
        capacity[r] = Capacity(_uint(count, "firms"), effective)
        available[g] = count * effective * model.recipes[r].outputs[g]
        if available[g] < solution.output[g]:
            problems.append(f"capacity[{r}]")
        try:
            stocks[r] = _assets(plan, required[r], model.goods)
            cash[r] = cash_flow(plan.events, period=model.period, goods=model.goods,
                                wage=plan.wage, money=plan.money, precision=world.precision,
                                tax_ratio=world.tax_ratio)
        except ValidationError as exc:
            raise ValidationError(Report(tuple(replace(d, batch_key=plan.key)
                                               for d in exc.report.errors))) from exc
        if not count and (cash[r].opening or any(stocks[r].values()) or plan.events):
            blocked.append(f"assets[{r}]")
        for item, qty in required[r].items():
            if stocks[r].get(item, 0) < qty:
                problems.append(f"stock[{r},{item}]")
        if cash[r].gap:
            problems.append(f"money[{r}]")

    evidence = dict(capacity=_freeze(capacity), available=_freeze(available),
                    cash=_freeze(cash), required_stock=_freeze(required))
    if blocked:
        return Configuration("resource_gap", conflicts=tuple(dict.fromkeys(problems + blocked)),
                             **evidence)
    bindings = {recipe.key: firms[recipe.recipe_id].key for recipe in world._plan().recipes
                if recipe.recipe_id in firms}
    batches = {r: _batch(world, firms[r], g, capacity[r].firms, stocks[r], cash[r].opening,
                         keys, model.recipes[r], required[r])
               for g, r in solution.paths.items()}
    world.enable_industry_checks(period=model.period, schedule=tuple(schedule), capacity=capacity,
                                 targets={g: int(q) for g, q in solution.output.items()},
                                 closing_on_hand=dict(model.closing_on_hand), recipe_batches=bindings)
    preview = world.preview()
    report = preview.industry
    population = preview.scale["population"]
    actual = population.value if population.status == "exact" else None
    if model.population is not None and actual is not None and model.population != actual:
        problems.append("population")
    for g, metric in preview.stock.items():
        if metric.status == "exact" and metric.value * 10 ** world.precision != model.opening[g]:
            problems.append(f"opening[{g}]")
    problems.extend(_schedule_conflicts(report, schedule, actual, solution.output,
                                        solution.final_demand, solution.multiples))
    status = "missing" if report.missing else "resource_gap" if problems else "solved"
    return Configuration(status, report.missing, tuple(dict.fromkeys(problems)),
                         world, _freeze(batches), **evidence, industry=report,
                         labor_peak=max((p for _, p, _ in report.labor), default=0))
