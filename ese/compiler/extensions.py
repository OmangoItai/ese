"""从静态映射生成 Rust 类型检查、C ABI 声明和原生构建步骤。"""
from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import tomllib

from .translate import ArgumentError, quote

_SCALARS = {"i64": "int64_t", "u32": "uint32_t", "u64": "uint64_t", "f64": "double"}
_ARRAYS = {"i64[]": "I", "f64[]": "F"}
_IDENTIFIER = r"[A-Za-z_][A-Za-z_0-9]*"


@dataclass
class Registry:
    filename: str
    specs: dict = field(default_factory=dict)
    locations: dict = field(default_factory=dict)

    def path(self, path):
        if not isinstance(path, str) or not path or Path(path).is_absolute():
            raise ValueError("依赖路径须相对于策略源文件")
        actual = (Path(self.filename).resolve().parent / path).resolve()
        if not actual.exists():
            raise ValueError(f"未找到原生依赖 {path}")
        return actual


def prepare(extensions, filename):
    """接受映射或具名二元组序列，后者允许在转为字典前诊断重复注册。"""
    registry = Registry(filename)
    if isinstance(extensions, Mapping):
        extensions = extensions.items()
    try:
        registrations = iter(extensions)
    except TypeError as error:
        raise ValueError("extensions 需要映射或名称与配置的二元组序列") from error
    for entry in registrations:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise ValueError("扩展声明需要名称与配置的二元组")
        name, spec = entry
        if not isinstance(name, str) or not re.fullmatch(fr"{_IDENTIFIER}(\.{_IDENTIFIER})+", name):
            raise ValueError(f"扩展需要完整 Python 函数名 {name!r}")
        if name in registry.specs:
            raise ValueError(f"重复扩展映射 {name}")
        if not isinstance(spec, Mapping) or set(spec) != {"symbol", "args", "returns", "abi", "dependency"}:
            raise ValueError(f"扩展 {name} 须提供 symbol、args、returns、abi 和 dependency")
        registry.specs[name] = spec
    return registry


@lru_cache(maxsize=1)
def target_platform():
    version = subprocess.check_output(["rustc", "-vV"], text=True)
    return next(line.split(": ", 1)[1] for line in version.splitlines() if line.startswith("host: "))


def _signature(spec):
    args = spec["args"]
    if isinstance(args, Mapping):
        names = list(args)
        if not all(isinstance(n, str) and n.isidentifier() for n in names):
            raise ValueError("扩展形参名称无效")
        args = list(args.values())
    elif isinstance(args, (list, tuple)):
        names = [f"arg{i}" for i in range(len(args))]
    else:
        raise ValueError("args 需要有序类型列表或形参映射")
    out = spec["returns"]
    like = None
    if isinstance(out, Mapping):
        if set(out) != {"type", "like"}:
            raise ValueError("数组结果声明需要 type 和 like")
        like = out["like"]
        if isinstance(like, str) and like in names:
            like = names.index(like)
        out = out["type"]
    for kind in [*args, out]:
        if not isinstance(kind, str) or kind not in _SCALARS and kind not in _ARRAYS:
            raise ValueError(f"不支持的原生类型 {kind!r}")
    if out in _ARRAYS:
        if like is None:
            like = next((i for i, kind in enumerate(args) if kind in _ARRAYS), None)
        if type(like) is not int or not 0 <= like < len(args) or args[like] not in _ARRAYS:
            raise ValueError("数组结果须指明用来分配缓冲区的数组输入")
    elif like is not None:
        raise ValueError("标量结果不能指定数组形状")
    return names, list(args), out, like


