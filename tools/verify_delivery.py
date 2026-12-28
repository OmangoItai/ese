"""Build and validate a fresh export of the Git index. Does not stage or commit."""
from __future__ import annotations

import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MODELS = ("small", "agrarian", "industrial", "modern-industrial")
DIAGRAMS = ("architecture", "compiler", "economy", "kernel", "loader", "queues", "tick")
STUDY_FIGURES = {
    "leontief": ("emissions",),
    "cobweb": ("amplitude", "cobweb", "intervention", "prices", "quantities"),
    "zi": ("efficiency", "prices", "profits", "supply-demand"),
    "scarf": ("activity", "auction", "deviation", "probe"),
}
REQUIRED = {
    ".gitignore", ".gitattributes", "pyproject.toml", "uv.lock", "README.md", "README.zh-CN.md",
    "kernel/pyproject.toml", "kernel/Cargo.toml", "kernel/Cargo.lock", "kernel/src/lib.rs",
    "kernel/src/loader/mpfr.txt", "ese/native/Cargo.toml", "ese/native/Cargo.lock",
    "kernel/src/orders/storage.rs", "kernel/src/bindings/subject.rs",
    "kernel/src/runtime/allocations.rs", "kernel/src/runtime/regression.rs",
    "kernel/src/runtime/business/pages.rs", "kernel/src/runtime/business/wire.rs",
    "kernel/src/runtime/business/tests.rs", "driver/failure_fixture.py", "driver/test_runtime_outputs.py",
    "ese/native/src/input.rs", "ese/native/src/generated.rs", "ese/compiler/runtime.rs", "ese/compiler/numeric.rs",
    "ese/native/bridge.rs", "ese/native/src/lib.rs", "ese/compiler/adapter.py",
    "ese/loader/__init__.py", "ese/loader/small.py", "ese/loader/societies.py",
    "driver/conftest.py", "driver/market_fixture.py", "driver/ese_driver.py", "driver/tick_runner.py",
    "driver/test_interchange.py", "driver/test_documentation.py", "driver/test_execution.py", "driver/test_market.py",
    "driver/test_leontief.py", "driver/test_cobweb.py", "driver/test_cobweb_summary.py", "driver/test_zi.py",
    "driver/test_scarf.py", "driver/test_scarf_report.py",
    "docs/design/vectors/small-v9-t1.json", "docs/design/vectors/market-v9-t1.json",
    "tools/README.md", "tools/bench_loader.py", "tools/bench_zi.py", "tools/check_c4_parallel.py",
    "tools/check_compiler_numeric.py", "tools/check_loader_math.py", "tools/gen_world.py",
    "tools/check_output_modes.py", "tools/limited_run.py", "tools/run_gates.py", "tools/check_docs.py", "tools/verify_delivery.py",
    "docs/design/README.md", "docs/design/interfaces.md", "docs/design/ACCEPTANCE.md",
    "docs/design/python-policy.md", "docs/design/kernel/kernel.md", "docs/design/kernel/encoding.md",
    "docs/design/kernel/determinism.md", "docs/design/loader/model.md",
    "docs/design/loader/loader-templates.md", "docs/design/loader/loader-acceptance.md",
    "docs/design/compiler/compiler.md", "docs/design/compiler/compiler-acceptance.md",
    "research/README.md", "research/EVALUATION.md", "research/loader/README.md", "research/loader/reproduce.py",
    *(f"research/{case}/{file}" for case in STUDY_FIGURES
      for file in ("SPEC.md", "SUMMARY.md", f"{case}.py", "theory.py", "figures.py")),
    *(f"research/{case}/figures/{name}.svg" for case, names in STUDY_FIGURES.items() for name in names),
    "research/leontief/data/summary.csv", "research/cobweb/data/trades.csv",
    "research/zi/data/trades.csv", "research/zi/data/efficiency.csv", "research/zi/data/benchmark.json",
    *(f"research/scarf/{name}.py" for name in ("analysis", "audit", "cases", "pilot")),
    "research/scarf/data/manifest.json",
    *(f"research/scarf/data/{name}.csv" for name in ("holdings", "paired", "periods", "probe", "summary",
                                                    "trades", "pilot-auction", "pilot-periods", "pilot-probe")),
    *(f"research/loader/figures/{name}.svg" for name in (*MODELS, "per-household")),
    *(f"docs/images/{lang}/{name}.svg" for lang in ("en", "zh-CN") for name in DIAGRAMS),
    *(f"docs/{name}.md" for name in ("README", "quickstart", "api", "examples", "SPEC", "compiler",
                                     "loader", "AISTART", "PLAN")),
}


