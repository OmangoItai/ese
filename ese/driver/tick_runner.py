"""世界装载、策略热替换、单轮执行和存档续跑。"""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
import sys

import ese_kernel as k
from ese.readonly import readonly_property
from ese.units import Units, _actual


if __package__:
    from .control import Control, atomic_save, interrupt, terminate, kernel, validate_macros
    from .run_control import RunControl, ControlError
    from .declarations import (DecisionCtx, Fill, Listing, RegulateDecl, SettleInKind,
                               Auction, WriteOff, TransferAsset, AssignClaim)
    from .move_log import append_moves
    from .policies import Policies, readonly
    from .scopes import decide
    from .snapshot_reader import configuration as snapshot_configuration
else:
    from control import Control, atomic_save, interrupt, terminate, kernel, validate_macros
    from run_control import RunControl, ControlError
    from declarations import (DecisionCtx, Fill, Listing, RegulateDecl, SettleInKind,
                               Auction, WriteOff, TransferAsset, AssignClaim)
    from move_log import append_moves
    from policies import Policies, readonly
    from scopes import decide
    from snapshot_reader import configuration as snapshot_configuration

MONEY = k.MONEY_GOOD_ID


def _checked(operation, *args, confirmed, **config):
    if not isinstance(confirmed, bool):
        raise TypeError("资源确认参数必须为 bool")
    try:
        return operation(*args, confirm_large=confirmed, **config)
    except ValueError as exc:
        if (confirmed or not str(exc).startswith("RESOURCE_CONFIRMATION_REQUIRED")
                or sys.stdin is None or not sys.stdin.isatty()):
            raise
        try:
            answer = input(f"{exc}，是否继续？[y/N] ")
        except (EOFError, OSError):
            answer = ""
        if answer.strip().casefold() not in {"y", "yes", "是"}:
            raise
    return operation(*args, confirm_large=True, **config)


def build_world(world, *, confirm_large=False):
    if isinstance(world, k.InitialWorld):
        return world
    if "path" in world:
        if set(world) != {"path"}:
            raise ValueError("文件世界不能另行覆盖定义")
        return _checked(k.WorldBuilder.load, str(world["path"]), confirmed=confirm_large)
    required = ("n_entities", "goods", "holdings", "bank_id", "government_id", "labels",
                "household_count", "households", "enterprises", "recipes", "precision", "rate_precision",
                "pay_period", "tax_ratio", "initial_mi", "entity_kinds")
    missing = set(required) - world.keys()
    if missing:
        raise ValueError(f"缺少世界数据 {sorted(missing)}")
    extra = world.keys() - set(required)
    if extra:
        raise ValueError(f"未知世界数据 {sorted(extra)}")
    if world["n_entities"] != len(world["entity_kinds"]):
        raise ValueError("主体登记 entity_kinds 长度与 n_entities 不符")
    builder = k.WorldBuilder(world["n_entities"])
    for g, labels, duration in world["goods"]:
        builder.add_good(g, labels, duration)
    seen = set()
    for e, g, q in world["holdings"]:
        if (e, g) in seen:
            raise ValueError(f"初始持有量重复登记 entity_id={e}, good_id={g}")
        seen.add((e, g))
        if g == MONEY:
            builder.set_money(e, q)
        else:
            builder.set_holding(e, g, q)
    builder.configure(*(world[key] for key in required[3:]))
    return builder


