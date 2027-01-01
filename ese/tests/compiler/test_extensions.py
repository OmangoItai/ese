"""C2 原生依赖、定宽转换、声明校验与错误传播。"""
import json
import os
import subprocess

import pytest

from ese.compiler import CompileError, compile_program, generate_project
from ese.compiler.extensions import target_platform


@pytest.fixture
def mappings(tmp_path):
    crate = tmp_path / "math_lib"
    (crate / "src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text(
        '[package]\nname="math_lib"\nversion="1.0.0"\nedition="2021"\n', encoding="utf8")
    (crate / "src" / "lib.rs").write_text("""
pub fn scale(x:i64, y:u32, z:u64) -> f64 { (x + y as i64) as f64 / z as f64 }
pub fn plus(a:&[i64],shape:&[usize],out:&mut[i64],out_shape:&[usize]) {
    assert_eq!(shape,out_shape);
    for (i,&x) in a.iter().enumerate(){out[i]=x+(i as i64);}
}
""", encoding="utf8")
    (tmp_path / "batch.c").write_text("""
#include <stdint.h>
int32_t sum(int64_t x,uint32_t y,int64_t *out) { *out=x+y;return 0; }
int32_t transpose_scale(const double *a,uint32_t n,const uint64_t *dims,
                        double *out,uint32_t m,const uint64_t *shape) {
    if (n!=2 || m!=n || dims[0]!=shape[0] || dims[1]!=shape[1]) return 9;
    for (uint64_t i=0;i<shape[0]*shape[1];++i)out[i]=a[i]*2+i;
    return 0;
}
""", encoding="utf8")
    (tmp_path / "math.cpp").write_text("""
#include <stdint.h>
extern "C" int32_t half(uint64_t n,double *out) { *out=n*0.5;return 0; }
extern "C" int32_t plus(const int64_t *a,uint32_t n,const uint64_t *dims,
                         int64_t *out,uint32_t m,const uint64_t *shape) {
    if (n!=m || n!=1 || dims[0]!=shape[0]) return 10;
    for (uint64_t i=0;i<shape[0];++i)out[i]=a[i]+i;
    return 0;
}
extern "C" int32_t fail(const int64_t *a,uint32_t n,const uint64_t *dims,
                         int64_t *out,uint32_t m,const uint64_t *shape) {
    if (n) *out=9001;
    return 17;
}
""", encoding="utf8")
    rust = dict(name="math_lib", path="math_lib")
    c = dict(path="batch.c", link="ese_c", platform=target_platform())
    cpp = dict(path="math.cpp", link="ese_cpp", platform=target_platform())
    return {
        "native.scale": dict(symbol="scale", abi="rust", dependency=rust,
                             args={"x": "i64", "y": "u32", "z": "u64"}, returns="f64"),
        "native.plus": dict(symbol="plus", abi="rust", dependency=rust, args=["i64[]"], returns="i64[]"),
        "native.csum": dict(symbol="sum", abi="c", dependency=c, args=["i64", "u32"], returns="i64"),
        "native.batch": dict(symbol="transpose_scale", abi="c", dependency=c,
                             args=["f64[]"], returns={"type": "f64[]", "like": 0}),
        "native.half": dict(symbol="half", abi="c++", dependency=cpp, args=["u64"], returns="f64"),
        "native.vector": dict(symbol="plus", abi="c++", dependency=cpp, args=["i64[]"], returns="i64[]"),
        "native.fail": dict(symbol="fail", abi="c++", dependency=cpp, args=["i64[]"], returns="i64[]"),
    }


SOURCE = """import native as n
from native import plus

def main():
    v = [2, 3, 4]
    return (n.scale(-1, z=2, y=4), plus(v), n.csum(-5, 3),
            n.batch([[1.0, 2.0], [3.0, 4.0]]), n.half(9), n.vector(v), v)

def fail():
    return n.fail([1])

def overflow():
    n_value = -1
    return n.half(n_value)
"""


def test_native_build_and_execute(mappings, tmp_path):
    exe = compile_program(SOURCE, tmp_path / "build", extensions=mappings,
                          filename=tmp_path / "strategy.py")
    env = {**os.environ, "PATH": "", "PYTHONPATH": "", "PYTHONHOME": ""}
    run = subprocess.run([exe], env=env, capture_output=True, check=True)
    assert json.loads(run.stdout) == [1.5, [2, 4, 6], -2, [[2., 5.], [8., 11.]], 4.5,
                                      [2, 4, 6], [2, 3, 4]]
    err = subprocess.run([exe, "fail"], env=env, capture_output=True)
    assert err.returncode and not err.stdout
    assert "strategy.py:10:" in err.stderr.decode("utf-8")
    assert "17" in err.stderr.decode("utf-8")
    assert b"9001" not in err.stderr
    bad = subprocess.run([exe, "overflow"], env=env, capture_output=True)
    assert bad.returncode and b"u64" in bad.stderr