def fingerprint(path):
    return sha256(path.read_bytes()).digest()


def manifest(root):
    return subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=root)


def export_index(root, dest):
    data = manifest(root)
    names = set()
    for record in data.rstrip(b"\0").split(b"\0"):
        if not record:
            continue
        status, path = record.split(b"\t", 1)
        mode, _, stage = status.split()
        if stage != b"0" or mode not in {b"100644", b"100755"}:
            raise ValueError(f"Expected an ordinary resolved file: {path!r}")
        names.add(path.decode("utf-8"))
    if missing := REQUIRED - names:
        raise ValueError("Missing from Git index: " + ", ".join(sorted(missing)))
    if any(dest.iterdir()):
        raise ValueError("Export destination must be empty")
    subprocess.run(["git", "checkout-index", "--all", f"--prefix={dest.as_posix()}/"],
                   cwd=root, check=True)
    files = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    if files != names or manifest(root) != data:
        raise ValueError("Index or file list changed during export")
    for name in files:
        path = Path(name)
        if (path.parts[0] in {"build", "worlds", "reports", "logs", "snapshots"} or
                set(path.parts) & {".git", ".venv", "__pycache__", ".pytest_cache", "target"} or
                path.suffix in {".pyc", ".pyd", ".so", ".dll", ".exe"}):
            raise ValueError(f"Unexpected build or local output: {name}")
        if name in REQUIRED and not (dest / name).stat().st_size:
            raise ValueError(f"Empty required file: {name}")
    print(f"Exported {len(files)} files, index {sha256(data).hexdigest()[:16]}", flush=True)
    return {name: fingerprint(dest / name) for name in files}


def environment(root):
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PROJECT", "PYTHONHOME",
                "PYTHONPATH", "PYTHONOPTIMIZE", "PYO3_PYTHON", "CARGO_TARGET_DIR", "CARGO_BUILD_TARGET_DIR"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep)
                                  if p and not Path(p).resolve().is_relative_to(root))
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    return env


def verify(work, env, inventory_only):
    def run(*args):
        print("+", *args, flush=True)
        subprocess.run(args, cwd=work, env=env, check=True)

    # The copied validator only needs the standard library.
    run(sys.executable, "-I", "tools/check_docs.py", "--links")
    if inventory_only:
        return
    python = ("uv", "run", "--locked", "python")
    run("uv", "sync", "--locked")
    run(*python, "-c", "import ese_kernel, pathlib, sys; "
        "root = pathlib.Path.cwd(); print(sys.version, ese_kernel.__file__); "
        "assert pathlib.Path(sys.prefix).resolve() == (root / '.venv').resolve(); "
        "assert pathlib.Path(ese_kernel.__file__).resolve().is_relative_to(root)")
    run(*python, "tools/run_gates.py")
    run("cargo", "test", "--locked", "--manifest-path", "ese/native/Cargo.toml")
    release = ("cargo", "test", "--lib", "--locked", "--release", "--manifest-path")
    run(*release, "kernel/Cargo.toml", "--", "--include-ignored", "--nocapture", "--test-threads=1")
    # 原生宿主复用内核模块，只需补测宿主自己的审批专项。
    run(*release, "ese/native/Cargo.toml", "native_admit_100k",
        "--", "--ignored", "--nocapture", "--test-threads=1")
    run(*python, "driver/test_market.py")
    run(*python, "driver/test_execution.py")
    run(*python, "tools/check_output_modes.py")
    run(*python, "tools/check_docs.py", "--examples")
    run(*python, "research/loader/reproduce.py")
    run(*python, "research/loader/reproduce.py", "--write", "--html")
    for name in MODELS:
        report = work / "reports/M8" / f"{name}.html"
        if not report.is_file() or "<svg" not in report.read_text(encoding="utf-8"):
            raise ValueError(f"Missing offline chart: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory-only", action="store_true", help="only export and check files and links")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ese-delivery-") as directory:
        work = Path(directory).resolve()
        before = export_index(ROOT, work)
        verify(work, environment(ROOT), args.inventory_only)
        changed = [name for name, digest in before.items()
                   if not (work / name).is_file() or fingerprint(work / name) != digest]
        if changed:
            raise ValueError("Changed tracked files: " + ", ".join(sorted(changed)))
    scope = "Inventory" if args.inventory_only else "Delivery"
    print(f"{scope} OK. All {len(before)} exported files unchanged.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
