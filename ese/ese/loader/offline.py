"""Offline edits are sparse declarations over a frozen, kernel-validated baseline."""
from dataclasses import dataclass, replace
from types import MappingProxyType

from ese_kernel import loader as _native

from ..readonly import readonly_attributes
from .errors import Report, fail
from .plan import Draft, ObjectRef, _map_rules, _text, _uint
from .roster import Roster, SourceGuard, export_roster
from .rules import SamplePlan


class _BoundKey(str):
    """An explicit reference must not be re-resolved via a display name."""


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Entity:
    _world: Draft
    id: int
    kind: str

    def set(self, **fields):
        self._world._edit_entity(self.id, self.kind, fields)

    def rename(self, name):
        if name is None:
            self._world._entity_names.pop(self.id, None)
        else:
            self._world._entity_names[self.id] = _text(name, "name")
        self._world._touch()


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Label:
    _world: Draft
    kind: str
    id: int

    @property
    def name(self):
        return next((k for k, v in self._world._labels[self.kind].items() if v == self.id), None)

    def rename(self, name):
        labels = self._world._labels[self.kind]
        if name is not None and labels.get(_text(name, "name"), self.id) != self.id:
            fail("REFERENCE", "标签名称已使用", field_path="name", actual=name)
        labels.pop(self.name, None)
        if name is not None:
            labels[name] = self.id
        self._world._touch()


def _restore_ids(plan, goods, recipes):
    """Draft's dense local ordinals become the original (possibly sparse) file IDs."""
    def real(g):
        return goods[g - 2]

    def remap(rows):
        return tuple(replace(row, good_id=real(row.good_id)) for row in rows)

    def batch(b):
        if b.kind == "Household":
            return b
        f = b.fields
        def products_for_file(rule):
            if isinstance(rule, SamplePlan):
                return replace(rule, candidates=remap(rule.candidates))
            return tuple(map(real, rule))
        products = _map_rules(f.products, products_for_file)
        return replace(b, fields=replace(f, products=products, stock=remap(f.stock)))

    return replace(
        plan, seed=plan.seed if plan.seed is not None else 0,
        goods=remap(plan.goods), initial_mi=remap(plan.initial_mi),
        institutions=tuple(replace(i, stock=remap(i.stock)) for i in plan.institutions),
        recipes=tuple(replace(r, recipe_id=recipes[r.recipe_id], inputs=remap(r.inputs),
                              outputs=remap(r.outputs)) for r in plan.recipes),
        batches=tuple(map(batch, plan.batches)),
    )


