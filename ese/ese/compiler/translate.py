"""静态分析和 Rust 源码生成。用户代码在构建期间不会被 import、eval 或执行。"""
from __future__ import annotations

import ast
from collections import Counter
import csv
from io import StringIO
import tokenize
from dataclasses import dataclass
from importlib import import_module
import math
from pathlib import Path

from .demand import argument_fields
from .flow import Bindings, stable_types, stores


class CompileError(ValueError):
    """Source diagnostics use one-based character positions, including non-ASCII text."""

    def __init__(self, reason, *, filename=None, function=None, line=None, column=None):
        self.filename, self.function = filename, function
        self.line, self.column, self.reason = line, column, reason
        if filename is None:
            super().__init__(reason)
        else:
            super().__init__(f"{filename}:{line}:{column}: {reason} [{function}]")


def _syntax_scope(source, line):
    """Recover a top-level function name even when the parser has no tree."""
    scope = "<module>"
    stream = tokenize.generate_tokens(StringIO(source).readline)
    try:
        for token in stream:
            if token.start[0] > line:
                break
            if token.start[1] or token.type in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT,
                                                 tokenize.DEDENT, tokenize.ENDMARKER):
                continue
            if token.string == "def":
                name = next(stream)
                if name.type == tokenize.NAME:
                    scope = name.string
            else:
                scope = "<module>"
    except (StopIteration, tokenize.TokenError, IndentationError):
        pass
    return scope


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
    integer: str | None = None


def integer(code):
    """Keep the unboxed spelling for a parent arithmetic node or an i128 slot."""
    return Expr(f"Value::Int({code})", "int", integer=code)


def quote(s):
    # Rust 字符串字面量，不能直接插入策略名、文件名或常量。
    table = {'"': '\\"', '\\': '\\\\', '\t': '\\t', '\r': '\\r', '\n': '\\n'}
    return '"' + ''.join(table.get(c, c if c.isprintable() else f'\\u{{{ord(c):x}}}') for c in s) + '"'


def vec(parts):
    return "vec![" + ",".join(parts) + "]"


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
        return integer(f"{value}i128")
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
          "plan": "plan", "orders": "orders", "gi": "global", "mi": "view", "gov": "view",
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
            "update": (1, "int"), "delete": (0, "int"), "ticks": (0, "tuple"), "clear": (0, "none")}
_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
        ast.Mod: "%", ast.MatMult: "@", ast.And: "and", ast.Or: "or", ast.Not: "not",
        ast.USub: "-", ast.UAdd: "+", ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<",
        ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Is: "is", ast.IsNot: "is not",
        ast.In: "in", ast.NotIn: "not in"}
_NUMBERS = {"int", "float"}
_ENTRIES = {"market": 0, "allocate": 0, "regulate": 0, "admit": 1, "order_due": 1,
            "order_debts": 1, "declare_bankruptcy": 1, "kind": 1}
_CONTEXT_RETURNS = {"market", "order_due", "order_debts", "declare_bankruptcy"}
_UNKNOWN = "unknown"


