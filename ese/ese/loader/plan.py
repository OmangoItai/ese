"""Declarations and immutable, per-revision input to the Rust expander."""
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from heapq import heappop, heappush
import sys
from types import MappingProxyType

from ..readonly import readonly_attributes, readonly_property
from .errors import Diagnostic, Report, SourceSpan, ValidationError, fail
from . import rules
from .rules import (Decimal, ZERO, I64, U32, U64, literal, _nonnegative, _text, _uint)


def _source():
    frame = sys._getframe(1)
    while frame.f_back is not None and frame.f_globals.get("__package__") == __package__:
        frame = frame.f_back
    return SourceSpan(frame.f_code.co_filename, frame.f_lineno, 0)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class StaticHolding:
    good_id: int
    qty: Decimal


@readonly_attributes
@dataclass(frozen=True, slots=True)
class InstitutionPlan:
    kind: str
    entity_id: int
    money: Decimal
    stock: tuple[StaticHolding, ...]
    label_ids: tuple[int, ...]
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class GoodPlan:
    key: str
    good_id: int
    delivery_duration: int
    label_ids: tuple[int, ...]
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class RecipePlan:
    key: str
    recipe_id: int
    inputs: tuple[StaticHolding, ...]
    outputs: tuple[StaticHolding, ...]
    workers: int
    duration: int
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class InitialPricePlan:
    good_id: int
    rule: rules.NumericRule
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class OverrideSegment:
    start: int
    stop: int
    rule: object
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class FieldPlan:
    base: object
    segments: tuple[OverrideSegment, ...]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class NumericFieldPlan(FieldPlan):
    bounds: rules.Bounds | None = None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class StockField:
    good_id: int
    good_key: str
    rule: NumericFieldPlan


@readonly_attributes
@dataclass(frozen=True, slots=True)
class HouseholdFields:
    people_per_household: NumericFieldPlan
    money: NumericFieldPlan
    labels: FieldPlan


@readonly_attributes
@dataclass(frozen=True, slots=True)
class EnterpriseFields:
    products: FieldPlan
    wage: NumericFieldPlan
    money: NumericFieldPlan
    stock: tuple[StockField, ...]
    stock_per_product: NumericFieldPlan | None
    industry: str | None
    labels: FieldPlan


@readonly_attributes
@dataclass(frozen=True, slots=True)
class BatchPlan:
    key: str
    kind: str
    count: int
    first_entity_id: int
    variables: tuple[rules.VariableDecl, ...]
    fields: HouseholdFields | EnterpriseFields
    source: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ExpansionPlan:
    format_version: int
    generator_version: int
    revision: int
    seed: int
    precision: int
    rate_precision: int
    pay_period: int
    tax_ratio: tuple[int, int]
    institutions: tuple[InstitutionPlan, InstitutionPlan]
    goods: tuple[GoodPlan, ...]
    recipes: tuple[RecipePlan, ...]
    batches: tuple[BatchPlan, ...]
    initial_mi: tuple[InitialPricePlan, ...]
    sources: tuple[SourceSpan, ...]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class OverrideDecl:
    sequence: int
    start: int
    stop: int
    field: str
    value: object
    source: SourceSpan


@dataclass(slots=True)
class _Decl:
    ordinal: int
    kind: str
    key: str
    name: str | None
    count: int
    source: SourceSpan
    fields: dict
    overrides: list[OverrideDecl] = field(default_factory=list)
    variables: tuple[rules.VariableDecl, ...] = ()
    bounds: dict[str, rules.Bounds] = field(default_factory=dict)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ObjectRef:
    _world: "Draft" = field(repr=False)
    kind: str
    declaration_ordinal: int
    index: int = 0

    @property
    def world_uid(self):
        return id(self._world)

    def set(self, **fields):
        self._world._set(self.declaration_ordinal, self.index, self.index + 1, fields)

    def rename(self, name):
        self._world._rename(self.declaration_ordinal, self.index, name)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Batch:
    _world: "Draft" = field(repr=False)
    declaration_ordinal: int
    start: int
    stop: int

    @property
    def key(self):
        return self._world._decls[self.declaration_ordinal].key

    def __len__(self):
        return self.stop - self.start

    def __getitem__(self, index):
        if isinstance(index, slice):
            first, last, step = index.indices(len(self))
            if step != 1:
                fail("SCHEMA", "只支持连续区间切片", field_path="slice")
            return replace(self, start=self.start + first, stop=self.start + max(first, last))
        if type(index) is not int or not -len(self) <= index < len(self):
            raise IndexError(index)
        kind = self._world._decls[self.declaration_ordinal].kind
        return ObjectRef(self._world, kind, self.declaration_ordinal, self.start + index % len(self))

    def set(self, **fields):
        self._world._set(self.declaration_ordinal, self.start, self.stop, fields)


