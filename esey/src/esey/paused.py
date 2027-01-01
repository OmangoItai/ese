"""停稳期间的 v9 工作状态视图。两端写入都经过 runner.state。"""

from bisect import bisect_left
from collections.abc import MutableMapping, MutableSequence
from fractions import Fraction
from weakref import ref

from ese.readonly import readonly_property
from ese_kernel import kernel

from .policies import external_only


class _Node:
    """只记访问路径，避免切换模式后继续写旧的工作副本。"""

    __slots__ = "_world", "_path"

    def __init__(self, world, path):
        self._world = world
        self._path = path

    def _data(self):
        node = self._world._state()
        for key in self._path:
            node = node[key]
        return node

    def __len__(self):
        return len(self._data())

    def __getitem__(self, key):
        node = self._data()
        if isinstance(key, slice) and isinstance(node, MutableSequence):
            return [self[i] for i in range(*key.indices(len(node)))]
        value = node[key]
        if isinstance(value, MutableMapping):
            return _Map(self._world, self._path + (key,))
        if isinstance(value, MutableSequence):
            return _List(self._world, self._path + (key,))
        return value

    def __setitem__(self, key, value):
        self._data()[key] = _materialize(value)
        self._world._mark(self._path + (key,))

    def __delitem__(self, key):
        del self._data()[key]
        self._world._mark(self._path + (key,))


def _materialize(value):
    """显式替换一段状态时，只取本次赋值涉及的值，不把编辑句柄写入存档。"""
    if isinstance(value, MutableMapping):
        return {k: _materialize(v) for k, v in value.items()}
    if isinstance(value, MutableSequence):
        return [_materialize(v) for v in value]
    return value


class _Map(_Node, MutableMapping):
    __slots__ = ()

    def __iter__(self):
        for key in self._data():
            self._world._check()
            yield key


class _List(_Node, MutableSequence):
    __slots__ = ()

    def insert(self, index, value):
        self._data().insert(index, _materialize(value))
        self._world._mark(self._path)


class _Stock:
    __slots__ = "_entity",

    def __init__(self, entity):
        self._entity = entity

    def _key(self, good):
        self._entity._world._check()
        number = self._entity._world._names("good", good)
        if number < 2:
            raise ValueError("库存只接受一般商品，现金请用 money")
        return number

    def __getitem__(self, good):
        return self._entity._hold(self._key(good))

    def __setitem__(self, good, value):
        self._entity._set_hold(self._key(good), value)


class _BusinessRow:
    __slots__ = "_row", "_aliases"

    def __init__(self, row, aliases):
        object.__setattr__(self, "_row", row)
        object.__setattr__(self, "_aliases", aliases)

    def __getattr__(self, field):
        try:
            return self._row[self._aliases.get(field, field)]
        except KeyError:
            raise AttributeError(field) from None

    def __setattr__(self, field, value):
        if isinstance(getattr(type(self), field, None), property):
            return object.__setattr__(self, field, value)
        key = self._aliases.get(field, field)
        if key not in self._row:
            raise AttributeError(field)
        self._row[key] = value


class _Debt(_BusinessRow):
    __slots__ = "_id",

    def __init__(self, key, row):
        super().__init__(row, {"creditor_id": "creditor", "debtor_id": "debtor",
                               "is_wage": "wage", "due_tick": "due"})
        object.__setattr__(self, "_id", int(key))

    @readonly_property
    def id(self):
        self._row._world._check()
        return self._id


class _Employment(_BusinessRow):
    __slots__ = ()

    def __init__(self, row):
        super().__init__(row, {"household_id": "household", "enterprise_id": "enterprise"})

    @property
    def count(self):
        rows = self._row._world.state["business"]["employment"]
        return rows.get(str(self.enterprise_id), {}).get(str(self.household_id), 0)

    @count.setter
    def count(self, value):
        rows = self._row._world.state["business"]["employment"]
        firm, home = str(self.enterprise_id), str(self.household_id)
        if value:
            if firm not in rows:
                rows[firm] = {}
            rows[firm][home] = value
        elif firm in rows:
            rows[firm].pop(home, None)
            if not rows[firm]:
                del rows[firm]


class _Tasks:
    __slots__ = "_entity",

    def __init__(self, entity):
        self._entity = entity

    def __iter__(self):
        for row in self._entity._world.state["business"]["tasks"]:
            if row["enterprise"] == self._entity.id:
                yield _BusinessRow(row, {"due_tick": "due"})

    def __len__(self):
        return sum(1 for _ in self)

    def __getitem__(self, index):
        return tuple(iter(self))[index]

    def __call__(self, recipe):
        self._entity._world._check()
        key = self._entity._world._names("recipe", recipe)
        return tuple(task for task in self if task.recipe == key)


