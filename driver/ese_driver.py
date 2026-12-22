"""可复现实验与 JSONL 账务重放。"""
from hashlib import sha256
import json
from pathlib import Path
if __package__:
    from .tick_runner import TickRunner
else:
    from tick_runner import TickRunner
from ese_kernel import STATE_NAMES


def digest(snapshot):
    return sha256(snapshot.encode()).digest()


def ledger(snapshot):
    balances = {}
    for e, slots in enumerate(json.loads(snapshot)["ledger"]["rows"]):
        for slot in slots:
            for state, qty in zip(STATE_NAMES, slot["bal"]):
                if qty:
                    balances[e, state, slot["good_id"]] = qty
    return balances


def replay(path, initial, offset=0):
    """从起始快照和只追加的流水重建各格余额。"""
    balances = ledger(initial)
    with Path(path).open("rb") as stream:
        stream.seek(offset)
        previous = None
        for line in stream:
            row = json.loads(line)
            pos = row["tick"], row["seq"]
            if previous is not None and pos <= previous:
                raise ValueError("流水顺序错误")
            previous = pos
            qty = row["qty"]
            if type(qty) is not int or qty <= 0:
                raise ValueError("非法流水数量")
            for field, delta in (("src", -qty), ("dst", qty)):
                e, state = row[field]
                key = e, state, row["good_id"]
                value = balances.get(key, 0) + delta
                if value < 0 or state not in STATE_NAMES:
                    raise ValueError(f"流水与初值不符 {key}")
                if value:
                    balances[key] = value
                else:
                    balances.pop(key, None)
    return balances


def run(*, seed, ticks, world, strategies, log=False, version="1", check=False):
    if type(ticks) is not int or ticks < 0:
        raise ValueError("ticks 必须是非负整数")
    if log is True:
        raise ValueError("请指定 JSONL 路径")
    path = Path(log) if log else None
    offset = path.stat().st_size if path and path.exists() else 0
    runner = TickRunner(world, strategies, seed=seed, version=version, log=path, check=check)
    start = runner.engine.snapshot()
    hashes = [digest(start)]
    end = start
    for _ in range(ticks):
        runner.step()
        end = runner.engine.snapshot()
        hashes.append(digest(end))
    match = None
    if path:
        if not ticks:
            path.touch(exist_ok=True)
        match = replay(path, start, offset) == replay(path, start, offset) == ledger(end)
    return dict(seed=seed, ticks=ticks, fingerprint=sha256(b"".join(hashes)).hexdigest(),
                state_hash=[h.hex() for h in hashes], replay_match=match)


def experiment(*, world, strategies, entry, alternatives, seeds, ticks):
    seeds = tuple(seeds)
    if len(set(seeds)) < 2:
        raise ValueError("实验需要多个不同种子")
    reports = {}
    for label, fn in alternatives.items():
        variant = dict(strategies, **{entry: fn})
        reports[label] = [run(seed=seed, ticks=ticks, world=world, strategies=variant,
                              check=True) for seed in seeds]
    return reports
