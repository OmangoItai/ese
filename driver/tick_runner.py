"""世界装载、策略热替换、单轮执行和存档续跑。"""
from __future__ import annotations

from pathlib import Path

import ese_kernel as k
from ese_kernel import kernel

if __package__:
    from .declarations import DecideDecl, DecisionCtx, Fill, Listing, RegulateDecl
    from .move_log import append_moves
    from .policies import Policies, readonly
    from .scopes import decide
    from .snapshot_reader import labels as snapshot_labels
else:
    from declarations import DecideDecl, DecisionCtx, Fill, Listing, RegulateDecl
    from move_log import append_moves
    from policies import Policies, readonly
    from scopes import decide
    from snapshot_reader import labels as snapshot_labels

MONEY = k.MONEY_GOOD_ID


def build_world(world):
    if "path" in world:
        if set(world) != {"path"}:
            raise ValueError("文件世界不能另行覆盖定义")
        return k.WorldBuilder.load(str(world["path"]))
    required = ("n_entities", "goods", "holdings", "bank_id", "government_id", "labels",
                "household_count", "households", "enterprises", "recipes", "precision", "rate_precision", "pay_period", "tax_ratio", "initial_mi")
    missing = set(required) - world.keys()
    if missing:
        raise ValueError(f"缺少世界数据 {sorted(missing)}")
    extra = world.keys() - set(required)
    if extra:
        raise ValueError(f"未知世界数据 {sorted(extra)}")
    builder = k.WorldBuilder(world["n_entities"])
    for g, labels, duration in world["goods"]:
        builder.add_good(g, labels, duration)
    for e, g, q in world["holdings"]:
        if g == MONEY:
            builder.set_money(e, q)
        else:
            builder.set_holding(e, g, q)
    builder.configure(*(world[key] for key in required[3:]))
    return builder


class TickRunner:
    """enterprises 按 ID 给出 (可生产商品列表, 每人每 tick 工资)。
    recipes 按配方 ID 给出 (投入, 产出, 每倍人数, 耗时)。households 按家庭 ID 给出 (人口, 整户存款)。
    initial_mi 为按商品 ID 提供的已发布初始行情。金额和商品数量使用存储整数。
    precision 和 rate_precision 分别是世界和利率的小数位数，pay_period 是发薪周期，tax_ratio 是初始税率分子分母。
    """
    def __init__(self, world, strategies, *, seed=0, version="1", log=None, check=False):
        builder = build_world(world)
        self.labels = builder.labels()
        self.policy = Policies(strategies)
        self.engine = k.Engine(builder, self.policy, seed, version)
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.log = log

    def mount(self, strategies, version):
        policy = Policies(strategies)
        if self.log and not callable(policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.engine.mount(policy, version)
        self.policy = policy

    @property
    def tick(self):
        return self.engine.tick

    def ledger_of(self, entity):
        return {g: dict(zip(k.STATE_NAMES, row)) for g, row in self.engine.balances(entity)}

    def due_at(self, tick):
        return self.engine.due_at(tick)

    def step(self):
        out = self.engine.run_tick()
        self._log_moves(out["tick"], out.pop("moves"))
        return out

    def _log_moves(self, tick, moves):
        if self.log:
            append_moves(self.log, tick, moves, self.policy.functions)

    def run(self, ticks):
        return [self.step() for _ in range(ticks)]

    def save(self, tick, path=None):
        if path is None:
            path = Path(f"ese-{tick}.json")
        if tick < 1 or tick + 1 != self.tick:
            raise ValueError("只保存当前 tick 末状态")
        Path(path).write_bytes(self.engine.snapshot().encode())
        return path

    @classmethod
    def load(cls, path, strategies, *, version="1", log=None, check=False):
        self = cls.__new__(cls)
        data = Path(path).read_text(encoding="utf8")
        self.labels = snapshot_labels(data)
        self.policy = Policies(strategies)
        self.engine = k.Engine.restore(data, self.policy, version, check)
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.log = log
        return self

    @classmethod
    def resume(cls, path, T, strategies, **options):
        runner = cls.load(path, strategies, **options)
        if T < runner.tick - 1:
            raise ValueError("终点早于存档")
        runner.run(T + 1 - runner.tick)
        return runner
