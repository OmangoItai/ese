"""Check an explicit aggregate production schedule in resolved storage units.

The period is [start, stop). A schedule includes *all* starts and final uses,
ordered by declaration within a tick. Each output lot becomes available at its
declared arrival, once. Closing on-hand inventory excludes goods in transit.
Nothing here selects a recipe, runs the economy, or edits the supplied plan.
"""
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import reduce

from ..readonly import readonly_attributes
from .errors import fail
from .plan import I64, U64, _uint


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Recipe:
    inputs: Mapping[int, int]
    outputs: Mapping[int, int]
    workers: int
    duration: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Start:
    tick: int
    recipe_id: int
    multiples: int
    arrivals: Mapping[int, int] | None = None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class FinalUse:
    tick: int | None
    good_id: int
    qty: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Capacity:
    """Firms assigned to this path and feasible starts per firm for the period."""
    firms: int
    per_firm: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class IndustryInputs:
    goods: tuple[int, ...]
    recipes: Mapping[int, Recipe]
    suppliers: Mapping[int, tuple[range, ...]] | None = None
    period: tuple[int, int] | None = None
    schedule: tuple[Start | FinalUse, ...] | None = None
    opening: Mapping[int, int | Fraction] | None = None
    closing_on_hand: Mapping[int, int | Fraction] | None = None
    population: int | None = None
    capacity: Mapping[int, Capacity] | None = None
    targets: Mapping[int, int] | None = None
    recipe_ranges: Mapping[int, range] | None = None
    precision: int | None = None

    @property
    def actual(self):
        from ..units import Units
        return Units().industry(self)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Flow:
    good_id: int
    produced: int
    consumed: int
    final_use: int
    in_transit: int | None
    on_hand: int | None
    material_gap: int | None
    before_first_arrival_gap: int | None
    balance_error: int | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Output:
    good_id: int
    target: int
    available: int | None
    gap: int | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class IndustryReport:
    missing: tuple[str, ...]
    # Recipe ID and the candidate ranges common to ALL of its outputs.
    sources: tuple[tuple[int, tuple[range, ...]], ...] | None
    unserved_inputs: tuple[int, ...] | None
    flows: tuple[Flow, ...] | None = None
    outputs: tuple[Output, ...] | None = None
    # (recipe, starts above capacity), (schedule index, material-ready multiples)
    over_capacity: tuple[tuple[int, int], ...] | None = None
    startable: tuple[tuple[int, int | None], ...] | None = None
    # (tick, good, balance after event), (tick, peak workers, still occupied)
    inventory: tuple[tuple[int, int, int | None], ...] | None = None
    labor: tuple[tuple[int, int, int], ...] | None = None
    labor_gap: int | None = None
    precision: int | None = None

    @property
    def actual(self):
        from ..units import Units
        return Units().industry(self)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Scale:
    seed: int
    households: int
    enterprises: int


def meets_benchmark(report: IndustryReport, declared: Scale, actual: Scale) -> bool:
    """Check the schedule evidence at the declared scale, not a modified world."""
    for scale in (declared, actual):
        _uint(scale.seed, "seed", U64)
        _uint(scale.households, "households")
        _uint(scale.enterprises, "enterprises")
    return bool(
        declared == actual and not report.missing and report.outputs and report.startable
        and not report.unserved_inputs and not report.over_capacity and report.labor_gap == 0
        and all(o.gap == 0 for o in report.outputs)
        and all(f.balance_error == f.before_first_arrival_gap == 0 for f in report.flows)
        and all(qty is not None and qty >= 0 for _, _, qty in report.inventory)
    )


def _intersection(left, right):
    """Intersect sorted, disjoint ID intervals without allocating per firm."""
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        a, b = left[i], right[j]
        first, stop = max(a.start, b.start), min(a.stop, b.stop)
        if first < stop:
            result.append(range(first, stop))
        if a.stop <= b.stop:
            i += 1
        else:
            j += 1
    return tuple(result)


