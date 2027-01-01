"""R6.1 esey 热替换工作进程，仅在独立监护下启动。"""
import argparse
from hashlib import file_digest
import json
import mmap
import os
from pathlib import Path
import sys
from time import perf_counter_ns
from unittest.mock import patch
import warnings


ROOT = Path(__file__).resolve().parents[3]
MAX_TICKS = 2**32 - 2


def target_ticks(start):
    if "target_ticks" not in start:
        return 3 if start["smoke"] else MAX_TICKS
    target = start["target_ticks"]
    allowed = (1, 2, 3) if start["smoke"] else (3650,)
    if type(target) is not int or target not in allowed:
        raise ValueError(f"esey 场次目标轮数须为 {allowed}")
    return target


def execute(folder, start, confirmed):
    # 隔离解释器只装原场的 Release 扩展。两层 Python 包从登记过的源码加载。
    package = start["ese_source"]
    if package not in ("ese", "build/r6/reference/ese"):
        raise ValueError("未知的 ESE 对照目录")
    sys.path[:0] = [str(ROOT / package), str(folder / "framework.zip/esey/src"), str(ROOT)]
    import ese_kernel
    from ese.loader import World
    import esey.experiment as api
    from tools.benchmarks.r6.r6_esey_policy import Strategy

    extension = Path(ese_kernel.ese_kernel.__file__).resolve()
    with extension.open("rb") as stream:
        if ese_kernel.DEBUG_BUILD or file_digest(stream, "sha256").hexdigest() != start["extension_sha256"]:
            raise RuntimeError("与第 2 场配套的 Release 扩展不符")
    n, smoke = start["N"], start["smoke"]
    target = target_ticks(start)
    strategy = Strategy(n)
    log = ese_kernel.R6Probe(folder, n, smoke, strategy)
    runner = reason = None

    class MeasuredRunner(api.TickRunner):
        """只在本进程接上原场的提交观测点。调用次数与执行顺序由 esey 控制。"""
        def __init__(self, *args, **options):
            nonlocal runner
            if runner is not None or options.get("units") != "actual":
                raise ValueError("必须单次启动并使用实际值")
            super().__init__(*args, confirm_large=confirmed, **options)
            if self.hashes or self.reports or self.log or self.checkpoint or self.default_log:
                raise ValueError("R6.1 必须关闭报告、流水、摘要及周期存档")
            runner = self
            self.policy._r6 = log
            log.ready(self.engine)
            with (folder / "ready.json").open("x", encoding="utf-8") as stream:
                json.dump(dict(pid=os.getpid(), startup_ns=perf_counter_ns() - start["clock_ns"],
                               target=target, units=options["units"], confirm_large=confirmed), stream)

        def step(self):
            nonlocal reason
            reason = log.stop()
            if reason is None:
                strategy.begin(self.tick)
                log.begin()
            return super().step()

    try:
        path = log.generate()
        # 仅在 200 主体的验收场调低预警门槛，实际触发载入和引擎启动两次确认。
        warning = {"warning_bytes": 1} if smoke and n == 200 else {}
        with warnings.catch_warnings():
            warnings.simplefilter("always", ResourceWarning)
            world = World.load(path, seed=42, confirm_large=confirmed, **warning)
            fingerprint = world.build(confirm_large=confirmed).fingerprint
            log.loaded(fingerprint)
            if fingerprint != start["expected_fingerprint"]:
                raise ValueError("初态指纹与 Rust 对照不符")
            experiment = strategy.experiment(world)
            del world

            @experiment.ese
            def stop_at_boundary(control, ctx):
                if reason is not None:
                    control.stop()

            with patch.object(api, "TickRunner", MeasuredRunner):
                result = experiment.run(target, seed=42, runtime="hot", reports=False, log=None)
        if runner is None or result.ticks != runner.completed or result.tick != result.ticks + 1:
            raise ValueError("实验轮次或观测入口不符")
        if reason is None:
            if result.status != "completed" or result.ticks != target:
                raise ValueError(f"实验意外结束 {result.status}")
            if "target_ticks" in start:
                # 定轮由 Experiment.run 自然结束，原版探针仅在自身触发停止时发布核账阶段。
                reason = "target"
                with (folder / "phase.txt").open("r+b") as stream, mmap.mmap(stream.fileno(), 0) as phase:
                    phase[:] = b"verify".ljust(len(phase))
            else:
                reason = log.stop()
                if reason != ("smoke" if smoke else "number_overflow"):
                    raise ValueError("轮次终点与内核记录不符")
        elif reason != "manual" or result.status != "terminated":
            raise ValueError("人工停止状态与内核记录不符")
        runner.engine.verify()
    except Exception as exc:
        message = str(exc)
        if "timing_missing" in message:
            cause = "timing_missing"
        elif isinstance(exc, OverflowError) or "ID 溢出" in message or "轮次溢出" in message:
            cause = "number_overflow"
        elif isinstance(exc, (ValueError, AssertionError)):
            cause = "assertion"
        else:
            cause = "process_error"
        log.end(cause, False, message)
        raise
    log.end(reason, True, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-large", action="store_true", required=True)
    args = parser.parse_args()
    start = json.loads((args.output / "start.json").read_bytes())
    if (start["runtime"] != "esey" or start["seed"] != 42 or
            start["N"] not in ((200, 5000) if start["smoke"] else (500_000,))):
        parser.error("需要 50 万主体 esey 或小世界的监护记录")
    execute(args.output, start, args.confirm_large)


if __name__ == "__main__":
    main()