class _Entity:
    __slots__ = "_world", "_id"

    def __init__(self, world, number):
        self._world = world
        self._id = number

    @readonly_property
    def id(self):
        self._world._check()
        return self._id

    @readonly_property
    def labels(self):
        return tuple(self._world._definition()["labels"].get(str(self.id), ()))

    @readonly_property
    def stock(self):
        self._world._check()
        return _Stock(self)

    def _slot(self, good):
        rows = self._world._state()["ledger"]["rows"][self.id]
        pos = bisect_left(rows, good, key=lambda row: row["good_id"])
        found = pos < len(rows) and rows[pos]["good_id"] == good
        return rows, pos, found

    def _hold(self, good):
        rows, pos, found = self._slot(good)
        return rows[pos]["bal"][0] if found else Fraction(0)

    def _set_hold(self, good, value):
        rows, pos, found = self._slot(good)
        # 使用 ESE 实际值写入口，仅在确有余额时保留稀疏账格。
        if found:
            bal = rows[pos]["bal"]
            previous = bal[0]
            bal[0] = value
        else:
            rows.insert(pos, {"good_id": good, "bal": [value, 0, 0]})
            bal = rows[pos]["bal"]
        if bal[0] < 0:
            if found:
                bal[0] = previous
            else:
                del rows[pos]
            raise ValueError("资产余额不能为负")
        if not any(bal):
            del rows[pos]

    @property
    def money(self):
        return self._hold(0)

    @money.setter
    def money(self, value):
        self._set_hold(0, value)

    @property
    def population(self):
        return self._world._definition()["households"][str(self.id)][0]

    @population.setter
    def population(self, value):
        self._world.state["business"]["definition"]["households"][str(self.id)][0] = value

    @property
    def wage(self):
        return self._world._definition()["enterprises"][str(self.id)][1]

    @wage.setter
    def wage(self, value):
        self._world.state["business"]["definition"]["enterprises"][str(self.id)][1] = value

    @readonly_property
    def employed(self):
        counts = self._world._state()["business"]["employment"]
        key = str(self.id)
        if self._world._kind(self.id) == "Household":
            return sum(row.get(key, 0) for row in counts.values())
        return sum(counts.get(key, {}).values())

    @readonly_property
    def occupied(self):
        return sum(task.workers for task in self.production)

    @readonly_property
    def available(self):
        if self._world._kind(self.id) == "Household":
            return self.population - self.employed
        return self.employed - self.occupied

    @readonly_property
    def production(self):
        self._world._check()
        return _Tasks(self)

    def _relations(self, role):
        return tuple(_Employment(row) for row in self._world.state["business"]["payroll"]
                     if row[role] == self.id)

    @readonly_property
    def employees(self):
        return self._relations("enterprise")

    @readonly_property
    def employers(self):
        return self._relations("household")

    def _debts(self, role):
        return tuple(_Debt(key, row) for key, row in self._world.state["business"]["debts"].items()
                     if row[role] == self.id)

    @readonly_property
    def debts(self):
        return self._debts("debtor")

    @readonly_property
    def claims(self):
        return self._debts("creditor")

    @readonly_property
    def orders(self):
        aliases = (("principal", "rate"), ("headcount", "wage"), ("quantity", "price"))
        result = []
        for row in self._world.state["book"]["orders"]:
            if row["status"] == "Open" and self.id in (row["seller_id"], row["buyer_id"]):
                qty, quote = aliases[min(2, row["good_id"])]
                result.append(_BusinessRow(row, {
                    qty: "qty", f"min_{quote}": "price_min", f"max_{quote}": "price_max",
                }))
        return tuple(result)


class _Group:
    __slots__ = "_world", "_kind", "_label"

    def __init__(self, world, *, kind=None, label=None):
        self._world = world
        self._kind = kind
        self._label = label

    def _includes(self, number):
        if self._kind is not None and self._world._kind(number) != self._kind:
            return False
        if self._label is not None:
            labels = self._world._definition()["labels"]
            return self._label in labels.get(str(number), ())
        return True

    def __iter__(self):
        for number in range(1, len(self._world._definition()["entity_kinds"])):
            self._world._check()
            if self._includes(number):
                yield _Entity(self._world, number)

    def __getitem__(self, key):
        self._world._check()
        ids = (self._world._names.by_name.get(("entity", key), ()) if isinstance(key, str)
               else (self._world._names("entity", key),))
        matches = [number for number in ids if self._includes(number)]
        if len(matches) != 1:
            raise KeyError(f"无法在本组唯一定位主体 {key!r}")
        return _Entity(self._world, matches[0])


class World:
    """与某一次暂停绑定。state 提供全量字段，分类入口按主体 ID 懒遍历。"""

    __slots__ = "_current", "_names", "_changes"

    def __init__(self, current, names):
        self._current = ref(current)
        self._names = names
        self._changes = set()

    def _mark(self, path):
        root = ("business", "definition")
        if path[:2] != root[:len(path)]:
            return
        if len(path) <= 2:
            self._changes.update((k, None) for k in ("precision", "households", "labels"))
        elif path[2] in ("precision", "rate_precision"):
            self._changes.add(("precision", None))
        elif path[2] in ("households", "enterprises", "labels"):
            self._changes.add((path[2], path[3] if len(path) > 3 else None))

    def _refresh(self, output, tick):
        if self._changes:
            try:
                self._names.refresh(self._definition(), self._changes)
            except (IndexError, KeyError, TypeError, ValueError) as error:
                raise ValueError(f"暂停位置的世界定义无效 {error}") from error
            output.set_units(tick, self._names.units)

    def _check(self):
        current = self._current()
        if current is None or current.edit is not self or current.exp._status != "paused":
            raise PermissionError("本次暂停的编辑权限已失效")
        external_only()
        try:
            kernel.tick
        except RuntimeError:
            return current
        raise PermissionError("经济策略无权访问暂停中的世界")

    def _state(self):
        return self._check().runner.state

    def _definition(self):
        return self._state()["business"]["definition"]

    def _kind(self, number):
        return self._definition()["entity_kinds"][number]

    @readonly_property
    def state(self):
        self._check()
        return _Map(self, ())

    def __iter__(self):
        return iter(_Group(self))

    def __getitem__(self, key):
        return _Group(self)[key]

    @readonly_property
    def households(self):
        self._check()
        return _Group(self, kind="Household")

    @readonly_property
    def enterprises(self):
        self._check()
        return _Group(self, kind="Enterprise")

    def label(self, key):
        self._check()
        return _Group(self, label=self._names("label", key))

    @readonly_property
    def government(self):
        return self[self._definition()["government_id"]]

    @readonly_property
    def bank(self):
        return self[self._definition()["bank_id"]]
