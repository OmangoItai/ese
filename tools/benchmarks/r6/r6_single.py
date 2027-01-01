"""R6.1 独立单场监护。此命令只做三轮小世界验证，定轮批次由 r6_batch.py 调度。"""
import argparse
from functools import cache
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tomllib
from zipfile import ZipFile

if __package__:
    from . import r6_watch as guard
    from .r6_compare import compare, BOUNDARY
    from .r6_report import summarize
else:
    import r6_watch as guard
    from r6_compare import compare, BOUNDARY
    from r6_report import summarize

ROOT = Path(__file__).resolve().parents[3]
ORIGINAL = ROOT / "reports/r6-1/rust/500000"
FRAMEWORK = ROOT / "reports/r6-batch/esey/500000/start.json"
REFERENCE = ROOT / "build/r6/reference"
REVISION = "91e8e78de4b6398bd80a1b8a46a0aaa4d7c00635"
PYTHON = ROOT / "build/r6/venv/Scripts/python.exe"
EXTENSION = "build/r6/venv/Lib/site-packages/ese_kernel/ese_kernel.pyd"
NATIVE = ROOT / "ese/kernel/target/release/examples/r6.exe"
SCRIPT = Path(__file__).resolve().with_name("r6_esey.py")
WORLDS = {200: "fnv1a64:1885f20787067869", 5000: "fnv1a64:95d8a093694461e0",
          500_000: "fnv1a64:96ca6ddb6b3c5630", 5_000_000: "fnv1a64:57b77d0b5671807c"}


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@cache
def framework_archive():
    """只取当年 C 场的框架、配置与锁。Windows 上也按 Git 中的 LF 字节对照原场。"""
    return subprocess.check_output([
        "git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=zip",
        REVISION, "esey/src", "ese/pyproject.toml", "esey/pyproject.toml", "uv.lock",
    ], cwd=ROOT)


def inputs(smoke):
    """核对已归档的第 2 场二进制，区分当时编入的源码与本场实际加载的 Python 文件。"""
    build = json.loads((ORIGINAL / "start.json").read_bytes())["build"]
    sources = build["sources"]
    if (build["profile"] != "release" or
            sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest() != build["snapshot"]):
        raise ValueError("第 2 场的构建记录不完整")
    # 不重编当前工作树。第 2 场之后主内核已更改，两个程序的指纹以原场记录为准。
    for file in (k for k in sources if k.startswith(("ese/driver/", "ese/ese/"))):
        if digest(REFERENCE / file) != sources[file]:
            raise ValueError(f"与第 2 场交付不一致 {file}")
    if digest(ROOT / EXTENSION) != sources[EXTENSION]:
        raise ValueError("原版 Release 扩展不符")
    if smoke and digest(NATIVE) != build["native_sha256"]:
        raise ValueError("原版 Rust 对照程序不符")
    original = json.loads(FRAMEWORK.read_bytes())
    runtime = original["runtime_sources"]
    if (original["build"]["snapshot"] != build["snapshot"]
            or digest(PYTHON) != runtime[PYTHON.relative_to(ROOT).as_posix()]):
        raise ValueError("C 场与第 2 场版本或解释器不符")
    expected = {k: v for k, v in runtime.items() if k.startswith("esey/src/")}
    expected.update({f"{name}/pyproject.toml": runtime[f"{name}/pyproject.toml"] for name in ("ese", "esey")})
    expected["uv.lock"] = sources["uv.lock"]
    with ZipFile(BytesIO(framework_archive())) as archive:
        actual = {k: sha256(archive.read(k)).hexdigest() for k in archive.namelist() if not k.endswith("/")}
        if actual != expected:
            raise ValueError("C 场框架、分发配置或原版锁不符")
        versions = {name: tomllib.loads(archive.read(f"{name}/pyproject.toml").decode())["project"]["version"]
                    for name in ("ese", "esey")}
    files = [PYTHON, *SCRIPT.parent.glob("r6_*.py"), ROOT / "tools/limited_run.py"]
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(files)}
    return dict(build=build, versions=versions, runtime_sources=hashes | actual, esey_revision=REVISION,
                ese_source=(REFERENCE / "ese").relative_to(ROOT).as_posix(),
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
    if runtime == "esey":
        (directory / "framework.zip").write_bytes(framework_archive())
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
