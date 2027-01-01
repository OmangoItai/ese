"""Sparse, session-only names. Neither the planner nor the encoder consumes a roster."""
from collections.abc import Mapping
import csv
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import MappingProxyType

from ..readonly import readonly_attributes
from .errors import Diagnostic, Report, SourceSpan, ValidationError, fail
from .plan import Draft, _text, _uint

_HEADER = ("kind", "id", "name")
_FIRST_ID = {"entity": 1, "good": 2, "recipe": 0, "entity_label": 0, "good_label": 0}
_LABELS = {"Entity": "entity_label", "Good": "good_label"}


def _key(kind, number):
    if not isinstance(kind, str) or kind not in _FIRST_ID:
        fail("SCHEMA", "未知名册类别", field_path="kind", actual=repr(kind))
    return kind, _uint(number, "id", low=_FIRST_ID[kind])


def _read(reader):
    if next(reader, None) != list(_HEADER):
        fail("SCHEMA", "名册列须为 kind,id,name", field_path="header")
    for row in reader:
        if len(row) != 3:
            fail("SCHEMA", "名册须为三列", field_path="row", actual=str(len(row)))
        kind, number, name = row
        if not number.isascii() or not number.isdecimal():
            fail("SCHEMA", "名册 ID 须为非负整数", field_path="id", actual=number)
        digits = number.lstrip("0") or "0"
        if len(digits) > 10:
            fail("CAPACITY", "名册 ID 超出 u32", field_path="id")
        yield kind, int(digits), name


@readonly_attributes
@dataclass(frozen=True, slots=True, init=False)
class Roster:
    _names: Mapping[tuple[str, int], str]
    _labels: Mapping[tuple[str, str], int]
    _source: object = field(repr=False, compare=False)

    def __init__(self, rows=(), *, source=None):
        names, labels = {}, {}
        for kind, number, name in rows:
            key = _key(kind, number)
            _text(name, "name")
            if key in names:
                fail("REFERENCE", "名册 ID 重复", field_path="id", actual=str(key))
            names[key] = name
            if kind in _LABELS.values():
                if (kind, name) in labels:
                    fail("REFERENCE", "同类标签名称不唯一", field_path="name", actual=name)
                labels[kind, name] = number
        object.__setattr__(self, "_names", MappingProxyType(names))
        object.__setattr__(self, "_labels", MappingProxyType(labels))
        object.__setattr__(self, "_source", source)

    @classmethod
    def from_draft(cls, draft: Draft, *, plan=None):
        """Use the resolved IDs, including households declared after enterprises."""
        if plan is None:
            plan = draft._plan()
        first = {b.key: b.first_entity_id for b in plan.batches}

        def rows():
            for institution in plan.institutions:
                name = draft._groups[institution.kind][0].name
                if name:
                    yield "entity", institution.entity_id, name
            for d, good in zip(draft._groups["Good"], plan.goods, strict=True):
                if d.name:
                    yield "good", good.good_id, d.name
            for d, recipe in zip(draft._groups["Recipe"], plan.recipes, strict=True):
                if d.name:
                    yield "recipe", recipe.recipe_id, d.name
            for kind in ("Household", "Enterprise"):
                for d in draft._groups[kind]:
                    if d.name:
                        yield "entity", first[d.key], d.name
            for (ordinal, index), name in draft._names.items():
                if name:
                    yield "entity", first[draft._decls[ordinal].key] + index, name
            for kind, category in _LABELS.items():
                for name, number in draft._labels[kind].items():
                    yield category, number, name

        return cls(rows(), source=getattr(draft, "_source_guard", None))

    @classmethod
    def load(cls, path):
        if path is None:
            return cls()
        try:
            with Path(path).open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.reader(stream, strict=True)
                try:
                    return cls(_read(reader))
                except ValidationError as error:
                    source = SourceSpan(str(path), reader.line_num, 0)
                    raise ValidationError(Report(tuple(
                        replace(d, source=source) for d in error.report.diagnostics))) from error
                except (csv.Error, UnicodeError) as error:
                    fail("SCHEMA", str(error), source=SourceSpan(str(path), reader.line_num, 0))
        except OSError as error:
            fail("IO", str(error), field_path="roster")

    def rows(self):
        for kind, number in sorted(self._names):
            yield kind, number, self._names[kind, number]

    def name(self, kind, number):
        return self._names.get(_key(kind, number))

    def label_id(self, kind, name):
        if kind not in _LABELS.values():
            fail("SCHEMA", "须指定主体标签或商品标签", field_path="kind", actual=repr(kind))
        return self._labels.get((kind, _text(name, "name")))

    def export(self, path, *, overwrite=False, source=None):
        if type(overwrite) is not bool:
            fail("SCHEMA", "overwrite 必须是布尔值", field_path="overwrite")
        path = Path(path)
        temporary = None
        guards = {guard for guard in (self._source, source) if guard is not None}
        try:
            for guard in guards:
                guard.check(path)
            with NamedTemporaryFile("w", encoding="utf8", newline="", dir=path.parent,
                                    prefix=".ese-roster-", delete=False) as stream:
                temporary = Path(stream.name)
                writer = csv.writer(stream)
                writer.writerow(_HEADER)
                writer.writerows(self.rows())
                stream.flush()
                os.fsync(stream.fileno())
            for guard in guards:
                guard.check(path)
            if overwrite:
                os.replace(temporary, path)
                temporary = None
            elif os.name == "nt":
                os.rename(temporary, path)
                temporary = None
            else:
                # POSIX rename silently replaces a competing writer's destination.
                os.link(temporary, path)
        except (OSError, csv.Error) as error:
            fail("IO", str(error), field_path="roster")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return RosterReceipt(path, _sync_directory(path.parent))


class SourceGuard:
    """Remember the original path and file identity even after a move or relink."""

    def __init__(self, path):
        try:
            self.path = Path(path).absolute()
            self.canonical = self.path.resolve(strict=True)
            self.identity = self.path.stat()
        except OSError as error:
            fail("IO", str(error), field_path="source")

    def check(self, destination):
        path = Path(destination)
        try:
            if path.absolute() == self.path or path.resolve() == self.canonical:
                fail("IO", "禁止覆盖加载来源", field_path="path", actual=str(path))
            try:
                info = path.stat()
            except FileNotFoundError:
                return
            if os.path.samestat(info, self.identity):
                fail("IO", "禁止覆盖加载来源别名", field_path="path", actual=str(path))
        except (OSError, RuntimeError) as error:
            fail("IO", str(error), field_path="path")


def _sync_directory(directory):
    try:
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        return False
    return True


@readonly_attributes
@dataclass(frozen=True, slots=True)
class RosterReceipt:
    path: Path
    durable: bool


def export_roster(draft, path, *, overwrite=False, source=None):
    roster = draft.roster() if hasattr(draft, "roster") else Roster.from_draft(draft)
    receipt = roster.export(path, overwrite=overwrite, source=source)
    draft.last_report = Report(() if receipt.durable else (
        Diagnostic("Warning", "IO", "名册已原子提交，平台未保证父目录断电持久性"),))
    return receipt.path