def _dependency(spec, registry):
    dep, abi = spec["dependency"], spec["abi"]
    if not isinstance(dep, Mapping) or abi not in ("rust", "c", "c++"):
        raise ValueError("abi 需要 rust、c 或 c++，dependency 需要依赖说明")
    pattern = fr"{_IDENTIFIER}(::{_IDENTIFIER})*" if abi == "rust" else _IDENTIFIER
    if not isinstance(spec["symbol"], str) or not re.fullmatch(pattern, spec["symbol"]):
        raise ValueError("原生符号名无效")
    if abi == "rust":
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", str(dep.get("name", ""))):
            raise ValueError("Rust 依赖需要包名")
        if set(dep) == {"name", "path"}:
            manifest = registry.path(dep["path"]) / "Cargo.toml"
            if not manifest.is_file() or tomllib.loads(manifest.read_text(encoding="utf-8")).get(
                    "package", {}).get("name") != dep["name"]:
                raise ValueError("Rust 依赖的 Cargo.toml 与包名不符")
        elif set(dep) != {"name", "version"} or not re.fullmatch(
                r"=?\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", str(dep["version"])):
            raise ValueError("Rust 依赖需要相对路径或锁定版本")
        return
    if dep.get("platform") != target_platform():
        raise ValueError("外部库目标平台不匹配")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", str(dep.get("link", ""))):
        raise ValueError("外部库需要链接名")
    if set(dep) - {"link", "path", "platform", "header"}:
        raise ValueError("外部库依赖含未知字段")
    path = registry.path(dep.get("path"))
    if path.suffix in (".a", ".lib"):
        if not registry.path(dep.get("header")).is_file():
            raise ValueError("外部库缺少签名校验头文件")
    elif not path.is_file() or path.suffix not in ((".c",) if abi == "c" else (".cpp", ".cc", ".cxx")):
        raise ValueError("需要对应 ABI 的源码或带头文件的静态库")


def _validate_arg(kind, actual, node):
    if actual == "unknown":
        return
    if kind in _ARRAYS:
        if actual not in ("list", "tuple", "array"):
            raise ArgumentError(node, f"{kind} 需要数组")
        if isinstance(node, (ast.List, ast.Tuple)):
            for element in node.elts:
                if isinstance(element, (ast.List, ast.Tuple)):
                    _validate_arg(kind, "list", element)
                elif isinstance(element, (ast.Constant, ast.UnaryOp)):
                    try:
                        item = ast.literal_eval(element)
                    except ValueError:
                        continue
                    _validate_arg(kind[:-2], {int: "int", float: "float"}.get(type(item)), element)
    elif kind == "f64":
        if actual not in ("float", "int"):
            raise ArgumentError(node, "f64 需要数值")
    elif actual != "int":
        raise ArgumentError(node, f"{kind} 需要整数")
    elif isinstance(node, (ast.Constant, ast.UnaryOp)):
        try:
            n = ast.literal_eval(node)
        except ValueError:
            return
        lo, hi = {"i64": (-(2**63), 2**63), "u32": (0, 2**32), "u64": (0, 2**64)}[kind]
        if not lo <= n < hi:
            raise ArgumentError(node, f"{kind} 参数超出范围")


def validate(name, node, arg_types, config):
    spec = config.specs[name]
    names, args, out, _ = _signature(spec)
    _dependency(spec, config)
    if len(node.args) > len(args) or len(arg_types) != len(args):
        raise ValueError(f"{name} 参数数量不符")
    keys = names[:len(node.args)] + [k.arg for k in node.keywords]
    if len(set(keys)) != len(names) or set(keys) != set(names):
        raise ValueError(f"{name} 形参名称重复或无效")
    raw = [*node.args, *(k.value for k in node.keywords)]
    for key, actual, value in zip(keys, arg_types, raw, strict=True):
        _validate_arg(args[names.index(key)], actual, value)
    return "array" if out in _ARRAYS else ("float" if out == "f64" else "int")


def install(project, used, config):
    """仅为已引用的函数安装依赖。SciPy 的两项官方映射复用同一套数值实现。"""
    builtins = {}
    if any(name.startswith("scipy.") for name in used):
        from .numeric import BUILTIN_EXTENSIONS
        builtins = BUILTIN_EXTENSIONS
    dispatch = []
    functions = []
    deps = {}
    foreign = {}
    locations = []
    for i, name in enumerate(sorted(used)):
        if name in builtins and (not config or name not in config.specs):
            dispatch.append(f"{quote(name)} => crate::numeric::call({quote(builtins[name])}, args, kw),")
            continue
        spec = config.specs[name]
        dep = spec["dependency"]
        locations.append(config.locations[name] + "\n")
        ns = ""
        if spec["abi"] == "rust":
            key = tuple(sorted(dep.items()))
            ns = deps.setdefault(key, f"ese_dep_{len(deps)}")
        else:
            key = tuple(sorted(dep.items())), spec["abi"]
            foreign.setdefault(key, []).append((spec, config.locations[name]))
        dispatch.append(f"{quote(name)} => call_{i}(args, kw),")
        functions.append(_function(i, spec, ns))
    with (project / "Cargo.toml").open("a", encoding="utf-8") as manifest:
        for key, ns in deps.items():
            dep = dict(key)
            manifest.write(f'\n[dependencies.{ns}]\npackage = {json.dumps(dep["name"])}\n')
            if "path" in dep:
                path = config.path(dep["path"]).as_posix()
                manifest.write(f'path = {json.dumps(path, ensure_ascii=False)}\n')
            else:
                manifest.write('version = "=' + dep["version"].lstrip("=") + '"\n')
    if foreign:
        _build_script(project, foreign, config)
    code = ["use crate::runtime::*;"]
    if functions:
        code.append(Path(__file__).with_suffix(".rs").read_text(encoding="utf-8"))
    code.extend(functions)
    code.extend(["pub fn call(name:&str,args:Vec<Value>,kw:Keywords)->V { match name {",
                 *dispatch, '_ => Err(format!("未注册原生调用 {name}")),}}'])
    (project / "src" / "extensions.rs").write_text("\n".join(code), encoding="utf-8")
    (project / "native_calls.txt").write_text("".join(locations), encoding="utf-8")


