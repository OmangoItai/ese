"""从当前 Git 索引独立验收 esey。通过仓库 limited_run.py 启动。"""
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PRODUCTS = ("ese/", "esey/", "pyproject.toml", "uv.lock")
SAMPLES = ("auction", "bakery", "budget", "cobweb", "expiry", "industry", "steel", "suppliers")


def inventory():
    pending = subprocess.check_output(["git", "ls-files", "--modified", "--others",
                                       "--exclude-standard", "-z", "--", *PRODUCTS], cwd=ROOT)
    if pending:
        paths = pending.rstrip(b"\0").decode("utf8").split("\0")
        raise ValueError(f"产品文件与索引不一致 {paths}")
    return subprocess.check_output(["git", "ls-files", "--stage", "-z", "--", *PRODUCTS], cwd=ROOT)


def quickstart(work):
    # 入门各段共用同一个 trial.py，只在选装环境执行。
    guide = (work / "esey/docs/quickstart.md").read_text(encoding="utf-8")
    expected = {f"{name}.py" for name in SAMPLES}
    scripts = {p.name for p in (work / "esey/examples").glob("*.py")}
    linked = set(re.findall(r"\]\(\.\./examples/([^/)]+\.py)\)", guide))
    for source, found in (("教学程序目录", scripts), ("快速入门", linked)):
        if found != expected:
            raise ValueError(f"{source}与验收清单不一致，缺少 {sorted(expected - found)}，"
                             f"未列入验收 {sorted(found - expected)}")
    blocks = re.findall(r"^```python esey\n(.*?)^```$", guide, re.MULTILINE | re.DOTALL)
    if len(blocks) != 3:
        raise ValueError("快速入门应包含对照、暂停和失败定位三段 esey 示例")
    return "\n".join(blocks)


def run_examples(python, run):
    for sample in SAMPLES:
        run(python, "-I", "-B", f"esey/examples/{sample}.py")
    run(python, "-I", "-B", "esey/examples/bakery.py", "--en")
    run(python, "-I", "-B", "esey/examples/cobweb.py", "compiled")
    # 两份首页教学程序允许读者直接改参数。验证固定输入时在脚本外独立核对。
    run(python, "-I", "-B", "-c", """
from runpy import run_path
import sys

steel = run_path("esey/examples/steel.py")["trial"]
assert [steel(days) for days in (2, 3)] == [(3, 5), (4, 0)]
for args in ([], ["--en"]):
    sys.argv = ["esey/examples/bakery.py", *args]
    bakery = run_path(sys.argv[0])
    assert bakery["ENGLISH"] == bool(args)
    assert bakery["PRICES"] == (5, 7, 9) and bakery["FLOUR_COST"] == 3
    for cost, profits in ((3, (20, 24, 12)), (1, (40, 36, 16))):
        actual = [bakery["trial"](price, cost) for price in bakery["PRICES"]]
        assert actual == list(zip((10, 6, 2), profits)), (args, cost, actual)
""")


