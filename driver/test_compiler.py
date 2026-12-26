"""C0 构建验证。只由 Cargo 运行生成的 Rust，不执行策略 Python。"""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from ese.compiler import CompileError, compile_program, generate_project, validate_config


@pytest.mark.parametrize("runtime", ["hot", "compiled"])
@pytest.mark.parametrize("mode", ["market", "central"])
def test_config_independent(runtime, mode):
    assert validate_config(runtime=runtime, mode=mode) == (runtime, mode)


@pytest.mark.parametrize("options", [
    {}, {"mode": "central"}, {"runtime": "hot"}, {"runtime": "python", "mode": "market"},
    {"runtime": "compiled", "mode": "plan"},
])
def test_config_required(options):
    with pytest.raises(ValueError):
        validate_config(**options)


def test_ordinary_rust_program(tmp_path):
    exe = compile_program('''
MULTIPLIER = 2
def scale(value, offset=0):
    return value * MULTIPLIER + offset

def main():
    xs = []
    lookup = {}
    for i in range(6):
        if i == 2:
            continue
        xs.append(scale(offset=1, value=i))
        lookup[i] = xs[-1]
    total, index = 0, 0
    while index < 20:
        if index >= len(xs):
            break
        total += xs[index]
        index += 1
    pairs = []
    for i, x in enumerate(xs, start=1):
        pairs.append((i, x))
    return (xs, xs[::-2], min(xs), max(xs), sum(xs), total, pairs,
            -3 // 2, -3 % 2, 1 < 3 < 5, lookup[4] if 4 in lookup else None,
            "中文"[1], False and 1 // 0, True or 1 // 0)
''', tmp_path)
    env = {**os.environ, "PATH": "", "PYTHONPATH": "", "PYTHONHOME": ""}
    result = subprocess.run([exe], env=env, check=True, capture_output=True)
    assert json.loads(result.stdout) == [
        [1, 3, 7, 9, 11], [11, 7, 1], 1, 11, 31, 31, [[1, 1], [2, 3], [3, 7], [4, 9], [5, 11]],
        -2, 1, True, 9, "文", False, True,
    ]
    assert "pyo3" not in (tmp_path / "Cargo.lock").read_text()


@pytest.mark.parametrize("line", [
    'return __import__("os")', 'return eval("1")', 'return getattr(x, "x")',
    'return [1, "x"]', 'return []', 'return {}', 'return (i for i in range(2))',
    'return (lambda: 1)()', 'return unknown(4)', 'return len(1, 2)', 'return 1 + "x"',
    'return kernel.bad(1)', 'return "x".__class__', 'return kernel.switch("central")',
    'x = []', 'return {1, 2}', 'import sys',
])
def test_build_rejects_before_cargo(tmp_path, line):
    with pytest.raises(CompileError, match=r"policy.py:2:\d+:"):
        generate_project(f"def f(x):\n    {line}\n", tmp_path, filename="policy.py")
    assert not (tmp_path / "Cargo.toml").exists()


def test_does_not_run_source_at_compile_time(tmp_path):
    with pytest.raises(CompileError, match=":1:1:"):
        generate_project("print(1)", tmp_path)


def test_strategy_and_macro_generation(tmp_path):
    roster = tmp_path / "roster.csv"
    roster.write_text("kind,id,name\nentity_label,9,工业\n", encoding="utf-8")
    compile_program('''
from driver.ese_driver import kernel, decide, interrupt, terminate
priority = {"工业": 3}

@decide(labels=["工业"], mode="once")
def produce(subjects, plan):
    queue = plan.production[kernel.tick + 1]
    for e in kernel.subjects:
        if not queue.find(entity_id=e):
            queue.add(entity_id=e, recipe=8, batches=2)
        else:
            queue.update({"batches":3}, entity_id=e)
    return plan, 7

@interrupt(when=lambda: 1 < kernel.tick < 90 and (kernel.tick - 1) % 10 == 0)
def pause():
    kernel.run()

@terminate(when=lambda: kernel.tick == 91)
def finish():
    kernel.save_as("output.json")

def market():
    return [], [], []

def allocate():
    if kernel.tick not in kernel.plan.production.ticks():
        kernel.plan.production[kernel.tick].add(entity_id=6, recipe=8, batches=1)
    return 1
''', tmp_path, roster=roster)
    code = (tmp_path / "src" / "program.rs").read_text(encoding="utf-8")
    assert '"produce", None, &[9], "once"' in code
    assert "(9,1)" in code
    assert '("interrupt","$when0","pause")' in code
    assert '("terminate","$when1","finish")' in code


def test_error_location_matches_original_source(tmp_path):
    exe = compile_program("def main():\n    return 3 // 0\n", tmp_path, filename="bad.py")
    proc = subprocess.run([exe], capture_output=True)
    assert proc.returncode
    assert "bad.py:2:12:" in proc.stderr.decode("utf-8")


@pytest.mark.parametrize("operation", [
    'batch.add(entity_id=7, batches=2)',
    'batch.find(recipe_id=8)',
    'batch.update({"owner": 7})',
    'batch.add(entity_id=7, recipe=8, batches=True)',
    'batch.update({"recipe": 2.0})',
    'plan.loans[1].add(seller_id=3, buyer_id=6, good_id=0, qty=5, price=1)',
    'plan.goods_orders[1].add(good_id=2, qty=3, price_min=1, price_max=2, deleted_at=2)',
    'plan.cancels[1.5].delete()',
])
def test_validate_static_plan_contract(tmp_path, operation):
    source = f"""@decide(entity_id=7)
def produce(me, plan):
    batch = plan.production[2]
    {operation}
    return plan, 5
"""
    with pytest.raises(CompileError, match=r"strategy\.py:4:\d+:"):
        generate_project(source, tmp_path)


def test_priorities_preserve_integer_order_and_ties(tmp_path):
    generate_project("priority = {1:9007199254740992,2:9007199254740993,3:9007199254740992}", tmp_path)
    code = (tmp_path / "src" / "program.rs").read_text(encoding="utf-8")
    assert "[(1,1),(2,2),(3,1)]" in code
    with pytest.raises(CompileError, match="i128"):
        generate_project(f"priority = {{1:{10**350}}}", tmp_path)
