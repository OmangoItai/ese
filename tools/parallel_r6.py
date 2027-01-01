"""在运行中的 R6.1 B 场旁单独启动 C。原队列只完成 A、B，C 不重跑。"""
import argparse
import json
import os
from pathlib import Path
import sys

if __package__:
    from . import r6_batch as batch, r6_single as single
else:
    import r6_batch as batch
    import r6_single as single


def read(path):
    return json.loads(path.read_bytes())


def prepare(root):
    queue = read(root / "batch.json")
    expected = [dict(runtime=r, N=n, target_ticks=t) for r, n, t in batch.FORMAL]
    if queue["scenes"] != expected:
        raise ValueError("原队列与本轮三场要求不符")
    rust = root / "rust/500000"
    start = read(rust / "start.json")
    versions = batch.inputs()
    if (any(start.get(k) != v for k, v in (versions["rust"] | expected[1]).items())
            or start["scene_index"] != 2 or start["smoke"] or start["seed"] != 42):
        raise ValueError("B 场版本、参数或启动文件已变化")
    if any((root / p).exists() for p in ("STOP", "scene-2.json", "parallel.json", "esey/500000",
                                         "rust/500000/watch.json", "rust/500000/STOP")):
        raise ValueError("B 已结束、已要求停止或 C 已安排")
    return queue["pid"], rust, versions["esey"]


def run(root):
    import _winapi as api

    pid, rust, hot = prepare(root)
    parent = api.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    try:
        if api.WaitForSingleObject(parent, 0) != api.WAIT_TIMEOUT:
            raise RuntimeError("原监护已退出")
        guard = single.guard
        # 本进程单独监护 C，较 B 提前停止。B 的 500 MiB 监护和目录都不变。
        guard.STOP = 1 << 30
        guard.POLL_MS = 10
        details = dict(supervisor_pid=os.getpid(), batch_pid=pid, parallel_with="rust/500000",
                       threshold_bytes=guard.STOP, poll_ms=guard.POLL_MS,
                       script_sha256=single.digest(Path(__file__)))
        # 原队列在 B 退出后、调度 C 前检查批次根目录。单场 STOP 才会通知计算进程。
        with (root / "STOP").open("x", encoding="utf-8") as flag:
            flag.write("C is handled by parallel_r6.py. Do not launch it again.\n")
        guard.write(root / "parallel.json", dict(start_utc=guard.utc(), **details))
        info = dict(hot, scene_index=3, target_ticks=3650, parallel=details)
        directory, summary = single.scene(root, 500_000, "esey", info)
        scene = {key: summary[key] for key in (
            "runtime", "N", "target_ticks", "reason", "last_timed_tick", "last_full_load_tick",
            "verified", "wall_ns", "mean_elapsed_ns", "stage", "peak_private_bytes",
            "peak_working_set_bytes", "min_available_bytes", "max_sample_gap_ns")}
        scene["completed"] = single.complete(summary)
        guard.write(root / "scene-3.json", scene)
        # 两份逐场记录均已落盘才读取共同前缀，保留原队列 result.json。
        api.WaitForSingleObject(parent, api.INFINITE)
        scenes = [read(root / f"scene-{i}.json") for i in (1, 2, 3)]
        comparison = single.compare(rust, directory)
        comparison.pop("esey_over_rust_elapsed", None)
        comparison["parallel"] = True
        comparison["timing_note"] = "两场部分时段并行，资源共享，仅核对共同满载轮，不能推断独占性能。"
        (directory / "compare.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2)
                                                + "\n", encoding="utf-8")
        complete = (all(s["completed"] for s in scenes) and comparison["comparable"]
                    and comparison["common_ticks"] == 3650)
        guard.write(root / "parallel-result.json", dict(stop_utc=guard.utc(), scenes=scenes,
                    completed=complete, common_ticks=comparison["common_ticks"], parallel=True))
        return 0 if scene["completed"] else 1
    finally:
        api.CloseHandle(parent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--confirm-large", required=True, action="store_true")
    args = parser.parse_args()
    sys.exit(run(args.output.resolve(strict=True)))
