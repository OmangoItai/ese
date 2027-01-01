"""C3。标准导入、构建诊断和独立原生进程的数值结果。"""
from fractions import Fraction
import json
import random
import struct
import subprocess

import pytest

from ese.compiler import CompileError, compile_program, generate_project


SOURCE = """
import numpy as np
from numpy import eye, float64
from scipy.linalg import solve as scipy_solve, inv as scipy_inv

def io_model():
    a = np.array([[0, 0.5], [0, 0]])
    y = np.array([3, 4])
    x = np.linalg.solve(np.eye(2) - a, y)
    return (x, a @ x + y, x.shape)

def broadcast():
    a = np.array([[1], [2]]) + np.array([0.5, 1.5])
    return (a.shape, a, np.mean(a, axis=1), np.min(a, -1), np.max(a, 0), np.sum(a))

def create():
    z = np.zeros((2, 3), dtype=np.int64)
    o = np.ones(shape=3, dtype=float64)
    i = eye(n=2, dtype="int64")
    return (z, o, i, (i * 3 - 1) / 2, 2 + o, np.array([3, 4], dtype=np.float64))

def slicing():
    a = np.array([[1, 2, 3], [4, 5, 6]])
    b = a[1]
    return (a.T, b.T, a[-1, -2], a[::-1, 2::-2], a[:, 1], a[0, :-1], b[:0].shape)

def products():
    a = np.array([[1, 2, 3], [4, 5, 6]])
    b = np.array([3, 4, 5])
    return (a @ b, b @ b, a @ a.T, b @ a.T, np.sum(b), np.mean(b))

def linalg():
    a = np.array([[0, 2], [1, 1]])
    b = np.array([[4, 6], [4, 7]])
    return (np.linalg.solve(a, b), scipy_solve(a, b), np.linalg.inv(a), scipy_inv(a))

def tie():
    a = np.array([[3, 8], [-3, 1]])
    b = np.array([7, 3])
    return (np.linalg.solve(a, b), scipy_solve(a, b), np.linalg.inv(a), scipy_inv(a))

def empty():
    a = np.zeros((2, 0), dtype=np.int64)
    return (np.sum(a), np.sum(a, axis=1), (a + np.ones(1)).shape)

def bad_index():
    return np.eye(2)[2]

def bad_step():
    return np.eye(2)[::0]

def bad_empty():
    return np.mean(np.zeros(0))

def bad_axis():
    return np.sum(np.eye(2), axis=2)

def bad_broadcast():
    return np.eye(2) + np.ones(3)

def bad_matmul():
    return np.eye(2) @ np.ones(3)

def bad_ragged():
    return np.array([[1, 2], [3]])

def bad_divisor():
    return np.eye(2) / 0

def bad_empty_axis_size():
    return np.zeros((0, 18446744073709551615)).shape

def bad_overflow():
    return np.array([9223372036854775807]) + 1

def bad_product():
    return np.array([9223372036854775807]) @ np.array([2])

def bad_sum():
    return np.sum(np.array([9223372036854775807, 1]))

def bad_singular():
    return np.linalg.solve(np.ones((2, 2)), np.ones(2))

def bad_inverse():
    return scipy_inv(np.ones((2, 2)))

def bad_rhs():
    return scipy_solve(np.eye(2), np.ones(3))

def bad_nonfinite():
    return np.ones(1) * 1e308 * 2
"""


@pytest.fixture(scope="module")
def numeric_exe(tmp_path_factory):
    return compile_program(SOURCE, tmp_path_factory.mktemp("numeric"), filename="numeric_policy.py")


