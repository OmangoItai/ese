"""Versioned presets that produce ordinary, editable Loader declarations.

The root supplies World constructor fields, bank/government arguments and
goods/recipes/batches keyed by their stable declaration keys. Batch arguments
include kind ("Household" or "Enterprise") and count. Subsequent layers patch
existing keys only. Use append={"batches": {key: fields}} for new declarations.
Parameter("households") takes its value from preset(..., households=...).
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace

from ..readonly import readonly_attributes
from .errors import Diagnostic, Report, SourceSpan, ValidationError, fail

_WORLD = ("pay_period", "tax_ratio", "initial_mi")
_INSTITUTIONS = ("bank", "government")
_GROUPS = ("goods", "recipes", "industries", "batches")
_FIELDS = {*_WORLD, *_INSTITUTIONS, *_GROUPS, "append", "industry_checks"}
_OPTIONS = {"seed", "precision", "rate_precision", "version", "batch_size", "warning_bytes"}


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Parameter:
    name: str

    def __post_init__(self):
        _name(self.name, "parameter")
        if self.name in _FIELDS | _OPTIONS | {"key", "world_type"}:
            fail("TEMPLATE", "模板参数与已有字段冲突", field_path=self.name)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ResolvedTemplate:
    key: str
    version: str | int
    parent: tuple[str, str | int] | None
    data: dict


@readonly_attributes
@dataclass(frozen=True, slots=True)
class TemplateInfo:
    key: str
    version: str | int
    parent_key: str | None
    parent_version: str | int | None
    generator_version: int
    seed: int


@readonly_attributes
@dataclass(frozen=True, slots=True)
class TemplateReport(Report):
    template: TemplateInfo | None = None


def _name(value, path):
    if not isinstance(value, str) or not value:
        fail("TEMPLATE", "需要非空 UTF-8 字符串", field_path=path, actual=repr(value))
    try:
        value.encode("utf-8")
    except UnicodeError:
        fail("TEMPLATE", "需要有效 UTF-8 字符串", field_path=path, actual=repr(value))
    return value


def _version(value):
    if type(value) is int and value >= 0:
        return value
    if not isinstance(value, str) or not value:
        fail("VERSION", "无效的版本号", field_path="version", actual=repr(value))
    return _name(value, "version")


def _mapping(value, path):
    if not isinstance(value, Mapping):
        fail("TEMPLATE", "需要声明映射", field_path=path, actual=type(value).__name__)
    return value


def _at_source(error, source):
    return ValidationError(Report(tuple(replace(d, source=source) for d in error.report.diagnostics)))


def _patch(fields, changes):
    # Maps of quantities and variables merge by key. Individual numeric rules
    # (including distributions), sequences and other values are indivisible.
    result = {**fields, **changes}
    for name in ("stock", "variables", "bounds"):
        if name in fields and name in changes:
            result[name] = {**_mapping(fields[name], name), **_mapping(changes[name], name)}
    return result


def _layer(data, layer, *, root):
    if "industry_checks" in layer:
        data["industry_checks"] = {**data.get("industry_checks", {}),
                                   **_mapping(layer["industry_checks"], "industry_checks")}
    for name in _WORLD + _INSTITUTIONS:
        if name not in layer:
            continue
        value = layer[name]
        if name in _INSTITUTIONS:
            value = _patch(data.get(name, {}), _mapping(value, name))
        elif name == "initial_mi":
            value = {**data.get(name, {}), **_mapping(value, name)}
        data[name] = value

    additions = _mapping(layer.get("append", {}), "append")
    if unknown := additions.keys() - set(_GROUPS):
        fail("TEMPLATE", "追加对象类别无效", field_path="append", actual=str(sorted(map(str, unknown))))
    for group in _GROUPS:
        items = data.setdefault(group, {})
        for changes, append in ((layer, root), (additions, True)):
            for key, fields in _mapping(changes.get(group, {}), group).items():
                _name(key, group)
                path = f"{group}.{key}"
                _mapping(fields, path)
                if append == (key in items):
                    fail("TEMPLATE", "重复声明键" if append else "覆盖目标不存在",
                         field_path=path, batch_key=key if group == "batches" else None)
                if "key" in fields:
                    fail("TEMPLATE", "稳定键只在声明映射中指定", field_path=path)
                items[key] = (dict(fields) if append or group == "recipes"
                              else _patch(items[key], fields))


def _bind(data, arguments, source):
    used, errors = set(), []

    def substitute(value, path):
        if isinstance(value, Parameter):
            used.add(value.name)
            if value.name not in arguments:
                errors.append(Diagnostic("Error", "TEMPLATE", "缺少模板参数", source=source,
                                         field_path=path, expected=value.name))
            return arguments.get(value.name)
        if isinstance(value, Mapping):
            return {k: substitute(v, f"{path}.{k}" if path else k) for k, v in value.items()}
        if type(value) in (list, tuple):
            return type(value)(substitute(x, f"{path}[{i}]") for i, x in enumerate(value))
        return value

    bound = substitute(data, "")
    for name in sorted(arguments.keys() - used):
        errors.append(Diagnostic("Error", "TEMPLATE", "未知模板参数", source=source,
                                 field_path=name))
    if errors:
        raise ValidationError(Report(tuple(errors)))
    return bound


def _declare_batch(world, key, *, kind, count, name=None, **fields):
    if kind not in ("Household", "Enterprise"):
        fail("TEMPLATE", "无效批次类别", field_path=f"batches.{key}.kind", batch_key=key)
    if name is None:
        method = world.households if kind == "Household" else world.enterprises
        return method(count, key=key, **fields)
    if type(count) is not int or count != 1:
        fail("TEMPLATE", "单个主体名称须对应单个对象", field_path=f"batches.{key}.name",
             batch_key=key, actual=repr(count), expected="1")
    method = world.household if kind == "Household" else world.enterprise
    return method(name, key=key, **fields)


class TemplateCatalog:
    """A registry scoped to one generator. Lookups return detached snapshots."""

    def __init__(self):
        self._keys = {}
        self._defaults = {}
        self._entries = {}

    def register(self, key, version, data, *, aliases=(), default=False, parent=None):
        _name(key, "key")
        _version(version)
        if (key, version) in self._entries:
            fail("VERSION", "同键同版本已发布", field_path="version", actual=str(version))
        if type(default) is not bool or (default and key in self._defaults):
            fail("VERSION", "默认版本声明无效或重复", field_path="default")
        if parent is not None:
            if not isinstance(parent, tuple) or len(parent) != 2 or parent[1] is None:
                fail("VERSION", "父模板须指定键和版本", field_path="parent")
            _name(parent[0], "parent.key")
            _version(parent[1])
        if not isinstance(aliases, (tuple, list)):
            fail("TEMPLATE", "别名须为序列", field_path="aliases")
        for name in (key, *aliases):
            if self._keys.get(_name(name, "aliases"), key) != key:
                fail("TEMPLATE", "模板键或别名冲突", field_path="aliases", actual=name)
        snapshot = deepcopy(dict(_mapping(data, "template")))
        for name in snapshot:
            if _name(name, "template") in _OPTIONS:
                fail("TEMPLATE", "构建选项须由调用方指定", field_path=name)
        self._entries[key, version] = parent, snapshot
        self._keys.update(dict.fromkeys((key, *aliases), key))
        if default:
            self._defaults[key] = version

    def resolve(self, key, *, version=None, **overrides):
        chain = {}
        while True:
            key = self._keys.get(_name(key, "key"), key)
            if version is None:
                version = self._defaults.get(key)
            if version is None or (key, _version(version)) not in self._entries:
                fail("VERSION", "找不到指定模板版本", field_path="version",
                     actual=f"{key}@{version}")
            if (key, version) in chain:
                fail("TEMPLATE", "模板继承成环", field_path="parent", actual=f"{key}@{version}")
            parent, layer = self._entries[key, version]
            chain[key, version] = layer
            if parent is None:
                break
            key, version = parent

        (key, version), *ancestors = chain
        data, arguments = {}, {}
        source = SourceSpan(f"{key}@{version}", 0, 0)
        layers = [*reversed(chain.items()), ((key, version), overrides)]
        for i, ((owner, revision), layer) in enumerate(layers):
            try:
                _layer(data, layer, root=i == 0)
            except ValidationError as exc:
                raise _at_source(exc, SourceSpan(f"{owner}@{revision}", 0, 0)) from exc
            arguments.update({k: v for k, v in layer.items() if k not in _FIELDS})
        bound = deepcopy(_bind(data, arguments, source))
        return ResolvedTemplate(key, version, ancestors[0] if ancestors else None, bound)

    def preset(self, world_type, key, *, seed, precision, rate_precision, version=None,
               batch_size=10_000, warning_bytes=1_000_000_000, **overrides):
        resolved = self.resolve(key, version=version, **overrides)
        data = resolved.data
        source = SourceSpan(f"{resolved.key}@{resolved.version}", 0, 0)
        path = "world"
        try:
            world = world_type(seed=seed, precision=precision, rate_precision=rate_precision,
                               batch_size=batch_size, warning_bytes=warning_bytes,
                               **{k: data[k] for k in _WORLD if k in data})
            world._source = source
            world._template = resolved.key, resolved.version, resolved.parent
            for path in _INSTITUTIONS:
                if path in data:
                    ref = getattr(world, path)(**data[path])
                    world._decls[ref.declaration_ordinal].source = source
            for group in _GROUPS:
                for stable_key, fields in data[group].items():
                    path = f"{group}.{stable_key}"
                    if group == "goods":
                        ref = world.good(key=stable_key, **fields)
                    elif group == "recipes":
                        ref = world.recipe(**fields)
                        world._decls[ref.declaration_ordinal].key = stable_key
                    elif group == "industries":
                        world.industry(stable_key, **fields)
                        continue
                    else:
                        ref = _declare_batch(world, stable_key, **fields)
                    world._decls[ref.declaration_ordinal].source = source
            if "industry_checks" in data:
                path = "industry_checks"
                checks = data[path]
                # Bundled scenarios need the final IDs, counts and precision.
                # Explicit checks still override the scenario field by field.
                if "_scenario" in checks:
                    make_checks, *args = checks.pop("_scenario")
                    checks = {**make_checks(world._plan(), *args), **checks}
                world.enable_industry_checks(**checks)
        except TypeError as exc:
            fail("TEMPLATE", f"模板参数缺失或无效，{exc}", source=source, field_path=path)
        except ValidationError as exc:
            raise _at_source(exc, source) from exc
        return world


class TemplateMixin:
    templates = TemplateCatalog()
    _template = None

    @classmethod
    def preset(cls, key, *, seed, precision, rate_precision, version=None,
               batch_size=10_000, warning_bytes=1_000_000_000, **overrides):
        return cls.templates.preset(cls, key, seed=seed, precision=precision,
                                    rate_precision=rate_precision, version=version,
                                    batch_size=batch_size, warning_bytes=warning_bytes, **overrides)

    def validate(self):
        report = super().validate()
        if self._template is None:
            return report
        key, version, parent = self._template
        plan = self._plan()
        info = TemplateInfo(key, version, *(parent or (None, None)), plan.generator_version, plan.seed)
        return TemplateReport(report.diagnostics, info)
