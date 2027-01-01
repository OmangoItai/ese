"""Industry selection and checks operate on declarations and sparse ID intervals."""
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from fractions import Fraction

from ese_kernel import loader as _native

from ..readonly import readonly_attributes
from .errors import fail
from .industry_checks import IndustryInputs, Recipe, check_industry
from .plan import Batch, _text, _uint, literal
from .preview import _rounded, _spans, plan_sampler, preview
from .rules import Sample


def _exact(value):
    if type(value) is Fraction:
        result = value
    else:
        number = literal(value, "weights")
        result = Fraction(int(number.digits)) * Fraction(10) ** number.exponent
        if number.negative:
            result = -result
    if result < 0:
        fail("NUMERIC", "产业权重不能为负", field_path="weights")
    return _bounded(result)


def _bounded(value):
    if abs(value.numerator) >= 10**4096 or value.denominator >= 10**4096:
        fail("NUMERIC", "产业分配有理数超出 4096 位", field_path="weights")
    return value


def allocate_industries(*, counts=None, total=None, weights=None):
    """Return counts in declaration order. Ties use the first declared industry."""
    explicit = counts is not None
    if explicit and (weights is not None or total is not None):
        fail("SCHEMA", "数量与总数加权重不能混用", field_path="counts")
    values = counts if explicit else weights
    if not isinstance(values, Mapping) or not values:
        fail("SCHEMA", "需要按声明顺序提供产业映射", field_path="industries")
    for key in values:
        _text(key, "industry")
    if explicit:
        result = {key: _uint(n, "count") for key, n in counts.items()}
        _uint(sum(result.values()), "total")
        return result
    _uint(total, "total")
    weights = {key: _exact(w) for key, w in weights.items()}
    denominator = Fraction(0)
    for w in weights.values():
        denominator = _bounded(denominator + w)
    if not denominator:
        fail("NUMERIC", "权重之和必须为正", field_path="weights")
    quota = {k: _bounded(_bounded(total * w) / denominator) for k, w in weights.items()}
    result = {k: int(q) for k, q in quota.items()}
    order = sorted((k for k in quota if weights[k]), key=lambda k: result[k] - quota[k])
    for key in order[:total - sum(result.values())]:
        result[key] += 1
    return result


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Composition:
    key: str
    count: int
    share: Fraction | None
    target: int | None
    deviation: int | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class IndustryBatch(Batch):
    _view: bool = False

    def __getitem__(self, index):
        result = Batch.__getitem__(self, index)
        return replace(result, _view=True) if isinstance(index, slice) else result

    def replace_industry(self, key):
        if self._view:
            fail("SCHEMA", "不能在切片上替换产业", field_path="industry")
        self._world._replace_industry(self.declaration_ordinal, key)


def _suppliers(batches, baseline):
    result = defaultdict(list)
    if baseline is not None:
        for good, spans in baseline.suppliers.items():
            result[good].extend(range(a, b) for a, b in spans)
    for b in batches:
        if b.kind != "Enterprise":
            continue
        first = b.first_entity_id
        for n, products in _spans(b.count, b.fields.products):
            if not isinstance(products, tuple):
                if products.k and products.k != len(products.candidates):
                    return None  # A strict random subset has no confirmed supplier IDs yet.
                products = (c.good_id for c in products.candidates) if products.k else ()
            for good in products:
                result[good].append(range(first, first + n))
            first += n
    return {g: tuple(sorted(runs, key=lambda r: r.start)) for g, runs in result.items()}


def _recipe_ranges(plan, bindings):
    """Resolve stable keys against this revision's actual entity placements."""
    recipes = {r.key: r.recipe_id for r in plan.recipes}
    firms = {b.key: b for b in plan.batches if b.kind == "Enterprise"}
    result = {}
    for key, batch_key in bindings.items():
        if _text(key, "recipe_batches") not in recipes:
            fail("REFERENCE", "未登记的配方键", field_path="recipe_batches", actual=key)
        path = f"recipe_batches[{key}]"
        if _text(batch_key, path) not in firms:
            fail("REFERENCE", "未登记的企业批次", field_path=path,
                 batch_key=batch_key, actual=batch_key)
        batch = firms[batch_key]
        start = batch.first_entity_id
        result[recipes[key]] = range(start, start + batch.count)
    return result


