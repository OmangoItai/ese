"""世界装载、策略热替换、单轮执行和存档续跑。"""
from __future__ import annotations

import json
from pathlib import Path
import sys

import ese_kernel as k


if __package__:
    from .control import Control, interrupt, terminate, kernel, validate_macros
    from .declarations import (DecisionCtx, Fill, Listing, RegulateDecl, SettleInKind,
                               Auction, WriteOff, TransferAsset, AssignClaim)
    from .move_log import append_moves
    from .policies import Policies, readonly
    from .scopes import decide
    from .snapshot_reader import configuration as snapshot_configuration
else:
    from control import Control, interrupt, terminate, kernel, validate_macros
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
                 mi_noise=0, gi_noise=0):
        if type(mi_period) is not int or not 0 < mi_period < 2**32:
            raise ValueError("mi_period 必须为正 u32")
        if mode not in ("market", "central"):
            raise ValueError("mode 须为 market 或 central")
        if runtime != "hot":
            raise ValueError("TickRunner 运行 Python 策略，runtime 须为 hot")
        builder = build_world(world, confirm_large=confirm_load)
        self.labels = builder.labels()
        # 两种模式可同时挂载，初始模式由调用者指定。
        self.policy = Policies(strategies, central=mode == "central")
        self.engine = _checked(k.Engine, builder, self.policy, seed, version, confirmed=confirm_large,
                               mi_period=mi_period, mi_noise=str(mi_noise), gi_noise=str(gi_noise))
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self._configure_logs(log, default_log)
        self.version = version
        self._init_control(macros, on_terminate)

    def _configure_logs(self, log, default_log):
        self.log = log
        self.defaults = []
        self.default_log = Path(default_log) if default_log is not None else None
        if log and self.default_log:
            moves = Path(log)
            if (moves.resolve() == self.default_log.resolve() or
                    moves.exists() and self.default_log.exists() and moves.samefile(self.default_log)):
                raise ValueError("违约事件与资产流水须使用不同文件")

    def mount(self, strategies=None, version=None, *, schedule=None, pending=None, macros=None):
        """轮界热替换。更换当前决策入口时须显式选择排程处理方式。"""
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
        policy = Policies(strategies, central=self.policy.custom)
        if version is None:
            version = self.version
        if self.log and not callable(policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        clear = None if schedule is None else schedule == "clear"
        self._flush_edits()
        self.engine.mount(policy, version, clear=clear)
        self.macros = items
        self.version = version
        self.policy = policy

    @property
    def tick(self):
        return self.engine.tick

    def ledger_of(self, entity):
        return {g: dict(zip(k.STATE_NAMES, row)) for g, row in self.engine.balances(entity)}

    def due_at(self, tick):
        return self.engine.due_at(tick)

    def step(self):
        out = self._advance()
        if out is None:
            return None
        events = out.pop("defaults")
        if events:
            self.defaults.extend(events)
            if self.default_log:
                with self.default_log.open("a", encoding="utf8") as stream:
                    for event in events:
                        stream.write(json.dumps(event) + "\n")
        self._log_moves(out["tick"], out.pop("moves"))
        return out

    def _log_moves(self, tick, moves):
        if self.log:
            append_moves(self.log, tick, moves, self.policy.functions)

    def run(self, ticks):
        reports = []
        for _ in range(ticks):
            report = self.step()
            if report is None:
                break
            reports.append(report)
        return reports

    def save(self, tick, path=None):
        if path is None:
            path = Path(f"ese-{tick}.json")
        if self.paused or self._running or self.terminated or tick < 1 or tick + 1 != self.tick:
            raise ValueError("只保存当前 tick 末状态")
        Path(path).write_bytes(self.engine.snapshot().encode())
        return path

    @classmethod
    def load(cls, path, strategies, *, version="1", log=None, default_log=None, check=False,
             macros=(), on_terminate=None, runtime="hot"):
        if runtime != "hot":
            raise ValueError("TickRunner 续跑须使用 hot")
        self = cls.__new__(cls)
        data = Path(path).read_text(encoding="utf8")
        saved = json.loads(data)
        control = isinstance(saved, dict) and "control_tick" in saved
        if control:
            if not {"completed_tick", "next_macro", "applied_switch", "state", "before"} <= saved.keys():
                raise ValueError("P0 存档缺少必要字段")
            data = json.dumps(saved["state"])
        self.labels, central = snapshot_configuration(data)
        self.policy = Policies(strategies, central=central)
        self.engine = k.Engine.restore(data, self.policy, version, check, control=control)
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self._configure_logs(log, default_log)
        self.version = version
        self._init_control(macros, on_terminate)
        self._source = Path(path).resolve()
        if control:
            before = json.dumps(saved["before"])
            _, previous = snapshot_configuration(before)
            policy = Policies(strategies, central=previous, before=True)
            self._restore_control(saved, k.Engine.restore(before, policy, version, check, before=True), policy)
        return self

    @classmethod
    def resume(cls, path, T, strategies, **options):
        runner = cls.load(path, strategies, **options)
        if T < runner.tick - 1:
            raise ValueError("终点早于存档")
        runner.run(T + 1 - runner.tick)
        return runner
