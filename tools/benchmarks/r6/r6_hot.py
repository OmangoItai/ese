"""R6.1 在独立 Release 环境挂载热替换策略。"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ese"))
from ese_kernel import DEBUG_BUILD, R6Probe
from driver.tick_runner import TickRunner
from ese.loader import _CoreWorld
if __package__:
    from .r6_policy import Strategy
else:
    from r6_policy import Strategy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subjects", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--confirm-large", required=True, action="store_true")
    parser.add_argument("--smoke", choices=[3], type=int)
    args = parser.parse_args()
    if DEBUG_BUILD:
        raise RuntimeError("R6.1 需要 Release 内核")
    strategy = Strategy(args.subjects)
    log = R6Probe(args.output, args.subjects, bool(args.smoke), strategy)
    try:
        path = log.generate()
        # 使用 Loader 的文件入口，跳过与压测无关的离线编辑名册。
        loaded = _CoreWorld.load(path, seed=42, confirm_large=True).build(confirm_large=True)
        log.loaded(loaded.fingerprint)
        runner = TickRunner(loaded.world, strategy.strategies(), mode="market", runtime="hot",
                            version="R6.1", seed=42, reports=False, hashes=False,
                            mi_period=1, mi_noise=0, gi_noise=0, confirm_large=True)
        del loaded
        runner.policy._r6 = log
        log.ready(runner.engine)
        while (reason := log.stop()) is None:
            strategy.begin(runner.tick)
            log.begin()
            runner.step()
        runner.engine.verify()
    except Exception as exc:
        message = str(exc)
        if "timing_missing" in message:
            reason = "timing_missing"
        elif isinstance(exc, OverflowError) or "ID 溢出" in message or "轮次溢出" in message:
            reason = "number_overflow"
        else:
            reason = "assertion" if isinstance(exc, (ValueError, AssertionError)) else "process_error"
        log.end(reason, False, message)
        raise
    log.end(reason, True, None)


if __name__ == "__main__":
    main()