def _placed_plan(plan, targets):
    """Offline expansions use patch-local IDs until merged into the loaded world."""
    return replace(plan, batches=tuple(replace(b, first_entity_id=first)
                                       for b, first in zip(plan.batches, targets)))


def _inputs(plan, policy, suppliers, population, opening):
    def basket(items):
        return {i.good_id: int(_rounded(i.qty, plan.precision) * 10 ** plan.precision)
                for i in items}

    recipes = {r.recipe_id: Recipe(basket(r.inputs), basket(r.outputs), r.workers, r.duration)
               for r in plan.recipes}
    if "recipe_batches" in policy:
        policy = policy.copy()
        policy["recipe_ranges"] = _recipe_ranges(plan, policy.pop("recipe_batches"))
    return IndustryInputs(tuple(g.good_id for g in plan.goods), recipes, suppliers,
                          population=population, opening=opening, precision=plan.precision, **policy)


class _IndustrySample(Sample):
    """Remember that this candidate list follows the batch's industry."""


class IndustryMixin:
    last_industry = None
    _checks = None

    def __init__(self, **settings):
        self._industries = {}
        self._sectors = {}
        super().__init__(**settings)

    def _touch(self):
        super()._touch()
        self.last_industry = None

    def industry(self, key, *, products):
        """Register explicit candidate goods, never inferred from a label."""
        key = _text(key, "industry")
        if key in self._industries:
            fail("SCHEMA", "重复产业键", field_path="industry", actual=key)
        outputs = {self._resolve(symbol, "outputs") for r in self._groups["Recipe"]
                   for symbol, _ in r.fields["outputs"]}
        ids = self._candidate_ids(products)
        if not ids <= outputs:
            fail("REFERENCE", "产业商品缺少产出配方", field_path="products", actual=str(sorted(ids - outputs)))
        self._industries[key] = tuple(self._groups["Good"][g - 2].key for g in sorted(ids))
        self._touch()

    def _candidate_ids(self, products):
        if isinstance(products, Sample):
            fail("SCHEMA", "产业候选商品须显式列出", field_path="products")
        return {self._resolve(s, "products") for s in self._values("products", products)}

    def _candidates(self, key, products=None):
        if _text(key, "industry") not in self._industries:
            fail("REFERENCE", "未登记产业", field_path="industry", actual=key)
        allowed = self._industries[key]
        if products is None:
            return allowed
        if isinstance(products, Sample):
            if products.candidates is None or isinstance(products, _IndustrySample):
                return _IndustrySample(products.k, allowed)
            self._candidates(key, products.candidates)
            return products
        if not self._candidate_ids(products) <= self._candidate_ids(allowed):
            fail("REFERENCE", "产品不在产业候选范围内", field_path="products", actual=key)
        return products

    def _enterprise(self, name, count, single, *, industry=None, **fields):
        if industry is not None:
            fields["products"] = self._candidates(industry, fields.get("products"))
        ref = super()._enterprise(name, count, single, **fields)
        if industry is not None:
            self._sectors[ref.key if not single else self._decls[ref.declaration_ordinal].key] = industry
        if single:
            return ref
        return IndustryBatch(self, ref.declaration_ordinal, ref.start, ref.stop)

    def _set(self, ordinal, start, stop, fields):
        d = self._decls[ordinal]
        if d.kind == "Enterprise" and d.key in self._sectors and "products" in fields:
            fields = dict(fields, products=self._candidates(self._sectors[d.key], fields["products"]))
        return super()._set(ordinal, start, stop, fields)

    def _replace_industry(self, ordinal, key):
        d = self._decls[ordinal]
        requested = d.fields["products"]
        products = self._candidates(key, requested if isinstance(requested, Sample) else None)
        overrides = [replace(change, value=self._candidates(key, change.value))
                     if change.field == "products" else change for change in d.overrides]
        fields = {**d.fields, "products": products}
        outputs = {self._resolve(s, "outputs") for r in self._groups["Recipe"]
                   for s, _ in r.fields["outputs"]}
        self._batch(replace(d, fields=fields, overrides=overrides), 0, outputs, {})
        d.fields = fields
        d.overrides = overrides
        self._sectors[d.key] = key
        self._touch()

    def industry_composition(self, *, targets=None):
        if targets is not None:
            targets = allocate_industries(counts=targets)
        actual = Counter()
        total = 0
        for d in self._groups["Enterprise"]:
            if d.key in self._sectors:
                actual[self._sectors[d.key]] += d.count
            total += d.count
        if self._loaded is not None:
            from . import _call
            total += _call(_native.statistics, self._loaded, list(self._updates), False).enterprises
        rows = []
        for k in dict.fromkeys((*self._industries, *(targets or {}))):
            n, target = actual[k], (targets or {}).get(k)
            rows.append(Composition(k, n, Fraction(n, total) if total else None,
                                    target, n - target if target is not None else None))
        return tuple(rows)

    def enable_industry_checks(self, *, period=None, schedule=None, capacity=None,
                               targets=None, closing_on_hand=None, recipe_batches=None):
        """Quantities are storage integers. Missing inputs stay unknown.

        recipe_batches optionally restricts a recipe key to one enterprise batch
        key. Unbound recipes retain all firms listing every required output.
        """
        policy = deepcopy(dict(period=period, schedule=schedule, capacity=capacity,
                               targets=targets, closing_on_hand=closing_on_hand))
        if recipe_batches is not None:
            if not isinstance(recipe_batches, Mapping):
                fail("SCHEMA", "需要配方键到企业批次键的映射", field_path="recipe_batches")
            policy["recipe_batches"] = dict(recipe_batches)
        plan = self._plan() if self._loaded is None else _placed_plan(*self._edit_plan())
        check_industry(_inputs(plan, policy, None, None, None))
        self._checks = policy
        self._touch()

    def _preview_data(self, sample_size, seed, *, analysis=False):
        from . import _call
        baseline = None
        if self._loaded is None:
            plan = self._plan()
            sampling = plan
        else:
            plan, targets = self._edit_plan()
            sampling = plan
            plan = _placed_plan(plan, targets)
            baseline = _call(_native.statistics, self._loaded, list(self._updates), True)
        report = preview(plan, sample_size=sample_size, seed=seed, estimate=self.estimate(),
                         baseline=baseline, sampler=plan_sampler(sampling, baseline))
        inputs = None
        if analysis or self._checks is not None:
            opening = {g: int(metric.value * 10 ** plan.precision)
                       for g, metric in report.stock.items() if metric.status == "exact"}
            pop = report.scale["population"]
            inputs = _inputs(plan, self._checks or {}, _suppliers(plan.batches, baseline),
                             int(pop.value) if pop.status == "exact" else None, opening)
        if self._checks is not None:
            report = replace(report, industry=check_industry(inputs))
        return plan, inputs, report

    def preview(self, *, sample_size=10_000, seed=0):
        return self._preview_data(sample_size, seed)[2]

    def analyze(self, *, sample_size=10_000, seed=0):
        """Analyze the current build, or use an isolated preview before building."""
        from .analysis import analyze
        return analyze(self, sample_size=sample_size, seed=seed)

    def build(self, *, confirm_large=False):
        from . import _call
        if self._checks is None or self._cache is not None:
            return super().build(confirm_large=confirm_large)
        plan = self._plan() if self._loaded is None else _placed_plan(*self._edit_plan())
        result = super().build(confirm_large=confirm_large)
        try:
            stats = _call(_native.statistics, result.world, [], False)
            inputs = _inputs(plan, self._checks, _suppliers((), stats), stats.population, stats.opening)
            self.last_industry = check_industry(inputs)
        except Exception:
            self._cache = None
            raise
        return result
