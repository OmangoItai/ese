"""Build, inspect and atomically publish initial worlds."""
import builtins
from dataclasses import dataclass
from pathlib import Path
import sys
import warnings

from ese_kernel import InitialWorld, loader as _native

from ..readonly import readonly_attributes
from .cashflow import Payroll, Trade
from .configuration import FirmPlan, configure_industry
from .errors import Diagnostic, Report, ValidationError, fail
from .industry import IndustryMixin, allocate_industries
from .offline import OfflineMixin
from .plan import Batch, Draft, ExpansionPlan, ObjectRef, U32, U64, _uint
from .roster import Roster
from .solver import industry_inputs, solve_industry
from .rules import (choice, lognormal, maximum, minimum, normal, ref, sample, uniform,
                    maximum as max, minimum as min)
from .small import register as _register_small
from .societies import register as _register_societies
from .templates import Parameter, TemplateCatalog, TemplateMixin


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    batch_size: int
    warning_bytes: int
    confirmed: bool


@readonly_attributes
@dataclass(frozen=True, slots=True)
class LoadLimits:
    max_file_bytes: int = U64
    max_entities: int = U32
    max_goods: int = U32
    max_holdings: int = U64


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ResourceItem:
    kind: str
    scope: str
    low: int | None
    high: int | None
    reason: str | None = None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class ResourceEstimate:
    generation_memory: int
    runtime_memory: int
    disk: int

    @property
    def items(self):
        return (
            ResourceItem("GenerationMemory", "构建或解码峰值", 0, self.generation_memory),
            ResourceItem("RuntimeMemory", "内核启动", 0, self.runtime_memory),
            ResourceItem("Disk", "新增世界文件", 0, self.disk),
            ResourceItem("RuntimeMemory", "运行增量", None, None, "订单与债务取决于策略"),
            ResourceItem("Disk", "运行增量", None, None, "日志与存档取决于运行时长"),
        )

    @property
    def peak(self):
        return builtins.max(self.generation_memory, self.runtime_memory, self.disk)


def _estimate(raw):
    return ResourceEstimate(raw.generation_memory, raw.runtime_memory, raw.disk)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class BatchView:
    key: str
    kind: str
    first_entity_id: int
    count: int

    @property
    def ids(self):
        return range(self.first_entity_id, self.first_entity_id + self.count)

    def __getitem__(self, index):
        return self.ids[index]

    def __len__(self):
        return self.count


@readonly_attributes
@dataclass(frozen=True, slots=True)
class BuildResult:
    world: InitialWorld
    batches: tuple[BatchView, ...]
    report: Report
    fingerprint: str
    stats: object
    estimate: ResourceEstimate

    @property
    def actual(self):
        """按 ID 读取已构建的世界，不重复展开或抽样。"""
        from ..units import world
        return world(self.world)


def _failure_location(message, args):
    if not args or not isinstance(args[0], ExpansionPlan):
        return {}
    plan = args[0]
    for j, batch in enumerate(plan.batches):
        # Use the planner's keys verbatim, including punctuation and Unicode.
        _, marker, suffix = message.rpartition(f" {batch.key}[")
        index, end, field = suffix.partition("].")
        if marker and end and index.isdecimal():
            first = args[1][j] if len(args) > 1 and isinstance(args[1], tuple) else batch.first_entity_id
            return dict(source=plan.sources[batch.source], batch_key=batch.key,
                        batch_index=int(index), entity_id=first + int(index), field_path=field)
    if "initial_mi[" in message:
        return dict(source=plan.sources[0], field_path="initial_mi")
    return {}


def _call(function, *args):
    try:
        return function(*args)
    except OSError as error:
        fail("IO", str(error))
    except (ValueError, OverflowError, TypeError) as error:
        message = str(error)
        prefix = message.partition(":")[0]
        if message.startswith(("world version", "bad world magic")):
            prefix = "VERSION"
        elif prefix == "RESOURCE_CONFIRMATION_REQUIRED":
            prefix = "RESOURCE"
        elif prefix not in {"SCHEMA", "REFERENCE", "NUMERIC", "CAPACITY", "VERSION", "INTERNAL", "IO"}:
            prefix = "SCHEMA"
        fail(prefix, message, **_failure_location(message, args))


