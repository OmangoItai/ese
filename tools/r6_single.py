"""R6.1 独立单场监护。此命令只做三轮小世界验证，定轮批次由 r6_batch.py 调度。"""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import sys
import tomllib

if __package__:
    from . import r6_watch as guard
    from .r6_compare import compare, BOUNDARY
    from .r6_report import summarize
else:
    import r6_watch as guard
    from r6_compare import compare, BOUNDARY
    from r6_report import summarize

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "reports/r6-1/rust/500000"
PYTHON = ROOT / "build/r6/venv/Scripts/python.exe"
EXTENSION = "build/r6/venv/Lib/site-packages/ese_kernel/ese_kernel.pyd"
NATIVE = ROOT / "ese/kernel/target/release/examples/r6.exe"
SCRIPT = ROOT / "tools/r6_esey.py"
WORLDS = {200: "fnv1a64:1885f20787067869", 5000: "fnv1a64:95d8a093694461e0",
          500_000: "fnv1a64:96ca6ddb6b3c5630", 5_000_000: "fnv1a64:57b77d0b5671807c"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def inputs(smoke):
    """核对已归档的第 2 场二进制，区分当时编入的源码与本场实际加载的 Python 文件。"""
    build = json.loads((ORIGINAL / "start.json").read_bytes())["build"]
    sources = build["sources"]
    if (build["profile"] != "release" or
            sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest() != build["snapshot"]):
        raise ValueError("第 2 场的构建记录不完整")
    # 不重编当前工作树。第 2 场之后主内核已更改，两个程序的指纹以原场记录为准。
    # 编译器和驱动可独立更新。归档和工作树只选一份，逐文件对照原场指纹。
    reference = ROOT / "build/r6/reference"
    source_root = reference if reference.is_dir() else ROOT
    required = [EXTENSION, "uv.lock", *(k for k in sources if k.startswith(("ese/driver/", "ese/ese/")))]
    for file in required:
        root = source_root if file.startswith("ese/") else ROOT
        if digest(root / file) != sources[file]:
            raise ValueError(f"与第 2 场交付不一致 {file}")
    if smoke and digest(NATIVE) != build["native_sha256"]:
        raise ValueError("原版 Rust 对照程序不符")
    files = [PYTHON, *ROOT.glob("esey/src/esey/**/*.py"), *ROOT.glob("tools/r6_*.py"),
             ROOT / "tools/limited_run.py", ROOT / "ese/pyproject.toml", ROOT / "esey/pyproject.toml"]
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}
    versions = {}
    for name in ("ese", "esey"):
        with (ROOT / name / "pyproject.toml").open("rb") as project:
            versions[name] = tomllib.load(project)["project"]["version"]
    return dict(build=build, versions=versions, runtime_sources=hashes,
                ese_source=(source_root / "ese").relative_to(ROOT).as_posix(),
                extension_sha256=sources[EXTENSION])


def command(directory, n, runtime):
    if runtime == "rust" and n in (200, 5000):
        return [str(NATIVE), "--output", str(directory), "--subjects", str(n),
                "--confirm-large", "--smoke", "3"]
    if runtime != "esey" or n not in (200, 5000, 500_000):
        raise ValueError("仅支持 50 万主体 esey 及指定的小世界")
    return [str(PYTHON), "-I", "-B", "-X", "utf8", str(SCRIPT),
            "--output", str(directory), "--confirm-large"]


def scene(output, n, runtime, info, *, native=None):
    directory = output / runtime / str(n)
    smoke = n in (200, 5000)
    if native is not None:
        if runtime != "rust" or n not in WORLDS:
            raise ValueError("定轮原生程序仅用于 Rust 场")
        cmd = [str(native), "--output", str(directory), "--subjects", str(n), "--confirm-large"]
        if smoke:
            cmd += ["--smoke", "3"]
        cmd += ["--ticks", str(info["target_ticks"])]
    else:
        cmd = command(directory, n, runtime)
    directory.mkdir(parents=True)
    start = dict(runtime=runtime, smoke=smoke, N=n, H=n-n//6, F=n//6, seed=42,
                 command=cmd, supervisor=[sys.executable, *sys.argv],
                 timing_boundary=BOUNDARY, expected_fingerprint=WORLDS[n],
                 mode="market", strategy_runtime="hot" if runtime == "esey" else "native",
                 entry="esey.Experiment.run" if runtime == "esey" else "State.advance",
                 platform=platform.platform(), architecture=platform.machine(), **info)
    print(guard.utc(), "start", directory, flush=True)
    with guard.suspended(cmd, directory) as child:
        guard.watch(child, directory, start)
    summary = summarize(directory)
    print(guard.utc(), runtime, summary["reason"], "ticks", summary["last_timed_tick"],
          "verified", summary["verified"], "error", summary["error"], flush=True)
    return directory, summary


def complete(summary):
    n = summary["N"]
    ticks = summary["last_timed_tick"]
    if summary.get("target_ticks") is not None:
        if ticks != summary["target_ticks"] or summary["reason"] != "target":
            return False
    elif summary["smoke"]:
        if ticks != 3 or summary["reason"] != "smoke":
            return False
    elif summary["reason"] != "manual":
        return False
    return (summary["verified"] and not summary["tick_error"] and not summary.get("stage_error")
            and not summary["error"] and not summary["peak_error"]
            and 0 <= summary["max_sample_gap_ns"] <= guard.MAX_GAP_NS
            and ticks == summary["last_full_load_tick"] and summary["fingerprint"] == WORLDS[n]
            and (summary["runtime"] != "esey" or 0 < (summary.get("startup_ns") or 0) < summary["wall_ns"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--smoke", type=int, choices=(200, 5000), required=True)
    parser.add_argument("--confirm-large", required=True, action="store_true")
    args = parser.parse_args(argv)
    if os.name != "nt":
        parser.error("R6.1 监护需要 Windows")
    output = args.output.resolve()
    n = args.smoke
    info = inputs(True)
    output.mkdir(parents=True, exist_ok=False)
    reference, summary = scene(output, n, "rust", info)
    if not complete(summary):
        return 1
    directory, summary = scene(output, n, "esey", info)
    comparison = compare(reference, directory)
    print("common_ticks", comparison["common_ticks"], comparison["reasons"], flush=True)
    return int(not (complete(summary) and comparison["comparable"]
                    and comparison["common_ticks"] == 3))


if __name__ == "__main__":
    sys.exit(main())
