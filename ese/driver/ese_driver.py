"""单次运行、多种子实验和结果报告。"""
from pathlib import Path

from ese_kernel import STATE_NAMES

if __package__:
    from .move_log import replay
    from .snapshot_reader import bankruptcy_report, digest, ledger
    from .tick_runner import (TickRunner, RunControl, ControlError, build_world, decide, kernel, interrupt, terminate,
                              SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim)
else:
    from move_log import replay
    from snapshot_reader import bankruptcy_report, digest, ledger
    from tick_runner import (TickRunner, RunControl, ControlError, build_world, decide, kernel, interrupt, terminate,
                              SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim)


def run(*, seed, ticks, world, strategies, mode, runtime, log=False, default_log=None, version="1", check=False,
        macros=(), on_terminate=None, mi_period=1, mi_noise=0, gi_noise=0, hashes=None, reports=None,
        report_log=None, checkpoint=None, checkpoint_every=0, units="storage", interactive=False):
    if type(interactive) is not bool:
        raise ValueError("interactive 必须为 bool")
    output = dict(hashes=hashes, reports=reports, report_log=report_log, units=units,
                  checkpoint=checkpoint, checkpoint_every=checkpoint_every)
    if type(ticks) is not int or not 0 <= ticks < 2**32:
        raise ValueError("ticks 必须是非负整数")
    if log is True:
        raise ValueError("请指定 JSONL 路径")
    if runtime == "compiled":
        from ese.compiler.adapter import run_native
        if macros or on_terminate:
            raise ValueError("原生宏须随程序构建。原生日志和存档由原生程序写入")
        if interactive:
            if __package__:
                from .native_control import NativeControl
            else:
                from native_control import NativeControl
            output["control"] = NativeControl
        return run_native(strategies, world, mode=mode, ticks=ticks, seed=seed, version=version,
                          log=log, default_log=default_log, build_world=build_world,
                          mi_period=mi_period, mi_noise=mi_noise, gi_noise=gi_noise, **output)
    path = Path(log) if log else None
    offset = path.stat().st_size if path and path.exists() else 0
    runner = TickRunner(world, strategies, mode=mode, runtime=runtime, seed=seed, version=version, log=path,
                        default_log=default_log, check=check, macros=macros, on_terminate=on_terminate,
                        mi_period=mi_period, mi_noise=mi_noise, gi_noise=gi_noise, **output)
    if interactive:
        return runner.run(ticks, interactive=True)
    start = runner.engine.snapshot() if path else None
    runner._include_moves = True
    details = runner.run(ticks)
    match = None
    if path:
        path.touch(exist_ok=True)
        match = replay(path, start, offset) == replay(path, start, offset) == ledger(runner.engine.snapshot())
    return dict(defaults=runner.defaults, bankrupt=runner.engine.bankrupt(), seed=seed,
                ticks=runner.completed, fingerprint=runner.fingerprint, reports=details,
                state_hash=runner.state_hash, replay_match=match)


def experiment(*, world, strategies, entry, alternatives, seeds, ticks, mode, runtime,
               mi_period=1, mi_noise=0, gi_noise=0, units="storage", debug=False):
    if type(debug) is not bool:
        raise TypeError("debug 须为 bool")
    if debug and runtime != "compiled":
        raise ValueError("debug=True 仅适用于 compiled")
    seeds = tuple(seeds)
    if len(set(seeds)) < 2:
        raise ValueError("实验需要多个不同种子")
    def group(variant):
        return [run(seed=seed, ticks=ticks, world=world, strategies=variant, mode=mode,
                    runtime=runtime, check=True, hashes=True, reports=True, mi_period=mi_period, mi_noise=mi_noise,
                    gi_noise=gi_noise, units=units) for seed in seeds]

    if runtime == "compiled":
        from tempfile import TemporaryDirectory
        from ese.compiler import validate_config
        from ese.compiler.adapter import build_native
        from ese.compiler.experiment import variants

        validate_config(runtime=runtime, mode=mode)
        sources = variants(strategies, entry, alternatives)
        # Consume each binary before rebuilding in the same temporary Cargo project.
        with TemporaryDirectory() as folder:
            return {name: group(build_native(source, folder, debug=debug))
                    for name, source in sources.items()}
    return {name: group(dict(strategies, **{entry: fn})) for name, fn in alternatives.items()}