class TickRunner(Control):
    """enterprises 按 ID 给出 (可生产商品列表, 每人每 tick 工资)。
    recipes 按配方 ID 给出 (投入, 产出, 每倍人数, 耗时)。households 按家庭 ID 给出 (人口, 整户存款)。
    entity_kinds 以主体 ID 为索引。initial_mi 为所有一般商品的初始单价。金额和商品数量使用存储整数。
    precision 和 rate_precision 分别是世界和利率的小数位数，pay_period 是发薪周期，tax_ratio 是初始税率分子分母。
    """
    def __init__(self, world, strategies, *, mode, runtime, seed=0, version="1", log=None, default_log=None, check=False,
                 confirm_load=False, confirm_large=False, macros=(), on_terminate=None, mi_period=1,
                 mi_noise=0, gi_noise=0, hashes=None, reports=None, report_log=None,
                 checkpoint=None, checkpoint_every=0, units="storage"):
        if type(mi_period) is not int or not 0 < mi_period < 2**32:
            raise ValueError("mi_period 必须为正 u32")
        if mode not in ("market", "allocate"):
            raise ValueError("mode 须为 market 或 allocate")
        if runtime != "hot":
            raise ValueError("TickRunner 运行 Python 策略，runtime 须为 hot")
        actual = _actual(units)
        builder = build_world(world, confirm_large=confirm_load)
        self.labels = builder.labels()
        # market 和 allocate 两个入口可同时挂载，初始模式由 mode 指定。
        self.policy = Policies(strategies, allocate_mode=mode == "allocate")
        self.engine = _checked(k.Engine, builder, self.policy, seed, version, confirmed=confirm_large,
                               mi_period=mi_period, mi_noise=str(mi_noise), gi_noise=str(gi_noise))
        if actual:
            self.policy._units = Units(*self.engine._precisions())
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.version = version
        self._init_control(macros, on_terminate)
        if isinstance(world, dict) and "path" in world:
            self._source = Path(world["path"]).resolve()
        self._configure_logs(log, default_log, hashes, reports, report_log, checkpoint, checkpoint_every)

    def _protect(self, target, *, periodic=False):
        for other in (self._source, self.log, self.default_log, self.report_log, None if periodic else self.checkpoint):
            if other and (target.resolve() == Path(other).resolve() or
                          (target.exists() and Path(other).exists() and target.samefile(other))):
                raise ValueError("另存路径不能指向原档、日志或周期档")

    def _configure_logs(self, log, default_log, hashes, reports, report_log, checkpoint, checkpoint_every):
        if any(v is not None and type(v) is not bool for v in (reports, hashes)):
            raise ValueError("reports 和 hashes 必须为 bool")
        if reports is False and report_log is not None:
            raise ValueError("reports=False 不能指定 report_log")
        if type(checkpoint_every) is not int or not 0 <= checkpoint_every < 2**32:
            raise ValueError("checkpoint_every 必须为非负 u32")
        if checkpoint_every and checkpoint is None:
            raise ValueError("周期存档缺少 checkpoint")
        self.checkpoint_every = checkpoint_every
        self.checkpoint = Path(checkpoint) if checkpoint is not None else None
        self.hashes = k.DEBUG_BUILD if hashes is None else hashes
        self.report_log = Path(report_log) if report_log is not None else None
        self.reports = (k.DEBUG_BUILD or report_log is not None) if reports is None else reports
        self.retain_reports = self.reports and self.report_log is None
        self._include_moves = self.report_log is not None
        self.completed = 0
        self.state_hash = []
        self._digest = sha256()
        if self.hashes:
            self._hash(self.engine.snapshot())
        self.log = log
        self.defaults = []
        self.default_log = Path(default_log) if default_log is not None else None
        paths = [Path(p) for p in (self._source, log, self.default_log, self.report_log,
                                   self.checkpoint, self._on_terminate) if p]
        for i, path in enumerate(paths):
            for other in paths[:i]:
                if path.resolve() == other.resolve() or (path.exists() and other.exists() and path.samefile(other)):
                    raise ValueError("原档、违约事件、报告、资产流水与存档须使用不同文件")

    def _hash(self, snapshot):
        value = sha256(snapshot.encode()).digest()
        self.state_hash.append(value.hex())
        self._digest.update(value)

    @readonly_property
    def fingerprint(self):
        return self._digest.hexdigest() if self.hashes else None

    def mount(self, strategies=None, version=None, *, schedule=None, pending=None, macros=None):
        """轮界热替换。更换当前决策入口时须显式选择排程处理方式。"""
        with self._gate:
            if self._control is not None:
                self._control._check("paused")
            return self._mount(strategies, version, schedule, pending, macros)

    def _mount(self, strategies, version, schedule, pending, macros):
        self._require_live()
        if pending is not None:
            if pending not in ("keep", "cancel") or schedule is not None:
                raise ValueError("热替换须唯一指定 pending 为 keep 或 cancel")
            schedule = "clear" if pending == "cancel" else "inherit"
        if schedule not in (None, "clear", "inherit"):
            raise ValueError("schedule 须为 clear 或 inherit")
        items = self.macros if macros is None else validate_macros(macros)
        if strategies is None and version is None:
            self.macros = items
            return
        if strategies is None:
            strategies = self.policy.functions
        policy = Policies(strategies, allocate_mode=self.policy.allocate_mode)
        if version is None:
            version = self.version
        if self.log and not callable(policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        clear = None if schedule is None else schedule == "clear"
        policy._units = self.policy._units
        self.engine.mount(policy, version, clear=clear)
        if self._edited is not None and self._edited._changed(("strategy_version",)):
            self._edited._put(("strategy_version",), version, [])
        self.macros = items
        self.version = version
        self.policy = policy

    @readonly_property
    def tick(self):
        return self.engine.tick

    def ledger_of(self, entity):
        if self.paused:
            with self._access():
                edits = self._work()
                try:
                    slots = edits.raw(("ledger", "rows", entity))
                except (KeyError, IndexError):
                    slots = []
                rows = {s["good_id"]: dict(zip(k.STATE_NAMES, s["bal"])) for s in slots}
                units = edits.units()
                return rows if units is None else units._view("Ledger", rows)
        rows = {g: dict(zip(k.STATE_NAMES, row)) for g, row in self.engine.balances(entity)}
        return self.policy._project("Ledger", rows)

    def due_at(self, tick):
        if self.paused:
            with self._access():
                if self._edited is not None and self._edited._changed(("clearing", "entries")):
                    entries = self._edited.raw(("clearing", "entries"))
                    return [order for due, order in entries if due == tick]
        return self.engine.due_at(tick)

    def step(self):
        if self._control is not None:
            self._control._reject("INVALID_STATE", "本次运行由 RunControl 控制")
        return self._step()

    def _step(self):
        self._require_live()
        if self._running:
            raise RuntimeError("禁止递归运行同一个世界")
        if self.paused:
            with self._access():
                self._wake()
        tick = self.tick
        try:
            out = self._advance()
            if out is None:
                return None
            self._phase = "轮末输出"
            events = out.pop("defaults", [])
            if self.retain_reports:
                self.defaults.extend(events)
            if self.default_log and events:
                with self.default_log.open("a", encoding="utf8") as stream:
                    for event in events:
                        stream.write(json.dumps(event) + "\n")
            moves = out.pop("moves", [])
            self._log_moves(out["tick"], moves)
            if self.reports and self._include_moves:
                out["moves"] = [[k, g, list(a) if a else None, list(b) if b else None, q]
                                for k, g, a, b, q in moves]
                out["defaults"] = events
            if self.report_log:
                with self.report_log.open("a", encoding="utf8") as stream:
                    stream.write(json.dumps(out, ensure_ascii=False) + "\n")
            periodic = self.checkpoint_every and tick % self.checkpoint_every == 0
            if periodic or self.hashes:
                snapshot = self.engine.snapshot()
                if periodic:
                    self._protect(self.checkpoint, periodic=True)
                    atomic_save(self.checkpoint, snapshot.encode())
                if self.hashes:
                    self._hash(snapshot)
            self.completed += 1
            if self.report_log:
                out.pop("moves")
                out.pop("defaults")
            return out
        except BaseException as error:
            self._abort()
            stage = getattr(error, "ese_stage", self._phase)
            error.args = (f"tick={tick} {stage} {error}",)
            raise

    def _log_moves(self, tick, moves):
        if self.log:
            k.kernel._isolated(append_moves, self.log, tick, moves, self.policy.functions)

    def run(self, ticks, *, interactive=False):
        self._require_live()
        if type(ticks) is not int or not 0 <= ticks < 2**32:
            raise ValueError("ticks 必须为非负 u32")
        if type(interactive) is not bool:
            raise ValueError("interactive 必须为 bool")
        with self._gate:
            if self._control is not None:
                self._control._reject("INVALID_STATE", "本次运行由 RunControl 控制")
            if interactive:
                if self._running or self.terminated:
                    raise ControlError("INVALID_STATE", self._position, "实例已启动或已终止")
                if self.paused and ticks:
                    self._wake()
                return RunControl(self, ticks)
        reports = []
        for _ in range(ticks):
            report = self.step()
            if report is None:
                break
            if self.retain_reports:
                reports.append(report)
        return reports

    def save(self, tick, path=None):
        self._require_live()
        if path is None:
            path = Path(f"ese-{tick}.json")
        if self._control is not None and self._control.status()["status"] != "completed":
            raise ValueError("交互运行中请在停稳后使用控制句柄另存")
        if self.paused or self._running or self.terminated or tick < 1 or tick + 1 != self.tick:
            raise ValueError("只保存当前 tick 末状态")
        self._protect(Path(path))
        atomic_save(Path(path), self.engine.snapshot().encode())
        return path

    @classmethod
    def load(cls, path, strategies, *, version="1", log=None, default_log=None, check=False,
             macros=(), on_terminate=None, runtime="hot", hashes=None, reports=None, report_log=None,
             checkpoint=None, checkpoint_every=0, units="storage"):
        if runtime != "hot":
            raise ValueError("TickRunner 续跑须使用 hot")
        actual = _actual(units)
        self = cls.__new__(cls)
        data = Path(path).read_text(encoding="utf8")
        saved = json.loads(data)
        control = isinstance(saved, dict) and "control_tick" in saved
        if control:
            if not {"completed_tick", "next_macro", "applied_switch", "state"} <= saved.keys():
                raise ValueError("P0 存档缺少必要字段")
            data = json.dumps(saved["state"])
        self.labels, mode = snapshot_configuration(data)
        self.policy = Policies(strategies, allocate_mode=mode == "allocate")
        self.engine = k.Engine.restore(data, self.policy, version, check, control=control)
        if actual:
            self.policy._units = Units(*self.engine._precisions())
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.version = version
        self._init_control(macros, on_terminate)
        self._source = Path(path).resolve()
        if control:
            self._restore_control(saved)
        self._configure_logs(log, default_log, hashes, reports, report_log, checkpoint, checkpoint_every)
        return self

    @classmethod
    def resume(cls, path, T, strategies, **options):
        runner = cls.load(path, strategies, **options)
        if T < runner.tick - 1:
            raise ValueError("终点早于存档")
        runner.run(T + 1 - runner.tick)
        return runner
