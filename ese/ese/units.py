"""Actual-value access to ESE records. Storage bytes and source objects stay intact."""
from __future__ import annotations

from collections.abc import Mapping, MutableMapping, MutableSequence, Sequence
from dataclasses import dataclass
import json
from operator import attrgetter
from os import PathLike
from pathlib import Path

import ese_kernel as _kernel

from .readonly import readonly_attributes

__all__ = ["Units", "UnitError", "world", "snapshot"]


class UnitError(ValueError):
    """A conversion failed before the original operation could be submitted."""

    def __init__(self, path, reason):
        self.field_path = path
        super().__init__(f"{path}: {reason}")


def _actual(units):
    if units not in ("storage", "actual"):
        raise UnitError("units", "须为 storage 或 actual")
    return units == "actual"


class _Fixed(int):
    """A direct kernel.fixed result is already in storage units."""

    def __new__(cls, n, digits):
        result = int.__new__(cls, n)
        result.digits = digits
        return result


def _id(value, path):
    if type(value) is not int or not 0 <= value < 2**32:
        raise UnitError(path, "需要 u32 整数 ID")
    return value


def _precision(value, path):
    if type(value) is not int or not 0 <= value <= 38:
        raise UnitError(path, "精度须为 0..38 的整数")
    return value


def _definition(record):
    try:
        return (_precision(record["precision"], "precision"),
                _precision(record["rate_precision"], "rate_precision"))
    except (KeyError, TypeError) as exc:
        raise UnitError("definition", "缺少世界精度") from exc


def _load_world(source, confirm_large=False):
    if isinstance(source, Mapping) and "path" in source:
        if set(source) != {"path"}:
            raise UnitError("world", "文件世界不能另行覆盖定义")
        source = source["path"]
    if isinstance(source, (str, PathLike)):
        from .loader import World
        source = World.load(source, confirm_large=confirm_large).build()
    elif getattr(source, "_cache", None) is not None:
        source = source._cache
    return getattr(source, "world", source)


def _json(source):
    if isinstance(source, (Mapping, list, tuple)):
        return source
    if isinstance(source, PathLike) or (isinstance(source, str) and not source.lstrip().startswith(("{", "["))):
        source = Path(source).read_bytes()
    return json.loads(source)


def _parts(field):
    if type(field) is str:
        record, _, key = field.rpartition(".")
        if record and key:
            return record, key
    raise UnitError(field, "需要记录名和字段名")


