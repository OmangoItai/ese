"""单次运行、多种子实验和结果报告。"""
from hashlib import sha256
from pathlib import Path

from ese_kernel import STATE_NAMES, kernel

if __package__:
    from .move_log import replay
    from .snapshot_reader import bankruptcy_report, digest, ledger
    from .tick_runner import TickRunner, decide
else:
    from move_log import replay
    from snapshot_reader import bankruptcy_report, digest, ledger
    from tick_runner import TickRunner, decide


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
    inactive = bankruptcy_report(end)
    return dict(bankrupt=inactive, seed=seed, ticks=ticks, fingerprint=sha256(b"".join(hashes)).hexdigest(),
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