def _validate(data, *, fractional_stock=None):
    if data.precision is not None:
        _uint(data.precision, "precision", 38)
    if not isinstance(data.goods, (tuple, list)) or not isinstance(data.recipes, Mapping):
        fail("SCHEMA", "需要商品序列和配方映射", field_path="goods/recipes")
    for path in ("opening", "closing_on_hand", "targets", "suppliers", "capacity"):
        value = getattr(data, path)
        if value is not None and not isinstance(value, Mapping):
            fail("SCHEMA", "需要映射", field_path=path)
    if data.schedule is not None and not isinstance(data.schedule, (tuple, list)):
        fail("SCHEMA", "排程须是有序事件序列", field_path="schedule")
    for g in data.goods:
        _uint(g, "goods", low=2)
    goods = set(data.goods)
    if len(goods) != len(data.goods):
        fail("SCHEMA", "重复商品", field_path="goods")

    def reference(g, path):
        if _uint(g, path) not in goods:
            fail("REFERENCE", "未登记的商品", field_path=path, actual=str(g))

    def recipe_id(r):
        if _uint(r, "recipe_id") not in data.recipes:
            fail("REFERENCE", "未登记的配方", field_path="recipe_id", actual=str(r))

    def total(value, path):
        # Period totals over many holdings are not individual i64 ledger entries.
        if type(value) is not int or value < 0:
            fail("SCHEMA", "汇总量须为非负整数", field_path=path)

    for path in ("opening", "closing_on_hand", "targets"):
        for g, amount in (getattr(data, path) or {}).items():
            reference(g, path)
            # Only the period solver accepts rational stock. Event checks and
            # candidate configuration still require integral storage amounts.
            if fractional_stock and path != "targets" and isinstance(amount, Fraction):
                fractional_stock(amount, f"{path}[{g}]")
            else:
                total(amount, path)
    products = set()
    for r, recipe in data.recipes.items():
        _uint(r, "recipe_id")
        if not isinstance(recipe, Recipe) or not isinstance(recipe.inputs, Mapping) or not isinstance(recipe.outputs, Mapping):
            fail("SCHEMA", "配方投入产出须为映射", field_path=f"recipes[{r}]")
        if not recipe.outputs:
            fail("SCHEMA", "配方输出不能为空", field_path="outputs")
        for path in ("inputs", "outputs"):
            for g, qty in getattr(recipe, path).items():
                reference(g, path)
                _uint(qty, path, I64, 1)
        products.update(recipe.outputs)
        _uint(recipe.workers, "workers", I64)
        _uint(recipe.duration, "duration")

    def interval_end(ids, previous, path):
        if (not isinstance(ids, range) or ids.step != 1 or ids.start < previous
                or ids.stop < ids.start):
            fail("SCHEMA", "企业区间须升序且不重叠", field_path=path)
        return _uint(ids.stop, path)

    for g, intervals in (data.suppliers or {}).items():
        reference(g, "suppliers")
        if not isinstance(intervals, (tuple, list)):
            fail("SCHEMA", "企业区间须为有序序列", field_path="suppliers")
        if intervals and g not in products:
            fail("REFERENCE", "企业产品缺少产出配方", field_path="suppliers", actual=str(g))
        previous = 1
        for ids in intervals:
            previous = interval_end(ids, previous, "suppliers")
    if data.recipe_ranges is not None and not isinstance(data.recipe_ranges, Mapping):
        fail("SCHEMA", "需要配方到企业区间的映射", field_path="recipe_ranges")
    for r, ids in (data.recipe_ranges or {}).items():
        recipe_id(r)
        interval_end(ids, 1, "recipe_ranges")
    for r, cap in (data.capacity or {}).items():
        recipe_id(r)
        if not isinstance(cap, Capacity):
            fail("SCHEMA", "需要 Capacity", field_path=f"capacity[{r}]")
        _uint(cap.firms, "firms")
        _uint(cap.per_firm, "per_firm", U64)
    if data.population is not None:
        total(data.population, "population")
    if data.period is not None:
        if not isinstance(data.period, tuple) or len(data.period) != 2:
            fail("SCHEMA", "统计期须指定起点和终点", field_path="period")
        first, stop = data.period
        _uint(first, "period", U64)
        _uint(stop, "period", U64, first + 1)
    for event in data.schedule or ():
        if not isinstance(event, (FinalUse, Start)):
            fail("SCHEMA", "未知排程事件", field_path="schedule")
        if event.tick is not None or isinstance(event, Start):
            _uint(event.tick, "tick", U64)
            if data.period is not None and not first <= event.tick < stop:
                fail("SCHEMA", "事件超出统计期", field_path="tick", actual=str(event.tick))
        if isinstance(event, FinalUse):
            reference(event.good_id, "final_use")
            total(event.qty, "final_use")
        else:
            recipe_id(event.recipe_id)
            recipe = data.recipes[event.recipe_id]
            _uint(event.multiples, "multiples", U64, 1)
            finish = _uint(event.tick + recipe.duration, "finish", U64)
            if event.arrivals is not None and not isinstance(event.arrivals, Mapping):
                fail("SCHEMA", "到货时间须按商品登记", field_path="arrivals")
            for g, arrival in (event.arrivals or {}).items():
                reference(g, "arrivals")
                if g not in recipe.outputs:
                    fail("REFERENCE", "到货不属于本次产出", field_path="arrivals")
                _uint(arrival, "arrivals", U64, finish)


