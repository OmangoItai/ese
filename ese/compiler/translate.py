"""静态分析和 Rust 源码生成。用户代码在构建期间不会被 import、eval 或执行。"""
from __future__ import annotations

import ast
import csv
from dataclasses import dataclass
from importlib import import_module
import math
from pathlib import Path


class CompileError(ValueError):
    """失败位置使用 Python 源文件名、从 1 开始的行列。"""


class ArgumentError(ValueError):
    """A mapping can report the precise argument or element that failed validation."""

    def __init__(self, node, message):
        self.node = node
        super().__init__(message)


@dataclass(frozen=True)
class Expr:
    rust: str
    kind: str = "unknown"
    queue: str | None = None


def quote(s):
    # Rust 字符串字面量，不能直接插入策略名、文件名或常量。
    table = {'"': '\\"', '\\': '\\\\', '\t': '\\t', '\r': '\\r', '\n': '\\n'}
    return '"' + ''.join(table.get(c, c if c.isprintable() else f'\\u{{{ord(c):x}}}') for c in s) + '"'


def vec(parts):
    return "vec![" + ",".join(parts) + "]"


def _argument_fields(fn, arg, grouped):
    """Prove direct field reads. A dynamic key, alias or helper call needs the whole input."""
    parent = {child: node for node in ast.walk(fn) for child in ast.iter_child_nodes(node)}
    fields = set()
    for ref, access in parent.items():
        if not isinstance(ref, ast.Name) or ref.id != arg:
            continue
        if not isinstance(ref.ctx, ast.Load):
            return None
        if grouped:
            if not isinstance(access, ast.Subscript) or access.value is not ref:
                return None
            ref, access = access, parent[access]
        if isinstance(access, ast.Attribute) and access.value is ref:
            fields.add(access.attr)
        elif (isinstance(access, ast.Subscript) and access.value is ref
              and isinstance(access.slice, ast.Constant) and isinstance(access.slice.value, str)):
            fields.add(access.slice.value)
        else:
            return None
    return sorted(fields)


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        if base:
            return f"{base}.{node.attr}"
    return ""


def literal(value):
    if value is None:
        return Expr("Value::None", "none")
    if isinstance(value, bool):
        return Expr(f"Value::Bool({str(value).lower()})", "bool")
    if isinstance(value, int) and -(2**127) <= value < 2**127:
        return Expr(f"Value::Int({value}i128)", "int")
    if isinstance(value, float) and math.isfinite(value):
        return Expr(f"Value::Float({value!r}f64)", "float")
    if isinstance(value, str):
        return Expr(f"Value::str({quote(value)})", "str")
    raise ValueError("只支持 None、布尔、i128 范围内的整数、有限浮点数和字符串")


_ESE_MODULES = {"ese", "ese_driver", "ese_kernel", "driver", "driver.ese_driver",
                "driver.tick_runner", "driver.declarations", "driver.scopes"}
_LIQUIDATION = {
    "SettleInKind": ("e", "debt_id", "good_id", "qty", "amount"),
    "Auction": ("e", "buyer_id", "good_id", "qty", "price"),
    "WriteOff": ("e", "debt_id", "amount"),
    "TransferAsset": ("e", "recipient_id", "good_id", "qty"),
    "AssignClaim": ("e", "recipient_id", "debt_id"),
}
_ESE_NAMES = {"kernel", "decide", "interrupt", "terminate", "Listing", "Fill", "RegulateDecl",
              *_LIQUIDATION}
_ATTRS = {"tick": "int", "mode": "str", "state": "map", "subjects": "tuple",
          "plan": "plan", "orders": "view", "gi": "global", "mi": "view", "gov": "view",
          "good": "view"}
_TRADE = {"seller_id", "buyer_id", "good_id", "qty", "price"}
_ORDER = {"seller_id", "buyer_id", "good_id", "qty", "price_min", "price_max", "deleted_at"}
_QUEUES = {
    "production": {"entity_id", "recipe", "batches"},
    "layoffs": {"entity_id", "count"},
    "goods": _TRADE,
    "employment": _TRADE,
    "loans": _TRADE | {"duration"},
    "goods_orders": _ORDER,
    "labor_orders": _ORDER | {"duration"},
    "loan_orders": _ORDER | {"duration"},
    "cancels": {"entity_id", "order_id"},
}
_DECL = {
    **{name: (fields, len(fields), len(fields)) for name, fields in _LIQUIDATION.items()},
    "Fill": (("seller_id", "buyer_id", "good_id", "qty", "price", "duration", "ask_order", "bid_order"), 5, 6),
    "Listing": (("good_id", "qty", "price_min", "price_max", "deleted_at", "seller_id", "buyer_id", "duration"), 5, 5),
    "RegulateDecl": (("tax_ratio", "gov_next"), 0, 2),
}
_BUILTINS = {"min": (1, None), "max": (1, None), "len": (1, 1), "enumerate": (1, 2),
             "range": (1, 3), "sum": (1, 2)}
_METHODS = {"append": (1, "none"), "total": (1, "int"), "add": (0, "none"), "find": (0, "tuple"),
            "update": (1, "int"), "delete": (0, "int"), "ticks": (0, "tuple")}