def _segments(changes, sources):
    """Resolve last-write-wins by sweeping override endpoints, never entity IDs."""
    ordered = sorted(changes, key=lambda change: change.start)
    edges = sorted({i for c in ordered for i in (c.start, c.stop)})
    active = []
    result = []
    cursor = 0
    for start, stop in zip(edges, edges[1:]):
        while cursor < len(ordered) and ordered[cursor].start == start:
            change = ordered[cursor]
            heappush(active, (-change.sequence, change))
            cursor += 1
        while active and active[0][1].stop <= start:
            heappop(active)
        if active:
            chosen = active[0][1]
            source = sources.setdefault(chosen.source, len(sources))
            if (result and result[-1].stop == start and result[-1].source == source
                    and result[-1].rule == chosen.value):
                result[-1] = replace(result[-1], stop=stop)
            else:
                result.append(OverrideSegment(start, stop, chosen.value, source))
    return tuple(result)


_MUTABLE = {
    "Bank": {"money", "stock", "labels"},
    "Government": {"money", "stock", "labels"},
    "Good": {"labels"},
    "Recipe": set(),
    "Household": {"people_per_household", "money", "labels"},
    "Enterprise": {"money", "products", "wage", "stock", "stock_per_product", "labels"},
}
_BATCH = ("Household", "Enterprise")
_INSTITUTIONS = ("Bank", "Government")


def _setting(name):
    return property(lambda self: self._settings[name])


def _collect(errors, check, *args):
    """Keep checking independent declarations. Callers discard partial results."""
    try:
        return check(*args)
    except ValidationError as exc:
        errors.extend(exc.report.errors)
        return None


