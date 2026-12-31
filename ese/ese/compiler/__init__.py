"""将静态 Python 策略生成独立 Cargo 工程。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from .translate import CompileError, Translator

__all__ = ["CompileError", "generate_project", "build_project", "compile_program", "validate_config"]


def validate_config(*, runtime=None, mode=None):
    if runtime not in ("hot", "compiled"):
        raise ValueError("runtime 必须显式指定为 hot 或 compiled")
    if mode not in ("market", "allocate"):
        raise ValueError("mode 必须显式指定为 market 或 allocate")
    return runtime, mode


_CARGO = """[package]
name = "ese_strategy"
version = "0.1.0"
edition = "2021"
build = "ese_build.rs"

[workspace]

[dependencies]
"""

_MAIN = """#![allow(dead_code,unused_imports,unused_mut,unused_variables,unused_assignments,unreachable_code,unused_braces,unused_parens)]
#[allow(unexpected_cfgs)]
mod runtime;
mod program;
mod numeric;
mod extensions;

struct Standalone;
impl runtime::Host for Standalone {
    fn call(&mut self,name:&str,_:Vec<runtime::Value>,_:runtime::Keywords)->runtime::V {
        Err(format!("{name} 需要内核运行上下文"))
    }
}

fn main() {
    let name = std::env::args().nth(1).unwrap_or_else(|| "main".to_string());
    match program::invoke(&mut Standalone, &name, Vec::new()).and_then(|v|v.json()) {
        Ok(json) => println!("{json}"),
        Err(e) => {eprintln!("{e}");std::process::exit(1)}
    }
}
"""

_EMPTY = """use crate::runtime::*;
pub fn call(name:&str,_:Vec<Value>,_:Keywords)->V { Err(format!("未引入映射 {name}")) }
"""


def generate_project(source: str, directory, *, filename="strategy.py", roster=None,
                     extensions=None, native=False) -> Path:
    """仅写入生成目录。构建之前，可由内核适配器替换默认的无参函数入口。"""
    compiler = Translator(source, str(filename), roster, extensions, native=native)
    rust = compiler.generate()
    project = Path(directory).resolve()
    src = project / "src"
    cargo = project / "Cargo.toml"
    if cargo.exists() and not cargo.read_text(encoding="utf-8").startswith(_CARGO):
        raise ValueError(f"不是编译器生成的工程目录 {project}")
    if not cargo.exists() and any((project / name).exists() for name in (
            "src", "ese_build.rs", "native_calls.txt", "Cargo.lock")):
        raise ValueError(f"请使用独立的构建目录 {project}")
    src.mkdir(parents=True, exist_ok=True)
    cargo.write_text(_CARGO, encoding="utf-8")
    (project / "ese_build.rs").write_text("fn main() {}\n", encoding="utf-8")
    (project / "native_calls.txt").write_text("", encoding="utf-8")
    if native:
        (src / "runtime.rs").write_text("pub use ese_native::values::*;\n", encoding="utf-8")
    else:
        shutil.copyfile(Path(__file__).with_name("runtime.rs"), src / "runtime.rs")
    main = _MAIN
    if native:
        main = _MAIN.split("struct Standalone;")[0] + "mod adapter;\nfn main() {adapter::main()}\n"
    (src / "main.rs").write_text(main, encoding="utf-8")
    (src / "program.rs").write_text(rust, encoding="utf-8")
    for module in ("extensions", "numeric"):
        used = compiler.used[module]
        if used:
            try:
                compiler.module(module).install(project, used, compiler.config)
            except ValueError as error:
                locations = getattr(compiler.config, "locations", {})
                prefix = next(iter(locations.values()), f"{filename}:1:1")
                raise CompileError(f"{prefix}: {error}") from error
        else:
            stub = _EMPTY
            if module == "numeric":
                stub += 'pub fn fixed(_:&Value,_:u32)->Result<i64,String> {Err("未引入 fixed".into())}\n'
            (src / f"{module}.rs").write_text(stub, encoding="utf-8")
    return project


def build_project(project, *, debug=False) -> Path:
    """默认构建 Release。仅在 debug=True 时使用 Cargo 的开发配置。"""
    if type(debug) is not bool:
        raise TypeError("debug 须为 bool")
    project = Path(project).resolve()
    # 多个策略工程可以同时构建，独立使用各自的 target，避免误用另一份可执行文件。
    target = project / "target"
    cmd = ["cargo", "build", "--target-dir", os.fspath(target)]
    if not debug:
        cmd.append("--release")
    options = dict(cwd=project, capture_output=True, encoding="utf-8", errors="replace")
    # 已缓存的依赖不刷新索引。离线解析缺包才按用户的 Cargo 配置重试。
    result = subprocess.run([*cmd, "--offline"], **options)
    if result.returncode and ("--offline" in result.stderr or "offline mode" in result.stderr):
        result = subprocess.run(cmd, **options)
    if result.returncode:
        locations = project / "native_calls.txt"
        prefix = locations.read_text(encoding="utf-8") if locations.exists() else ""
        raise CompileError(prefix + (result.stderr or result.stdout))
    profile = "debug" if debug else "release"
    return target / profile / ("ese_strategy.exe" if os.name == "nt" else "ese_strategy")


def compile_program(source: str, directory, *, filename="strategy.py", roster=None,
                    extensions=None, debug=False) -> Path:
    project = generate_project(source, directory, filename=filename, roster=roster,
                               extensions=extensions)
    return build_project(project, debug=debug)