def _capacity(data, scheduled, completed, sources, missing):
    possible = Counter()
    unknown = set()
    excess = []
    for r, count in sorted(scheduled.items()):
        cap = (data.capacity or {}).get(r)
        if cap is None:
            missing.add(f"capacity[{r}]")
            unknown.update(data.recipes[r].outputs)
            continue
        firms = cap.firms
        if sources is not None:
            firms = min(firms, sum(map(len, sources[r])))
        limit = firms * cap.per_firm
        if count > limit:
            excess.append((r, count - limit))
        for g, qty in data.recipes[r].outputs.items():
            possible[g] += min(completed[r], limit) * qty
    outputs = []
    for g, target in sorted((data.targets or {}).items()):
        available = None if g in unknown else possible[g]
        gap = None if available is None else max(0, target - available)
        outputs.append(Output(g, target, available, gap))
    return (tuple(outputs) if data.targets is not None else None,
            tuple(excess) if data.capacity is not None and not unknown else None)


def recipe_sources(recipes, suppliers, recipe_ranges=None):
    """Intersect all output suppliers with any assigned production batch."""
    if suppliers is None:
        return None
    sources = {}
    for r, recipe in sorted(recipes.items()):
        spans = (tuple(i for i in suppliers.get(g, ()) if i) for g in sorted(recipe.outputs))
        candidates = reduce(_intersection, spans)
        if recipe_ranges is not None and r in recipe_ranges:
            candidates = _intersection(candidates, (recipe_ranges[r],))
        sources[r] = candidates
    return sources


