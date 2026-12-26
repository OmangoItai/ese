"""Cross-check C3 native results without importing the simulation or requiring NumPy.

python -B tools/check_compiler_numeric.py --linux docker
The Linux backend uses a local, offline, read-only image by default.  To use
an installed WSL Debian with rustc on PATH, pass --linux wsl.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = next(p for p in Path(__file__).resolve().parents if (p / "kernel" / "Cargo.toml").is_file())
HERE = ROOT / "build" / "cross-check"
IMAGE = "rust:1.87-slim-bookworm"

SOURCE = """
import numpy as np
from scipy.linalg import solve as sci_solve, inv as sci_inv

def io_model():
    a = np.array([[0, 0.5], [0, 0]])
    y = np.array([3, 4])
    x = np.linalg.solve(np.eye(2) - a, y)
    return x, a @ x + y, sci_solve(np.eye(2) - a, y)

def ties():
    a = np.array([[3, 8], [-3, 1]])
    y = np.array([7, 3])
    return np.linalg.solve(a, y), sci_solve(a, y), np.linalg.inv(a), sci_inv(a)

def pivot():
    a = np.array([[0, 2, 3], [7, 3, 5], [-2, 3, 1]])
    y = np.array([[0.5, -7], [6, 3.25], [4.5, -3.1]])
    x = np.linalg.solve(a, y)
    return x, sci_solve(a, y), np.linalg.inv(a), sci_inv(a), a @ x

def broadcast():
    a = np.array([[1], [2]]) + np.array([0.5, 1.5])
    return a, np.mean(a, axis=1), np.min(a, -1), np.max(a, 0), np.sum(a)

def arrays():
    x = np.array([[0.3, -2.5, 0.1], [0.7, 11.0, -0.7]], dtype=np.float64)
    y = np.array([0.75, 0.01, -3])
    return x.T, x[::-1, ::-2], x[:, 0], x @ y, y @ y, x @ x.T, y @ x.T, (x + y) * y / 3

def order():
    a = np.array([1e16, 1.0, -1e16, 3.0])
    return np.sum(a), np.mean(a), a @ np.ones(4), a / 7.0, 0.1 + 0.2

def limits():
    return (np.array([-0.0, 0.0, 5e-324, 2.2250738585072014e-308, 1.0000000000000002, 1.7976931348623157e308]),
            np.array([-9223372036854775808, 9223372036854775807]), np.sum(np.zeros((3, 0)), axis=1),
            np.eye(3, dtype=np.int64), np.ones(2, dtype=np.int64) * -3)
"""

# Only the display layer differs from the normal standalone program.  Emit exact
# binary64 payloads before any JSON round-trip or string formatting can round them.
HARNESS = r"""
#![allow(dead_code,unused_imports,unused_mut,unused_variables,unused_assignments,unreachable_code,unused_braces)]
mod runtime;
mod program;
mod numeric;
mod extensions;
use runtime::{Buffer, Host, Keywords, Value, V};

struct Context;
impl Host for Context {
    fn call(&mut self, name:&str,_args:Vec<Value>,_kw:Keywords)->V {
        Err(format!("unexpected kernel callback {name}"))
    }
}

fn dump(name: &str, x: Value) {
    match x {
        Value::Tuple(values) => {
            for (i, item) in values.into_iter().enumerate() {dump(&format!("{name}.{i}"),item);}
        }
        Value::Array(a) => {
            match a.data {
                Buffer::F(v) => {
                    print!("{name}\tf64\t{:?}\t",a.shape);
                    for x in v {print!("{:016x} ",x.to_bits());}
                }
                Buffer::I(v) => {
                    print!("{name}\ti64\t{:?}\t",a.shape);
                    for x in v {print!("{:016x} ",x as u64);}
                }
            }
            println!();
        }
        Value::Float(x) => println!("{name}\tf64\t[]\t{:016x}",x.to_bits()),
        Value::Int(x) => println!("{name}\ti64\t[]\t{:016x}",i64::try_from(x).unwrap() as u64),
        _ => panic!("unexpected value at {name}"),
    }
}

