"""原生测试的构建、启动和产物读取。"""
from functools import partial
from inspect import getsource
import json
import os
import subprocess

from ese.compiler.adapter import build_native


# 逐轮对照需要原生程序默认返回明细和摘要。同一测试工程的策略重建共用 Debug 产物。
build_debug_native = partial(build_native, debug=True)


def execute(binary, *args, fail=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    env["PATH"] = os.environ["SystemRoot"] + r"\System32" if os.name == "nt" else ""
    p = subprocess.run([binary, *map(str, args)], env=env, capture_output=True, encoding="utf8",
                       errors="replace", timeout=40)
    if fail:
        assert p.returncode != 0, p.stdout
        return p.stderr
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def kind(template):
    return "用户/" + template


def compile_strategies(project, strategies, extra=""):
    source = "from driver.ese_driver import kernel, decide, interrupt, Fill, WriteOff, TransferAsset\n" + extra
    for name, fn in strategies.items():
        entry = fn.__name__ if name == "decide" else name
        source += "\n" + getsource(fn).replace("def " + fn.__name__ + "(", "def " + entry + "(")
    return build_debug_native(source, project, filename="units_policy.py")