@pytest.mark.parametrize("error", ["platform", "type", "range", "duplicate", "arity", "name", "missing"])
def test_reject_bad_mapping_before_build(error, mappings, tmp_path):
    item = mappings["native.csum"]
    if error == "platform":
        item["dependency"]["platform"] = "other"
    elif error == "type":
        item["args"] = ["i64", "invalid"]
    elif error == "name":
        item["symbol"] = "sum;"
    elif error == "range":
        item["args"] = ["u32", "u32"]
    elif error == "arity":
        item["args"] = ["u32"]
    elif error == "missing":
        item["dependency"]["path"] = "gone.c"
    elif error == "duplicate":
        mappings = [("native.csum", item)] * 2
    with pytest.raises(CompileError, match=r"strategy\.py:[12]:\d+:"):
        generate_project("import native\ndef main(): return native.csum(-5,3)\n",
                         tmp_path / "build", filename=tmp_path / "strategy.py", extensions=mappings)
    assert not (tmp_path / "build" / "Cargo.toml").exists()


@pytest.mark.parametrize("fn,expr", [
    ("csum", "1,2"), ("scale", "1,2,3"), ("half", "1"),
])
def test_real_signature_mismatch(fn, expr, mappings, tmp_path):
    spec = mappings[f"native.{fn}"]
    if fn == "half":
        spec["symbol"] = "absent"
    else:
        spec["args"] = ["u32"] * len(spec["args"])
    with pytest.raises(CompileError, match=r"strategy\.py:2:\d+: native\."):
        compile_program(f"import native\ndef main(): return native.{fn}({expr})\n",
                        tmp_path / "build", filename=tmp_path / "strategy.py", extensions=mappings)


def test_only_used_dependencies_installed(mappings, tmp_path):
    project = generate_project("import native\ndef main(): return native.scale(2,2,2)\n",
                               tmp_path / "build", filename=tmp_path / "strategy.py", extensions=mappings)
    assert "math_lib" in (project / "Cargo.toml").read_text(encoding="utf8")
    assert "clang" not in (project / "ese_build.rs").read_text(encoding="utf8")


def test_link_prebuilt_archive_and_check_header(tmp_path, mappings):
    spec = mappings["native.csum"]
    target = spec["dependency"]["platform"]
    lib = "ese_c.lib" if target.endswith("-msvc") else "libese_c.a"
    (tmp_path / "batch.h").write_text(
        "#include <stdint.h>\nint32_t sum(int64_t, uint32_t, int64_t*);\n", encoding="utf8")
    subprocess.run(["clang", "--target=" + target, "-c", "batch.c", "-o", "batch.o"],
                   cwd=tmp_path, check=True)
    subprocess.run(["llvm-ar", "rcs", lib, "batch.o"], cwd=tmp_path, check=True)
    spec["dependency"] = dict(path=lib, link="ese_c", platform=target, header="batch.h")
    exe = compile_program("import native\ndef main(): return native.csum(-5,3)\n",
                          tmp_path / "build", filename=tmp_path / "strategy.py",
                          extensions={"native.csum": spec})
    assert json.loads(subprocess.check_output([exe])) == -2


def test_status_error_protects_saved_schedule(tmp_path, mappings):
    from ese.compiler.adapter import build_native
    from ese_fixtures.native import execute
    from ese_fixtures.worlds import world
    from driver.tick_runner import build_world

    path = tmp_path / "world.bin"
    build_world(world({6: [1, 2], 7: [1]})).write(str(path))
    program = """
from ese import decide, kernel
import native

@decide(entity_id=7)
def manufacture(me, plan):
    if kernel.tick == 1:
        plan.production[2].add(entity_id=7, recipe=8, batches=2)
    if kernel.tick == 2:
        plan.production[2].update({"batches": 3}, entity_id=7)
        native.fail([1])
    return plan, 1

def market():
    return [], [], []
"""
    original, result, log = (tmp_path / s for s in ("original", "result", "log"))
    exe = build_native(program, tmp_path / "project", filename=tmp_path / "run.py",
                       extensions=mappings)
    execute(exe, "--world", path, "--mode", "market", "--ticks", 1, "--save", original)
    raw = original.read_bytes()
    message = execute(exe, "--load", original, "--ticks", 1, "--save", result, "--log", log,
                      fail=True)
    assert "run.py:11:" in message and "17" in message
    assert original.read_bytes() == raw and not result.exists() and log.read_bytes() == b""
    fixed = program.replace("native.fail([1])", "native.vector([1])")
    exe = build_native(fixed, tmp_path / "project", filename=tmp_path / "run.py", extensions=mappings)
    execute(exe, "--load", original, "--ticks", 1, "--save", result)
    assert json.loads(result.read_bytes())["business"]["outputs"] == {"71": 3}


@pytest.mark.parametrize("number", ["-9223372036854775809", "-0.5"])
def test_signed_array_argument_reports_element_position(mappings, tmp_path, number):
    source = f"""import native
def main():
    return native.plus([[
        {number}
    ]])
"""
    with pytest.raises(CompileError, match=r"strategy.py:4:9: .*i64"):
        generate_project(source, tmp_path / "bad", extensions=mappings, filename=tmp_path / "strategy.py")


@pytest.mark.parametrize("bad", [1, [None], [("abc",)]])
def test_invalid_registration_structure_has_source_location(tmp_path, bad):
    with pytest.raises(CompileError, match=r"strategy.py:1:1: .*二元组"):
        generate_project("def main(): return 0", tmp_path, extensions=bad)