def _policy(stage, estimate, batch_size, warning_bytes, confirmed):
    if type(confirmed) is not bool:
        fail("SCHEMA", "confirm_large 必须是布尔值")
    diagnostics = ()
    if estimate.peak >= warning_bytes:
        message = f"{stage}资源预警，上界 {estimate.peak} 字节，阈值 {warning_bytes} 字节"
        diagnostics = (Diagnostic("Warning", "RESOURCE", message, field_path=stage,
                                  actual=str(estimate.peak), expected=f"< {warning_bytes}"),)
        warnings.warn(message, ResourceWarning, stacklevel=3)
        if not confirmed and sys.stdin is not None and sys.stdin.isatty():
            try:
                confirmed = input(message + "，继续？[y/N] ").strip().lower() in {"y", "yes", "是"}
            except (EOFError, OSError):
                confirmed = False
        if not confirmed:
            raise ValidationError(Report(diagnostics + (Diagnostic("Error", "RESOURCE", "操作已取消"),)))
    return ExecutionPolicy(batch_size, warning_bytes, confirmed), diagnostics


def _native_warnings(result, plan):
    positions = {b.key: b.first_entity_id for b in result.batches}
    return tuple(Diagnostic(
        "Warning", "NUMERIC", event.message, source=plan.sources[event.source],
        batch_key=event.batch_key, batch_index=event.batch_index,
        entity_id=(positions[event.batch_key] + event.batch_index
                   if event.batch_key in positions else None),
        field_path=event.field_path, actual=event.actual, expected=event.expected,
        count=event.count,
    ) for event in result.diagnostics)


class _CoreWorld(Draft):
    _loaded = None
    last_export = None
    last_report = Report()

    def estimate(self):
        if self._loaded is not None:
            return self._cache.estimate
        return _estimate(_call(_native.estimate, self._plan()))

    def validate(self):
        self.estimate()
        return Report()

    def build(self, *, confirm_large=False):
        if self._cache is None:
            estimate = self.estimate()
            policy, diagnostics = _policy("build", estimate, self.batch_size,
                                          self.warning_bytes, confirm_large)
            result = _call(_native.expand, self._plan(), policy)
            batches = tuple(BatchView(b.key, b.kind, b.first_entity_id, b.count)
                            for b in result.batches)
            self.last_report = Report(diagnostics + _native_warnings(result, self._plan()))
            self._cache = BuildResult(result.world, batches, self.last_report,
                                      result.fingerprint, result.stats, estimate)
        return self._cache

    def export(self, path, *, overwrite=False, confirm_large=False):
        if type(overwrite) is not bool:
            fail("SCHEMA", "overwrite 必须是布尔值")
        result = self.build(confirm_large=confirm_large)
        _, diagnostics = _policy("export", _estimate(result.world.estimate), self.batch_size,
                                  self.warning_bytes, confirm_large)
        receipt = _call(_native.export, result.world, Path(path), overwrite)
        if not receipt.durable:
            diagnostics += (Diagnostic("Warning", "IO", "已原子提交，平台未保证父目录断电持久性"),)
        self.last_export = receipt
        self.last_report = Report(diagnostics)
        return Path(receipt.path)

    @classmethod
    def load(cls, path, *, seed=None, batch_size=10_000, warning_bytes=1_000_000_000,
             confirm_large=False):
        _uint(batch_size, "batch_size", low=1)
        _uint(warning_bytes, "warning_bytes", U64)
        if seed is not None:
            _uint(seed, "seed", U64)
        path = Path(path)
        preflight = _call(_native.preflight, path, LoadLimits())
        estimate = _estimate(preflight.estimate)
        policy, diagnostics = _policy("load", estimate, batch_size, warning_bytes, confirm_large)
        loaded = _call(_native.load, path, policy)
        world = loaded.world
        p, r, period, ratio = world.parameters
        draft = cls(seed=seed if seed is not None else 0, precision=p, rate_precision=r,
                    pay_period=period, tax_ratio=ratio, initial_mi=world.initial_mi,
                    batch_size=batch_size, warning_bytes=warning_bytes)
        draft._settings["seed"] = seed
        draft._loaded = loaded.definition
        draft.last_report = Report(diagnostics)
        draft._cache = BuildResult(world, (), draft.last_report, world.fingerprint,
                                   loaded.stats, estimate)
        return draft


class World(IndustryMixin, TemplateMixin, OfflineMixin, _CoreWorld):
    """Editable declarations, with one build and export path for all sources."""


_register_small(World.templates)
_register_societies(World.templates)


__all__ = ["World", "BuildResult", "Batch", "BatchView", "ObjectRef", "Diagnostic",
           "Report", "ValidationError", "ResourceEstimate", "LoadLimits",
           "Roster", "Parameter", "TemplateCatalog", "allocate_industries",
           "industry_inputs", "solve_industry", "configure_industry", "FirmPlan", "Trade", "Payroll",
           "choice", "lognormal", "normal", "ref", "sample", "uniform",
           "min", "max", "minimum", "maximum"]
