"""Conservative facts used while lowering strategy functions to Rust."""
import ast
from collections import defaultdict


def stores(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}


class Bindings(ast.NodeVisitor):
    """Only paths that reach a read contribute to its definite assignment."""

    def __init__(self, fn):
        self.bound = {p.arg for p in fn.args.args}
        self.unbound = set()
        self.fallthrough = {}
        self.block(fn.body)

    def block(self, nodes):
        for node in nodes:
            if self.bound is None:
                break
            self.visit(node)
            if isinstance(node, (ast.Return, ast.Continue, ast.Break)):
                self.bound = None

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.bound.add(node.id)
        elif node.id not in self.bound:
            self.unbound.add(node)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit(node.value)
            self.visit(node.target)

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name) and node.target.id not in self.bound:
            self.unbound.add(node.target)
        self.visit(node.value)
        self.visit(node.target)

    def visit_If(self, node):
        self.visit(node.test)
        before = self.bound.copy()
        self.block(node.body)
        yes, self.bound = self.bound, before
        self.block(node.orelse)
        self.fallthrough[node] = yes is not None, self.bound is not None
        if self.bound is None:
            self.bound = yes
        elif yes is not None:
            self.bound &= yes

    def visit_For(self, node):
        self.visit(node.iter)
        before = self.bound.copy()
        self.visit(node.target)
        self.block(node.body)
        self.bound = before  # A loop can execute zero times.

    def visit_While(self, node):
        self.visit(node.test)
        before = self.bound.copy()
        self.block(node.body)
        self.bound = before


def stable_types(compiler, entries, bindings):
    """A local has a fixed representation only if *every* source supports it.

    Include loop back edges, parameter reassignments and all direct callers,
    independent of definition order. Dynamic entry arguments start unknown.
    A plain int excludes encoded fixed points and actual-unit projections.
    """
    functions = compiler.functions
    decisions = {name for name, *_ in compiler.decisions}
    locals_ = {name: stores(fn) | {p.arg for p in fn.args.args} for name, fn in functions.items()}
    writes = defaultdict(list)
    called = set()

    def resolved(scope, node):
        base = node
        while isinstance(base, ast.Attribute):
            base = base.value
        if isinstance(base, ast.Name) and base.id in locals_.get(scope, ()):
            return ""
        return compiler.resolve(node)

    def assign(scope, target, source):
        if isinstance(target, ast.Name):
            writes[scope, target.id].append((scope, source))
        elif isinstance(target, (ast.List, ast.Tuple)):
            static = isinstance(source, (ast.List, ast.Tuple)) and len(target.elts) == len(source.elts)
            for i, element in enumerate(target.elts):
                assign(scope, element, source.elts[i] if static else None)

    def record(scope, node):
        if isinstance(node, ast.Call):
            target = resolved(scope, node.func)
            if target not in functions:
                return
            called.add(target)
            signature = functions[target].args
            params = [p.arg for p in signature.args]
            given = dict(zip(params, node.args))
            given.update((k.arg, k.value) for k in node.keywords)
            for key, value in given.items():
                writes[target, key].append((scope, value))
            for key, value in zip(reversed(params), reversed(signature.defaults)):
                if key not in given:
                    writes[target, key].append((None, value))
        if isinstance(node, ast.Return):
            writes[scope, None].append((scope, node.value))
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if isinstance(node, ast.For):
                is_range = (isinstance(node.iter, ast.Call) and resolved(scope, node.iter.func) == "range"
                            and "range" not in functions)
                value = "int" if is_range else None
            elif isinstance(node, ast.AugAssign):
                value = ast.BinOp(left=node.target, op=node.op, right=node.value)
            else:
                value = node.value
            for target in targets:
                assign(scope, target, value)

    for root in compiler.constants.values():
        for node in ast.walk(root):
            record(None, node)
    for name, fn in functions.items():
        for default in fn.args.defaults:
            for node in ast.walk(default):
                record(None, node)
        for stmt in fn.body:
            for node in ast.walk(stmt):
                record(name, node)
        if bindings[name].bound is not None:
            writes[name, None].append((name, None))
    for name, fn in functions.items():
        if name not in called or name in entries or fn.decorator_list:
            for i, param in enumerate(fn.args.args):
                writes[name, param.arg].append((name, "plan" if name in decisions and i == 1 else None))

    possible = {key: {"int", "plan"} for key in writes}

    def supports(scope, node, kind):
        if isinstance(node, str):
            return node == kind
        if isinstance(node, ast.Name):
            if node.id in locals_.get(scope, ()):
                return kind in possible.get((scope, node.id), ())
            node = compiler.constants.get(node.id)
            return isinstance(node, ast.Constant) and kind == "int" and type(node.value) is int
        if isinstance(node, ast.Attribute):
            return resolved(scope, node) == ("kernel.tick" if kind == "int" else "kernel.plan")
        if isinstance(node, ast.Call):
            name = resolved(scope, node.func)
            if name in functions:
                return kind in possible.get((name, None), ())
            return name == "len" and kind == "int"
        if isinstance(node, ast.IfExp):
            return supports(scope, node.body, kind) and supports(scope, node.orelse, kind)
        if isinstance(node, ast.BoolOp):
            return all(supports(scope, v, kind) for v in node.values)
        if kind == "int":
            if isinstance(node, ast.Constant):
                return type(node.value) is int
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv, ast.Mod)):
                return supports(scope, node.left, kind) and supports(scope, node.right, kind)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
                return supports(scope, node.operand, kind)
        return False

    # Remove incompatible candidates until propagation through aliases, calls
    # and loop-carried updates reaches a fixed point.
    changed = True
    while changed:
        changed = False
        for key, sources in writes.items():
            for kind in tuple(possible[key]):
                if not all(supports(scope, node, kind) for scope, node in sources):
                    possible[key].remove(kind)
                    changed = True
    return {name: {key: next(iter(kinds)) for (scope, key), kinds in possible.items()
                   if scope == name and len(kinds) == 1} for name in functions}
