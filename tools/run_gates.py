"""从仓库根目录执行 uv run --locked python tools/run_gates.py。"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
_executed = []


# 并行时通过 -p tools.run_gates 加载本文件，收集和实跑分别记录原始 nodeid。
def pytest_runtest_logfinish(nodeid, location):
    _executed.append(nodeid)


def pytest_sessionfinish(session, exitstatus):
    nodes = [item.nodeid for item in session.items] if session.config.option.collectonly else _executed
    Path(os.environ["ESE_PYTEST_NODES"]).write_text(json.dumps(nodes), encoding="utf-8")


def _pytest_environment(**overrides):
    # 个人的 -k、-m 和 --ignore 等选项不能缩小整批门禁的收集与实跑范围。
    env = dict(os.environ, **overrides)
    env.pop("PYTEST_ADDOPTS", None)
    return env


def _pytest_group(root, index, paths):
    tmp = root / str(index)
    tmp.mkdir()
    nodes = tmp / "nodes.json"
    env = _pytest_environment(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
                             ESE_PYTEST_NODES=str(nodes), PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider",
               "-p", "tools.run_gates", "--basetemp", str(tmp / "p"),
               *(["-v"] if index else ["--collect-only", "-q"]), *paths]
    with subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace") as process:
        if index:
            for line in process.stdout:
                print(f"[pytest {index}/2] {line.rstrip()}", flush=True)
        else:
            output = process.stdout.read()
        if process.wait():
            if not index:
                print(output, file=sys.stderr)
            raise subprocess.CalledProcessError(process.returncode, command)
    return json.loads(nodes.read_text(encoding="utf-8"))


def _parallel_pytest():
    with TemporaryDirectory(prefix="eg") as directory:
        root = Path(directory)
        planned = _pytest_group(root, 0, ["ese/tests/"])
        counts = Counter(node.partition("::")[0] for node in planned)
        if len(counts) < 2 or len(set(planned)) != len(planned):
            raise ValueError("pytest 全量收集出现重复节点或可分配模块不足")

        def weight(path):
            # 每个需要编译的模块另计一次构建开销，保持模块级夹具和缓存留在同一组。
            name = Path(path).stem
            builds = (Path(path).parent.name in {"native", "compiler"} or
                      name.startswith("test_units") or name == "test_experiment")
            return counts[path] + (100 if builds else 0)

        groups, loads = [[], []], [0, 0]
        for path in sorted(counts, key=weight, reverse=True):
            index = loads.index(min(loads))
            groups[index].append(path)
            loads[index] += weight(path)
        print(f"[pytest] 全量收集 {len(planned)} 项", flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = []
            for index, paths in enumerate(groups, 1):
                print(f"[pytest {index}/2] {len(paths)} 个模块，预计 {sum(counts[p] for p in paths)} 项", flush=True)
                jobs.append(pool.submit(_pytest_group, root, index, paths))
            for index, (paths, job) in enumerate(zip(groups, jobs), 1):
                expected = Counter(node for node in planned if node.partition("::")[0] in paths)
                actual = Counter(job.result())
                if actual != expected:
                    raise ValueError(f"pytest 第 {index} 组节点不符，缺少 {list(expected - actual)[:10]}，"
                                     f"多出或重复 {list(actual - expected)[:10]}")
        print(f"[pytest] 两组均通过，已核对 {len(planned)} 项，无重复或遗漏", flush=True)


def main():
    workers = os.environ.get("ESE_PYTEST_WORKERS", "1")
    if workers not in ("1", "2"):
        print("ESE_PYTEST_WORKERS 仅支持 1 或 2", file=sys.stderr)
        return 2
    for command in (
        ["cargo", "test", "--locked", "--manifest-path", "ese/kernel/Cargo.toml"],
        ["uv", "sync", "--locked", "--reinstall-package", "ese-kernel"],
    ):
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            return result.returncode
    if workers == "1":
        return subprocess.run(["uv", "run", "--locked", "pytest", "ese/tests/", "-q"],
                              cwd=ROOT, env=_pytest_environment()).returncode
    try:
        _parallel_pytest()
    except subprocess.CalledProcessError as error:
        return error.returncode
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
