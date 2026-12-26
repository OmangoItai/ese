"""单次运行、多种子实验和结果报告。"""
from hashlib import sha256
from pathlib import Path

from ese_kernel import STATE_NAMES

if __package__:
    from .move_log import replay
    from .snapshot_reader import bankruptcy_report, digest, ledger
    from .tick_runner import (TickRunner, build_world, decide, kernel, interrupt, terminate,
                              SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim)
else:
    from move_log import replay
    from snapshot_reader import bankruptcy_report, digest, ledger
    from tick_runner import (TickRunner, build_world, decide, kernel, interrupt, terminate,
                              SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim)


def run(*, seed, ticks, world, strategies, mode, runtime, log=False, default_log=None, version="1", check=False,
        macros=(), on_terminate=None, mi_period=1, mi_noise=0, gi_noise=0):
    if type(ticks) is not int or ticks < 0:
        raise ValueError("ticks 必须是非负整数")
    if log is True:
        raise ValueError("请指定 JSONL 路径")
    if runtime == "compiled":
        from ese.compiler.adapter import run_native
        if macros or on_terminate:
            raise ValueError("原生宏须随程序构建。原生日志和存档由原生程序写入")
        return run_native(strategies, world, mode=mode, ticks=ticks, seed=seed, version=version,
                          log=log, default_log=default_log, build_world=build_world,
                          mi_period=mi_period, mi_noise=mi_noise, gi_noise=gi_noise)
    path = Path(log) if log else None
    offset = path.stat().st_size if path and path.exists() else 0
    runner = TickRunner(world, strategies, mode=mode, runtime=runtime, seed=seed, version=version, log=path,
                        default_log=default_log, check=check, macros=macros, on_terminate=on_terminate,
                        mi_period=mi_period, mi_noise=mi_noise, gi_noise=gi_noise)
    start = runner.engine.snapshot()
    hashes = [digest(start)]
    end = start
    for _ in range(ticks):
        if runner.step() is None:
            break
        end = runner.engine.snapshot()
        hashes.append(digest(end))
    match = None
    if path:
        if not ticks:
            path.touch(exist_ok=True)
        match = replay(path, start, offset) == replay(path, start, offset) == ledger(end)
    inactive = bankruptcy_report(end)
    return dict(defaults=runner.defaults, bankrupt=inactive, seed=seed, ticks=len(hashes)-1, fingerprint=sha256(b"".join(hashes)).hexdigest(),
                state_hash=[h.hex() for h in hashes], replay_match=match)


def experiment(*, world, strategies, entry, alternatives, seeds, ticks, mode, runtime,
               mi_period=1, mi_noise=0, gi_noise=0):
    seeds = tuple(seeds)
    if len(set(seeds)) < 2:
        raise ValueError("实验需要多个不同种子")
    def group(variant):
        return [run(seed=seed, ticks=ticks, world=world, strategies=variant, mode=mode,
                    runtime=runtime, check=True, mi_period=mi_period, mi_noise=mi_noise,
                    gi_noise=gi_noise) for seed in seeds]

    if runtime == "compiled":
        from tempfile import TemporaryDirectory
        from ese.compiler import validate_config
        from ese.compiler.adapter import build_native
        from ese.compiler.experiment import variants

        validate_config(runtime=runtime, mode=mode)
        sources = variants(strategies, entry, alternatives)
        # Consume each binary before rebuilding in the same temporary Cargo project.
        with TemporaryDirectory() as folder:
            return {name: group(build_native(source, folder)) for name, source in sources.items()}
    return {name: group(dict(strategies, **{entry: fn})) for name, fn in alternatives.items()}