_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
        ast.Mod: "%", ast.MatMult: "@", ast.And: "and", ast.Or: "or", ast.Not: "not",
        ast.USub: "-", ast.UAdd: "+", ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<",
        ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Is: "is", ast.IsNot: "is not",
        ast.In: "in", ast.NotIn: "not in"}
_NUMBERS = {"int", "float"}
_ENTRIES = {"market": 0, "allocate": 0, "regulate": 0, "admit": 1, "order_due": 1,
            "order_debts": 2, "declare_bankruptcy": 1, "kind": 1}
_CONTEXT_RETURNS = {"market", "order_due", "order_debts", "declare_bankruptcy"}
_UNKNOWN = "unknown"


class Translator:
    def __init__(self, source, filename, roster=None, extensions=None):
        self.filename = filename
        self.source = source
        try:
            self.tree = ast.parse(source, filename=filename)
            # 让 Python 自身检查错误的 break、重复形参、重复关键字等。
            compile(self.tree, filename, "exec", dont_inherit=True)
        except SyntaxError as e:
            raise CompileError(f"{filename}:{e.lineno}:{e.offset}: {e.msg}") from e
        self.imports = {}
        self.functions = {}
        self.fn_ids = {}
        self.constants = {}
        self.macros = []
        self.decisions = []
        self.priority = {}
        self.returns = {}
        self.roster = roster
        self.used = {"extensions": set(), "numeric": set()}
        self.config = extensions
        self.external = set()
        self._modules = {}
        self.local = {}
        self.types = {}
        self._resolving = set()
        self._serial = 0
        self.current = None
        if extensions is not None:
            try:
                self.config = self.module("extensions").prepare(extensions, filename)
                self.external = set(self.config.specs)
            except ValueError as e:
                self.error(self.tree, str(e))

    def module(self, name):
        if name not in self._modules:
            try:
                self._modules[name] = import_module(f"{__package__}.{name}")
            except ModuleNotFoundError as e:
                if e.name != f"{__package__}.{name}":
                    raise
                raise CompileError(f"{self.filename}:1:1: 未安装 {name} 映射") from e
        return self._modules[name]

    def pos(self, node):
        line = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0)
        line_text = self.source.splitlines()[line- 1] if self.source else ""
        col = len(line_text.encode("utf8")[: col].decode("utf8", errors="ignore")) + 1
        return f"{self.filename}:{line}:{col}"

    def error(self, node, reason):
        raise CompileError(f"{self.pos(node)}: {reason}")

    def checked(self, node, rust):
        return f'({rust}).map_err(|err| format!("{{}}: {{}}", {quote(self.pos(node))},err))?'

    def unique(self, prefix="tmp"):
        self._serial += 1
        return f"{prefix}_{self._serial}"

    def resolve(self, node):
        raw = dotted(node)
        first, dot, suffix = raw.partition(".")
        if first in self.local:
            return ""
        expanded = self.imports.get(first, first) + dot + suffix
        for module in sorted(_ESE_MODULES, key=len, reverse=True):
            if expanded.startswith(module + "."):
                return expanded[len(module) + 1: ]
        return expanded

    def add_import(self, node):
        if isinstance(node, ast.ImportFrom) and (node.level or node.module is None):
            self.error(node, "不支持相对导入")
        for item in node.names:
            source = item.name
            if isinstance(node, ast.ImportFrom):
                source = f"{node.module}.{item.name}"
                alias = item.asname or item.name
            else:
                alias = item.asname or item.name.split(".")[0]
            module, _, name = source.rpartition(".")
            permitted = (source in _ESE_MODULES or module in _ESE_MODULES and name in _ESE_NAMES
                         or source in ("numpy", "numpy.linalg", "scipy", "scipy.linalg")
                         or source.startswith(("numpy.", "scipy.linalg."))
                         or any(c == source or c.startswith(source + ".") for c in self.external))
            if not permitted or name == "*":
                self.error(item, f"未映射的导入 {source}")
            self.imports[alias] = alias if isinstance(node, ast.Import) and not item.asname else source

    def constant(self, node):
        if isinstance(node, ast.Name) and node.id in self.constants:
            node = self.constants[node.id]
        try:
            return ast.literal_eval(node)
        except (TypeError, ValueError) as e:
            self.error(node, f"配置需要静态字面量 ({type(e).__name__})")

    def tag(self, node, value):
        if isinstance(value, str):
            matches = set()
            if self.roster is not None:
                try:
                    with Path(self.roster).open(encoding="utf-8-sig", newline="") as stream:
                        rows = csv.reader(stream)
                        if next(rows, None) != ["kind", "id", "name"]:
                            self.error(node, "主体名册列须为 kind,id,name")
                        matches = {int(n) for kind, n, name in rows if kind == "entity_label" and value == name}
                except (OSError, ValueError) as e:
                    self.error(node, f"主体名册无效 {e}")
            if len(matches) != 1:
                self.error(node, f"无法唯一解析主体标签 {value!r}")
            value = matches.pop()
        if type(value) is not int or not 0 <= value < 2**32:
            self.error(node, f"主体标签无效 {value!r}")
        return value

    def decorator(self, fn):
        if len(fn.decorator_list) != 1:
            self.error(fn, "策略只允许单个挂载装饰器")
        d = fn.decorator_list[0]
        if not isinstance(d, ast.Call) or d.args or any(not k.arg for k in d.keywords):
            self.error(d, "需要带具名配置的策略或宏装饰器")
        name = self.resolve(d.func)
        kw = {k.arg: k.value for k in d.keywords}
        if name == "decide":
            if kw.keys() - {"entity_id", "labels", "mode"} or len(fn.args.args) != 2:
                self.error(d, "decide 需要 (self, plan) 及合法挂载字段")
            vals = {key: self.constant(x) for key, x in kw.items()}
            entity, tags, mode = vals.get("entity_id"), vals.get("labels", []), vals.get("mode", "each")
            if (not isinstance(tags, (list, tuple)) or bool(tags) == (entity is not None)
                    or mode not in ("each", "once")):
                self.error(d, "decide 须指定 entity_id 或非空 labels 及 each/once")
            if entity is not None and (type(entity) is not int or not 0 < entity < 2**32
                                       or mode != "each" or any(entity == e for _, e, _, _ in self.decisions)):
                self.error(d, "decide 专属主体无效或重复")
            self.decisions.append((fn.name, entity, sorted({self.tag(d, t) for t in tags}), mode))
        elif name in ("interrupt", "terminate"):
            if kw.keys() != {"when"} or fn.args.args:
                self.error(d, "宏需要无参函数和 when 条件")
            cond = kw["when"]
            if isinstance(cond, ast.Lambda) and not (cond.args.args or cond.args.vararg or cond.args.kwarg
                                                    or cond.args.kwonlyargs or cond.args.posonlyargs):
                key = f"$when{len(self.macros)}"
                ret = ast.copy_location(ast.Return(value=cond.body), cond.body)
                pred = ast.copy_location(ast.FunctionDef(name=key, args=cond.args, body=[ret],
                                        decorator_list=[], returns=None, type_comment=None, type_params=[]), cond)
                self.functions[key] = pred
            elif isinstance(cond, ast.Name) and cond.id in self.functions and not self.functions[cond.id].args.args:
                key = cond.id
            else:
                self.error(cond, "when 需要静态可解析的无参函数或 lambda")
            self.macros.append((name, key, fn.name))
        else:
            self.error(d, "不支持的装饰器")

    def collect(self):
        for node in self.tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self.add_import(node)
            elif isinstance(node, ast.FunctionDef):
                a = node.args
                if a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or getattr(node, "type_params", ()):
                    self.error(node, "不支持可变参数、仅位置、仅关键字或泛型形参")
                if node.name in self.functions or node.name in self.constants or node.name in self.imports:
                    self.error(node, "函数名重复")
                self.functions[node.name] = node
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if len(targets) != 1 or not isinstance(targets[0], ast.Name) or node.value is None:
                    self.error(node, "顶层只支持命名常量")
                key = targets[0].id
                if key in self.constants or key in self.functions or key in self.imports:
                    self.error(node, "常量重复定义")
                self.constants[key] = node.value
            elif not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
                self.error(node, f"不支持顶层 {type(node).__name__}")
        if "priority" in self.constants:
            n = self.constants["priority"]
            priorities = self.constant(n)
            if not isinstance(priorities, dict):
                self.error(n, "priority 须为映射")
            for key, value in priorities.items():
                label = self.tag(n, key)
                if type(value) is not int and not (type(value) is float and math.isfinite(value)):
                    self.error(n, "priority 须为有限数值")
                if self.priority.setdefault(label, value) != value:
                    self.error(n, "标签优先级冲突")
        for fn in list(self.functions.values()):
            if fn.decorator_list:
                self.decorator(fn)
            elif fn.name in _ENTRIES and len(fn.args.args) != _ENTRIES[fn.name]:
                self.error(fn, f"{fn.name} 需要 {_ENTRIES[fn.name]} 个形参")
        self.fn_ids = {name:f"f{i}" for i, name in enumerate(self.functions)}

    def generate(self):
        self.collect()
        for name, node in self.constants.items():
            self.expression(node)
        functions = [self.function(fn) for fn in self.functions.values()]
        calls = [f"{quote(name)}=>{symbol}(host,args)" for name, symbol in self.fn_ids.items()]
        decisions = [f"({quote(name)}, {f'Some({e})' if e else 'None'}, &{tags}, {quote(mode)})"
                     for name, e, tags, mode in self.decisions]
        macros = ["(" + ",".join(map(quote, row)) + ")" for row in self.macros]
        # Only the relative order matters. Casting integer priorities to f64 can create ties.
        ranks = {value: i for i, value in enumerate(sorted(set(self.priority.values())), 1)}
        priority = [f"({tag},{ranks[value]})" for tag, value in self.priority.items()]
        projected = {name: (mode == "once",) for name, _, _, mode in self.decisions}
        projections = []
        for name, groups in {**projected, "pricing": (False, False), "lending": (False, False),
                             "declare_bankruptcy": (True,), "order_debts": (False, True)}.items():
            if name not in self.functions:
                continue
            fn = self.functions[name]
            for i, (arg, grouped) in enumerate(zip(fn.args.args, groups)):
                fields = _argument_fields(fn, arg.arg, grouped)
                if fields is not None:
                    names = ",".join(map(quote, fields))
                    projections.append(f'({quote(name)},{i})=>Some(&[{names}]),')
        return "\n".join([
            "use crate::runtime::*;",
            'pub const FUNCTIONS:&[&str]=&[' + ",".join(map(quote, self.functions)) + '];',
            'pub const DECISIONS:&[(&str,Option<u32>,&[u32],&str)]=&[' + ",".join(decisions) + '];',
            'pub const PRIORITY:&[(u32,u64)]=&[' + ",".join(priority) + '];',
            'pub const MACROS:&[(&str,&str,&str)]=&[' + ",".join(macros) + '];',
            "pub fn fields(name:&str, arg:usize)->Option<&'static [&'static str]>{match (name,arg){",
            *projections,
            "_=>None}}",
            'pub fn invoke(host:&mut dyn Host,name:&str,args:Vec<Value>)->V {',
            'let args:Vec<_>=args.into_iter().map(Value::freeze).collect(); match name {',
            *[x + "," for x in calls],
            '_=>Err(format!("未找到函数 {name}"))}}',
            *functions,
        ])

    def function(self, fn):
        self.current = fn
        args = [x.arg for x in fn.args.args]
        names = set(args) | {node.id for node in ast.walk(fn)
                             if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        self.local = {key:f"var{i}" for i, key in enumerate(sorted(names))}
        self.types = {k: _UNKNOWN for k in names}
        self.members = {}
        self.queues = {}
        self.empty = {}
        self.return_types = set()
        if any(name == fn.name for name, *_ in self.decisions):
            self.types[args[0]] = "view"
            self.types[args[1]] = "plan"
        self.loop_depth = 0
        items = [f"fn {self.fn_ids[fn.name]}(host:&mut dyn Host,args:Vec<Value>)->V {{",
                 f'if args.len()!={len(args)} {{return Err({quote(self.pos(fn)+": 入口形参数量不符")}.into());}}',
                 'let mut inputs=args.into_iter();']
        for name in args:
            items.append(f"let mut {self.local[name]}:Option<Value>=inputs.next();")
        for name in sorted(names - set(args)):
            items.append(f"let mut {self.local[name]}:Option<Value>=None;")
        items += self.statements(fn.body)
        items.append("Ok(Value::None)}")
        if self.empty:
            self.error(next(iter(self.empty.values())), "无法推断空容器类型，须有具体写入或调用上下文")
        self.returns[fn.name] = next(iter(self.return_types)) if len(self.return_types) == 1 else _UNKNOWN
        return "\n".join(items)

    def statements(self, nodes):
        return [self.statement(node) for node in nodes]

    def statement(self, node):
        if isinstance(node, ast.Return):
            if self.current.name in _CONTEXT_RETURNS:
                for value in ast.walk(node):
                    if isinstance(value, ast.Name):
                        self.empty.pop(value.id, None)
            x = self.expression(node.value, expected=self.current.name in _CONTEXT_RETURNS)
            self.return_types.add(x.kind)
            return f"return Ok({x.rust});"
        if isinstance(node, ast.Expr):
            return f"let _ = {self.expression(node.value).rust};"
        if isinstance(node, ast.Pass):
            return ""
        if isinstance(node, ast.If):
            test = self.expression(node.test)
            yes = "\n".join(self.statements(node.body))
            no = "\n".join(self.statements(node.orelse))
            return f"if {self.checked(node.test, test.rust+'.truth()')} {{\n{yes}\n}} else {{\n{no}\n}}"
        if isinstance(node, (ast.For, ast.While)):
            if node.orelse:
                self.error(node, "不支持循环 else")
            self.loop_depth += 1
            if isinstance(node, ast.For):
                if (isinstance(node.iter, ast.Call) and self.resolve(node.iter.func) == "range"
                        and "range" not in self.functions):
                    iterator = self.call(node.iter, lazy_range=True).rust
                    item_kind = "int"
                else:
                    value = self.expression(node.iter)
                    iterator = self.checked(node.iter, value.rust + ".items()")
                    item_kind = _UNKNOWN
                temp = self.unique()
                head = f"for {temp} in {iterator} {{\n" + self.assign(node.target, Expr(temp, item_kind))
            else:
                test = self.expression(node.test)
                head = "while " + self.checked(node.test, test.rust + ".truth()") + " {"
            body = "\n".join(self.statements(node.body))
            self.loop_depth -= 1
            return head + "\n" + body + "\n}"
        if isinstance(node, (ast.Continue, ast.Break)) and self.loop_depth:
            return "continue;" if isinstance(node, ast.Continue) else "break;"
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if node.value is None:
                self.error(node, "声明时需要初值")
            empty = isinstance(node.value, (ast.List, ast.Dict)) and not (
                node.value.elts if isinstance(node.value, ast.List) else node.value.keys)
            value = self.expression(node.value, expected=empty)
            temp = self.unique()
            result = [f"let {temp}={value.rust};"]
            for target in targets:
                result.append(self.assign(target, Expr(f"{temp}.clone()", value.kind, value.queue)))
                if isinstance(target, ast.Name) and empty:
                    self.empty[target.id] = node.value
                if isinstance(target, ast.Name) and isinstance(node.value, ast.List) and not empty:
                    self.members[target.id] = self.expression(node.value.elts[0], expected=True).kind
            return "\n".join(result)
        if isinstance(node, ast.AugAssign):
            if not isinstance(node.target, ast.Name):
                if not isinstance(node.target, (ast.Subscript, ast.Attribute)):
                    self.error(node, "不支持该增强赋值")
                base = self.expression(node.target.value)
                key = self.expression(node.target.slice) if isinstance(node.target, ast.Subscript) else literal(node.target.attr)
                prefix = f"let base={base.rust};let key={key.rust};"
                old = Expr(self.checked(node, "base.get(&key)"))
                result = self.operation(node, node.op, old, self.expression(node.value))
                return "{" + prefix + self.checked(node, f"base.assign(key.clone(),{result.rust})") + ";}"
            x = self.operation(node, node.op, self.expression(node.target), self.expression(node.value))
            return self.assign(node.target, x)
        self.error(node, f"不支持的语句 {type(node).__name__}")

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            key = target.id
            self.types[key] = value.kind
            self.queues[key] = value.queue
            return f"{self.local[key]}=Some({value.rust});"
        if isinstance(target, (ast.List, ast.Tuple)):
            it = self.unique("unpack")
            out = [f"let mut {it}=" + self.checked(target, f"{value.rust}.unpack({len(target.elts)})") + ".into_iter();"]
            for elt in target.elts:
                out.append(self.assign(elt, Expr(f"{it}.next().unwrap()")))
            return "\n".join(out)
        if isinstance(target, (ast.Subscript, ast.Attribute)):
            obj = self.expression(target.value)
            if obj.kind in ("tuple", "str", "view", "global", "plan", "batch", "queue"):
                self.error(target, "不可写入只读值")
            if isinstance(target.value, ast.Name):
                self.empty.pop(target.value.id, None)
            key = self.expression(target.slice) if isinstance(target, ast.Subscript) else literal(target.attr)
            return self.checked(target, f"{obj.rust}.assign({key.rust},{value.rust})") + ";"
        self.error(target, "不支持该赋值目标")

    def operation(self, node, op, left, right):
        symbol = _OPS.get(type(op))
        if not symbol:
            self.error(node, "不支持的运算符")
        kinds = {left.kind, right.kind}
        if "array" in kinds:
            if symbol not in ("+", "-", "*", "/", "@") or not kinds <= {"array", _UNKNOWN, *_NUMBERS}:
                self.error(node, f"不支持数组运算 {left.kind} {symbol} {right.kind}")
            if symbol == "@" and kinds & _NUMBERS:
                self.error(node, "矩阵乘法不支持标量")
            kind = "array"
        elif _UNKNOWN in kinds:
            kind = _UNKNOWN
        elif kinds <= _NUMBERS and symbol != "@":
            kind = "float" if "float" in kinds or symbol == "/" else "int"
        elif symbol == "+" and len(kinds) == 1 and left.kind in {"tuple", "list", "str"}:
            kind = left.kind
        else:
            self.error(node, f"{left.kind} {symbol} {right.kind} 类型不兼容")
        return Expr(self.checked(node, f"binary({quote(symbol)},{left.rust},{right.rust})"), kind)

    def expression(self, node, *, expected=False):
        if node is None:
            return literal(None)
        if isinstance(node, ast.Constant):
            try:
                return literal(node.value)
            except ValueError as e:
                self.error(node, str(e))
        name = self.resolve(node)
        if name in ("numpy.int64", "numpy.float64"):
            dtype = name.split(".")[1]
            return Expr(f"Value::str({quote(dtype)})", dtype)
        if isinstance(node, ast.Name):
            if node.id in self.local:
                local = self.local[node.id]
                error = quote(f"{self.pos(node)}: {node.id} 尚未赋值")
                return Expr(f"({local}.clone().ok_or({error})?)", self.types[node.id], self.queues.get(node.id))
            if node.id in self.constants:
                if node.id in self._resolving:
                    self.error(node, "常量定义循环引用")
                self._resolving.add(node.id)
                result = self.expression(self.constants[node.id])
                self._resolving.remove(node.id)
                return result
            self.error(node, f"未知变量或动态函数引用 {node.id}")
        if isinstance(node, (ast.Tuple, ast.List)):
            is_list = isinstance(node, ast.List)
            if is_list and not node.elts and not expected:
                self.error(node, "无法推断空列表类型")
            elements = [self.expression(v, expected=expected) for v in node.elts]
            concrete = {x.kind for x in elements if x.kind != _UNKNOWN}
            if is_list and len(concrete) > 1 and not concrete <= _NUMBERS:
                self.error(node, "列表元素类型不一致")
            return Expr(("Value::list(" if is_list else "Value::Tuple(") + vec(x.rust for x in elements) + ")",
                        "list" if is_list else "tuple")
        if isinstance(node, ast.Dict):
            if not node.keys and not expected:
                self.error(node, "无法推断空映射类型")
            if any(k is None for k in node.keys):
                self.error(node, "不支持动态展开映射")
            pairs = [(self.expression(k), self.expression(v)) for k, v in zip(node.keys, node.values)]
            keys = {k.kind for k, v in pairs if k.kind != _UNKNOWN}
            if len(keys) > 1 or keys.intersection({"list", "map", "array"}):
                self.error(node, "映射键类型不一致或不可用")
            return Expr("Value::map(" + vec(f"({k.rust},{v.rust})" for k, v in pairs) + ")", "map")
        if isinstance(node, ast.BinOp):
            return self.operation(node, node.op, self.expression(node.left), self.expression(node.right))
        if isinstance(node, ast.UnaryOp):
            op = _OPS.get(type(node.op))
            if not op:
                self.error(node, "不支持的一元运算")
            if op == "-" and isinstance(node.operand, ast.Constant) and type(node.operand.value) is int:
                try:
                    return literal(-node.operand.value)
                except ValueError as e:
                    self.error(node, str(e))
            x = self.expression(node.operand)
            return Expr(self.checked(node, f"unary({quote(op)},{x.rust})"), "bool" if op == "not" else x.kind)
        if isinstance(node, ast.Compare):
            left = self.expression(node.left)
            text = ["{let mut prev=" + left.rust + ";let mut valid=true;"]
            for op, next_node in zip(node.ops, node.comparators):
                right = self.expression(next_node)
                op = _OPS[type(op)]
                if op in ("is", "is not") and left.kind != "none" and right.kind != "none":
                    self.error(node, "is / is not 只支持与 None 比较")
                check = self.checked(node, f"compare({quote(op)},&prev,&next)")
                text.append("if valid {let next=" + right.rust + ";valid=" + check + ";prev=next;}")
                left = right
            text.append("Value::Bool(valid)}")
            return Expr("".join(text), "bool")
        if isinstance(node, ast.IfExp):
            cond = self.expression(node.test)
            yes, no = (self.expression(x, expected=expected) for x in (node.body, node.orelse))
            test = self.checked(node, cond.rust + ".truth()")
            return Expr(f"(if {test} {{{yes.rust}}} else {{{no.rust}}})", yes.kind if yes.kind == no.kind else _UNKNOWN)
        if isinstance(node, ast.BoolOp):
            values = [self.expression(x) for x in node.values]
            out = "{let mut last=" + values[0].rust + ";"
            truth = self.checked(node, "last.truth()")
            for x in values[1:]:
                out += f"if {'' if isinstance(node.op,ast.And) else '!'}{truth} {{last={x.rust};}}"
            return Expr(out + "last}", values[0].kind if len({v.kind for v in values}) == 1 else _UNKNOWN)
        if isinstance(node, ast.Subscript):
            obj = self.expression(node.value)
            key = self.expression(node.slice)
            kind = "batch" if obj.kind == "queue" else _UNKNOWN
            if obj.kind == "queue" and key.kind not in ("int", _UNKNOWN):
                self.error(node, "计划轮次须为整数")
            if key.kind == "slice":
                kind = obj.kind
            return Expr(self.checked(node, f"{obj.rust}.get(&{key.rust})"), kind, obj.queue)
        if isinstance(node, ast.Slice):
            parts = ",".join(self.expression(x).rust for x in (node.lower, node.upper, node.step))
            return Expr(self.checked(node, f"slice({parts})"), "slice")
        if isinstance(node, ast.Attribute):
            if name.startswith("kernel.") and name.count(".") == 1:
                attr = name.split(".")[1]
                if attr not in _ATTRS:
                    self.error(node, f"未知内核字段 {name}")
                return Expr(self.checked(node, f"kernel(host,{quote(name)},vec![],vec![])"), _ATTRS[attr])
            obj = self.expression(node.value)
            kind = _UNKNOWN
            if obj.kind == "plan":
                if node.attr not in _QUEUES:
                    self.error(node, "计划队列不存在")
                kind = "queue"
            elif obj.kind == "global":
                if node.attr not in ("tick", "households", "enterprises", "recipes", "entities",
                                     "transit", "production", "debts"):
                    self.error(node, f"未知全局信息字段 {node.attr}")
                kind = "int" if node.attr == "tick" else "view"
            elif obj.kind == "array":
                if node.attr not in ("shape", "T"):
                    self.error(node, "数组属性不支持")
                kind = "tuple" if node.attr == "shape" else "array"
            elif node.attr.startswith("_"):
                self.error(node, "不支持私有属性或反射")
            return Expr(self.checked(node, f"{obj.rust}.attr({quote(node.attr)})"),
                        kind, node.attr if kind == "queue" else None)
        if isinstance(node, ast.Call):
            return self.call(node)
        self.error(node, f"不支持表达式 {type(node).__name__}")

    def bind(self, node, params, required, positional, args, kwargs):
        if len(args) > positional:
            self.error(node, "位置参数过多")
        given = dict(zip(params, args))
        for key, x in kwargs.items():
            if key not in params or key in given:
                self.error(node, f"未知或重复参数 {key}")
            given[key] = x
        for key in params[:required]:
            if key not in given:
                self.error(node, f"缺少参数 {key}")
        return given

    def validate_batch(self, node, queue, method, kw):
        for key, x in kw.items():
            if x.kind not in ("int", _UNKNOWN):
                self.error(node, f"计划字段 {key} 须为整数")
        if queue is None:
            return  # 来自辅助函数参数的动态队列仍经内核校验。
        allowed = _QUEUES[queue]
        keys = set(kw)
        if method == "update" and isinstance(node.args[0], ast.Dict):
            for key, value in zip(node.args[0].keys, node.args[0].values):
                if isinstance(key, ast.Constant):
                    keys.add(key.value)
                if isinstance(value, ast.Constant) and type(value.value) is not int:
                    self.error(value, "计划修改值须为整数")
        if keys - allowed:
            self.error(node, f"{queue} 包含未知字段 {sorted(keys - allowed, key=str)}")
        if method == "add":
            required = allowed
            if queue.endswith("_orders"):
                if not keys.intersection({"buyer_id", "seller_id"}):
                    self.error(node, "挂单请求缺少主体")
                required = required - {"buyer_id", "seller_id"}
                if queue == "labor_orders":
                    required = required - {"duration"}
                    if "buyer_id" in keys:
                        required = required - {"price_min", "price_max"}
            if required - keys:
                self.error(node, f"{queue} 缺少字段 {sorted(required - keys)}")

    def call(self, node, *, lazy_range=False):
        name = self.resolve(node.func)
        if any(not kw.arg for kw in node.keywords):
            self.error(node, "不支持动态展开实参")
        # 各实参先按用户书写顺序求值。随后按声明顺序传给函数。
        setup = []
        def temp(expr):
            key = self.unique("arg")
            setup.append(f"let {key}={expr.rust};")
            return Expr(key, expr.kind, expr.queue)
        def finish(rust, kind, fallible=True):
            result = self.checked(node, rust) if fallible else rust
            return Expr("({" + "".join(setup) + result + "})", kind)
        obj = None
        if isinstance(node.func, ast.Attribute) and node.func.attr in _METHODS and name not in self.external:
            obj = temp(self.expression(node.func.value))
        context = (name in _DECL or name in self.external or name.startswith(("numpy.", "scipy.")))
        args = [temp(self.expression(a, expected=context)) for a in node.args]
        kw = {k.arg: temp(self.expression(k.value, expected=context)) for k in node.keywords}
        argv = vec(x.rust for x in args)
        named = vec(f"({quote(key)}.to_owned(),{x.rust})" for key, x in kw.items())
        if name in self.functions:
            fn = self.functions[name]
            params = [p.arg for p in fn.args.args]
            n = len(params)
            required = n - len(fn.args.defaults)
            bound = self.bind(node, params, required, n, args, kw)
            for key, d in zip(params[required:], fn.args.defaults):
                if key not in bound:
                    bound[key] = temp(self.expression(d))
            for raw in [*node.args, *(k.value for k in node.keywords)]:
                if isinstance(raw, ast.Name) and raw.id in self.empty:
                    self.empty.pop(raw.id)
            return finish(f"{self.fn_ids[name]}(host,{vec(bound[k].rust for k in params)})", self.returns.get(name, _UNKNOWN))
        if name in _BUILTINS:
            low, high = _BUILTINS[name]
            if name in ("enumerate", "sum") and kw.keys() == {"start"} and len(args) == 1:
                args.append(kw.pop("start"))
                argv = vec(x.rust for x in args)
            if kw or len(args) < low or high is not None and len(args) > high:
                self.error(node, f"{name} 参数不符")
            if name in ("len", "sum", "range", "enumerate") and args and args[0].kind == "none":
                self.error(node, "参数不能为 None")
            if name == "range" and any(arg.kind not in ("int", _UNKNOWN) for arg in args):
                self.error(node, "range 参数需要整数")
            if lazy_range:
                return finish(f"range_values({argv})", "iterator")
            kind = {"len": "int", "enumerate": "tuple", "range": "tuple"}.get(name, _UNKNOWN)
            return finish(f"builtin({quote(name)},{argv})", kind)
        if name in _DECL:
            params, required, limit = _DECL[name]
            bound = self.bind(node, params, required, limit, args, kw)
            if name in _LIQUIDATION:
                for key, x in bound.items():
                    if x.kind not in ("int", _UNKNOWN):
                        self.error(node, f"{name} 字段 {key} 须为整数")
                bound["kind"] = literal(name)
            if name == "RegulateDecl":
                bound.setdefault("tax_ratio", Expr("Value::Tuple(vec![Value::Int(0),Value::Int(1)])"))
                if "gov_next" not in bound or bound["gov_next"].kind == "none":
                    bound["gov_next"] = Expr("Value::map(vec![])")
            if name == "Fill":
                # 辅助函数传来的可选参数可能直到运行时才是 None。与热端一样省略它们。
                fields = vec(f"(Value::str({quote(k)}),{bound[k].rust})" for k in params[:required])
                setup.append(f"let mut fields={fields};")
                for key in ("ask_order", "bid_order", "duration"):
                    if key in bound:
                        value = bound[key].rust
                        setup.append(f"if {value}!=Value::None {{ fields.push((Value::str({quote(key)}),{value})); }}")
                return finish("Value::map(fields)", "map", False)
            pairs = vec(f"(Value::str({quote(key)}),{x.rust})" for key, x in bound.items() if x.kind != "none")
            return finish(f"Value::map({pairs})", "map", False)
        if name in self.external or name.startswith(("numpy.", "scipy.")):
            module = "extensions" if name in self.external else "numeric"
            types = [x.kind for x in args] + [x.kind for x in kw.values()]
            try:
                kind = self.module(module).validate(name, node, types, self.config)
            except ArgumentError as e:
                self.error(e.node, str(e))
            except ValueError as e:
                self.error(node, str(e))
            if module == "extensions":
                self.config.locations.setdefault(name, f"{self.pos(node)}: {name}")
            self.used[module].add(name)
            if module == "numeric" and name in self.module("numeric").BUILTIN_EXTENSIONS:
                self.used["numeric"].discard(name)
                self.used["numeric"].add(self.module("numeric").BUILTIN_EXTENSIONS[name])
                self.used["extensions"].add(name)
                module = "extensions"
            return finish(f"crate::{module}::call({quote(name)},{argv},{named})", kind)
        if name.startswith("kernel.") and obj is None:
            kind = "none"
            if name == "kernel.switch":
                self.bind(node, ("mode", "pending"), 2, 1, args, kw)
            elif name == "kernel.fixed":
                self.bind(node, ("x", "precision"), 2, 1, args, kw)
                precision = next(k.value for k in node.keywords if k.arg == "precision")
                if isinstance(precision, ast.Constant) and precision.value not in ("p", "r"):
                    self.error(precision, 'precision 只能是 "p" 或 "r"')
                self.used["numeric"].add(name)
                kind = "int"
            elif name in ("kernel.pricing", "kernel.lending"):
                self.bind(node, ("buy", "sell"), 2, 2, args, kw)
                kind = _UNKNOWN
            elif name in ("kernel.good.getLabelById", "kernel.good.getIdByLabel"):
                self.bind(node, ("good_id" if name.endswith("ById") else "label_id",), 1, 1, args, kw)
                kind = "list"
            elif name == "kernel.save_as":
                self.bind(node, ("path",), 1, 1, args, kw)
            elif name == "kernel.run":
                self.bind(node, (), 0, 0, args, kw)
            else:
                self.error(node, f"不支持的内核调用 {name}")
            return finish(f"kernel(host,{quote(name)},{argv},{named})", kind)
        if obj is not None:
            method = node.func.attr
            n, kind = _METHODS[method]
            if len(args) != n or (method in ("append", "ticks") and kw):
                self.error(node, f"{method} 参数不符")
            expected = {"append": "list", "ticks": "queue", "total": "global"}.get(method, "batch")
            if obj.kind not in (expected, _UNKNOWN):
                self.error(node, f"{obj.kind} 不支持方法 {method}")
            receiver = node.func.value
            if method == "total":
                self.bind(node, ("field", "good_id"), 1, 1, args, kw)
                if args[0].kind not in ("str", _UNKNOWN):
                    self.error(node, "total 需要统计字段名")
                if "good_id" in kw and kw["good_id"].kind not in ("int", _UNKNOWN):
                    self.error(node, "good_id 须为整数")
                if isinstance(node.args[0], ast.Constant):
                    field = node.args[0].value
                    if field not in ("cash", "inventory", "population", "employed"):
                        self.error(node, f"不支持的全局信息聚合 {field}")
                    if ("good_id" in kw) != (field == "inventory"):
                        self.error(node, "仅 inventory 聚合需要指定 good_id")
            if method == "append" and isinstance(receiver, ast.Name):
                key = receiver.id
                if isinstance(node.args[0], ast.Name) and node.args[0].id == key:
                    self.error(node, "容器不能递归包含自身")
                self.empty.pop(key, None)
                previous = self.members.setdefault(key, args[0].kind)
                if args[0].kind != previous and _UNKNOWN not in (args[0].kind, previous):
                    self.error(node, f"列表 {key} 元素类型不一致")
            if method == "update" and args[0].kind not in ("map", _UNKNOWN):
                self.error(node, "update 需要修改字段映射")
            if method in ("add", "update", "find", "delete"):
                self.validate_batch(node, obj.queue, method, kw)
            return finish(f"method(host,{obj.rust},{quote(method)},{argv},{named})", kind)
        self.error(node, f"无法静态解析的调用或未映射函数 {name or dotted(node.func) or type(node.func).__name__}")
