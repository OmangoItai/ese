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
DIAGRAMS = ("architecture", "compiler", "economy", "kernel", "loader", "queues", "tick",
            "stress-capacity", "stress-endurance", "stress-memory", "stress-runtime")
SAMPLES = {"auction", "bakery", "budget", "cobweb", "expiry", "industry", "steel", "suppliers"}
# A removed module disappears from pytest collection. Check its presence independently.
TEST_MODULES = {
    "ese/tests/compiler": "c6_direct compiler compiler_demand compiler_flow compiler_units extensions numeric",
    "ese/tests/driver": (
        "admission allocation business channels control control_protocol control_save delivery documentation "
        "execution experiment global_information goods information information_noise intervals invariants "
        "ledger liquidation macros_view market matching move_log nested_orders orders parallel plan pricing "
        "public_api public_switch quotes resource_checks run_control runtime_outputs scopes snapshot sorting "
        "subject_plan switching tick tick_compatibility units units_callbacks units_runtime world"
    ),
    "ese/tests/loader": (
        "loader loader_analysis loader_analysis_records loader_cashflow loader_configuration loader_generation "
        "loader_industry loader_industry_checks loader_offline loader_plan loader_preview loader_roster loader_rules "
        "loader_small loader_societies loader_society_balances loader_solver loader_static_diagnostics "
        "loader_template_streams loader_templates"
    ),
    "ese/tests/native": (
        "c4 c4_business c4_delivery c4_information c4_market c4_plans c4_recipe c4_rejections c4_switch c4_world "
        "interactive interchange native native_information native_liquidation native_logs"
    ),
    "esey/tests": (
        "bank branches compiled control_switch decisions experiment extensions_native market native_control outputs paused"
    ),
}
STUDY_FIGURES = {
    "leontief": ("emissions",),
    "cobweb": ("amplitude", "cobweb", "intervention", "prices", "quantities"),
    "zi": ("efficiency", "prices", "profits", "supply-demand"),
    "scarf": ("activity", "auction", "deviation", "probe"),
}
REQUIRED = {
    ".gitignore", ".gitattributes", "pyproject.toml", "uv.lock", "README.md", "README.zh-CN.md",
    "PERFORMANCE.md", "esey/docs/PLAN.md", "esey/verify.py", "esey/pyproject.toml",
    "esey/docs/quickstart.md", "esey/docs/prototypes.md", "esey/docs/syntax.md", "esey/skills/esey/SKILL.md",
    "ese/docs/design/history/PLAN-M0-C6.md", "ese/docs/design/history/PLAN-R6-R7.md",
    "esey/docs/history/PLAN-P1-P7.md", "esey/docs/history/PLAN-P8-P12.md",
    *(f"esey/examples/{name}.py" for name in SAMPLES),
    *(f"{folder}/test_{name}.py" for folder, names in TEST_MODULES.items() for name in names.split()),
    *(f"esey/tests/bench_{name}.py" for name in ("market", "native_market", "terminal")),
    "ese/tests/__init__.py", "esey/tests/__init__.py",
    *(f"esey/tests/esey_fixtures/{name}.py" for name in
      ("__init__", "bank", "decisions", "experiment", "market", "outputs")),
    *(f"ese/tests/ese_fixtures/{name}.py" for name in
      ("__init__", "business", "information", "interactive", "interchange", "native", "worlds")),
    *(f"tools/fixtures/{name}.py" for name in ("__init__", "business", "interchange")),
    "tools/benchmarks/bench_control.py", "tools/benchmarks/r6/parallel_r6.py",
    *(f"tools/benchmarks/r6/r6_{name}.py" for name in
      ("batch", "build", "build_bounded", "compare", "esey", "esey_policy", "hot", "policy",
       "report", "single", "watch")),
    *(f"tools/tests/test_r6_{name}.py" for name in
      ("compare", "esey_policy", "esey_target", "report", "single", "watch")),
    "AISTART.md", "headup.png", "esey/docs/esey.md", "ese/pyproject.toml", "ese/ese/__init__.py",
    "ese/kernel/pyproject.toml", "ese/kernel/Cargo.toml", "ese/kernel/Cargo.lock", "ese/kernel/src/lib.rs",
    "ese/kernel/src/loader/mpfr.txt", "ese/ese/native/Cargo.toml", "ese/ese/native/Cargo.lock",
    "ese/kernel/src/orders/storage.rs", "ese/kernel/src/bindings/subject.rs",
    "ese/kernel/src/units.rs", "ese/kernel/src/bindings/units.rs", "ese/ese/units.py", "ese/ese/readonly.py",
    "ese/ese/native/src/actual.rs", "ese/docs/design/units.md", "tools/benchmarks/bench_units.py",
    "ese/kernel/src/runtime/allocations.rs", "ese/kernel/src/runtime/regression.rs",
    "ese/kernel/src/runtime/business/pages.rs", "ese/kernel/src/runtime/business/wire.rs",
    "ese/kernel/src/runtime/business/tests.rs", "ese/tests/ese_fixtures/failure_fixture.py",
    "ese/ese/native/src/input.rs", "ese/ese/native/src/generated.rs", "ese/ese/compiler/runtime.rs", "ese/ese/compiler/numeric.rs",
    "ese/ese/native/bridge.rs", "ese/ese/native/src/lib.rs", "ese/ese/compiler/adapter.py",
    "ese/ese/compiler/demand.py", "ese/ese/compiler/flow.py", "ese/ese/native/src/matches.rs",
    "tools/benchmarks/bench_compiler.py",
    "ese/ese/loader/__init__.py", "ese/ese/loader/small.py", "ese/ese/loader/societies.py",
    "ese/tests/conftest.py", "ese/tests/ese_fixtures/market_fixture.py", "ese/driver/ese_driver.py", "ese/driver/tick_runner.py",
    "esey/src/esey/__init__.py", "esey/src/esey/experiment.py", "esey/src/esey/compiled.py",
    "esey/src/esey/results.py", "tools/verify_research.py",
    "tools/tests/test_verify_research.py",
    "ese/docs/design/vectors/small-v9-t1.json", "ese/docs/design/vectors/market-v9-t1.json",
    "tools/README.md", "tools/benchmarks/bench_loader.py", "tools/checks/check_c4_parallel.py",
    "tools/checks/check_compiler_numeric.py", "tools/checks/check_loader_math.py", "tools/checks/gen_world.py",
    "tools/checks/check_output_modes.py", "tools/limited_run.py", "tools/tests/test_limited_run.py",
    "tools/run_gates.py", "tools/check_docs.py", "tools/verify_delivery.py",
    "ese/docs/design/README.md", "ese/docs/design/interfaces.md", "ese/docs/design/ACCEPTANCE.md",
    "ese/docs/design/python-policy.md", "ese/docs/design/kernel/kernel.md", "ese/docs/design/kernel/encoding.md",
    "ese/docs/design/kernel/determinism.md", "ese/docs/design/loader/model.md",
    "ese/docs/design/loader/loader-templates.md", "ese/docs/design/loader/loader-acceptance.md",
    "ese/docs/design/compiler/compiler.md", "ese/docs/design/compiler/compiler-acceptance.md",
    "research/README.md", "research/EVALUATION.md", "research/loader/README.md", "research/loader/reproduce.py",
    *(f"research/{case}/{file}" for case in STUDY_FIGURES
      for file in ("SPEC.md", "SUMMARY.md", f"{case}.py", f"test_{case}.py", "theory.py", "figures.py")),
    *(f"research/{case}/native/{file}" for case in ("cobweb", "zi", "scarf")
      for file in ("Cargo.toml", "src/lib.rs")),
    "research/leontief/report.py", "research/cobweb/recording.py", "research/cobweb/test_cobweb_summary.py",
    "research/cobweb/conftest.py",
    "research/zi/auction.py", "research/zi/inputs.py", "research/scarf/native/src/model.rs",
    "research/scarf/recording.py", "research/scarf/scarf_native.py", "research/scarf/test_scarf_report.py",
    *(f"research/{case}/figures/{name}.svg" for case, names in STUDY_FIGURES.items() for name in names),
    "research/leontief/data/summary.csv", "research/cobweb/data/trades.csv",
    "research/zi/data/trades.csv", "research/zi/data/efficiency.csv", "research/zi/data/benchmark.json",
    *(f"research/scarf/{name}.py" for name in ("analysis", "audit", "cases", "pilot")),
    "research/scarf/data/manifest.json",
    *(f"research/scarf/data/{name}.csv" for name in ("holdings", "paired", "periods", "probe", "summary",
                                                    "trades", "pilot-auction", "pilot-periods", "pilot-probe")),
    *(f"research/loader/figures/{name}.svg" for name in (*MODELS, "per-household")),
    *(f"ese/docs/images/{lang}/{name}.svg" for lang in ("en", "zh-CN") for name in DIAGRAMS),
    *(f"ese/docs/{name}.md" for name in ("README", "quickstart", "api", "examples", "SPEC", "compiler",
                                         "loader", "PLAN")),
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
    samples = {name for name in names if name.startswith("esey/examples/") and name.endswith(".py")}
    if extra := samples - REQUIRED:
        raise ValueError("Unlisted examples: " + ", ".join(sorted(extra)))
    if any(dest.iterdir()):
        raise ValueError("Export destination must be empty")
    subprocess.run(["git", "checkout-index", "--all", f"--prefix={dest.as_posix()}/"],
                   cwd=root, check=True)
    files = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    if files != names or manifest(root) != data:
        raise ValueError("Index or file list changed during export")
    for name in files:
        path = Path(name)
        if (path.parts[0] in {"build", "worlds", "reports", "logs", "snapshots", "tmp"} or
                set(path.parts) & {".git", ".venv", ".uv-cache", "__pycache__", ".pytest_cache", "target"} or
                path.suffix in {".pyc", ".pyd", ".so", ".dll", ".exe"}):
            raise ValueError(f"Unexpected build or local output: {name}")
        if name in REQUIRED and not (dest / name).stat().st_size:
            raise ValueError(f"Empty required file: {name}")
    print(f"Exported {len(files)} files, index {sha256(data).hexdigest()[:16]}", flush=True)
    return {name: fingerprint(dest / name) for name in files}


def environment(root):
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "UV_PROJECT", "PYTHONHOME",
                "PYTHONPATH", "PYTHONOPTIMIZE", "PYTEST_ADDOPTS", "PYO3_PYTHON", "CARGO_TARGET_DIR", "CARGO_BUILD_TARGET_DIR",
                "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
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
    run(sys.executable, "-I", "tools/check_docs.py", "--links", "--clean-export")
    if inventory_only:
        return
    python = ("uv", "run", "--locked", "python")
    run("uv", "sync", "--locked")
    # -I removes the checkout from sys.path. Imports must work via the new environment.
    run(*python, "-I", "-c", """
import sys
from importlib.metadata import distributions
from pathlib import Path
import driver.tick_runner, ese.compiler, ese.loader, ese.units, ese_kernel.ese_kernel

root = Path.cwd()
print(sys.version)
venv = (root / ".venv").resolve()
assert Path(sys.prefix).resolve() == venv
assert "esey" not in {d.name.lower() for d in distributions()}
for module, location in (
    (ese.loader, root / "ese/ese/loader"),
    (ese.units, root / "ese/ese"),
    (ese.compiler, root / "ese/ese/compiler"),
    (driver.tick_runner, root / "ese/driver"),
    (ese_kernel.ese_kernel, venv),
):
    path = Path(module.__file__).resolve()
    print(module.__name__, path)
    assert path.is_relative_to(location.resolve()), (path, location)
""")
    run(*python, "tools/run_gates.py")
    run("cargo", "test", "--locked", "--manifest-path", "ese/ese/native/Cargo.toml")
    release = ("cargo", "test", "--lib", "--locked", "--release", "--manifest-path")
    run(*release, "ese/kernel/Cargo.toml", "--", "--include-ignored", "--nocapture", "--test-threads=1")
    # 原生宿主复用内核模块，只需补测宿主自己的审批专项。
    run(*release, "ese/ese/native/Cargo.toml", "native_admit_100k",
        "--", "--ignored", "--nocapture", "--test-threads=1")
    run(*python, "ese/tests/driver/test_market.py")
    run(*python, "ese/tests/driver/test_execution.py")
    run(*python, "tools/checks/check_output_modes.py")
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
        index = manifest(ROOT)
        before = export_index(ROOT, work)
        verify(work, environment(ROOT), args.inventory_only)
        if manifest(ROOT) != index:
            raise ValueError("Git index changed during verification")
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