def _run(exe, name):
    out = subprocess.run([exe, name], capture_output=True, encoding="utf8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_io_broadcast_and_reductions(numeric_exe):
    x, y, shape = _run(numeric_exe, "io_model")
    assert x == y == [5, 4] and shape == [2]
    assert all(type(v) is float for v in x)
    assert _run(numeric_exe, "broadcast") == [[2, 2], [[1.5, 2.5], [2.5, 3.5]],
                                             [2., 3.], [1.5, 2.5], [2.5, 3.5], 10.]
    assert _run(numeric_exe, "empty") == [0, [0, 0], [2, 0]]


def test_shapes_types_indexing_and_products(numeric_exe):
    z, o, i, d, p, a = _run(numeric_exe, "create")
    assert z == [[0] * 3] * 2 and type(z[0][0]) is int
    assert o == [1.] * 3 and type(o[0]) is float
    assert i == [[1, 0], [0, 1]] and type(i[1][0]) is int
    assert d == [[1., -0.5], [-0.5, 1.]] and p == [3.] * 3
    assert a == [3., 4.] and type(a[0]) is float
    assert _run(numeric_exe, "slicing") == [[[1, 4], [2, 5], [3, 6]], [4, 5, 6], 5,
                                          [[6, 4], [3, 1]], [2, 5], [1, 2], [0]]
    assert _run(numeric_exe, "products") == [[26, 62], 50, [[14, 32], [32, 77]],
                                           [26, 62], 12, 4.]


def test_scipy_numpy_pivot_and_matrix_rhs(numeric_exe):
    x, y, a, b = _run(numeric_exe, "linalg")
    assert x == y == [[2., 4.], [2., 3.]]
    assert a == b == [[-0.5, 1.], [0.5, 0.]]
    x, y, a, b = _run(numeric_exe, "tie")
    assert [v.hex() for v in x] == [v.hex() for v in y]
    assert x == [(7. - 8. * (10. / 9.)) / 3., 10. / 9.]
    assert [v.hex() for row in a for v in row] == [v.hex() for row in b for v in row]


@pytest.mark.parametrize("name, message", [
    ("bad_empty_axis_size", "dimension"),
    ("bad_index", "bounds"), ("bad_step", "步长"), ("bad_empty", "empty"),
    ("bad_axis", "axis"), ("bad_broadcast", "dimension"), ("bad_matmul", "dimension"),
    ("bad_ragged", "dimension"), ("bad_divisor", "zero"), ("bad_overflow", "overflow"),
    ("bad_product", "overflow"), ("bad_sum", "overflow"), ("bad_singular", "singular"),
    ("bad_inverse", "singular"), ("bad_rhs", "dimension"), ("bad_nonfinite", "non-finite"),
])
def test_runtime_failure_reports_source(numeric_exe, name, message):
    out = subprocess.run([numeric_exe, name], capture_output=True, encoding="utf8")
    line = SOURCE[:SOURCE.index(f"def {name}(")].count("\n") + 2
    assert out.returncode != 0 and not out.stdout
    assert f"numeric_policy.py:{line}:" in out.stderr and message in out.stderr


@pytest.mark.parametrize("call", [
    "np.eye(2, order='F')", "np.array([1], dtype='int32')",
    "np.zeros((1, 2, 3))", "np.ones(3, dtype=np.int32)", "np.mean([1], (0,))",
    "np.linalg.solve(np.eye(2))", "np.linalg.inv(np.eye(2), True)",
    "np.sum([1], a=[2])", "np.zeros(2.5)", "np.eye(True)", "np.cos(1)",
])
def test_unsupported_signatures_fail_at_build(tmp_path, call):
    source = f"import numpy as np\ndef main():\n    return {call}\n"
    with pytest.raises(CompileError, match="bad.py:3:"):
        generate_project(source, tmp_path, filename="bad.py")


def test_only_import_used_numeric_mappings(tmp_path):
    generate_project("import numpy as np\ndef main():\n    return np.eye(2)\n", tmp_path)
    code = (tmp_path / "src" / "numeric.rs").read_text(encoding="utf8")
    assert '"numpy.eye"' in code
    assert '"numpy.ones"' not in code and '"scipy.linalg.inv"' not in code


def test_scipy_registers_only_referenced_extension(tmp_path):
    generate_project("from scipy.linalg import inv\ndef main():\n    return inv([[3]])\n", tmp_path)
    native = (tmp_path / "src" / "numeric.rs").read_text(encoding="utf8")
    ext = (tmp_path / "src" / "extensions.rs").read_text(encoding="utf8")
    assert '"scipy.linalg.inv"' in ext and '"numpy.linalg.inv"' in ext
    assert '"numpy.linalg.inv"' in native and '"scipy.linalg.inv"' not in native
    assert '"scipy.linalg.solve"' not in ext and '"numpy.linalg.solve"' not in native


def test_exact_fixed_against_binary_fraction(tmp_path):
    # 用精确分数独立复核扩展接口的舍入，覆盖整个世界精度范围及边界。
    generate_project("import numpy as np\ndef main():\n    return np.ones(2)\n", tmp_path)
    rng = random.Random(921)
    vectors = [(0.125, 2), (0.375, 2), (-0.375, 2), (2.675, 2), (float(-(1 << 63)), 0),
               (float(1 << 63), 0), (5e-324, 38), (1e308, 38), (2., 2), (3., 2)]
    vectors.extend((rng.uniform(-1e19, 1e19) * 10 ** -p, p) for p in range(39) for _ in range(40))
    cases = []
    for x, precision in vectors:
        bits, = struct.unpack(">Q", struct.pack(">d", x))
        expected = round(Fraction.from_float(x) * 10 ** precision)
        result = f"Some({expected})" if -(1 << 63) <= expected < (1 << 63) else "None"
        cases.append(f"({bits}u64, {precision}u32, {result}),")
    code = """
#![allow(dead_code)]
mod runtime;
mod numeric;
use runtime::Value::{Float,Int};
fn main() {
    let cases: &[(u64,u32,Option<i64>)] = &[
""" + "\n".join(cases) + """
    ];
    for &(bits,p,expected) in cases {
        let x = f64::from_bits(bits);
        assert_eq!(numeric::fixed(&Float(x),p).ok(),expected,"{x} {p}");
    }
    assert_eq!(numeric::fixed(&Int(2), 2).unwrap(), 200);
    assert!(numeric::fixed(&Float(f64::NAN), 1).is_err());
    assert!(numeric::fixed(&Float(f64::INFINITY), 1).is_err());
    assert!(numeric::fixed(&Int(i128::MAX), 2).is_err());
}
"""
    check = tmp_path / "src" / "check.rs"
    check.write_text(code, encoding="utf8")
    exe = tmp_path / "fixed_test.exe"
    subprocess.run(["rustc", "--edition=2021", check, "-o", exe], check=True)
    subprocess.run([exe], check=True)

STRATEGY = """
from ese import kernel, decide, RegulateDecl
import numpy as np
import scipy.linalg as la

@decide(entity_id=6)
def factory(me, plan):
    plan.production[kernel.tick].add(entity_id=6, recipe=8, batches=np.sum(np.array([1, 2])))
    if kernel.tick == 2:
        case = me["labels"][0]
        if case == 1:
            bad = np.ones(2) / 0
        if case == 2:
            bad = la.inv(np.ones((2, 2)))
        if case == 3:
            bad = np.eye(2)[2]
        if case == 4:
            bad = np.mean(np.zeros(0))
        if case == 5:
            bad = np.array([9223372036854775807]) + 1
        if case == 6:
            bad = np.eye(2) @ np.ones(1)
        if case == 7:
            bad = np.ones(2) * 1e308 * 2
        if case == 8:
            plan.production[2].add(entity_id=7, recipe=8, batches=np.sum(np.array([2])))
        if case == 9:
            plan.production[2].add(entity_id=6, recipe=8, batches=np.mean(np.ones((1, 1)), axis=1)[0])
    return plan, 1

def regulate():
    a = np.array([[1], [2]]) + np.array([0.5, 1.5])
    means = np.mean(a, axis=1)
    x = la.solve(np.eye(2) - np.array([[0, 0.5], [0, 0]]), np.array([3, 4]))
    return RegulateDecl((0, 1), {"low": kernel.fixed(means[0], precision="p"),
                                 "high": kernel.fixed(means[1], precision="p"),
                                 "output": kernel.fixed(x[0], precision="p"),
                                 "rate": kernel.fixed(0.125, precision="r")})

def market():
    return [], [], []
"""


def test_known_float_cannot_become_production_count(tmp_path):
    source = STRATEGY.replace("np.mean(np.ones((1, 1)), axis=1)[0]", "np.mean(np.ones(1))")
    with pytest.raises(CompileError, match="batches"):
        generate_project(source, tmp_path)


def test_numeric_strategy_commit_and_failure_preserves_save(tmp_path):
    from ese.compiler.adapter import build_native
    from ese_fixtures.native import execute
    from ese_fixtures.worlds import world
    from driver.tick_runner import build_world

    binary = build_native(STRATEGY, tmp_path / "native", filename="factory.py")
    for case, reason in enumerate(("zero", "singular", "bounds", "empty", "overflow",
                                   "dimension", "non-finite", "作用域", "整数"), start=1):
        model = tmp_path / f"world{case}"
        before = tmp_path / f"saved{case}"
        target = tmp_path / f"rolled{case}"
        log = tmp_path / f"log{case}"
        build_world(dict(world({6: [case]}), precision=2)).write(str(model))
        execute(binary, "--world", model, "--mode", "market", "--ticks", 1, "--save", before)
        raw = before.read_bytes()
        saved = json.loads(raw)
        assert saved["gov"] == {"low": 200, "high": 300, "output": 500, "rate": 125000}
        assert saved["business"]["outputs"] == {"71": 3}
        message = execute(binary, "--load", before, "--ticks", 1, "--save", target,
                          "--log", log, fail=True)
        assert reason in message and "factory.py:" in message
        assert before.read_bytes() == raw and not target.exists()
        assert not log.exists() or not log.read_bytes()


def test_hot_fixed_uses_the_current_world_and_rounds_only_once():
    from driver.ese_driver import kernel
    from driver.tick_runner import TickRunner
    from ese_fixtures.worlds import world

    def market():
        assert kernel.fixed(2.0, precision="p") == 200
        assert kernel.fixed(0.125, precision="p") == 12
        assert kernel.fixed(-0.375, precision="p") == -38
        assert kernel.fixed(0.125, precision="r") == 125000
        assert kernel.fixed(2.675, precision="p") == 267
        for x in (True, None, float("inf"), float("nan")):
            with pytest.raises(ValueError):
                kernel.fixed(x, precision="p")
        with pytest.raises(OverflowError):
            kernel.fixed(2**63, precision="p")
        return [], [], []

    TickRunner(dict(world(), precision=2, rate_precision=6), dict(market=market),
               runtime="hot", mode="market").step()


def test_invalid_numeric_argument_reports_exact_line(tmp_path):
    source = 'import numpy as np\ndef main():\n    return np.zeros((0,\n        -0.5))'
    with pytest.raises(CompileError, match="bad.py:4:9: .*整数"):
        generate_project(source, tmp_path, filename="bad.py")


def test_fixed_in_interrupt_reads_pending_edits(tmp_path):
    from ese.compiler.adapter import build_native
    from driver.ese_driver import interrupt, kernel
    from ese_fixtures.native import execute
    from ese_fixtures.worlds import world
    from driver.tick_runner import TickRunner, build_world

    model = dict(world(), precision=2)
    path = tmp_path / "initial"
    build_world(model).write(str(path))

    @interrupt(when=lambda: kernel.tick == 1)
    def change():
        kernel.state["business"]["definition"]["precision"] = 3
        kernel.state["gov"]["value"] = kernel.fixed(0.125, precision="p")

    hot = TickRunner(model, dict(market=lambda: ([], [], [])), runtime="hot",
                     mode="market", macros=[change])
    assert hot.step() is None and hot.state["gov"]["value"] == 125
    source = """
from ese import interrupt, kernel

@interrupt(when=lambda: kernel.tick == 1)
def change():
    kernel.state["business"]["definition"]["precision"] = 3
    kernel.state["gov"]["value"] = kernel.fixed(0.125, precision="p")

def market(): return [], [], []
"""
    binary = build_native(source, tmp_path / "macro")
    saved = tmp_path / "paused"
    execute(binary, "--world", path, "--ticks", 1, "--mode", "market", "--save", saved)
    assert json.loads(saved.read_bytes())["state"]["gov"]["value"] == 125