class OfflineMixin:
    _source_guard = None

    @classmethod
    def load(cls, path, *, seed=None, batch_size=10_000, warning_bytes=1_000_000_000,
             confirm_large=False, roster=None):
        from . import _call
        draft = super().load(path, seed=seed, batch_size=batch_size,
                             warning_bytes=warning_bytes, confirm_large=confirm_large)
        draft._source_guard = SourceGuard(path)
        draft._edit = _call(_native.EditBase, draft._loaded)
        draft._restore(Roster.load(roster))
        return draft

    def _value(self, amount):
        return f"{amount}e-{self.precision}"

    def _basket(self, quantities):
        return {g: self._value(q) for g, q in quantities.items()}

    def _assets(self, number):
        holdings = dict(self._loaded.holdings(number))
        return dict(money=self._value(holdings.pop(0, 0)), stock=self._basket(holdings))

    def _restore(self, roster):
        cache = self._cache
        self._entity_names = {}
        self._updates = {}
        self._originals = {"good": {}, "recipe": {}, "entity": {}}
        self._label_ids = {"Entity": set(self._edit.entity_label_ids), "Good": set()}
        self._good_ids, self._recipe_ids = [], []
        self._settings["initial_mi"] = MappingProxyType(self._basket(self.initial_mi))
        for number, labels, delivery in self._edit.goods:
            ref = Draft.good(self, roster.name("good", number), delivery=delivery)
            self._originals["good"][number] = ref
            self._good_ids.append(number)
            self._label_ids["Good"].update(labels)
            self._decls[ref.declaration_ordinal].fields["labels"] = tuple(labels)
        for number, (inputs, outputs, workers, duration) in self._edit.recipes.items():
            ref = self.recipe(self._basket(inputs), self._basket(outputs), workers=workers,
                              duration=duration, name=roster.name("recipe", number))
            self._originals["recipe"][number] = ref
            self._recipe_ids.append(number)
        for method, number in zip((self.bank, self.government), self._edit.institutions):
            ref = method(roster.name("entity", number), **self._assets(number))
            self._originals["entity"][number] = ref
            self._decls[ref.declaration_ordinal].fields["labels"] = tuple(self._edit.labels_of(number))

        for kind, number, name in roster.rows():
            if kind == "entity" and number not in self._originals["entity"]:
                _uint(number, "entity", self._loaded.n_entities - 1, 1)
                self._entity_names[number] = name
            elif kind.endswith("_label"):
                group = "Good" if kind == "good_label" else "Entity"
                # A registered label can remain in the roster after its last
                # assignment was cleared. The binary only has assigned labels.
                self._label_ids[group].add(number)
                self._labels[group][name] = number
            elif number not in self._originals[kind]:
                fail("REFERENCE", "名册对象未登记", field_path=kind, actual=str(number))
        self._next_label = {k: max(ids, default=-1) + 1 for k, ids in self._label_ids.items()}
        self._revision, self._validated, self._cache = 0, None, cache

    def _symbol(self, value, path):
        if self._loaded is not None and type(value) is int:
            value = self.get_good(value)
        if isinstance(value, ObjectRef):
            return _BoundKey(super()._symbol(value, path))
        return super()._symbol(value, path)

    def _resolve(self, symbol, path):
        if isinstance(symbol, _BoundKey):
            return self._good_keys[symbol]
        return super()._resolve(symbol, path)

    def _register_labels(self, kind, fields):
        if not hasattr(self, "_next_label") or "labels" not in fields:
            return super()._register_labels(kind, fields)
        group = "Good" if kind == "Good" else "Entity"
        table = self._labels[group]
        new = dict.fromkeys(name for name in fields["labels"] if name not in table)
        start = self._next_label[group]
        if new:
            _uint(start + len(new) - 1, "labels")
            table.update({name: start + i for i, name in enumerate(new)})
            self._label_ids[group].update(range(start, start + len(new)))
            self._next_label[group] += len(new)
        fields["labels"] = tuple(sorted({table[name] for name in fields["labels"]}))

    def _object(self, kind, number):
        _uint(number, kind)
        if self._loaded is None or number not in self._originals[kind]:
            fail("REFERENCE", "未加载该对象", field_path=kind, actual=str(number))
        return self._originals[kind][number]

    def get_good(self, id):
        return self._object("good", id)

    def get_recipe(self, id):
        return self._object("recipe", id)

    def get_entity(self, id):
        _uint(id, "entity", low=1)
        if self._loaded is None or id >= self._loaded.n_entities:
            fail("REFERENCE", "未加载该主体", field_path="entity", entity_id=id)
        if id in self._originals["entity"]:
            return self._originals["entity"][id]
        return Entity(self, id, self._loaded.kind(id))

    def _label(self, kind, number):
        _uint(number, "label")
        if self._loaded is None or number not in self._label_ids[kind]:
            fail("REFERENCE", "未加载该标签", field_path=kind, actual=str(number))
        return Label(self, kind, number)

    def get_good_label(self, id):
        return self._label("Good", id)

    def get_entity_label(self, id):
        return self._label("Entity", id)

    def _edit_entity(self, number, kind, fields):
        if number in self._updates:
            self._updates[number].set(**fields)
            return
        # Materialize only this row, with a private stable key. A failed first set
        # must leave no declaration, changed revision, or invalidated build cache.
        state = self._revision, self._cache, self._validated
        key = f"loaded:{number}"
        while key in self._batch_keys:
            key += ":"
        if kind == "Household":
            people, money = self._loaded.household(number)
            ref = self.household(people_per_household=people, money=self._value(money), key=key)
        else:
            products, wage = self._loaded.enterprise(number)
            ref = self.enterprise(products=products, wage=self._value(wage),
                                  **self._assets(number), key=key)
        self._decls[ref.declaration_ordinal].fields["labels"] = tuple(self._edit.labels_of(number))
        self._revision = state[0]
        try:
            ref.set(**fields)
        except Exception:
            self._decls.pop()
            self._groups[kind].pop()
            self._batch_keys.remove(key)
            self._revision, self._cache, self._validated = state
            raise
        self._updates[number] = ref

    def good(self, name=None, *, delivery, labels=(), key=None, initial_price=None):
        if self._loaded is None:
            if initial_price is not None:
                fail("SCHEMA", "新建世界须通过 initial_mi 提供价格", field_path="initial_mi")
            return super().good(name, delivery=delivery, labels=labels, key=key)
        self._price_rule(initial_price)
        number = _uint((self._good_ids[-1] if self._good_ids else 1) + 1, "good")
        ref = super().good(name, delivery=delivery, labels=labels, key=key)
        self._good_ids.append(number)
        self._settings["initial_mi"] = MappingProxyType({**self.initial_mi, ref: initial_price})
        return ref

    def recipe(self, *args, **kwargs):
        if self._loaded is None or not hasattr(self, "_next_label"):
            return super().recipe(*args, **kwargs)
        number = _uint((self._recipe_ids[-1] if self._recipe_ids else -1) + 1, "recipe")
        ref = super().recipe(*args, **kwargs)
        self._recipe_ids.append(number)
        return ref

    def _placements(self):
        # The expander groups by kind. Number final rows in declaration order instead.
        ids = {ref.declaration_ordinal: n for n, ref in self._updates.items()}
        next_id = self._loaded.n_entities
        placement = {}
        for d in self._decls:
            if d.kind in ("Household", "Enterprise"):
                if d.ordinal in ids:
                    placement[d.key] = ids[d.ordinal]
                else:
                    placement[d.key] = next_id
                    next_id = _uint(next_id + d.count, "n_entities")
        return placement

    def _edit_plan(self):
        plan = _restore_ids(self._plan(), self._good_ids, self._recipe_ids)
        targets = self._placements()
        return plan, tuple(targets[b.key] for b in plan.batches)

    def estimate(self):
        from . import _call, _estimate
        if self._loaded is None or not self.revision:
            return super().estimate()
        return _estimate(_call(self._edit.estimate, *self._edit_plan()))

    def build(self, *, confirm_large=False):
        from . import BatchView, BuildResult, _call, _policy, _native_warnings
        if self._loaded is None or self._cache is not None:
            return super().build(confirm_large=confirm_large)
        estimate = self.estimate()
        policy, diagnostics = _policy("build", estimate, self.batch_size,
                                      self.warning_bytes, confirm_large)
        plan, targets = self._edit_plan()
        result = _call(self._edit.expand, plan, targets, policy)
        batches = tuple(BatchView(b.key, b.kind, b.first_entity_id, b.count)
                        for b in result.batches)
        self.last_report = Report(diagnostics + _native_warnings(result, plan))
        self._cache = BuildResult(result.world, batches, self.last_report,
                                  result.fingerprint, result.stats, estimate)
        return self._cache

    def export(self, path, *, overwrite=False, confirm_large=False):
        if self._source_guard is not None:
            self._source_guard.check(path)
        return super().export(path, overwrite=overwrite, confirm_large=confirm_large)

    def roster(self):
        if self._loaded is None:
            return Roster.from_draft(self)
        plan, targets = self._edit_plan()
        view = replace(plan, batches=tuple(replace(b, first_entity_id=id)
                                           for b, id in zip(plan.batches, targets)),
                       institutions=tuple(replace(i, entity_id=id) for i, id in
                                          zip(plan.institutions, self._edit.institutions)))
        return Roster((*Roster.from_draft(self, plan=view).rows(),
                       *(("entity", id, name) for id, name in self._entity_names.items())),
                      source=self._source_guard)

    def export_roster(self, path, *, overwrite=False):
        return export_roster(self, path, overwrite=overwrite, source=self._source_guard)