class Translator:
    def __init__(self, source, filename, roster=None, extensions=None, *, native=False):
        self.native = native
        self.filename = filename
        self.source = source
        self.lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        try:
            self.tree = ast.parse(source, filename=filename)
            # 让 Python 自身检查错误的 break、重复形参、重复关键字等。
            compile(self.tree, filename, "exec", dont_inherit=True)
        except SyntaxError as e:
            line = e.lineno or 1
            raise CompileError(e.msg, filename=filename, function=_syntax_scope(source, line),
                               line=line, column=max(e.offset or 1, 1)) from e
        self.imports = {}
        self.functions = {}
        self.fn_ids = {}
        self.constants = {}
        self.scales = {}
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
        self.empty = {}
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
                self.error(self.tree, f"未安装 {name} 映射")
        return self._modules[name]

    def coordinates(self, node):
        line = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0)
        line_text = self.lines[line - 1] if self.lines else ""
        return line, len(line_text.encode("utf8")[:col].decode("utf8")) + 1

    def pos(self, node):
        line, col = self.coordinates(node)
        return f"{self.filename}:{line}:{col}"

    def scope(self, line):
        for fn in self.tree.body:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = fn.decorator_list[0] if fn.decorator_list else fn
                if start.lineno <= line <= fn.end_lineno:
                    return fn.name
        return "<module>"

    def error(self, node, reason):
        line, col = self.coordinates(node)
        raise CompileError(reason, filename=self.filename, function=self.scope(line),
                           line=line, column=col)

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
        self.bindings = {name: Bindings(fn) for name, fn in self.functions.items()}
        self.stable = stable_types(self, {*_ENTRIES, "pricing", "lending"}, self.bindings)
        for name, node in self.constants.items():
            self.expression(node)
        functions = [self.function(fn) for fn in self.functions.values()]
        calls = [self.dispatch(fn) for fn in self.functions.values()]
        decisions = [f"({quote(name)}, {f'Some({e})' if e else 'None'}, &{tags}, {quote(mode)})"
                     for name, e, tags, mode in self.decisions]
        macros = ["(" + ",".join(map(quote, row)) + ")" for row in self.macros]
        # Only the relative order matters. Casting integer priorities to f64 can create ties.
        ranks = {value: i for i, value in enumerate(sorted(set(self.priority.values())), 1)}
        priority = [f"({tag},{ranks[value]})" for tag, value in self.priority.items()]
        projected = {name: (mode == "once",) for name, _, _, mode in self.decisions}
        projections = []
        for name, groups in {**projected, "pricing": (False, False), "lending": (False, False),
                             "declare_bankruptcy": (True,), "order_debts": (True,)}.items():
            if name not in self.functions:
                continue
            fn = self.functions[name]
            for i, (arg, grouped) in enumerate(zip(fn.args.args, groups)):
                fields = argument_fields(self.functions, fn, arg.arg, grouped)
                if fields is not None:
                    names = ",".join(map(quote, fields))
                    projections.append(f'({quote(name)},{i})=>Some(&[{names}]),')
        return "\n".join([
            "use crate::runtime::*;",
            *self.constant_table(),
            'pub const FUNCTIONS:&[&str]=&[' + ",".join(map(quote, self.functions)) + '];',
            'pub const DECISIONS:&[(&str,Option<u32>,&[u32],&str)]=&[' + ",".join(decisions) + '];',
            'pub const PRIORITY:&[(u32,u64)]=&[' + ",".join(priority) + '];',
            'pub const MACROS:&[(&str,&str,&str)]=&[' + ",".join(macros) + '];',
            "pub fn fields(name:&str, arg:usize)->Option<&'static [&'static str]>{match (name,arg){",
            *projections,
            "_=>None}}",
            'pub fn invoke(host:&mut dyn Host,name:&str,args:Vec<Value>)->V {',
            'match name {',
            *[x + "," for x in calls],
            '_=>Err(format!("未找到函数 {name}"))}}',
            *functions,
        ])

    def dispatch(self, fn):
        # Only the host crosses this dynamic boundary. Internal calls have
        # already been bound, in source evaluation order, by call().
        args = [f"arg{i}" for i in range(len(fn.args.args))]
        inputs = [a + (".integer()?" if self.stable[fn.name].get(p.arg) == "int" else ".freeze()")
                  for a, p in zip(args, fn.args.args)]
        error = quote(self.pos(fn) + ": 入口形参数量不符")
        wrap = ".map(Value::Int)" if self.stable[fn.name].get(None) == "int" else ""
        return (f"{quote(fn.name)}=>{{let [{','.join(args)}]:[Value;{len(args)}]="
                f"args.try_into().map_err(|_|{error})?;"
                f"{self.fn_ids[fn.name]}(host,{','.join(inputs)}){wrap}}}")

    def function(self, fn):
        self.current = fn
        args = [x.arg for x in fn.args.args]
        names = set(args) | stores(fn)
        self.local = {key:f"var{i}" for i, key in enumerate(sorted(names))}
        self.literal_locals = {}
        if self.native:
            # A single, definitely assigned binding can also name a literal.
            writes = Counter(n.id for n in ast.walk(fn)
                             if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
            for n in ast.walk(fn):
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                    key = n.targets[0].id
                    if key not in args and writes[key] == 1 and isinstance(n.value, ast.Constant):
                        self.literal_locals[key] = n.value
        self.hints = self.stable[fn.name]
        # A helper's plan hint permits specialization of a valid fixed request,
        # but its dynamic upstream contract still owns missing/unknown fields.
        self.types = {k: "int" if self.hints.get(k) == "int" else _UNKNOWN for k in names}
        self.unbound = self.bindings[fn.name].unbound
        self.flags = {node.id for node in self.unbound} & names
        self.members = {}
        self.queues = {}
        self.empty = {}
        self.return_types = set() if self.bindings[fn.name].bound is None else {"none"}
        if any(name == fn.name for name, *_ in self.decisions):
            self.types[args[0]] = "view"
            self.types[args[1]] = "plan"
        self.loop_depth = 0
        params = [f"mut {self.local[k]}:{'i128' if self.hints.get(k) == 'int' else 'Value'}"
                  for k in args]
        output = "Result<i128,String>" if self.hints.get(None) == "int" else "V"
        items = [f"fn {self.fn_ids[fn.name]}(host:&mut dyn Host,{','.join(params)})->{output} {{"]
        for name in sorted(names - set(args)):
            ty, default = ("i128", "0") if self.hints.get(name) == "int" else ("Value", "Value::None")
            slot = self.local[name]
            if name in self.flags:
                items.append(f"let mut {slot}:{ty}={default};let mut {slot}_bound=false;")
            else:
                items.append(f"let mut {slot}:{ty};")
        items += self.statements(fn.body)
        # A proven integer result requires an explicit return on every path.
        items.append("}" if self.bindings[fn.name].bound is None else "Ok(Value::None)}")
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
            if self.hints.get(None) == "int":
                rhs = x.integer or self.checked(node, f"({x.rust}).integer()")
                return f"return Ok({rhs});"
            return f"return Ok({x.rust});"
        if isinstance(node, ast.Expr):
            return f"let _ = {self.expression(node.value).rust};"
        if isinstance(node, ast.Pass):
            return ""
        if isinstance(node, ast.If):
            test = self.expression(node.test)
            before = self.types.copy(), self.queues.copy()
            yes = "\n".join(self.statements(node.body))
            yes_types, yes_queues = self.types, self.queues
            self.types, self.queues = before
            no = "\n".join(self.statements(node.orelse))
            reach = self.bindings[self.current.name].fallthrough
            from_yes, from_no = reach.get(node, (True, True))
            if not from_no:
                self.types, self.queues = yes_types, yes_queues
            elif from_yes:
                for name in self.types:
                    if self.types[name] != yes_types[name]:
                        self.types[name] = _UNKNOWN
                    if self.queues.get(name) != yes_queues.get(name):
                        self.queues.pop(name, None)
            return f"if {self.checked(node.test, test.rust+'.truth()')} {{\n{yes}\n}} else {{\n{no}\n}}"
        if isinstance(node, (ast.For, ast.While)):
            if node.orelse:
                self.error(node, "不支持循环 else")
            self.loop_depth += 1
            # Back edges can carry a different value or a different queue.
            for name in stores(node):
                self.types[name] = "int" if self.hints.get(name) == "int" else _UNKNOWN
                self.queues.pop(name, None)
            after = self.types.copy(), self.queues.copy()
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
                item = integer(temp) if item_kind == "int" else Expr(temp)
                head = f"for {temp} in {iterator} {{\n" + self.assign(node.target, item)
            else:
                test = self.expression(node.test)
                head = "while " + self.checked(node.test, test.rust + ".truth()") + " {"
            body = "\n".join(self.statements(node.body))
            self.types, self.queues = after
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
            result = [f"let {temp}={value.integer or value.rust};"]
            for target in targets:
                bound = integer(temp) if value.integer else Expr(f"{temp}.clone()", value.kind, value.queue)
                result.append(self.assign(target, bound))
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
            self.types[key] = "int" if self.hints.get(key) == "int" else value.kind
            self.queues[key] = value.queue
            slot = self.local[key]
            rhs = value.rust
            if self.hints.get(key) == "int":
                rhs = value.integer or self.checked(target, f"({rhs}).integer()")
            flag = f"{slot}_bound=true;" if key in self.flags else ""
            return f"{slot}={rhs};{flag}"
        if isinstance(target, (ast.List, ast.Tuple)):
            it = self.unique("unpack")
            out = [f"let mut {it}=" + self.checked(target, f"{value.rust}.unpack({len(target.elts)})") + ".into_iter();"]
            for elt in target.elts:
                out.append(self.assign(elt, Expr(f"{it}.next().unwrap()")))
            return "\n".join(out)
        if isinstance(target, (ast.Subscript, ast.Attribute)):
            obj = self.expression(target.value)
            if obj.kind in ("tuple", "str", "view", "global", "plan", "batch", "queue", "orders"):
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
        if left.integer and right.integer:
            a, b = left.integer, right.integer
            if symbol in ("//", "%"):
                return integer(self.checked(node, f"integer_division({a},{b},{str(symbol == '%').lower()})"))
            checked = {"+": "checked_add", "-": "checked_sub", "*": "checked_mul"}.get(symbol)
            if checked:
                return integer(self.checked(node, f'({a}).{checked}({b}).ok_or("整数溢出")'))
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

    def global_expression(self, node):
        # Module constants and default values cannot capture a caller's locals.
        saved, self.local = self.local, {}
        empty, self.empty = self.empty, {}
        try:
            return self.expression(node)
        finally:
            self.local = saved
            self.empty = empty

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
                if node in self.unbound:
                    error = quote(f"{self.pos(node)}: {node.id} 尚未赋值")
                    local = f"({{if !{local}_bound {{return Err({error}.into());}} {local}.clone()}})"
                elif self.hints.get(node.id) != "int":
                    local += ".clone()"
                if self.hints.get(node.id) == "int":
                    return integer(local)
                return Expr(local, self.types[node.id], self.queues.get(node.id))
            if node.id in self.constants:
                if node.id in self._resolving:
                    self.error(node, "常量定义循环引用")
                self._resolving.add(node.id)
                result = self.global_expression(self.constants[node.id])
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
            if x.integer and op == "-":
                return integer(self.checked(node, f'({x.integer}).checked_neg().ok_or("整数溢出")'))
            if x.integer and op == "+":
                return x
            if x.integer and op == "not":
                return Expr(f"Value::Bool(({x.integer}) == 0)", "bool")
            return Expr(self.checked(node, f"unary({quote(op)},{x.rust})"), "bool" if op == "not" else x.kind)
        if isinstance(node, ast.Compare):
            left = self.expression(node.left)
            steps = [(_OPS[type(op)], self.expression(item)) for op, item in zip(node.ops, node.comparators)]
            plain = left.integer and all(right.integer and op in ("==", "!=", "<", "<=", ">", ">=")
                                         for op, right in steps)
            text = ["{let mut prev=" + (left.integer if plain else left.rust) + ";let mut valid=true;"]
            for op, right in steps:
                if op in ("is", "is not") and left.kind != "none" and right.kind != "none":
                    self.error(node, "is / is not 只支持与 None 比较")
                check = f"prev {op} next" if plain else self.checked(node, f"compare({quote(op)},&prev,&next)")
                value = right.integer if plain else right.rust
                text.append("if valid {let next=" + value + ";valid=" + check + ";prev=next;}")
                left = right
            text.append("Value::Bool(valid)}")
            return Expr("".join(text), "bool")
        if isinstance(node, ast.IfExp):
            cond = self.expression(node.test)
            yes, no = (self.expression(x, expected=expected) for x in (node.body, node.orelse))
            test = self.checked(node, cond.rust + ".truth()")
            if yes.integer and no.integer:
                return integer(f"(if {test} {{{yes.integer}}} else {{{no.integer}}})")
            return Expr(f"(if {test} {{{yes.rust}}} else {{{no.rust}}})",
                        yes.kind if yes.kind == no.kind else _UNKNOWN,
                        yes.queue if yes.queue == no.queue else None)
        if isinstance(node, ast.BoolOp):
            values = [self.expression(x) for x in node.values]
            if all(x.integer for x in values):
                test = "last!=0" if isinstance(node.op, ast.And) else "last==0"
                rest = "".join(f"if {test} {{last={x.integer};}}" for x in values[1:])
                return integer("{let mut last=" + values[0].integer + ";" + rest + "last}")
            out = "{let mut last=" + values[0].rust + ";"
            truth = self.checked(node, "last.truth()")
            for x in values[1:]:
                out += f"if {'' if isinstance(node.op,ast.And) else '!'}{truth} {{last={x.rust};}}"
            return Expr(out + "last}",
                        values[0].kind if len({v.kind for v in values}) == 1 else _UNKNOWN,
                        values[0].queue if len({v.queue for v in values}) == 1 else None)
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
                result = self.checked(node, f"kernel(host,{quote(name)},vec![],vec![])")
                if attr == "tick":
                    return integer(self.checked(node, result + ".integer()"))
                return Expr(result, _ATTRS[attr])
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
            # A plan passed through helpers can bind a well-shaped add without
            # moving errors from dynamically checked helper branches to build time.
            hinted = (self.native and kind == _UNKNOWN and node.attr in _QUEUES
                      and isinstance(node.value, ast.Name) and node.value.id in self.local
                      and self.hints.get(node.value.id) == "plan")
            queue = node.attr if kind == "queue" or hinted else None
            getter = "plan_queue" if self.native and queue else "attr"
            return Expr(self.checked(node, f"{obj.rust}.{getter}({quote(node.attr)})"),
                        kind, queue)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.GeneratorExp):
            self.error(node, "不支持生成器表达式 GeneratorExp")
        if isinstance(node, ast.DictComp):
            self.error(node, "不支持字典推导式 DictComp")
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

    def literal_slot(self, node, scales, *, explicit=False):
        """Only total, side-effect-free expressions can be moved to load time."""
        if isinstance(node, ast.Name):
            if node.id in self.local:
                if node in self.unbound:
                    return None
                node = self.literal_locals.get(node.id)
            else:
                node = self.constants.get(node.id)
        if not (isinstance(node, ast.Constant) or
                isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd))
                and isinstance(node.operand, ast.Constant)):
            return None
        try:
            value = ast.literal_eval(node)
            if type(value) not in ((int, float) if explicit else (int, float, str)):
                return None
            spelling = literal(value).rust
        except (ValueError, TypeError):
            return None
        slot, used, fixed = self.scales.setdefault(spelling, (len(self.scales), set(), set()))
        used.update(scales)
        if explicit:
            fixed.update(scales)
        return slot

    def constant_table(self):
        if not self.native:
            return []
        items, arms = [], []
        for value, (i, scales, fixed) in self.scales.items():
            p, r = ("true" if key in fixed else "actual" if key in scales else "false" for key in "pr")
            arms.append(f"{i}=>{value},")
            items.append(f"(literal({i}),{p},{r})")
        skip = "" if any(fixed for _, _, fixed in self.scales.values()) else "if !actual {return vec![];}"
        return ["fn literal(i:usize)->Value {match i {", *arms, "_=>unreachable!()}}",
                "pub fn constants(actual:bool)->Vec<(Value,bool,bool)>{" + skip + vec(items) + "}"]

    def actual_number(self, key, queue=None):
        # The host selects storage or actual at run time. Counts are always integral.
        return (self.native and key in ("qty", "price", "price_min", "price_max", "amount")
                and not (key == "qty" and queue in ("employment", "labor_orders")))

    def validate_batch(self, node, queue, method, kw):
        for key, x in kw.items():
            if self.actual_number(key, queue) and x.kind in ("float", "str"):
                continue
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
                    if (self.actual_number(key.value, queue) and isinstance(value, ast.Constant)
                            and type(value.value) in (float, str)):
                        continue
                if isinstance(value, ast.Constant) and type(value.value) is not int:
                    self.error(value, "计划修改值须为整数")
        if keys - allowed:
            self.error(node, f"{queue} 包含未知字段 {sorted(keys - allowed, key=str)}")
        if method == "add" and (problem := self.missing_add_fields(queue, keys)):
            self.error(node, problem)

    @staticmethod
    def missing_add_fields(queue, keys):
        required = _QUEUES[queue]
        if queue.endswith("_orders"):
            if not keys.intersection({"buyer_id", "seller_id"}):
                return "挂单请求缺少主体"
            required = required - {"buyer_id", "seller_id"}
            if queue == "labor_orders":
                required = required - {"duration"}
                if "buyer_id" in keys:
                    required = required - {"price_min", "price_max"}
        if required - keys:
            return f"{queue} 缺少字段 {sorted(required - keys)}"

    @staticmethod
    def direct_add(batch, kw):
        """Bind slots only after validate_batch. The temporaries retain source evaluation order."""
        queue = batch.queue
        variants = {"production": "Production", "layoffs": "Layoff", "cancels": "Cancel"}
        optional = set()
        fields = []
        if queue in variants:
            variant = variants[queue]
            keys = sorted(_QUEUES[queue])
        else:
            order = queue.endswith("_orders")
            variant = "Order" if order else "Trade"
            kind = {"goods": "Goods", "goods_orders": "Goods", "loans": "Loans",
                    "loan_orders": "Loans", "employment": "Labor", "labor_orders": "Labor"}[queue]
            fields.append(f"market:TradeKind::{kind}")
            keys = sorted((_ORDER if order else _TRADE) | {"duration"})
            optional.add("duration")
            if order:
                optional.update(("price_min", "price_max"))
        for key in keys:
            if key in optional:
                value = f"Some({kw[key].rust})" if key in kw else "None"
            elif key in ("buyer_id", "seller_id") and key not in kw:
                value = "Value::Int(0)"
            else:
                value = kw[key].rust
            fields.append(f"{key}:{value}")
        return f"host.add({batch.rust},DirectInstruction::{variant}{{{','.join(fields)}}})"

    def call(self, node, *, lazy_range=False):
        name = self.resolve(node.func)
        if name not in self.functions and name not in self.external:
            if name == "__import__":
                self.error(node, "不支持动态导入 __import__")
            if name == "sorted" or isinstance(node.func, ast.Attribute) and node.func.attr == "sort":
                self.error(node, f"未映射的排序调用 {dotted(node.func) or '.sort'}")
        if any(not kw.arg for kw in node.keywords):
            self.error(node, "不支持动态展开实参")
        # 各实参先按用户书写顺序求值。随后按声明顺序传给函数。
        setup = []
        def temp(expr):
            key = self.unique("arg")
            if name in self.functions and expr.integer:
                setup.append(f"let {key}={expr.integer};")
                return integer(key)
            setup.append(f"let {key}={expr.rust};")
            return Expr(key, expr.kind, expr.queue)
        def finish(rust, kind, fallible=True):
            result = self.checked(node, rust) if fallible else rust
            return Expr("({" + "".join(setup) + result + "})", kind)
        obj = None
        if isinstance(node.func, ast.Attribute) and node.func.attr in _METHODS and name not in self.external:
            obj = temp(self.expression(node.func.value))
            if obj.kind == _UNKNOWN and obj.queue:
                keys = {k.arg for k in node.keywords}
                if (node.func.attr != "add" or keys - _QUEUES[obj.queue]
                        or self.missing_add_fields(obj.queue, keys)):
                    obj = Expr(obj.rust)
        context = (name in _DECL or name in self.external or name.startswith(("numpy.", "scipy.")))
        args = [temp(self.expression(a, expected=context)) for a in node.args]
        kw = {}
        for k in node.keywords:
            x = self.expression(k.value, expected=context)
            if (obj and obj.queue and node.func.attr in ("add", "find", "update", "delete")
                    and self.actual_number(k.arg, obj.queue) and k.arg in _QUEUES[obj.queue]):
                rate = k.arg != "qty" and obj.queue in ("loans", "loan_orders")
                slot = self.literal_slot(k.value, "r" if rate else "p")
                if slot is not None:
                    x = Expr(f"host.constant({slot},{str(rate).lower()},false).unwrap_or_else(||literal({slot}))", x.kind)
            kw[k.arg] = temp(x)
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
                    bound[key] = temp(self.global_expression(d))
            for raw in [*node.args, *(k.value for k in node.keywords)]:
                if isinstance(raw, ast.Name) and raw.id in self.empty:
                    self.empty.pop(raw.id)
            hints = self.stable[name]
            inputs = []
            for key in params:
                x = bound[key]
                if hints.get(key) == "int":
                    inputs.append(x.integer or self.checked(node, f"{x.rust}.integer()"))
                else:
                    inputs.append(x.rust)
            invoke = f"{self.fn_ids[name]}(host,{','.join(inputs)})"
            if hints.get(None) == "int":
                return integer("({" + "".join(setup) + self.checked(node, invoke) + "})")
            return finish(invoke, self.returns.get(name, _UNKNOWN))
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
                return finish(f"range_integers({argv})", "iterator")
            kind = {"len": "int", "enumerate": "tuple", "range": "tuple"}.get(name, _UNKNOWN)
            result = finish(f"builtin({quote(name)},{argv})", kind)
            if name == "len":
                return integer(self.checked(node, result.rust + ".integer()"))
            return result
        if name in _DECL:
            params, required, limit = _DECL[name]
            bound = self.bind(node, params, required, limit, args, kw)
            if name in _LIQUIDATION:
                for key, x in bound.items():
                    if self.actual_number(key) and x.kind in ("float", "str"):
                        continue
                    if x.kind not in ("int", _UNKNOWN):
                        self.error(node, f"{name} 字段 {key} 须为整数")
                bound["kind"] = literal(name)
            if name == "RegulateDecl":
                bound.setdefault("tax_ratio", Expr("Value::Tuple(vec![Value::Int(0),Value::Int(1)])"))
                if "gov_next" not in bound or bound["gov_next"].kind == "none":
                    bound["gov_next"] = Expr("Value::map(vec![])")
            if name == "Fill":
                if self.native:
                    slots = ",".join(bound[k].rust if k in bound else "Value::None" for k in params)
                    raw = dict(zip(params, node.args))
                    raw.update((k.arg, k.value) for k in node.keywords)
                    good = raw["good_id"]
                    g = good.value if isinstance(good, ast.Constant) and type(good.value) is int else None
                    quantity = None if g == 1 else self.literal_slot(raw["qty"], "p")
                    price = self.literal_slot(raw["price"], "pr" if g is None else ("r" if g == 0 else "p"))
                    constants = "[" + ",".join("None" if n is None else f"Some({n})" for n in (quantity, price)) + "]"
                    return finish(f"Value::fill([{slots}],{constants})", "map", False)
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
                self.config.locations.setdefault(name, f"{self.pos(node)}: {name} [{self.scope(node.lineno)}]")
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
                if self.native and isinstance(precision, ast.Constant):
                    raw = node.args[0] if node.args else next(k.value for k in node.keywords if k.arg == "x")
                    slot = self.literal_slot(raw, precision.value, explicit=True)
                    if slot is not None:
                        rate = str(precision.value == "r").lower()
                        # Both arguments are literals. P0 (possibly edited) or a failed
                        # conversion must still enter the ordinary fixed() call here.
                        fallback = self.checked(node, f'kernel(host,"kernel.fixed",vec![literal({slot})],'
                                                f'vec![("precision".to_owned(),Value::str({quote(precision.value)}))])')
                        return Expr(f"match host.constant({slot},{rate},true){{Some(x)=>x,None=>{fallback}}}", kind)
            elif name in ("kernel.pricing", "kernel.lending"):
                self.bind(node, ("buy", "sell"), 2, 2, args, kw)
                kind = _UNKNOWN
            elif name in ("kernel.good.getLabelById", "kernel.good.getIdByLabel"):
                self.bind(node, ("good_id" if name.endswith("ById") else "label_id",), 1, 1, args, kw)
                kind = "list"
            elif name == "kernel.save_as":
                self.bind(node, ("path",), 1, 1, args, kw)
            elif name in ("kernel.run", "kernel.pause", "kernel.stop"):
                self.bind(node, (), 0, 0, args, kw)
            else:
                self.error(node, f"不支持的内核调用 {name}")
            return finish(f"kernel(host,{quote(name)},{argv},{named})", kind)
        if obj is not None:
            method = node.func.attr
            n, kind = _METHODS[method]
            mapping = (self.native and method == "add" and len(args) == 1 and not kw
                       and args[0].kind in ("map", _UNKNOWN, "view"))
            if (len(args) != n and not mapping) or (method in ("append", "ticks", "clear") and kw):
                self.error(node, f"{method} 参数不符")
            expected = {"append": "list", "ticks": "queue", "total": "global",
                        "clear": "orders"}.get(method, "batch")
            if obj.kind != expected and (method == "clear" or obj.kind != _UNKNOWN):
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
            if method in ("add", "update", "find", "delete") and not mapping:
                self.validate_batch(node, obj.queue if obj.kind == "batch" else None, method, kw)
                if self.native and method == "add" and obj.queue is not None:
                    return finish(self.direct_add(obj, kw), kind)
            return finish(f"method(host,{obj.rust},{quote(method)},{argv},{named})", kind)
        self.error(node, f"无法静态解析的调用或未映射函数 {name or dotted(node.func) or type(node.func).__name__}")