class Draft:
    """Keep declarations separate from ID assignments and published results."""

    seed = _setting("seed")
    precision = _setting("precision")
    rate_precision = _setting("rate_precision")
    pay_period = _setting("pay_period")
    tax_ratio = _setting("tax_ratio")
    batch_size = _setting("batch_size")
    warning_bytes = _setting("warning_bytes")
    initial_mi = _setting("initial_mi")

    def __init__(self, *, seed, precision, rate_precision, pay_period, tax_ratio,
                 initial_mi, batch_size=10_000, warning_bytes=1_000_000_000):
        if not isinstance(tax_ratio, (tuple, list)) or len(tax_ratio) != 2:
            fail("SCHEMA", "初始税率须为一对整数", field_path="tax_ratio")
        den = _uint(tax_ratio[1], "tax_ratio.denominator", I64, 1)
        num = _uint(tax_ratio[0], "tax_ratio.numerator", den)
        if not isinstance(initial_mi, Mapping):
            fail("SCHEMA", "初始单价须为映射", field_path="initial_mi")
        self._settings = dict(
            seed=_uint(seed, "seed", U64),
            precision=_uint(precision, "precision", 38),
            rate_precision=_uint(rate_precision, "rate_precision", 38),
            pay_period=_uint(pay_period, "pay_period", low=1),
            tax_ratio=(num, den),
            initial_mi=MappingProxyType(dict(initial_mi)),
            batch_size=_uint(batch_size, "batch_size", low=1),
            warning_bytes=_uint(warning_bytes, "warning_bytes", U64),
        )
        self._source = _source()
        self._revision = 0
        self._sequence = 0
        self._decls = []
        self._groups = {kind: [] for kind in _MUTABLE}
        self._batch_keys = set()
        self._good_keys = {}
        self._good_names = {}
        self._labels = {"Good": {}, "Entity": {}}
        self._names = {}
        self._cache = self._validated = None

    @readonly_property
    def revision(self):
        return self._revision

    def _touch(self):
        self._revision += 1
        self._cache = self._validated = None

    def _rename(self, ordinal, index, name):
        d = self._decls[ordinal]
        if name is not None:
            _text(name, "name")
        if d.kind == "Good":
            # Existing symbolic references stay bound across a rename.
            old = d.name
            if old is not None and self._good_names.get(old) == d.key:
                self._bind_name(old, d.key)
                del self._good_names[old]
            if name is not None:
                self._register_name(name, d.key)
        if d.count == 1:
            d.name = name
        else:
            self._names[ordinal, index] = name
        self._touch()

    def _bind_name(self, old, key):
        def bound(value):
            return key if value == old else value

        def update(path, value):
            if path in ("inputs", "outputs", "stock"):
                return tuple((bound(symbol), qty) for symbol, qty in value)
            if path == "products":
                if isinstance(value, rules.Sample):
                    if value.candidates is None:
                        return value
                    return replace(value, candidates=tuple(map(bound, value.candidates)))
                return tuple(map(bound, value))
            return value

        if old in self.initial_mi:
            if key in self.initial_mi and old != key:
                fail("REFERENCE", "同一商品重复定价", field_path="initial_mi")
            self._settings["initial_mi"] = MappingProxyType(
                {bound(k): v for k, v in self.initial_mi.items()})
        for d in self._decls:
            d.fields = {p: update(p, v) for p, v in d.fields.items()}
            d.overrides = [replace(o, value=update(o.field, o.value)) for o in d.overrides]

    def _register_name(self, name, key):
        prior = self._good_names.get(name, key)
        self._good_names[name] = key if prior == key else None

    def _symbol(self, value, path):
        if isinstance(value, ObjectRef):
            if (value._world is not self or value.kind != "Good"
                    or not 0 <= value.declaration_ordinal < len(self._decls)
                    or self._decls[value.declaration_ordinal].kind != "Good"):
                fail("REFERENCE", "须引用本世界商品", field_path=path)
            return self._decls[value.declaration_ordinal].key
        if not isinstance(value, str):
            fail("REFERENCE", "新建世界不能用数字 ID 引用商品", field_path=path)
        return _text(value, path)

    def _resolve(self, symbol, path):
        key = self._good_names.get(symbol, symbol)
        if key not in self._good_keys or (symbol in self._good_keys and symbol != key):
            fail("REFERENCE", "未登记或不唯一的商品", actual=symbol,
                 expected="商品键或唯一商品名", field_path=path)
        return self._good_keys[key]

    def _price_rule(self, value):
        rule = rules.numeric(value, "initial_mi", self.precision, self.seed)
        rules.check_field(rule, "initial_mi", set())
        return rule

    def _values(self, path, value, *, batch=False):
        if path in ("people_per_household", "money", "wage", "stock_per_product"):
            if batch:
                return rules.numeric(value, path, self.precision, self.seed)
            return _nonnegative(value, path, self.precision)
        if path in ("stock", "inputs", "outputs"):
            if not isinstance(value, Mapping) or (path == "outputs" and not value):
                fail("SCHEMA", "需要商品到数量的映射，配方输出不能为空", field_path=path)
            entries = []
            for symbol, qty in value.items():
                rule = (rules.numeric(qty, path, self.precision, self.seed) if batch
                        else _nonnegative(qty, path, self.precision, positive=path != "stock"))
                entries.append((self._symbol(symbol, path), rule))
            return tuple(sorted(entries, key=lambda item: item[0]))
        if path in ("products", "labels"):
            if path == "products" and isinstance(value, rules.Sample):
                rules.require_seed(self.seed)
                if value.candidates is None:
                    return value
                symbols = tuple(sorted(self._symbol(v, path) for v in value.candidates))
                return replace(value, candidates=symbols)
            if not isinstance(value, (list, tuple, set, frozenset)):
                fail("SCHEMA", "需要商品或标签序列", field_path=path)
            if path == "products":
                return tuple(sorted(self._symbol(v, path) for v in value))
            labels = tuple(_text(v, path) for v in value)
            return tuple(sorted(labels)) if isinstance(value, (set, frozenset)) else labels
        if path == "workers":
            return _uint(value, path, I64)
        return _uint(value, path)

    def _normalize(self, fields, source, key=None, index=None, *, variables=(), bounds=None):
        result, errors = {}, []
        known = {v.key for v in variables}
        continuous = set()
        if "people_per_household" in fields:
            for v in variables:
                if isinstance(v.rule, rules.Normal) or not continuous.isdisjoint(rules.references(v.rule)):
                    continuous.add(v.key)
        for path in sorted(fields):
            try:
                value = self._values(path, fields[path], batch=key is not None)
                if key is not None and path == "stock":
                    for symbol, rule in value:
                        rules.check_field(rule, f"stock:{symbol}", known)
                elif key is not None and path not in ("products", "labels"):
                    rules.check_field(value, path, known, bounds.get(path) if bounds else None,
                                      continuous)
                result[path] = value
            except ValidationError as exc:
                errors.extend(replace(d, source=source, batch_key=key, batch_index=index)
                              for d in exc.report.errors)
        if errors:
            raise ValidationError(Report(tuple(errors)))
        return result

    def _register_labels(self, kind, fields):
        if "labels" not in fields:
            return
        registry = self._labels["Good" if kind == "Good" else "Entity"]
        names = tuple(dict.fromkeys(fields["labels"]))
        _uint(len(registry) + sum(name not in registry for name in names), "labels")
        fields["labels"] = tuple(sorted(registry.setdefault(name, len(registry))
                                        for name in names))

    def _append(self, kind, name, fields, *, key=None, count=1, single=True,
                variables=None, bounds=None):
        source = _source()
        if name is not None:
            _text(name, "name")
        group = self._groups[kind]
        if kind in _INSTITUTIONS and group:
            fail("SCHEMA", "机构只能登记一次", field_path=kind, source=source)
        if kind in _BATCH:
            _uint(count, "count")
            if key is None:
                key = f"auto:{len(self._batch_keys)}"
            if _text(key, "key") in self._batch_keys:
                fail("SCHEMA", "批次键重复", field_path="key", actual=key, source=source)
        else:
            key = key if key is not None else f"{kind.lower()}:{len(group)}"
            _text(key, "key")
            if kind == "Good" and key in self._good_keys:
                fail("SCHEMA", "商品键重复", field_path="key", actual=key, source=source)
        _uint(len(self._decls), "declaration_ordinal")
        _uint(len(group) + (2 if kind == "Good" else 0), "id")
        values, limits = (), {}
        if kind in _BATCH:
            try:
                values, limits = rules.batch_rules(kind, variables, bounds, self.precision, self.seed)
            except ValidationError as exc:
                diagnostics = tuple(replace(error, source=source, batch_key=key)
                                    for error in exc.report.errors)
                raise ValidationError(Report(diagnostics)) from exc
        prepared = self._normalize(fields, source, key if kind in _BATCH else None,
                                   variables=values, bounds=limits)
        self._register_labels(kind, prepared)
        d = _Decl(len(self._decls), kind, key, name, count, source, prepared,
                  variables=values, bounds=limits)
        if kind == "Good":
            self._good_keys[key] = 2 + len(group)
            if name is not None:
                self._register_name(name, key)
        elif kind in _BATCH:
            self._batch_keys.add(key)
        self._decls.append(d)
        group.append(d)
        self._touch()
        if single:
            return ObjectRef(self, kind, d.ordinal)
        return Batch(self, d.ordinal, 0, count)

    def bank(self, name=None, *, money, stock, labels=()):
        return self._append("Bank", name, dict(money=money, stock=stock, labels=labels))

    def government(self, name=None, *, money, stock, labels=()):
        return self._append("Government", name, dict(money=money, stock=stock, labels=labels))

    def good(self, name=None, *, delivery, labels=(), key=None):
        return self._append("Good", name, dict(delivery=delivery, labels=labels), key=key)

    def recipe(self, inputs, outputs, *, workers, duration, name=None):
        return self._append("Recipe", name, dict(
            inputs=inputs, outputs=outputs, workers=workers, duration=duration))

    def household(self, name=None, *, people_per_household, money, labels=(), key=None,
                  variables=None, bounds=None):
        return self._append("Household", name, dict(
            people_per_household=people_per_household, money=money, labels=labels),
            key=key, variables=variables, bounds=bounds)

    def households(self, count, *, people_per_household, money, labels=(), key=None,
                   variables=None, bounds=None):
        return self._append("Household", None, dict(
            people_per_household=people_per_household, money=money, labels=labels),
            key=key, count=count, single=False, variables=variables, bounds=bounds)

    def enterprise(self, name=None, **fields):
        return self._enterprise(name, 1, True, **fields)

    def enterprises(self, count, **fields):
        return self._enterprise(None, count, False, **fields)

    def _enterprise(self, name, count, single, *, products, wage, money, stock=None,
                    stock_per_product=None, labels=(), key=None, variables=None, bounds=None):
        fields = dict(products=products, wage=wage, money=money, labels=labels,
                      stock={} if stock is None else stock)
        if stock_per_product is not None:
            fields["stock_per_product"] = stock_per_product
        return self._append("Enterprise", name, fields, key=key, count=count, single=single,
                            variables=variables, bounds=bounds)

    def _set(self, ordinal, start, stop, fields):
        d = self._decls[ordinal]
        source = _source()
        unknown = set(fields) - _MUTABLE[d.kind]
        if not fields or unknown:
            fail("SCHEMA", "没有指定可修改字段或包含非法字段", source=source,
                 field_path=",".join(sorted(unknown)), expected=str(sorted(_MUTABLE[d.kind])))
        clean = self._normalize(fields, source, d.key if d.kind in _BATCH else None, start,
                                variables=d.variables, bounds=d.bounds)
        if start == stop:
            return
        # Resolve the whole proposed change before committing any part, including
        # the label registry and the revision counter.
        if d.kind == "Enterprise" and {"products", "stock", "stock_per_product"} & fields.keys():
            candidate = [OverrideDecl(self._sequence + i, start, stop, k, v, source)
                         for i, (k, v) in enumerate(clean.items())]
            outputs = {self._resolve(sym, "outputs") for r in self._groups["Recipe"]
                       for sym, _ in r.fields["outputs"]}
            self._batch(replace(d, overrides=d.overrides + candidate), 0, outputs, {})
        elif "stock" in clean:
            self._holdings(clean["stock"], "stock")
        self._register_labels(d.kind, clean)
        if d.kind in _BATCH:
            for name, value in clean.items():
                d.overrides.append(OverrideDecl(self._sequence, start, stop, name, value, source))
                self._sequence += 1
        else:
            d.fields.update(clean)
        self._touch()

    def _holdings(self, items, path, errors=None):
        # A valid recipe output remains a known source even when a sibling
        # symbol is invalid. Do not manufacture downstream "missing" errors.
        issues = [] if errors is None else errors
        result = {}
        for symbol, qty in items:
            good_id = _collect(issues, self._resolve, symbol, path)
            if good_id is None:
                continue
            if good_id in result:
                issues.append(Diagnostic("Error", "REFERENCE", "重复商品引用", field_path=path,
                                         actual=symbol, expected="每个商品只引用一次"))
                continue
            result[good_id] = qty
        if errors is None and issues:
            raise ValidationError(Report(tuple(issues)))
        return tuple(StaticHolding(g, result[g]) for g in sorted(result))

    def _batch(self, d, first_id, outputs, sources):
        source = sources.setdefault(d.source, len(sources))
        changes = {}
        for change in d.overrides:
            changes.setdefault(change.field, []).append(change)

        def plan(path, default=ZERO, cls=NumericFieldPlan):
            result = cls(d.fields.get(path, default), _segments(changes.get(path, ()), sources))
            return replace(result, bounds=d.bounds[path]) if path in d.bounds else result

        money = plan("money")
        labels = plan("labels", cls=FieldPlan)
        if d.kind == "Household":
            fields = HouseholdFields(plan("people_per_household"), money, labels)
        else:
            errors = []

            def products(symbols):
                sampling = isinstance(symbols, rules.Sample)
                requested = symbols.candidates if sampling else symbols
                ids = outputs if requested is None else {
                    _collect(errors, self._resolve, s, "products") for s in requested}
                if None in ids:
                    return None  # The candidate count is unknown.
                missing = ids - outputs
                if missing:
                    fail("REFERENCE", "企业产品缺少产出配方", batch_key=d.key,
                         field_path="products", actual=str(sorted(missing)))
                if not sampling:
                    return tuple(sorted(ids))
                if symbols.k > len(ids):
                    fail("CAPACITY", "无放回抽样数量超过候选范围", batch_key=d.key,
                         field_path="products", actual=str(symbols.k), expected=f"0..{len(ids)}")
                return rules.SamplePlan(symbols.k, tuple(
                    rules.CandidateGood(g, self._groups["Good"][g - 2].key) for g in sorted(ids)))

            def stock(entries):
                return {x.good_id: x.qty for x in self._holdings(entries, "stock")}

            selected = _map_rules(plan("products", cls=FieldPlan),
                                  lambda rule: _collect(errors, products, rule))
            explicit = _map_rules(plan("stock", cls=FieldPlan),
                                  lambda rule: _collect(errors, stock, rule))
            if errors:
                raise ValidationError(Report(tuple(errors)))
            per_product = plan("stock_per_product", None)
            if per_product.base is not None or per_product.segments:
                _check_stock(d, explicit, selected, per_product)
                if per_product.base is None:
                    per_product = replace(per_product, base=ZERO)
            else:
                per_product = None
            # Transpose the sparse interval maps. An omitted base holding is
            # explicitly reset on an override, other absent goods need no row.
            rows = {good: [] for good in explicit.base}
            for segment in explicit.segments:
                for good in segment.rule.keys() | explicit.base.keys():
                    qty = segment.rule.get(good, ZERO)
                    if qty != explicit.base.get(good, ZERO):
                        rows.setdefault(good, []).append(replace(segment, rule=qty))
            stocks = []
            stock_bounds = {key for key in d.bounds if key.startswith("stock:")}
            known = {v.key for v in d.variables}
            for good in sorted(rows):
                key = self._groups["Good"][good - 2].key
                path = f"stock:{key}"
                stock_bounds.discard(path)
                amounts = NumericFieldPlan(explicit.base.get(good, ZERO), tuple(rows[good]),
                                           d.bounds.get(path))
                if amounts.bounds is not None:
                    for rule in (amounts.base, *(s.rule for s in amounts.segments)):
                        rules.check_field(rule, path, known, amounts.bounds)
                stocks.append(StockField(good, key, amounts))
            if stock_bounds or (per_product is None and "stock_per_product" in d.bounds):
                fail("REFERENCE", "边界未指定有效库存字段", batch_key=d.key,
                     field_path=min(stock_bounds) if stock_bounds else "stock_per_product")
            fields = EnterpriseFields(selected, plan("wage"), money, tuple(stocks),
                                      per_product, None, labels)
        return BatchPlan(d.key, d.kind, d.count, first_id, d.variables, fields, source)

    def _plan(self):
        if self._validated is not None:
            return self._validated
        issues = []
        sources = {self._source: 0}

        def record(d, error):
            issues.append((d.ordinal if d else -1, replace(
                error, source=error.source or (d.source if d else self._source),
                batch_key=error.batch_key or (d.key if d and d.kind in _BATCH else None))))

        def resolve(d, fn, *args):
            try:
                return fn(*args)
            except ValidationError as exc:
                for error in exc.report.errors:
                    record(d, error)
                return None

        institutions = []
        for i, kind in enumerate(_INSTITUTIONS, 1):
            if not self._groups[kind]:
                record(None, Diagnostic("Error", "SCHEMA", "缺少机构", field_path=kind,
                                        actual="0", expected="1"))
                continue
            d = self._groups[kind][0]
            holdings = resolve(d, self._holdings, d.fields["stock"], "stock")
            institutions.append(InstitutionPlan(
                kind, i, d.fields["money"], holdings, d.fields["labels"],
                sources.setdefault(d.source, len(sources))))

        prices = {}
        for raw, value in self.initial_mi.items():
            symbol = resolve(None, self._symbol, raw, "initial_mi")
            price = resolve(None, self._price_rule, value)
            if symbol is None:
                continue
            good = resolve(None, self._resolve, symbol, "initial_mi")
            if good is None:
                continue
            if good in prices:
                record(None, Diagnostic("Error", "REFERENCE", "同一商品重复定价",
                                        field_path="initial_mi", actual=symbol))
            prices[good] = InitialPricePlan(good, price, 0)
        goods = []
        for i, d in enumerate(self._groups["Good"], 2):
            if i not in prices:
                record(d, Diagnostic("Error", "REFERENCE", "商品缺少初始单价",
                                     field_path="initial_mi", expected=d.key))
            goods.append(GoodPlan(d.key, i, d.fields["delivery"], d.fields["labels"],
                                  sources.setdefault(d.source, len(sources))))

        recipes = []
        outputs = set()
        for i, d in enumerate(self._groups["Recipe"]):
            inputs = resolve(d, self._holdings, d.fields["inputs"], "inputs")
            output_errors = []
            produced = self._holdings(d.fields["outputs"], "outputs", output_errors)
            for error in output_errors:
                record(d, error)
            outputs.update(o.good_id for o in produced)
            recipes.append(RecipePlan(d.key, i, inputs, produced, d.fields["workers"],
                                      d.fields["duration"], sources.setdefault(d.source, len(sources))))

        batches = []
        first_id = 3
        for kind in _BATCH:
            for d in self._groups[kind]:
                batches.append(resolve(d, self._batch, d, first_id, outputs, sources))
                first_id += d.count
                resolve(d, _uint, first_id, "n_entities")
        if issues:
            issues.sort(key=lambda item: (item[0], item[1].batch_index or 0, item[1].field_path or ""))
            raise ValidationError(Report(tuple(error for _, error in issues)))

        self._validated = ExpansionPlan(
            1, 1, self.revision, self.seed, self.precision, self.rate_precision,
            self.pay_period, self.tax_ratio, tuple(institutions), tuple(goods),
            tuple(recipes), tuple(batches), tuple(prices[i] for i in sorted(prices)), tuple(sources))
        return self._validated


def _map_rules(field, transform):
    return replace(field, base=transform(field.base), segments=tuple(
        replace(s, rule=transform(s.rule)) for s in field.segments))


def _check_stock(d, *fields):
    """Compare only intervals on which all three fields are constant."""
    endpoints = {0}
    for plan in fields:
        for s in plan.segments:
            endpoints.update((s.start, s.stop))
    cursors = [0] * len(fields)
    for i in sorted(endpoints):
        if i >= d.count:
            break
        active = []
        for n, plan in enumerate(fields):
            runs = plan.segments
            while cursors[n] < len(runs) and runs[cursors[n]].stop <= i:
                cursors[n] += 1
            j = cursors[n]
            active.append(runs[j].rule if j < len(runs) and runs[j].start <= i else plan.base)
        inventory, products, amount = active
        if isinstance(products, rules.SamplePlan):
            products = (g.good_id for g in products.candidates) if products.k else ()
        if amount is not None and not inventory.keys().isdisjoint(products):
            fail("SCHEMA", "同一商品不能同时使用 stock 和 stock_per_product",
                 batch_key=d.key, batch_index=i, field_path="stock")


