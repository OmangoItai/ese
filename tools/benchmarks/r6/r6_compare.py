"""R6.1 只比较 Rust 与 esey 热替换从第 1 轮起共同完成的连续满载轮。"""
from contextlib import closing
from hashlib import sha256
import json
from math import isclose
from pathlib import Path

if __package__:
    from .r6_report import MEMORY, TRADES, records
else:
    from r6_report import MEMORY, TRADES, records


BOUNDARY = "P0..State.advance.return"
# 第 2 场和最终版小世界的 start.json 没有 timing_boundary。只认已查过的计量入口。
LEGACY = {
    "ese/kernel/examples/r6/main.rs": "bf56e2087563828106c44e63e9eab02dcb1a457219e7900b2ae38548a494183c",
    "ese/kernel/examples/r6/record.rs": "1528ea445e3cc653c3f892cc54d8d495380640ec548e8cec096091cb1de20142",
}


def _expected(n, t):
    """35 项业务计数，另核对 tick 和 full_load。按计划独立推导，防止两边同时少记。"""
    f, h, old = n // 6, n - n // 6, int(t > 1)
    return dict(cancellations=old*n, completed=f, debts_created=n, decisions=n, defaults=0,
                delivered=n, delivered_past=0, expired=0, goods_admitted=n, goods_matches=n,
                goods_orders=2*n, goods_trades=n, goods_volume=n, hired=4*h, in_transit=0,
                labor_admitted=h, labor_matches=h, labor_orders=n, labor_trades=h, laid_off=old*4*h,
                lent=n, loan_matches=n, loan_orders=2*n, loan_trades=n, loans_admitted=n,
                moves=(3+old)*n, occupied=0, open_orders=n, outstanding=n, overdue=0,
                production=f, proposed=2*n+h, rejected=0, repaid=old*n, skipped=0)