def check_industry(data: IndustryInputs) -> IndustryReport:
    """Evaluate declared quantities, preserving deficits rather than rescheduling."""
    _validate(data)
    missing = {key for key in ("suppliers", "period", "schedule", "population",
                               "capacity", "targets") if getattr(data, key) is None}
    sources = recipe_sources(data.recipes, data.suppliers, data.recipe_ranges)
    source_rows = unserved = None
    if sources is not None:
        inputs, supported = set(), set()
        for r, recipe in data.recipes.items():
            inputs.update(recipe.inputs)
            if sources[r]:
                supported.update(recipe.outputs)
        source_rows = tuple(sources.items())
        unserved = tuple(sorted(inputs - supported))
    for path in ("opening", "closing_on_hand"):
        missing.update(f"{path}[{g}]" for g in data.goods if g not in (getattr(data, path) or {}))
    if data.period is None or data.schedule is None:
        return IndustryReport(tuple(sorted(missing)), source_rows, unserved, precision=data.precision)

    # Events are sparse, even when a production cycle takes billions of ticks.
    stop = data.period[1]
    actions, deliveries, immediate = defaultdict(list), defaultdict(list), defaultdict(list)
    releases, scheduled, completed = Counter(), Counter(), Counter()
    produced, consumed, used, transit = Counter(), Counter(), Counter(), Counter()
    untimed = set()
    for index, event in enumerate(data.schedule):
        if isinstance(event, FinalUse):
            used[event.good_id] += event.qty
            if event.tick is None:
                missing.add(f"schedule[{index}].tick")
                untimed.add(event.good_id)
            else:
                actions[event.tick].append((index, event))
            continue
        actions[event.tick].append((index, event))
        r, n = event.recipe_id, event.multiples
        recipe = data.recipes[r]
        scheduled[r] += n
        finish = event.tick + recipe.duration
        if finish >= stop:
            continue
        completed[r] += n
        if recipe.duration:
            releases[finish] += n * recipe.workers
        for g, unit in sorted(recipe.outputs.items()):
            qty = n * unit
            produced[g] += qty
            arrival = (event.arrivals or {}).get(g)
            if arrival is None:
                missing.add(f"schedule[{index}].arrivals[{g}]")
                # This good's availability becomes unknown from completion on.
                arrival, qty = finish, None
            if arrival >= stop:
                transit[g] += qty
            elif arrival == event.tick:
                immediate[index].append((g, qty))
            else:
                deliveries[arrival].append((g, qty))

    opening = data.opening or {}
    stock = {g: None if g in untimed else opening.get(g) for g in data.goods}
    initial_gap = {g: 0 if qty is not None else None for g, qty in stock.items()}
    arrived, unknown = set(), set()
    inventory, startable, labor = [], [], []

    def move(tick, g, delta):
        if delta is None:
            unknown.add(g)
            stock[g] = None
            if g not in arrived:
                initial_gap[g] = None
        elif stock[g] is not None:
            stock[g] += delta
            if delta > 0:
                arrived.add(g)
            elif g not in arrived:
                initial_gap[g] = max(initial_gap[g], -stock[g])
        inventory.append((tick, g, stock[g]))

    occupied = 0
    for tick in sorted(actions.keys() | deliveries.keys() | releases.keys()):
        occupied -= releases[tick]
        peak = occupied
        for g, qty in deliveries[tick]:
            move(tick, g, qty)
        for index, event in actions[tick]:
            if isinstance(event, FinalUse):
                move(tick, event.good_id, -event.qty)
                continue
            recipe = data.recipes[event.recipe_id]
            n = event.multiples
            workers = recipe.workers * n
            peak = max(peak, occupied + workers)
            if recipe.duration:
                occupied += workers
            ready = n
            for g, qty in sorted(recipe.inputs.items()):
                if stock[g] is None:
                    ready = None
                elif ready is not None:
                    ready = min(ready, max(0, stock[g]) // qty)
                consumed[g] += qty * n
                move(tick, g, -qty * n)
            startable.append((index, ready))
            for g, qty in immediate[index]:
                move(tick, g, qty)
        labor.append((tick, peak, occupied))

    flows = []
    for g in sorted(data.goods):
        closing = (data.closing_on_hand or {}).get(g)
        on_hand = balance = gap = None
        if g in opening and g not in unknown:
            # Period totals remain known even if the timing of final use does not.
            on_hand = opening[g] + produced[g] - transit[g] - used[g] - consumed[g]
            available = max(0, on_hand + consumed[g])
            gap = max(0, consumed[g] - available)
            if closing is not None:
                balance = on_hand - closing
        flows.append(Flow(g, produced[g], consumed[g], used[g],
                          None if g in unknown else transit[g], on_hand, gap,
                          initial_gap[g], balance))
    outputs, excess = _capacity(data, scheduled, completed, sources, missing)
    peak = max((p for _, p, _ in labor), default=0)
    gap = None if data.population is None else max(0, peak - data.population)
    return IndustryReport(tuple(sorted(missing)), source_rows, unserved, tuple(flows),
                          outputs, excess, tuple(startable), tuple(inventory), tuple(labor), gap,
                          precision=data.precision)
