"""Prepare single-entry variants before running a compiled experiment."""
import ast


def variants(source, entry, alternatives):
    """Replace one top-level function, preserving its binding and all other code."""
    if not isinstance(source, str):
        raise TypeError("编译对照实验需要策略源码，不能在已构建的程序中替换单个函数")
    functions = [f for f in ast.parse(source).body if isinstance(f, ast.FunctionDef)
                 and f.name == entry]
    if len(functions) != 1:
        raise ValueError(f"策略源码须包含唯一的顶层函数 {entry}")
    original = functions[0]
    lines = source.splitlines(keepends=True)
    prefix = "".join(lines[:original.lineno - 1])
    suffix = "".join(lines[original.end_lineno:])
    result = {}
    for name, replacement in alternatives.items():
        if not isinstance(replacement, str):
            raise TypeError(f"对照组 {name} 需要函数源码")
        nodes = ast.parse(replacement).body
        if (len(nodes) != 1 or not isinstance(nodes[0], ast.FunctionDef)
                or nodes[0].name != entry or nodes[0].decorator_list):
            raise ValueError(f"对照组 {name} 只能提供函数 {entry} 的定义，沿用原挂载")
        result[name] = prefix + replacement + "\n" + suffix
    return result