def _function(index, spec, ns):
    names, args, out, like = _signature(spec)
    foreign = spec["abi"] != "rust"
    lines = [f"fn call_{index}(args:Vec<Value>,kw:Keywords)->V {{",
             "let a=bind(&[" + ",".join(quote(n) for n in names) + "],args,kw)?;"]
    types, params = [], []
    for i, kind in enumerate(args):
        if kind in _SCALARS:
            types.append(kind)
            if kind == "f64":
                params.append(f"a[{i}].number()?")
            else:
                params.append(f'{kind}::try_from(a[{i}].integer()?).map_err(|_|"扩展 {kind} 参数溢出")?')
            continue
        scalar = kind[:-2]
        lines += [f"let b{i}=buffer(&a[{i}],{str(kind=='f64[]').lower()})?;",
                  f"let Buffer::{_ARRAYS[kind]}(input{i})=&b{i}.data else{{unreachable!()}};"]
        if foreign:
            lines.append(f"let axes{i}:Vec<u64>=b{i}.shape.iter().map(|&v|v as u64).collect();")
            types.extend([f"*const {scalar}", "u32", "*const u64"])
            params.extend([f"input{i}.as_ptr()", f"axes{i}.len() as u32", f"axes{i}.as_ptr()"])
        else:
            types.extend([f"&[{scalar}]", "&[usize]"])
            params.extend([f"input{i}", f"&b{i}.shape"])
    if out in _ARRAYS:
        scalar = out[:-2]
        lines.append(f"let mut output=vec![{scalar}::default();input{like}.len()];")
        if foreign:
            types.extend([f"*mut {scalar}", "u32", "*const u64"])
            params.extend(["output.as_mut_ptr()", f"axes{like}.len() as u32", f"axes{like}.as_ptr()"])
        else:
            types.extend([f"&mut [{scalar}]", "&[usize]"])
            params.extend(["&mut output", f"&b{like}.shape"])
    elif foreign:
        types.append(f"*mut {out}")
        params.append("&mut output")
        lines.append(f"let mut output={out}::default();")
    if foreign:
        decl = ",".join(f"x{i}:{kind}" for i, kind in enumerate(types))
        lines += [
            'extern "C" {',
            f'#[link_name={quote(spec["symbol"])}] fn foreign_{index}({decl})->i32;',
            '}',
            '// 参数在下方的同步调用结束前不释放。第三方实现负责遵守已核对的 C ABI。',
            f'let status=unsafe{{foreign_{index}({",".join(params)})}};',
            'if status!=0{return Err(format!("原生调用失败，状态码 {status}"));}',
        ]
    else:
        result = "()" if out in _ARRAYS else out
        lines.append(f'let function: fn({",".join(types)})->{result}={ns}::{spec["symbol"]};')
        assign = "" if out in _ARRAYS else "let output="
        lines.append(f'{assign}function({",".join(params)});')
    if out == "f64[]":
        lines.append('if output.iter().any(|v|!v.is_finite()){return Err("扩展返回非有限数组".into());}')
    if out in _ARRAYS:
        lines.append(f"Ok(Value::Array(Array{{shape:b{like}.shape,data:Buffer::{_ARRAYS[out]}(output)}}))")
    elif out == "f64":
        lines.append('if !output.is_finite(){return Err("扩展返回非有限值".into());}')
        lines.append("Ok(Value::Float(output))")
    else:
        lines.append("Ok(Value::Int(output.into()))")
    lines.append("}")
    return "\n".join(lines)


