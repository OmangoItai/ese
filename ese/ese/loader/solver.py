"""Explicit fixed-path input/output modelling in IndustryInputs storage units."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Literal

from ..readonly import readonly_attributes
from ..units import Units, _actual

from .errors import fail
from .industry import _inputs
from .industry_checks import (IndustryInputs, IndustryReport, Start, _validate,
                              check_industry, recipe_sources)
from .rules import _uint, literal

_LIMIT = 10 ** 4096


def _bounded(value):
    if abs(value.numerator) >= _LIMIT or value.denominator >= _LIMIT:
        fail("NUMERIC", "求解中间量超过 4096 位", field_path="balance")
    return value


def _quantity(value, path):
    if not isinstance(value, Fraction):
        d = literal(value, path)
        value = Fraction(int(d.digits)) * Fraction(10) ** d.exponent
        if d.negative:
            value = -value
    if value < 0:
        fail("NUMERIC", "数量不能为负", field_path=path)
    return _bounded(value)


def _freeze(items=()):
    return MappingProxyType(dict(items))


@readonly_attributes
@dataclass(frozen=True, slots=True)
class IndustrySolution:
    status: Literal["missing", "infeasible", "solved", "resource_gap"]
    missing: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    paths: Mapping[int, int] = field(default_factory=_freeze)
    final_demand: Mapping[int, Fraction] = field(default_factory=_freeze)
    output: Mapping[int, Fraction] = field(default_factory=_freeze)
    consumption: Mapping[int, Fraction] = field(default_factory=_freeze)
    multiples: Mapping[int, Fraction] = field(default_factory=_freeze)
    capacity_gaps: Mapping[int, Fraction] = field(default_factory=_freeze)
    industry: IndustryReport | None = None
    model: IndustryInputs | None = None
    signed_status: Literal["not_run", "unique", "multiple", "inconsistent"] = "not_run"
    signed_output: Mapping[int, Fraction] = field(default_factory=_freeze)
    precision: int | None = None

    @property
    def actual(self):
        return Units().industry(self)


def _storage(values, field, precision):
    if values is None:
        return None
    if not isinstance(values, Mapping):
        fail("SCHEMA", "需要按商品 ID 指定映射", field_path=field)
    units = Units(precision)
    result = {}
    for g, value in values.items():
        q = units._scalar("Industry", field, value, True, None, f"{field}[{g}]")
        result[g] = q.numerator if q.denominator == 1 else q
    return result


def industry_inputs(world, *, period=None, opening=None, closing_on_hand=None,
                    population=None, capacity=None, schedule=None, suppliers=None, units="storage"):
    """Use the same resolved goods and rounded recipes as World industry checks."""
    plan = world._plan() if world._loaded is None else world._edit_plan()[0]
    if _actual(units):
        opening = _storage(opening, "opening", plan.precision)
        closing_on_hand = _storage(closing_on_hand, "closing_on_hand", plan.precision)
    policy = dict(period=period, closing_on_hand=closing_on_hand,
                  capacity=capacity, schedule=schedule)
    return _inputs(plan, policy, suppliers, population, opening)


def _paths(data, selected, missing):
    candidates = defaultdict(list)
    for r, recipe in data.recipes.items():
        for g in recipe.outputs:
            candidates[g].append(r)
    paths = {}
    for g in sorted(data.goods):
        if g in selected:
            r = _uint(selected[g], f"paths[{g}]")
            if r not in candidates[g]:
                fail("REFERENCE", "所选配方不产出该商品", field_path=f"paths[{g}]")
        elif len(candidates[g]) == 1:
            r = candidates[g][0]
        else:
            missing.add(f"paths[{g}]")
            continue
        if len(data.recipes[r].outputs) != 1:
            fail("SCHEMA", "固定生产路径暂不支持联产", field_path=f"paths[{g}]")
        paths[g] = r
    return paths


def _balance(data, paths, demand):
    """Build I - A and the net demand in ascending good ID order."""
    rows = {g: {g: Fraction(1)} for g in paths}
    rhs = {}
    for g in paths:
        use = _bounded(demand[g] + _bounded(data.closing_on_hand[g]))
        rhs[g] = _bounded(use - _bounded(data.opening[g]))
    for j, r in paths.items():
        recipe = data.recipes[r]
        for g, qty in recipe.inputs.items():
            rows[g][j] = rows[g].get(j, 0) - Fraction(qty, recipe.outputs[j])
    return rows, rhs


def _eliminate(row, rhs, factor, line, pivot_rhs):
    """Subtract a scaled pivot equation, keeping the row sparse."""
    rhs = _bounded(rhs - _bounded(factor * pivot_rhs))
    for j, v in line.items():
        value = _bounded(row.get(j, 0) - _bounded(factor * v))
        if value:
            row[j] = value
        else:
            row.pop(j, None)
    return rhs


def _feasible(rows, rhs):
    """Exact phase I simplex for Bx = b, x >= 0, including rank deficient B.

    Each row is basic + sum(row[j] * x[j]) = rhs. Start with one
    nonnegative artificial basic variable per good (negative variable ID).
    Minimize their sum, retiring each artificial variable when it leaves.
    Bland's index tie-break also covers degenerate zero-demand pivots.
    """
    basis = {g: -g for g in rows}
    for g in rows:
        if rhs[g] < 0:
            rhs[g] = -rhs[g]
            rows[g] = {j: -v for j, v in rows[g].items()}

    while True:
        residual = tuple(g for g, var in basis.items() if var < 0 and rhs[g])
        if not residual:
            result = dict.fromkeys(rows, Fraction(0))
            result.update((j, rhs[g]) for g, j in basis.items() if j > 0)
            return result, ()
        gains = Counter()
        for g, var in basis.items():
            if var < 0:
                for j, v in rows[g].items():
                    gains[j] = _bounded(gains[j] + v)
        enter = min((j for j, gain in gains.items() if gain > 0), default=None)
        if enter is None:
            return None, tuple(f"balance[{g}]" for g in residual)

        _, leave, pivot = min((_bounded(rhs[g] / row[enter]), basis[g], g)
                              for g, row in rows.items() if row.get(enter, 0) > 0)
        divisor = rows[pivot].pop(enter)
        if leave > 0:
            rows[pivot][leave] = Fraction(1)
        basis[pivot] = enter
        rhs[pivot] = _bounded(rhs[pivot] / divisor)
        line = rows[pivot] = {j: _bounded(v / divisor) for j, v in rows[pivot].items()}
        for g, row in rows.items():
            if enter not in row:
                continue
            factor = row.pop(enter)
            rhs[g] = _eliminate(row, rhs[g], factor, line, rhs[pivot])


def _residual(row, rhs, output):
    for j, value in row.items():
        rhs = _bounded(rhs - _bounded(value * output[j]))
    return rhs


def _signed_balance(rows, rhs):
    """Solve the original equations after phase I proves infeasibility."""
    matrix = [(row.copy(), rhs[g]) for g, row in rows.items()]
    pivots = []
    for j in rows:
        k = len(pivots)
        pivot = next((i for i in range(k, len(matrix)) if matrix[i][0].get(j)), None)
        if pivot is None:
            continue
        matrix[k], matrix[pivot] = matrix[pivot], matrix[k]
        line, b = matrix[k]
        pivots.append(j)
        for i in range(k + 1, len(matrix)):
            row, value = matrix[i]
            if row.get(j):
                factor = _bounded(row[j] / line[j])
                matrix[i] = row, _eliminate(row, value, factor, line, b)

    if any(b for _, b in matrix[len(pivots):]):
        return "inconsistent", {}

    # Free variables stay zero. Back-substitute only the pivot columns.
    output = dict.fromkeys(rows, Fraction(0))
    for k in reversed(range(len(pivots))):
        j = pivots[k]
        row, b = matrix[k]
        divisor = row.pop(j)
        output[j] = _bounded(_residual(row, b, output) / divisor)

    if any(_residual(row, rhs[g], output) for g, row in rows.items()):
        fail("INTERNAL", "带符号解未通过原方程核对", field_path="balance")
    if not any(x < 0 for x in output.values()):
        fail("INTERNAL", "带符号解与非负可行性判定矛盾", field_path="balance")
    return ("unique" if len(pivots) == len(rows) else "multiple"), output


def _schedule_conflicts(report, schedule, population, output, demand, multiples):
    conflicts = []
    starts = Counter()
    for event in schedule:
        if isinstance(event, Start):
            starts[event.recipe_id] += event.multiples
    for r in sorted(starts.keys() | multiples.keys()):
        if starts[r] != multiples.get(r, 0):
            conflicts.append(f"starts[{r}]")
    for flow in report.flows:
        g = flow.good_id
        if flow.produced != output[g] or flow.final_use != demand[g] or flow.balance_error:
            conflicts.append(f"balance[{g}]")
    for tick, g, qty in report.inventory:
        if qty is not None and qty < 0:
            conflicts.append(f"inventory[{tick},{g}]")
    for tick, peak, _ in report.labor:
        if population is not None and peak > population:
            conflicts.append(f"labor[{tick}]")
    if report.over_capacity:
        conflicts.extend(f"capacity[{r}]" for r, _ in report.over_capacity)
    return tuple(dict.fromkeys(conflicts))


def solve_industry(data: IndustryInputs, *, final_demand=None, per_capita=None,
                   paths=None, units="storage") -> IndustrySolution:
    """Solve one period at fixed input coefficients. No scheduling or world edits.

    Give every good an explicit demand (including zeros) and both inventory
    targets. Only a unique single-output recipe can be inferred. Capacity and
    schedule, if provided, are checked after finding a nonnegative solution.
    If none exists, signed_output is diagnostic only and cannot size firms.
    """
    # Resolve eligible firms through the same product and batch intersections
    # used at build time, without executing the schedule twice.
    _validate(data, fractional_stock=_quantity if data.schedule is None else None)
    sources = recipe_sources(data.recipes, data.suppliers, data.recipe_ranges)
    counts = {r: sum(map(len, spans)) for r, spans in (sources or {}).items()}
    if final_demand is not None and per_capita is not None:
        fail("SCHEMA", "最终需求和人均需求只能指定一种", field_path="final_demand")
    if paths is None:
        paths = {}
    raw, name = ((per_capita, "per_capita") if per_capita is not None
                 else (final_demand, "final_demand"))
    goods = set(data.goods)
    for key, values in (("paths", paths), (name, raw)):
        if values is None:
            continue
        if not isinstance(values, Mapping):
            fail("SCHEMA", "需要按商品 ID 指定映射", field_path=key)
        for g in values:
            if _uint(g, key) not in goods:
                fail("REFERENCE", "未登记的商品", field_path=key, actual=str(g))

    missing = set()
    if data.period is None:
        missing.add("period")
    if per_capita is not None and data.population is None:
        missing.add("population")
    for key, values in ((name, raw), ("opening", data.opening),
                        ("closing_on_hand", data.closing_on_hand)):
        if values is None:
            missing.add(key)
        else:
            missing.update(f"{key}[{g}]" for g in goods - values.keys())
    paths = _paths(data, paths, missing)
    if _actual(units):
        raw = _storage(raw, name, data.precision)
    demand = {g: _quantity(q, f"{name}[{g}]") for g, q in (raw or {}).items()}
    if missing:
        return IndustrySolution("missing", tuple(sorted(missing)), precision=data.precision)
    if per_capita is not None:
        demand = {g: _bounded(q * data.population) for g, q in demand.items()}

    output, conflicts = _feasible(*_balance(data, paths, demand))
    if output is None:
        # Phase I mutates its tableau. Rebuild only on the infeasible path.
        signed_status, signed_output = _signed_balance(*_balance(data, paths, demand))
        return IndustrySolution("infeasible", conflicts=conflicts, paths=_freeze(paths),
                                final_demand=_freeze(demand), signed_status=signed_status,
                                signed_output=_freeze(signed_output), precision=data.precision)

    consumption = dict.fromkeys(paths, Fraction(0))
    multiples, gaps = {}, {}
    for g, r in paths.items():
        recipe = data.recipes[r]
        n = multiples[r] = _bounded(output[g] / recipe.outputs[g])
        for i, qty in recipe.inputs.items():
            consumption[i] = _bounded(consumption[i] + _bounded(n * qty))
        if n and sources is not None and not counts[r]:
            gaps[g] = output[g]
        if data.capacity is not None and n:
            cap = data.capacity.get(r)
            if cap is None:
                missing.add(f"capacity[{r}]")
                continue
            firms = cap.firms
            if sources is not None:
                firms = min(firms, counts[r])
            gap = _bounded(output[g] - firms * cap.per_firm * recipe.outputs[g])
            if gap > 0:
                gaps[g] = gap
    report = None
    if data.schedule is not None:
        # An indivisible target cannot be silently rounded for the integer checker.
        targets = {g: int(q) for g, q in output.items() if q.denominator == 1}
        report = check_industry(replace(data, targets=targets))
        conflicts = _schedule_conflicts(report, data.schedule, data.population,
                                        output, demand, multiples)
        missing.update(report.missing)
    status = "missing" if missing else "resource_gap" if gaps or conflicts else "solved"
    # Only the fixed technology and the period balance carry over to a new
    # candidate. A subsequent change to the caller's dicts must not rebase it.
    recipes = {r: replace(recipe, inputs=_freeze(recipe.inputs), outputs=_freeze(recipe.outputs))
               for r, recipe in data.recipes.items() if r in multiples}
    model = IndustryInputs(tuple(data.goods), _freeze(recipes), period=data.period,
                           opening=_freeze(data.opening), closing_on_hand=_freeze(data.closing_on_hand),
                           population=data.population, precision=data.precision)
    return IndustrySolution(status, tuple(sorted(missing)), conflicts, _freeze(paths),
                            _freeze(demand), _freeze(output), _freeze(consumption),
                            _freeze(multiples), _freeze(gaps), report, model, precision=data.precision)
