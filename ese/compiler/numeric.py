"""编译期数值映射。构造与运算均生成 Rust 调用，不导入 Python 数值库。"""
import ast
from pathlib import Path

from .translate import ArgumentError

# SciPy 的首批两个调用通过扩展表复用官方求解器，无额外外部依赖。
BUILTIN_EXTENSIONS = {
    "scipy.linalg.solve": "numpy.linalg.solve",
    "scipy.linalg.inv": "numpy.linalg.inv",
}

# 配对顺序同时用于位置参数和具名参数的校验，第二个元素是必填参数个数。
SIGNATURES = {
    "numpy.array": (("data", "dtype"), 1),
    "numpy.zeros": (("shape", "dtype"), 1),
    "numpy.ones": (("shape", "dtype"), 1),
    "numpy.eye": (("n", "dtype"), 1),
    **{f"numpy.{op}": (("a", "axis"), 1) for op in ("sum", "min", "max", "mean")},
    "numpy.linalg.solve": (("a", "b"), 2),
    "numpy.linalg.inv": (("a",), 1),
}

def _literal_shape(node):
    if isinstance(node, (ast.List, ast.Tuple)):
        if len(node.elts) not in (1, 2):
            raise ArgumentError(node, "shape 仅支持一维或二维")
        for dim in node.elts:
            if isinstance(dim, (ast.Constant, ast.UnaryOp)):
                try:
                    value = ast.literal_eval(dim)
                except ValueError:
                    continue
                if type(value) is not int:
                    raise ArgumentError(dim, "shape 各轴长度须为整数")


def _check(param, node, kind):
    if kind == "unknown" and param != "dtype":
        return
    if param in ("a", "b", "data"):
        if kind not in ("array", "list", "tuple"):
            raise ArgumentError(node, f"{param} 须为数组或有序数值序列")
    elif param == "dtype":
        if kind in ("int64", "float64", "none"):
            return
        if not isinstance(node, ast.Constant) or node.value not in ("int64", "float64", None):
            raise ArgumentError(node, "dtype 只支持 int64、float64 或 None")
    elif param == "axis" and kind not in ("int", "none"):
        raise ArgumentError(node, "axis 只支持单个整数轴或 None")
    elif param == "shape":
        if kind not in ("int", "list", "tuple"):
            raise ArgumentError(node, "shape 须为整数或一维、二维形状")
        _literal_shape(node)
    elif param == "n" and kind != "int":
        raise ArgumentError(node, "n 须为整数")


def validate(name: str, node: ast.Call, arg_types: list[str], config=None) -> str:
    """核对调用形式。形状与轴范围等运行期条件由 numeric.rs 校验。"""
    name = BUILTIN_EXTENSIONS.get(name, name)
    if name not in SIGNATURES:
        raise ValueError(f"未映射的数值函数 {name}")
    params, required = SIGNATURES[name]
    if len(node.args) > len(params):
        raise ValueError(f"{name} 位置参数过多")
    given = {}
    args = list(zip(params, node.args))
    args.extend((kw.arg, kw.value) for kw in node.keywords)
    for (key, arg), kind in zip(args, arg_types, strict=True):
        if key not in params:
            raise ArgumentError(arg, f"{name} 不支持参数 {key}")
        if key in given:
            raise ArgumentError(arg, f"{name} 重复参数 {key}")
        _check(key, arg, kind)
        given[key] = kind
    for key in params[:required]:
        if key not in given:
            raise ValueError(f"{name} 缺少参数 {key}")
    if "axis" in params:
        # 向量按轴归约仍可能返回标量，不能将所有 axis 调用推断成数组。
        if name == "numpy.mean" and given.get("axis", "none") == "none":
            return "float"
        return "unknown"
    return "array"


def install(project: Path, used: set[str], config=None) -> None:
    """映射仅依赖标准库，按完整名称生成本次用到的入口。"""
    code = Path(__file__).with_suffix(".rs").read_text(encoding="utf8")
    allowed = sorted(set(used).intersection(SIGNATURES))
    # 运算符和切片由 runtime 转发。映射按完整名字分派，避免任意模块同名调用。
    branches = [f'        "{full}" => "{full.rsplit(".", 1)[-1]}",' for full in allowed]
    before, end = code.split("    // NUMERIC_NAMES_BEGIN")
    _, after = end.split("    // NUMERIC_NAMES_END")
    code = before + "\n".join(branches) + after
    (Path(project) / "src" / "numeric.rs").write_text(code, encoding="utf8")