def _c_signature(spec):
    _, args, out, _ = _signature(spec)
    fields = []
    for kind in args:
        if kind in _SCALARS:
            fields.append(_SCALARS[kind])
        else:
            fields += ["const " + _SCALARS[kind[:-2]] + "*", "uint32_t", "const uint64_t*"]
    if out in _SCALARS:
        fields.append(_SCALARS[out] + "*")
    else:
        fields += [_SCALARS[out[:-2]] + "*", "uint32_t", "const uint64_t*"]
    return ", ".join(fields)


def _build_script(project, foreign, registry):
    """编译器以函数指针核对声明。由最终链接核对 C 名称，不猜测二进制签名。"""
    script = [r'''
use std::{env,process::Command,path::PathBuf};
fn run(tool:&str,args:&[&str]) {
    let result=Command::new(tool).args(args).status().unwrap_or_else(|e|panic!("{tool} {e}"));
    if !result.success(){panic!("{tool} {args:?} 编译失败");}
}
fn main(){
    let out=PathBuf::from(env::var_os("OUT_DIR").unwrap());
''']
    seen = set()
    for i, ((deps, abi), group) in enumerate(foreign.items()):
        dep = dict(deps)
        source = registry.path(dep["path"])
        binary = source.suffix in (".lib", ".a")
        header = registry.path(dep["header"]) if binary else source
        if dep["link"] in seen:
            raise ValueError(f"链接名冲突 {dep['link']}")
        seen.add(dep["link"])
        name = dep["link"]
        windows = dep["platform"].endswith("-msvc")
        lib = f"{name}.lib" if windows else f"lib{name}.a"
        if binary and source.name != lib:
            raise ValueError(f"静态库文件名须与链接名一致 {lib}")
        target = "c" if abi == "c" else "cpp"
        check = project / f"ese_verify_{i}.{target}"
        verify = ["#include <stdint.h>", f'#include "{header.as_posix()}"']
        symbols = set()
        for j, (spec, loc) in enumerate(group):
            symbol = spec["symbol"]
            if symbol in symbols:
                raise ValueError(f"{loc}: 重复的 C 符号 {symbol}")
            symbols.add(symbol)
            verify.append(f"int32_t (*const ese_check_{i}_{j})({_c_signature(spec)})=&{symbol};")
        check.write_text("\n".join(verify) + "\n", encoding="utf-8")
        cc = "clang" if abi == "c" else "clang++"
        flags = ["--target=" + dep["platform"], "-std=c11" if abi == "c" else "-std=c++17"]
        if abi == "c":
            flags.append("-Werror=incompatible-function-pointer-types")
        if not windows:
            flags.append("-fPIC")
        script.extend([
            f'assert_eq!(env::var("TARGET").unwrap(),{quote(dep["platform"])},"目标平台不符");',
            f'println!("cargo:rerun-if-changed={{}}",{quote(header.as_posix())});',
            f'println!("cargo:rerun-if-changed={{}}",{quote(source.as_posix())});',
            f'println!("cargo:rerun-if-changed={check.name}");',
        ])
        if binary:
            flags.extend(["-fsyntax-only", check.name])
            script.append(f'run("{cc}",&[{",".join(map(quote, flags))}]);')
            script.append(f'println!("cargo:rustc-link-search=native={{}}",{quote(source.parent.as_posix())});')
        else:
            flags.extend(["-c", check.name, "-o"])
            script.extend([
                f'let obj=out.join("ese_{i}.o");',
                f'let lib=out.join("{lib}");',
                f'run("{cc}",&[{",".join(map(quote, flags))},obj.to_str().unwrap()]);',
                'run("llvm-ar",&["rcs",lib.to_str().unwrap(),obj.to_str().unwrap()]);',
                'println!("cargo:rustc-link-search=native={}",out.display());',
            ])
        script.append(f'println!("cargo:rustc-link-lib=static={name}");')
        if abi == "c++" and not windows:
            std = "c++" if "apple" in dep["platform"] else "stdc++"
            script.append(f'println!("cargo:rustc-link-lib=dylib={std}");')
    script.append("}")
    (project / "ese_build.rs").write_text("\n".join(script), encoding="utf-8")