def _scene(path, runtime, issues):
    """从单场汇总取整场数据。前置条件另查 start 和 ready 记录。"""
    def metadata(name):
        try:
            value = json.loads((path / name).read_bytes())
            if isinstance(value, dict):
                return value
        except (OSError, ValueError):
            pass
        issues.append(f"{runtime}: missing or invalid {name}")
        return {}

    summary, start = metadata("summary.json"), metadata("start.json")
    build = start["build"] if isinstance(start.get("build"), dict) else {}
    sources = build["sources"] if isinstance(build.get("sources"), dict) else {}
    kernel = {k: v for k, v in sources.items() if k.startswith("ese/kernel/src/")
              or k in ("ese/kernel/Cargo.lock", "ese/kernel/Cargo.toml")}
    required = ("ese/kernel/src/runtime/tick.rs", "ese/kernel/Cargo.lock", "ese/kernel/Cargo.toml")
    if not all(k in kernel for k in required) or not all(isinstance(v, str) and v for v in kernel.values()):
        issues.append(f"{runtime}: incomplete kernel sources")
    boundary = start.get("timing_boundary")
    if runtime == "rust" and "timing_boundary" not in start and all(sources.get(k) == v for k, v in LEGACY.items()):
        boundary = BOUNDARY
    if boundary != BOUNDARY:
        issues.append(f"{runtime}: timing_boundary")
    if build.get("profile") != "release":
        issues.append(f"{runtime}: release required")
    if start.get("runtime") != runtime or start.get("seed") != 42:
        issues.append(f"{runtime}: runtime or seed")
    n, smoke = start.get("N"), start.get("smoke")
    if (type(smoke) is not bool or type(n) is not int
            or not (14 <= n < 50_000 and n % 6 == 2 if smoke else n == 500_000)
            or start.get("F") != n // 6 or start.get("H") != n - n // 6):
        issues.append(f"{runtime}: invalid workload")
    for key in ("runtime", "N", "H", "F", "seed", "smoke"):
        if summary.get(key) != start.get(key):
            issues.append(f"{runtime}: inconsistent {key}")
    ready = {}
    try:
        for row in records(path / "stages.jsonl"):
            if row.get("stage") == "ready":
                if ready:
                    raise ValueError("duplicate ready")
                ready = row
    except (ValueError, OSError):
        issues.append(f"{runtime}: invalid stages.jsonl")
    fp = ready.get("fingerprint")
    if (not fp or fp != summary.get("fingerprint") or ready.get("seed") != 42
            or (not smoke and fp != "fnv1a64:96ca6ddb6b3c5630")):
        issues.append(f"{runtime}: missing or inconsistent ready fingerprint/seed")
    b0 = ready.get("private_bytes")
    if type(b0) is not int or b0 < 0 or b0 != summary.get("initial_private_bytes"):
        issues.append(f"{runtime}: initial_private_bytes")
    result = {k: summary.get(k) for k in (
        "N", "H", "F", "seed", "smoke", "fingerprint", "initial_private_bytes", "wall_ns",
        "last_timed_tick", "last_full_load_tick", "cumulative_ns", "reason", "stage", "verified",
        "peak_private_bytes", "peak_working_set_bytes", "min_available_bytes", "trigger_available_bytes",
        "tick_error", "error", "exit_code", "peak_job_bytes", "peak_error", "max_sample_gap_ns")}
    result.update(directory=str(path), timing_boundary=boundary, profile=build.get("profile"),
                  kernel_sha256=sha256(json.dumps(kernel, sort_keys=True).encode()).hexdigest(),
                  startup_ns=summary.get("startup_ns", ready.get("startup_ns")),
                  build_ns=build.get("build_ns"))
    # 旧场未采集独立启动耗时。非计时部分还含逐轮核账、写盘和收尾。
    wall, elapsed = result["wall_ns"], result["cumulative_ns"]
    result["outside_ticks_ns"] = wall - elapsed if type(wall) is int and type(elapsed) is int else None
    timed, full = result["last_timed_tick"], result["last_full_load_tick"]
    if type(timed) is not int or type(full) is not int or not 0 <= full <= timed:
        issues.append(f"{runtime}: invalid tick range")
    return result


def _check(row, scene, t, expected, elapsed, previous):
    """返回首项不一致的字段。两条记录均须满足同一组断言。"""
    if type(row.get("tick")) is not int or row["tick"] != t:
        return "tick"
    if row.get("full_load") is not True:
        return "full_load"
    for k, value in expected.items():
        if type(row.get(k)) is not int or row[k] != value:
            return k
    ns = row.get("elapsed_ns")
    if type(ns) is not int or ns <= 0 or row.get("cumulative_ns") != elapsed + ns:
        return "timing"
    for rate, k in zip(("goods_per_s", "loans_per_s", "labor_per_s"), TRADES):
        if type(row.get(rate)) not in (int, float) or not isclose(row[rate], row[k]*1e9/ns, rel_tol=1e-12):
            return rate
    for key in MEMORY:
        if type(row.get(key)) is not int or row[key] < 0:
            return key
    if row.get("delta_bytes") != row["private_bytes"] - previous:
        return "delta_bytes"
    if row.get("growth_bytes") != row["private_bytes"] - scene["initial_private_bytes"]:
        return "growth_bytes"
    return None


def check_reference(reference: Path):
    """正式启动前只读核对第 2 场。旧场轮数只用于核对文件，不传给实验。"""
    issues = []
    scene = _scene(reference, "rust", issues)
    if (issues or scene["smoke"] or not scene["verified"] or scene["tick_error"]
            or scene["last_full_load_tick"] != scene["last_timed_tick"]):
        raise ValueError(f"第 2 场参考记录不完整 {issues}")
    elapsed = count = 0
    previous = scene["initial_private_bytes"]
    for count, row in enumerate(records(reference / "ticks.jsonl"), 1):
        bad = _check(row, scene, count, _expected(scene["N"], count), elapsed, previous)
        if bad:
            raise ValueError(f"第 2 场第 {count} 轮记录不符 {bad}")
        elapsed += row["elapsed_ns"]
        previous = row["private_bytes"]
    if not count or count != scene["last_full_load_tick"] or elapsed != scene["cumulative_ns"]:
        raise ValueError("第 2 场逐轮记录与汇总不符")
    return count


def compare(reference: Path, directory: Path) -> dict:
    """两场先各自完成 r6_report.summarize。仅向新场写 compare.json。"""
    if reference.resolve() == directory.resolve():
        raise ValueError("新场与参考场不能共用目录")
    issues = []
    scenes = {k: _scene(path, k, issues) for k, path in (("rust", reference), ("esey", directory))}
    left, right = scenes.values()
    for key in ("N", "smoke", "fingerprint", "kernel_sha256"):
        if left[key] != right[key]:
            issues.append(f"mismatch: {key}")
    totals = dict.fromkeys(TRADES, 0)
    times = dict.fromkeys(scenes, 0)
    private = {k: v["initial_private_bytes"] for k, v in scenes.items()}
    common = 0
    if not issues:
        # 按最后完整轮取交集，不提前读取另一端多出的轮或截断末行。
        limit = min(left["last_full_load_tick"], right["last_full_load_tick"])
        with closing(records(reference / "ticks.jsonl")) as a, closing(records(directory / "ticks.jsonl")) as b:
            for t in range(1, limit + 1):
                expected = _expected(left["N"], t)
                rows = {}
                for name, stream in (("rust", a), ("esey", b)):
                    try:
                        rows[name] = next(stream)
                        bad = _check(rows[name], scenes[name], t, expected, times[name], private[name])
                    except (OSError, ValueError, StopIteration) as exc:
                        bad = str(exc) or "missing row"
                    if bad:
                        issues.append(f"{name}: tick {t}: {bad}")
                if issues:
                    break
                common = t
                for name, row in rows.items():
                    times[name] += row["elapsed_ns"]
                    private[name] = row["private_bytes"]
                for key in TRADES:
                    totals[key] += rows["rust"][key]
    # 失败前的连续记录仍可追溯。只有监护强停可留下未换行的末条及未核的末态。
    for name, scene in scenes.items():
        if scene["last_timed_tick"] != scene["last_full_load_tick"]:
            issues.append(f"{name}: load failed after tick {scene['last_full_load_tick']}")
        reason, error = scene["reason"], scene["tick_error"]
        interrupted = reason in ("memory", "manual") and not scene["verified"] and scene["exit_code"] != 0
        if scene["peak_error"] or (scene["max_sample_gap_ns"] or 0) > 200_000_000:
            issues.append(f"{name}: monitoring")
        if error and not (interrupted and error == "truncated"):
            issues.append(f"{name}: {error}")
        if not interrupted and (not scene["verified"] or scene["error"]):
            issues.append(f"{name}: {reason or 'unknown stop'}")
    if not common:
        issues.append("no common verified ticks")
    result = dict(comparable=not issues, reasons=issues, common_ticks=common, totals=totals, **scenes)
    if common:
        for name, scene in scenes.items():
            scene["common"] = dict(cumulative_ns=times[name], mean_elapsed_ns=times[name]/common,
                                   mean_per_s={k: v*1e9/times[name] for k, v in totals.items()},
                                   last_private_bytes=private[name])
    if result["comparable"]:
        result["esey_over_rust_elapsed"] = times["esey"] / times["rust"]
    (directory / "compare.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result
