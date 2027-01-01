"""R6.1 依次执行三场定轮压测。每场独立监护、核账和留证，绝不重试。"""
import argparse
import json
import os
from pathlib import Path
import sys

if __package__:
    from . import r6_build_bounded as bounded, r6_single as single
else:
    import r6_build_bounded as bounded
    import r6_single as single


FORMAL = (("rust", 5_000_000, 365), ("rust", 500_000, 3650), ("esey", 500_000, 3650))


def inputs():
    """只沿用旧场的内核和环境。两端计时来自本次新场次。"""
    hot = single.inputs(False)
    original = hot["build"]
    build = json.loads((bounded.BUILD / "build.json").read_bytes())
    if (build["profile"] != "release" or build["original_snapshot"] != original["snapshot"]
            or bounded.snapshot(build["sources"]) != build["snapshot"]
            or single.digest(bounded.NATIVE) != build["native_sha256"]):
        raise ValueError("定轮 Rust 程序与构建记录不符")
    for key, value in original["sources"].items():
        if key.startswith("ese/kernel/") and key != bounded.HOST and build["sources"].get(key) != value:
            raise ValueError(f"定轮 Rust 与原场内核不一致 {key}")
    return {"esey": hot, "rust": dict(hot, build=build)}


def run(output, smoke):
    jobs = FORMAL if smoke is None else (("rust", smoke, 2), ("esey", smoke, 2))
    versions = inputs()
    output.mkdir(parents=True, exist_ok=False)
    guard = single.guard
    guard.write(output / "batch.json", dict(
        pid=os.getpid(), start_utc=guard.utc(), command=[sys.executable, *sys.argv],
        threshold_bytes=guard.STOP, max_gap_ns=guard.MAX_GAP_NS,
        scenes=[dict(runtime=r, N=n, target_ticks=t) for r, n, t in jobs]))
    results = []
    for index, (runtime, n, target) in enumerate(jobs, 1):
        if (output / "STOP").exists():
            break
        # 长时间运行时，下一场开始前重新核对所有将载入的文件。
        if index > 1 and inputs() != versions:
            raise ValueError("批次运行期间构建或运行文件发生变化，停止后续场次")
        info = dict(versions[runtime], target_ticks=target, scene_index=index)
        directory, summary = single.scene(output, n, runtime, info,
                                          native=bounded.NATIVE if runtime == "rust" else None)
        result = {k: summary[k] for k in (
            "runtime", "N", "target_ticks", "reason", "last_timed_tick", "last_full_load_tick",
            "verified", "wall_ns", "mean_elapsed_ns", "stage", "peak_private_bytes",
            "peak_working_set_bytes", "min_available_bytes", "max_sample_gap_ns")}
        result["completed"] = single.complete(summary)
        results.append(result)
        guard.write(output / f"scene-{index}.json", result)
        if summary["reason"] == "manual" and summary["exit_code"] != 0:
            break  # 监护程序被中断。单场 STOP 正常核账退出时仍可继续。
    comparison = None
    if len(results) == len(jobs):
        comparison = single.compare(output / "rust" / str(n), directory)
        print("common_ticks", comparison["common_ticks"], comparison["reasons"], flush=True)
    complete = (comparison is not None and comparison["comparable"]
                and comparison["common_ticks"] == jobs[-1][2] and all(r["completed"] for r in results))
    guard.write(output / "result.json", dict(stop_utc=guard.utc(), scenes=results, completed=complete,
                                             common_ticks=comparison and comparison["common_ticks"]))
    return 0 if complete else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    runs = parser.add_mutually_exclusive_group(required=True)
    runs.add_argument("--smoke", type=int, choices=(200, 5000))
    runs.add_argument("--formal", action="store_true")
    parser.add_argument("--confirm-large", required=True, action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt":
        parser.error("R6.1 监护需要 Windows")
    return run(args.output.resolve(), args.smoke)


if __name__ == "__main__":
    sys.exit(main())