@readonly_attributes
@dataclass(frozen=True, slots=True, init=False, repr=False)
class Units:
    """Use from_world for attached data. Supply only known precision for detached logs."""

    _p: int | None
    _r: int | None
    _native: _kernel.Units

    def __init__(self, precision=None, rate_precision=None):
        if precision is not None:
            _precision(precision, "precision")
        if rate_precision is not None:
            _precision(rate_precision, "rate_precision")
        object.__setattr__(self, "_p", precision)
        object.__setattr__(self, "_r", rate_precision)
        object.__setattr__(self, "_native", _kernel.Units(precision, rate_precision))

    @classmethod
    def from_world(cls, source, *, confirm_large=False):
        """Accept a draft, built/loaded world, dictionary, or v9 file without sampling."""
        source = _load_world(source, confirm_large)
        if isinstance(source, Mapping):
            return cls(*_definition(source))
        if isinstance(source, _kernel.InitialWorld):
            return cls(*source.parameters[:2])
        try:
            return cls(source.precision, source.rate_precision)
        except AttributeError as exc:
            raise UnitError("world", "缺少世界定义") from exc

    @classmethod
    def from_snapshot(cls, source):
        """Bind a detached report or stream to a snapshot of the same world."""
        return cls().snapshot(source)._units

    def _bind(self, p, r=None):
        for name, known, supplied in (("precision", self._p, p), ("rate_precision", self._r, r)):
            if supplied is not None:
                _precision(supplied, name)
                if known is not None and known != supplied:
                    raise UnitError(name, "与所属世界精度冲突")
        return Units(self._p if p is None else p, self._r if r is None else r)

    def _for_edit(self, state):
        # P0 may have changed the precision after a nested view was obtained.
        try:
            current = _definition(state["business"]["definition"])
        except (KeyError, TypeError) as exc:
            raise UnitError("state.business.definition", "缺少世界定义") from exc
        return self if current == (self._p, self._r) else Units(*current)

    def _state_item(self, path, value, read, *, write=False):
        """Project a single v9 path without materialising its ancestors."""
        if not path:
            return self._store("Snapshot", value) if write else self._view("Snapshot", value)
        record, good = "Snapshot", None
        for key in path[:-1]:
            spec = _kernel.Units.field(record, str(key))
            if not spec or not spec[0]:
                return value
            record = spec[0]
            if record == "Flow":
                good = int(key)
        spec = _kernel.Units.field(record, str(path[-1]))
        if spec and spec[1] and good is None:
            good = read((*path[:-1], "good_id"))
        return self._item(record, path[-1], value, {}, f"state{path}", good=good, write=write)

    def _scalar(self, record, key, value, write, good, path):
        if good is not None:
            _id(good, path + ".good_id")
        try:
            if write and type(value) is _Fixed:
                return self._native.convert(record, key, int(value), True, good, value.digits)
            return self._native.convert(record, key, value, write, good)
        except (ValueError, OverflowError, TypeError, ArithmeticError) as exc:
            raise UnitError(path, str(exc)) from exc

    def read(self, field, value, *, good_id=None):
        """Read a known storage scalar, retaining the full i64 or i128 value."""
        return self._scalar(*_parts(field), value, False, good_id, field)

    def encode(self, field, value, *, good_id=None):
        """Encode a scalar once. The destination still validates the business operation."""
        return self._scalar(*_parts(field), value, True, good_id, field)

    def _item(self, record, key, value, parent, path, *, good=None, write=False, editable=None):
        name = str(key)
        if write and isinstance(value, _Record) and value._record == "Unscaled":
            value = value._source
        spec = _kernel.Units.field(record, name)
        if spec is None:
            if not write and editable is None and (isinstance(value, (dict, list))
                                                   or record == "Unscaled" and isinstance(value, tuple)):
                return self._view("Unscaled", value, path)
            return value
        child, needs_good = spec
        if child is None:
            if needs_good and good is None:
                good = parent.get("good_id")
            result = self._scalar(record, name, value, write, good, path)
            if not write and editable is None and isinstance(result, (dict, list)):
                return self._view("Unscaled", result, path)
            return result
        if value is None:
            return None
        if child == "Flow":
            good = int(key)
        if child == "Acceptance":
            # v9 goods receipts alone omit good_id and contain the delivery ID and tax.
            child = "Receipt" if all(k in value for k in ("order_id", "due_at", "tax")) else "Fill"
        if write:
            return self._store(child, value, path, good)
        return self._view(child, value, path, good, editable)

    def _store(self, record, value, path=None, good=None):
        """Encode only a submitted row or an explicitly replaced subtree."""
        path = path or record

        def put(key, item):
            return self._item(record, key, item, value, f"{path}[{key}]", good=good, write=True)

        if isinstance(value, Mapping):
            return {k: put(k, v) for k, v in value.items()}
        if isinstance(value, (list, tuple, _Sequence)):
            result = [put(i, v) for i, v in enumerate(value)]
            original = value._source if isinstance(value, _Sequence) else value
            return tuple(result) if isinstance(original, tuple) else result
        raise UnitError(path, "需要记录或序列")

    def _view(self, record, value, path=None, good=None, editable=None):
        if value is None:
            return None
        if isinstance(value, Mapping):
            cls = _EditableMap if editable is not None else _Map
        elif isinstance(value, (list, tuple)) and not hasattr(value, "_fields"):
            cls = _EditableSequence if editable is not None else _Sequence
        else:
            cls = _Record
        return cls(self, record, value, path or record, good, editable)

    def world(self, source, *, confirm_large=False):
        """A scalar accessor over an already built world, or a view of a storage dictionary."""
        initial = _load_world(source, confirm_large)
        if isinstance(initial, Mapping):
            return self._bind(*_definition(initial))._view("Definition", initial, "world")
        if not isinstance(initial, _kernel.InitialWorld):
            raise UnitError("world", "需要已构建的世界、世界字典或世界文件")
        return _World(self._bind(*initial.parameters[:2]), initial)

    def encode_world(self, data):
        """Convert an explicitly actual-valued world dictionary for the existing builder."""
        return self._bind(*_definition(data))._store("Definition", data, "world")

    def snapshot(self, source):
        """Read a v9 end-of-tick or P0 snapshot. Never mount strategies or resume."""
        saved = _json(source)
        try:
            state = saved["state"] if "control_tick" in saved else saved
            if state["version"] != _kernel.WORLD_VERSION:
                raise UnitError("version", "存档世界版本不一致")
            mode = state.get("mode")
            if type(mode) is not str or mode not in ("market", "allocate"):
                raise UnitError("mode", "存档模式须为 market 或 allocate")
            units = self._bind(*_definition(state["business"]["definition"]))
        except (TypeError, KeyError) as exc:
            raise UnitError("snapshot", "存档缺少世界定义") from exc
        return units._view("Snapshot", state)

    def result(self, source):
        """The complete result of run(), including reports and bankrupt accounts."""
        return self._view("Result", _json(source))

    def report(self, source):
        return self._view("Report", _json(source))

    def move(self, source):
        return self._view("Move", _json(source))

    def lines(self, path, *, kind="report"):
        """Yield one projected JSONL row at a time, with no report accumulation."""
        try:
            record = {"report": "Report", "move": "Move", "default": "Default"}[kind]
        except KeyError as exc:
            raise UnitError("kind", "需要 report、move 或 default") from exc
        with open(path, encoding="utf-8") as stream:
            for n, line in enumerate(stream, 1):
                try:
                    row = json.loads(line)
                except ValueError as exc:
                    raise UnitError(f"{path}:{n}", str(exc)) from exc
                yield self._view(record, row, f"{path}:{n}")

    def industry(self, source):
        """Read fixed-path inputs, solutions or inventory checks without rescaling analysis."""
        from .loader.industry_checks import IndustryInputs, IndustryReport
        from .loader.solver import IndustrySolution
        if isinstance(source, IndustryReport):
            return self._bind(source.precision)._view("IndustryReport", source)
        if not isinstance(source, (IndustryInputs, IndustrySolution)):
            raise UnitError("industry", "需要产业输入、期间解或产业检查报告")
        return _Industry(self._bind(source.precision), source)