def check(work):
    guide = quickstart(work)
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "UV_PROJECT", "UV_PROJECT_ENVIRONMENT", "PYTHONHOME",
                "PYTHONPATH", "PYTHONOPTIMIZE", "PYTEST_ADDOPTS", "PYO3_PYTHON", "CARGO_TARGET_DIR",
                "CARGO_BUILD_TARGET_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join(s for s in env["PATH"].split(os.pathsep)
                                  if s and not Path(s).resolve().is_relative_to(ROOT))
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1")

    def run(*args):
        print("+", *args, flush=True)
        subprocess.run(args, cwd=work, env=env, check=True)

    for extra in (False, True):
        venv = work / (".venv-extra" if extra else ".venv-base")
        env["UV_PROJECT_ENVIRONMENT"] = str(venv)
        run("uv", "sync", "--locked", *(["--extra", "esey"] if extra else []))
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        run(python, "-I", "-B", "-c", f"""
from importlib.metadata import distributions, requires, version
from pathlib import Path
import sys
import ese.loader, driver.tick_runner, ese_kernel.ese_kernel
from driver.tick_runner import TickRunner
installed = {{d.name.lower() for d in distributions()}}
world = ese.loader.World(seed=42, precision=2, rate_precision=6, pay_period=1,
                         initial_mi={{"steel": 1}}, tax_ratio=(0, 1))
world.government(money=0, stock={{}})
world.bank(money=0, stock={{}})
world.good("steel", delivery=0)
world.enterprise(products=[], wage=1, stock={{}}, money=0)
runner = TickRunner(world.build().world, dict(market=lambda: ([], [], []), admit=lambda f: True),
                    seed=42, mode="market", runtime="hot")
runner.step()
assert runner.completed == 1
assert 'esey' not in sys.modules
assert ('esey' in installed) is {extra}
assert Path(ese.loader.__file__).resolve().is_relative_to(Path('ese').resolve())
assert Path(ese_kernel.ese_kernel.__file__).resolve().is_relative_to(Path(sys.prefix))
if {extra}:
    import esey
    assert version('esey') == version('ese')
    assert 'ese==' + version('ese') in requires('esey')
    assert Path(esey.__file__).resolve().is_relative_to(Path('esey').resolve())
print(sys.version, sorted(installed), version('ese'), version('ese-kernel'))
""")
    run(python, "-I", "-B", "-m", "pytest", "-v", "--tb=short", "esey/tests")
    run_examples(python, run)
    run(python, "-I", "-B", "esey/tests/bench_market.py")
    run(python, "-I", "-B", "esey/tests/bench_native_market.py")
    run(python, "-I", "-B", "esey/tests/test_outputs.py")
    run(python, "-I", "-B", "esey/tests/bench_terminal.py")
    run(python, "-I", "-B", "esey/tests/bench_terminal.py", "compiled")
    run(python, "-I", "-B", "-c", guide)


def main():
    manifest = inventory()
    paths = []
    for entry in manifest.rstrip(b"\0").split(b"\0"):
        head, path = entry.split(b"\t", 1)
        mode, _, stage = head.split()
        if stage != b"0" or mode not in (b"100644", b"100755"):
            raise ValueError(f"未解决的索引项 {path!r}")
        paths.append(path)
    required = {b"ese/ese/readonly.py", b"esey/pyproject.toml", b"esey/verify.py", b"esey/src/esey/__init__.py",
                b"esey/skills/esey/SKILL.md", b"esey/docs/quickstart.md", b"uv.lock",
                b"esey/tests/__init__.py"}
    required.update(f"esey/examples/{name}.py".encode() for name in SAMPLES)
    required.update(f"esey/tests/esey_fixtures/{name}.py".encode() for name in (
        "__init__", "bank", "decisions", "experiment", "market", "outputs"))
    required.update(f"esey/tests/bench_{name}.py".encode() for name in (
        "market", "native_market", "terminal"))
    required.update(f"esey/tests/test_{name}.py".encode() for name in (
        "bank", "branches", "compiled", "control_switch", "decisions",
        "experiment", "extensions_native", "market", "native_control", "outputs", "paused"))
    if missing := required.difference(paths):
        raise ValueError(f"索引缺少交付文件 {sorted(missing)}")
    with TemporaryDirectory(prefix="esey-check-") as directory:
        work = Path(directory)
        subprocess.run(["git", "checkout-index", "--stdin", "-z", f"--prefix={work.as_posix()}/"],
                       input=b"\0".join(paths) + b"\0", cwd=ROOT, check=True)
        print("index", sha256(manifest).hexdigest()[:16], len(paths), "files", flush=True)
        files = [work / path.decode("utf8") for path in paths]
        before = {path: sha256(path.read_bytes()).digest() for path in files}
        check(work)
        if inventory() != manifest:
            raise ValueError("验收期间产品索引发生变化")
        if changed := [path for path in files if sha256(path.read_bytes()).digest() != before[path]]:
            raise ValueError(f"验收期间文件被修改 {changed}")
    print("esey OK")


if __name__ == "__main__":
    main()
