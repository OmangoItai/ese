"""从工作树构建 R6.1 双端 Release。Python 观测点只放在独立副本内。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter_ns


ROOT = Path(__file__).resolve().parents[3]
KERNEL = ROOT / "ese/kernel"
BUILD = ROOT / "build/r6"
HOT = BUILD / "kernel"
ENV = BUILD / "venv"
VENV = ROOT / ".venv/Scripts"
NATIVE = KERNEL / "target/release/examples/r6.exe"


def instrument():
    """只接入阶段发布和提交后观测。找不到唯一的接入位置时拒绝构建。"""
    changes = {}

    def insert(file, anchor, addition):
        path = KERNEL / "src" / file
        text = changes.get(path, path.read_text(encoding="utf-8"))
        if text.count(anchor) != 1:
            raise RuntimeError(f"R6.1 需复核观测入口 {path} {anchor}")
        changes[path] = text.replace(anchor, addition + anchor)

    # 仅向副本写入观测点。内核、驱动、默认安装环境都保持原样。
    insert("lib.rs", "mod bindings;", '''
#[allow(dead_code)]
#[path = "../examples/r6/world.rs"]
mod initial;
#[path = "../examples/r6/platform.rs"]
mod platform;
#[allow(dead_code)]
#[path = "../examples/r6/record.rs"]
mod record;
''')
    insert("bindings/mod.rs", "    m.add_class::<engine::Engine>()?;",
           "    m.add_class::<engine::R6Probe>()?;\n")
    insert("bindings/policy.rs", "        *self.2.lock().unwrap() = name;",
           "        crate::platform::phase(name);\n")
    insert("bindings/engine.rs", "fn encode_report(", 'include!("../../examples/r6/hot.rs");\n\n')
    insert("bindings/engine.rs", "        let result = encode_report(py, report, reports, moves, defaults)?;",
           "        r6_commit(py, self.policy.as_ref(py), &next, &report)?;\n")
    files = [KERNEL / x for x in ("Cargo.toml", "Cargo.lock", "pyproject.toml")]
    for source in [*files, *KERNEL.glob("src/**/*"), *KERNEL.glob("examples/r6/*.rs")]:
        if not source.is_file():
            continue
        dest = HOT / source.relative_to(KERNEL)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source in changes:
            if not dest.exists() or dest.read_text(encoding="utf-8") != changes[source]:
                dest.write_text(changes[source], encoding="utf-8")
        elif not dest.exists() or dest.read_bytes() != source.read_bytes():
            shutil.copyfile(source, dest)


def main():
    if sys.platform != "win32":
        raise SystemExit("R6.1 监护与采样需要 Windows")
    os.chdir(ROOT)
    instrument()
    # uv 按 URL 解析轮子路径。使用不含 # 的项目临时目录。
    temp = BUILD / "temp"
    temp.mkdir(exist_ok=True)
    env = dict(os.environ, CARGO_BUILD_JOBS="1", UV_OFFLINE="1",
               UV_CACHE_DIR=str(ROOT / ".uv-cache"), CARGO_NET_OFFLINE="true",
               TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp))
    info = dict(head=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                profile="release", commands=[], tools={}, sources={})
    for tool in ("rustc", "cargo", "uv", VENV / "maturin.exe", VENV / "python.exe"):
        info["tools"][Path(tool).stem] = subprocess.check_output([tool, "--version"], text=True).strip()

    def run(*args):
        command = list(map(str, args))
        start = perf_counter_ns()
        subprocess.run(command, env=env, check=True)
        info["commands"].append(dict(command=command, elapsed_ns=perf_counter_ns() - start))

    run("cargo", "build", "--manifest-path", KERNEL / "Cargo.toml", "--example", "r6",
        "--release", "--locked", "--offline", "-j", "1")
    if not (ENV / "Scripts/python.exe").exists():
        run("uv", "venv", "--offline", "--no-project", "--python", VENV / "python.exe", ENV)
    env.update(VIRTUAL_ENV=str(ENV), PYO3_PYTHON=str(ENV / "Scripts/python.exe"),
               PATH=str(ENV / "Scripts") + os.pathsep + env["PATH"])
    run(VENV / "maturin.exe", "develop", "--manifest-path", HOT / "Cargo.toml",
        "--release", "--uv", "--locked", "--offline", "-j", "1")
    files = [KERNEL / x for x in ("Cargo.toml", "Cargo.lock", "pyproject.toml")]
    files += [ROOT / "uv.lock", NATIVE, *ENV.glob("Lib/site-packages/ese_kernel/*.pyd")]
    files += [*KERNEL.glob("src/**/*"), *KERNEL.glob("examples/r6/*.rs"),
              *ROOT.glob("ese/driver/*.py"), *ROOT.glob("ese/ese/**/*.py"), *Path(__file__).resolve().parent.glob("r6_*.py")]
    for file in sorted(files):
        if file.is_file() and "target" not in file.parts:
            info["sources"][file.relative_to(ROOT).as_posix()] = sha256(file.read_bytes()).hexdigest()
    info["native_sha256"] = sha256(NATIVE.read_bytes()).hexdigest()
    info["snapshot"] = sha256(json.dumps(info["sources"], sort_keys=True).encode()).hexdigest()
    info["build_ns"] = sum(step["elapsed_ns"] for step in info["commands"])
    (BUILD / "build.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(info["snapshot"], info["build_ns"], flush=True)


if __name__ == "__main__":
    main()
