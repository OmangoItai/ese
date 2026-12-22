"""ESE v2 策略适配和运行入口。所有账务及 tick 调度由 Rust 执行。"""
from __future__ import annotations
import json
from pathlib import Path
from types import MappingProxyType
from dataclasses import dataclass
import ese_kernel as k

MONEY = k.MONEY_GOOD_ID


class Listing(dict):
    def __init__(self, good_id, qty, price_min, price_max, listed_until, *,
                 seller_id=None, buyer_id=None):
        if (seller_id is None) == (buyer_id is None):
            raise ValueError("挂单只填自己一方")
        super().__init__(good_id=good_id, qty=qty, price_min=price_min,
                         price_max=price_max, listed_until=listed_until)
        if seller_id is not None:
            self["seller_id"] = seller_id
        else:
            self["buyer_id"] = buyer_id


class Fill(dict):
    """自定义分配的拟成交记录，价格为单价。"""
    def __init__(self, seller_id, buyer_id, good_id, qty, price):
        super().__init__(seller_id=seller_id, buyer_id=buyer_id,
                         good_id=good_id, qty=qty, price=price)


class DecideDecl(dict):
    def __init__(self, listings=(), cancels=()):
        super().__init__(listings=list(listings), cancels=list(cancels))


class RegulateDecl(dict):
    def __init__(self, tax_ratio=(0, 1), gov_next=None):
        super().__init__(tax_ratio=tax_ratio, gov_next=dict(gov_next or {}))


def readonly(obj):
    if isinstance(obj, dict):
        return MappingProxyType({key: readonly(v) for key, v in obj.items()})
    if isinstance(obj, (tuple, list)):
        return tuple(map(readonly, obj))
    return obj


@dataclass(frozen=True)
class DecisionCtx:
    t: int
    self_: object
    mi: object
    gov: object
    noise: int | None = None


class Policies:
    def __init__(self, strategies, labels):
        self.functions = dict(strategies)
        self.labels = {int(e): tuple(ids) for e, ids in labels.items()}
        self.width = {}
        for ids in self.labels.values():
            for tag in set(ids):
                self.width[tag] = self.width.get(tag, 0) + 1
        unknown = self.functions.keys() - {
            "decide", "regulate", "deposit", "admit", "order_due",
            "allocate", "rank_goods", "rank_orders", "price", "kind"}
        if unknown:
            raise ValueError(f"未知策略入口 {unknown}")

        self.custom = "allocate" in self.functions
        if self.custom and not callable(self.functions["allocate"]):
            raise ValueError("allocate 必须是可调用函数")

    def allocate(self, mi):
        return self.functions["allocate"](readonly(mi))

    def _subject(self, e):
        fn = self.functions.get("decide")
        if isinstance(fn, dict):
            candidates = fn.get("labels", {})
            tags = [t for t in self.labels.get(e, ()) if t in candidates]
            default = candidates[min(tags, key=lambda t: (self.width[t], t))] if tags else fn.get("default")
            fn = fn.get("entities", {}).get(e, default)
        return fn

    def noisy_entities(self, count):
        if not hasattr(self, "_noisy"):
            self._noisy = tuple(e for e in range(1, count)
                                if getattr(self._subject(e), "prng_use", False))
        return self._noisy

    def decide(self, e, tick, rows, orders, mi, gov, tax, draw):
        fn = self._subject(e)
        if fn is None:
            return DecideDecl()
        ledger = {g: dict(zip(k.STATE_NAMES, values)) for g, values in rows.items()}
        own = dict(entity_id=e, ledger=ledger, orders=orders, labels=self.labels.get(e, ()))
        return fn(DecisionCtx(tick, readonly(own), readonly(mi), readonly(dict(gov, tax_ratio=tax)), draw))

    def regulate(self, tick, mi, gov, tax):
        fn = self.functions.get("regulate")
        if fn is None:
            return RegulateDecl(tax, gov)
        return fn(DecisionCtx(tick, None, readonly(mi), readonly(dict(gov, tax_ratio=tax))))

    def deposit(self, listing):
        return self.functions["deposit"](readonly(listing))

    def admit(self, fill):
        return self.functions["admit"](readonly(fill))

    def price(self, a, b):
        return self.functions["price"](a, b)

    def _rank(self, key, ids):
        fn = self.functions.get(key)
        return ids if fn is None else fn(tuple(ids))

    def rank_goods(self, ids):
        return self._rank("rank_goods", ids)

    def rank_orders(self, ids):
        return self._rank("rank_orders", ids)

    def order_due(self, ids):
        return self._rank("order_due", ids)


class TickRunner:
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
        self.engine = k.Engine(view, self.policy, seed, version, self.labels, check)
        if log and not callable(self.policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        self.log = log

    def mount(self, strategies, version):
        policy = Policies(strategies, self.labels)
        if self.log and not callable(policy.functions.get("kind")):
            raise ValueError("启用日志须提供 kind 函数")
        moves = self.engine.mount(policy, version)
        self.policy = policy
        # 切换发生在下一轮首笔搬运之前，序号排在该轮 0 之前。
        self._log_moves(self.tick, moves, -len(moves))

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

    def _log_moves(self, tick, moves, start=0):
        if self.log:
            with Path(self.log).open("a", encoding="utf8") as stream:
                for seq, (template, good, src, dst, qty) in enumerate(moves, start):
                    kind = self.policy.functions["kind"](template)
                    row = dict(tick=tick, seq=seq, kind=kind, good_id=good,
                               src=src, dst=dst, qty=qty)
                    stream.write(json.dumps(row, ensure_ascii=False)+"\n")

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
        self.labels = json.loads(data)["labels"]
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