fn main()->Result<(),String> {
    for &name in program::FUNCTIONS {
        dump(name,program::invoke(&mut Context,name,vec![])?);
    }
    for (i,(x,p)) in [(2.0,2),(3.0,2),(0.125,2),(0.375,2),(-0.125,2),(-0.375,2),
                      (0.1,17), (f64::from_bits(1),38), (-9223372036854775808.0,0)].into_iter().enumerate() {
        dump(&format!("fixed.{i}"), Value::Int(numeric::fixed(&Value::Float(x),p)?.into()));
    }
    Ok(())
}
"""


def generate(working):
    sys.path.insert(0, str(ROOT))
    from ese import compiler

    src = compiler.generate_project(SOURCE, working, filename="cross.py") / "src"
    (src / "bits.rs").write_text(HARNESS, encoding="utf8", newline="\n")
    (working / "cross.py").write_text(SOURCE, encoding="utf8", newline="\n")
    digest = hashlib.sha256()
    for path in sorted(src.glob("*.rs")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return src, digest.hexdigest()


def run(command, *, cwd=HERE, env=None):
    p = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=180)
    if p.returncode:
        error = p.stderr or p.stdout
        encoding = "utf-16-le" if b"\x00" in error else "utf8"
        raise RuntimeError(f"{command[0]} exited {p.returncode}\n{error.decode(encoding,'replace')}")
    return p.stdout.decode("utf8").replace("\r\n", "\n")


def flags(profile):
    debug = profile == "debug"
    checks = "yes" if debug else "no"
    return ["--edition=2021", "-C", f"opt-level={0 if debug else 3}", "-C",
            f"debug-assertions={checks}", "-C", f"overflow-checks={checks}"]


def host(src, working):
    env = {**os.environ, "TMP": str(working), "TEMP": str(working), "CARGO_NET_OFFLINE": "true"}
    version = run(["rustc", "-vV"], cwd=working, env=env)
    if "windows" not in version:
        raise RuntimeError("This check requires a Windows rustc host")
    results = {}
    for profile in ("debug", "release"):
        exe = working / f"{profile}.exe"
        run(["rustc", *flags(profile), str(src / "bits.rs"), "-o", str(exe)], cwd=working, env=env)
        results[f"windows-{profile}"] = run([str(exe)], cwd=working, env=env)
    return version, results


def linux(src, backend):
    if backend == "docker":
        command = [
            "docker", "run", "--rm", "--pull=never", "--network=none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
            "--mount", f"type=bind,src={src},dst=/work,readonly",
            "--tmpfs", "/tmp:rw,exec,nosuid,nodev,size=512m", "--workdir=/work", IMAGE,
        ]
        path = "bits.rs"
    else:
        command = ["wsl.exe", "--distribution", "Debian", "--exec"]
        path = run([*command, "wslpath", "-a", str(src / "bits.rs")]).strip()
    script = [
        "set -eu",
        "cat /etc/debian_version",
        "rustc -vV",
        "work=/tmp" if backend == "docker" else 'work=$(dirname "$1")/../wsl; mkdir -p "$work"',
        'export TMPDIR="$work" CARGO_NET_OFFLINE=true',
    ]
    for profile in ("debug", "release"):
        script += [
            f"echo =={profile}==",
            "rustc " + " ".join(flags(profile)) + f' "$1" -o "$work/{profile}"',
            f'"$work/{profile}"',
        ]
    stdout = run([*command, "sh", "-ec", "\n".join(script), "cross-check", path])
    version, traces = stdout.split("==debug==\n", 1)
    debug, release = traces.split("==release==\n", 1)
    return version, {"linux-debug": debug, "linux-release": release}


def check(trace):
    rows = {}
    counts = {"f64": 0, "i64": 0}
    for line in trace.splitlines():
        name, kind, shape, raw = line.split("\t")
        shape = json.loads(shape)
        words = raw.split()
        size = 1
        for dim in shape:
            size *= dim
        if len(words) != size or name in rows or any(len(w) != 16 for w in words):
            raise ValueError(f"malformed data at {name}")
        counts[kind] += size
        rows[name] = kind, shape, words

    def expected(name, kind, shape, values):
        fmt = ">d" if kind == "f64" else ">q"
        words = [struct.pack(fmt, x).hex() for x in values]
        if rows[name] != (kind, shape, words):
            raise ValueError(f"reference mismatch for {name}: {rows[name]}")
    expected("io_model.0", "f64", [2], [5, 4])
    expected("broadcast.1", "f64", [2], [2, 3])
    expected("order.0", "f64", [], [3.0])
    expected("limits.0", "f64", [6], [-0., 0., 5e-324, sys.float_info.min, 1.0000000000000002, sys.float_info.max])
    expected("limits.1", "i64", [2], [-(2**63), 2**63-1])
    coefficients = [(2., 2), (3., 2), (.125, 2), (.375, 2), (-.125, 2), (-.375, 2),
                    (.1, 17), (5e-324, 38), (float(-(2**63)), 0)]
    for i, (x, precision) in enumerate(coefficients):
        exact = round(Fraction.from_float(x) * 10**precision)
        expected(f"fixed.{i}", "i64", [], [exact])
    for name, left, right in [("io_model",0,1), ("io_model",0,2), ("ties",0,1), ("ties",2,3),
                              ("pivot",0,1), ("pivot",2,3)]:
        if rows[f"{name}.{left}"] != rows[f"{name}.{right}"]:
            raise ValueError(f"inconsistent numerical mappings for {name}")
    return {"rows": len(rows), **counts}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--linux", choices=("docker", "wsl", "off"), default="docker")
    args = parser.parse_args()
    working = HERE / "ese.compiler"
    working.mkdir(parents=True, exist_ok=True)
    src, sources = generate(working)
    win, traces = host(src, working)
    report = {"module": "ese.compiler", "generated_sources_sha256": sources, "windows": win,
              "linux_backend": args.linux, "runs": {}}
    report["values_per_run"] = check(traces["windows-debug"])
    if args.linux != "off":
        distro, more = linux(src, args.linux)
        report["linux"] = distro
        traces.update(more)
    for name, trace in traces.items():
        data = trace.encode("utf8")
        (working / f"{name}.bits").write_bytes(data)
        check(trace)
        report["runs"][name] = hashlib.sha256(data).hexdigest()
    report["equal"] = len(set(traces.values())) == 1
    raw = json.dumps(report, indent=2, ensure_ascii=False)
    (working / "result.json").write_text(raw + "\n", encoding="utf8")
    print(raw)
    if not report["equal"]:
        raise SystemExit("Trace mismatch. Compare the .bits files in " + str(working))


if __name__ == "__main__":
    main()