def world(source, *, confirm_large=False):
    return Units().world(source, confirm_large=confirm_large)


def snapshot(source):
    return Units().snapshot(source)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _World:
    units: Units
    _source: object

    def _get(self, field, id, good=None):
        path = f"World.{field}"
        _id(id, path)
        if good is not None:
            _id(good, path)
        return self.units.read(path, self._source._unit_value(field, id, good))

    def holding(self, entity_id, good_id):
        return self._get("holdings", entity_id, good_id)

    def deposit(self, household_id):
        return self._get("deposit", household_id)

    def wage(self, enterprise_id):
        return self._get("wage", enterprise_id)

    def price(self, good_id):
        return self._get("initial_mi", good_id)

    def input(self, recipe_id, good_id):
        return self._get("inputs", recipe_id, good_id)

    def output(self, recipe_id, good_id):
        return self._get("outputs", recipe_id, good_id)


@readonly_attributes(name="actual")
@dataclass(frozen=True, slots=True)
class _Industry:
    units: Units
    _source: object

    def __getattr__(self, name):
        value = getattr(self._source, name)
        if name == "recipes":
            return self.units._view("RecipeRows", value)
        if name in ("model", "industry") and value is not None:
            return self.units.industry(value)
        if name == "schedule" and value is not None:
            return self.units._view("IndustrySchedule", value)
        if value is not None and name in ("opening", "closing_on_hand", "targets", "final_demand",
                                          "output", "consumption", "capacity_gaps", "signed_output"):
            return _Quantities(self.units, name, value)
        return value


@readonly_attributes
@dataclass(frozen=True, slots=True, eq=False)
class _Quantities(Mapping):
    units: Units
    _name: str
    _source: Mapping

    def __getitem__(self, key):
        return self.units._scalar("Industry", self._name, self._source[key], False, None,
                                  f"Industry.{self._name}[{key}]")

    def __iter__(self):
        return iter(self._source)

    def __contains__(self, key):
        return key in self._source

    def __len__(self):
        return len(self._source)


@readonly_attributes(name=attrgetter("_path"))
@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _Record:
    _units: Units
    _record: str
    _source: object
    _path: str
    _good: int | None
    _editable: Mapping | None

    def _get(self, key, value, *, write=False):
        path = f"{self._path}[{key}]"
        units = self._units if self._editable is None else self._units._for_edit(self._editable)
        return units._item(self._record, key, value, self._source, path,
                           good=self._good, write=write, editable=self._editable)

    def __getattr__(self, key):
        if key.startswith("_") or isinstance(self._source, (list, dict)):
            raise AttributeError(key)
        value = getattr(self._source, key)
        if callable(value):
            raise AttributeError(key)
        return self._get(key, value)

    def total(self, field, *, good_id=None):
        value = self._source.total(field, good_id=good_id)
        return self._units.read("gi.total." + field, value)


class _Map(_Record, Mapping):
    __slots__ = ()

    def __getitem__(self, key):
        value = self._source[key]
        if self._record == "mi" and type(key) is int:
            return self._units.read("mi.price", value)
        return self._get(key, value)

    def __iter__(self):
        return iter(self._source)

    def __contains__(self, key):
        return key in self._source

    def __len__(self):
        return len(self._source)

    def copy(self):
        return dict(self)


class _Sequence(_Record, Sequence):
    __slots__ = ()

    def __getitem__(self, key):
        if isinstance(key, slice):
            return tuple(self[i] for i in range(*key.indices(len(self))))
        value = self._source[key]
        return self._get(len(self) + key if key < 0 else key, value)

    def __len__(self):
        return len(self._source)

    def __eq__(self, other):
        if not isinstance(other, Sequence):
            return NotImplemented
        return len(self) == len(other) and all(a == b for a, b in zip(self, other))


class _EditableMap(_Map, MutableMapping):
    __slots__ = ()

    def __setitem__(self, key, value):
        self._source[key] = self._get(key, value, write=True)

    def __delitem__(self, key):
        del self._source[key]


class _EditableSequence(_Sequence, MutableSequence):
    __slots__ = ()

    def __setitem__(self, key, value):
        if isinstance(key, slice):
            start, _, step = key.indices(len(self))
            self._source[key] = [self._get(start + i * step, v, write=True) for i, v in enumerate(value)]
        else:
            self._source[key] = self._get(len(self) + key if key < 0 else key, value, write=True)

    def __delitem__(self, key):
        del self._source[key]

    def insert(self, index, value):
        self._source.insert(index, self._get(index, value, write=True))
