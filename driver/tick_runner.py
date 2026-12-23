"""世界装载、策略热替换、单轮执行和存档续跑。"""
from __future__ import annotations

from pathlib import Path

import ese_kernel as k

if __package__:
    from .declarations import DecideDecl, DecisionCtx, Fill, Listing, RegulateDecl
    from .move_log import append_moves
    from .policies import Policies, readonly
    from .snapshot_reader import labels as snapshot_labels
else:
    from declarations import DecideDecl, DecisionCtx, Fill, Listing, RegulateDecl
    from move_log import append_moves
    from policies import Policies, readonly
    from snapshot_reader import labels as snapshot_labels

MONEY = k.MONEY_GOOD_ID


class TickRunner:
    """世界的 workers 映射家庭 ID 到可就业人数，enterprises 登记企业 ID。
    wage_per_tick 和 pay_period 由全世界共用。recipes 按 ID 给出
    (每批投入, 每批产出, 耗时)，投入与产出均为商品 ID 到数量的映射。
    loan_terms 显式给出 (出借人, 借款人, 本金, 应付额)。还款时间取现金买单的 deleted_at。
    """
    def __init__(self, world, strategies, *, seed=0, version="1", log=None, check=False):
        if "path" in world:
            view = k.OrderBookView.from_world_file(str(world["path"]))
        else:
            view = k.OrderBookView(world["n_entities"], world["goods"])
        view.set_authorities(world["bank_id"], world["government_id"])
        for e, g, q in world.get("holdings", ()):
            view.seed(e, g, q)
        self.labels = world.get("labels", {})
        self.policy = Policies(strategies, self.labels)
        # 这里只接受明确的逐 tick 固定工资，不把整周期报价自行折算。
        business = (
            list(world.get("enterprises", ())), world.get("workers", {}),
            world.get("wage_per_tick"), world.get("pay_period"),
            list(world.get("loan_terms", ())), world.get("recipes", {}),
        )
        self.engine = k.Engine(view, self.policy, seed, version, self.labels, check, business)
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.log = log

    def mount(self, strategies, version):
        policy = Policies(strategies, self.labels)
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
        if tick < 0 or tick + 1 != self.tick:
            raise ValueError("只保存当前 tick 末状态")
        Path(path).write_bytes(self.engine.snapshot().encode())
        return path

    @classmethod
    def load(cls, path, strategies, *, version="1", log=None, check=False):
        self = cls.__new__(cls)
        data = Path(path).read_text(encoding="utf8")
        self.labels = snapshot_labels(data)
        self.policy = Policies(strategies, self.labels)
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
