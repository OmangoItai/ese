"""Trace one callback input through local aliases and statically bound helpers.

Track possible origins, not current Python types. Assignments only add origins,
so loops and both arms of a branch converge to a conservative union. A value
escaping through an unmodelled operation requires the full authorized view.
"""
from __future__ import annotations

import ast


_SUBJECT, _GROUP, _ROWS = 1, 2, 4  # one record, ID -> record, sequence of records
_FIELDS = frozenset(("entity_id", "ledger", "labels", "orders", "debts", "employment",
                     "production", "payroll", "production_goods", "wage_per_tick", "income"))


class _Dynamic(Exception):
    pass


def argument_fields(functions, fn, arg, grouped):
    if not any(isinstance(n, ast.Name) and n.id == arg for n in ast.walk(fn)):
        return []
    # These callbacks take debt or liquidation records. Only an unused argument
    # can be omitted; they do not receive projected subject views.
    if fn.name in ("order_debts", "declare_bankruptcy"):
        return None

    fields = set()
    results = {}

    def analyze(callee, args):
        key = callee.name, args
        if key not in results:
            results[key] = None
            analysis = _Reads(functions, analyze, fields, callee, args)
            results[key] = analysis.run(callee.body)
        if results[key] is None:  # recursive call
            raise _Dynamic
        return results[key]

    origin = _GROUP if grouped else _SUBJECT
    try:
        if analyze(fn, tuple(origin if p.arg == arg else 0 for p in fn.args.args)):
            return None  # callback returns the record itself
    except (_Dynamic, RecursionError):
        return None
    # Even an ID-only iteration must receive real group keys in member order.
    # Absent fields stay absent, including membership tests on optional keys.
    return sorted(fields & _FIELDS or {"entity_id"})


class _Reads(ast.NodeVisitor):
    def __init__(self, functions, analyze, fields, fn, args):
        self.functions, self.analyze, self.fields = functions, analyze, fields
        self.origins = {p.arg: value for p, value in zip(fn.args.args, args)}
        self.result = 0
        # A helper may collect group members in a local list. Only a unique
        # fresh target rules out mutation of an argument or caller's container.
        writes = {}
        fresh = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                writes[node.id] = writes.get(node.id, 0) + 1
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.List) and not node.value.elts):
                fresh.add(node.targets[0].id)
        self.local_lists = {name for name in fresh - self.origins.keys() if writes[name] == 1}

    def run(self, statements):
        while True:
            before = self.origins.copy()
            for node in statements:
                self.visit(node)
            if self.origins == before:
                return self.result

    def generic_visit(self, node):
        for child in ast.iter_child_nodes(node):
            if self.visit(child):
                raise _Dynamic
        return 0

    def visit_Name(self, node):
        return self.origins.get(node.id, 0)

    def visit_Attribute(self, node):
        value = self.visit(node.value)
        if value == _SUBJECT and isinstance(node.ctx, ast.Load):
            self.fields.add(node.attr)
        elif value:
            raise _Dynamic
        return 0

    def visit_Subscript(self, node):
        base = self.visit(node.value)
        if self.visit(node.slice) or base and not isinstance(node.ctx, ast.Load):
            raise _Dynamic
        if not base:
            return 0
        if not base & _SUBJECT:
            return base if isinstance(node.slice, ast.Slice) else _SUBJECT
        if (base != _SUBJECT or not isinstance(node.slice, ast.Constant)
                or not isinstance(node.slice.value, str)):
            raise _Dynamic
        self.fields.add(node.slice.value)
        return 0

    def visit_Compare(self, node):
        if (len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn))
                and isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)
                and self.visit(node.comparators[0]) == _SUBJECT):
            self.fields.add(node.left.value)
            return 0
        return self.generic_visit(node)

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            if value:
                self.origins[target.id] = self.origins.get(target.id, 0) | value
        elif isinstance(target, (ast.List, ast.Tuple)) and not value & _SUBJECT:
            for item in target.elts:
                self.assign(item, _SUBJECT if value & _ROWS else 0)
        elif value or self.visit(target):  # including reads in a subscript assignment
            raise _Dynamic

    def visit_Assign(self, node):
        if (len(node.targets) == 1 and isinstance(node.targets[0], (ast.List, ast.Tuple))
                and isinstance(node.value, (ast.List, ast.Tuple))
                and len(node.targets[0].elts) == len(node.value.elts)):
            values = [self.visit(expr) for expr in node.value.elts]
            for target, value in zip(node.targets[0].elts, values):
                self.assign(target, value)
            return 0
        value = self.visit(node.value)
        for target in node.targets:
            self.assign(target, value)
        return 0

    def visit_AnnAssign(self, node):
        self.assign(node.target, self.visit(node.value))
        return 0

    def visit_For(self, node):
        target, source = node.target, node.iter
        if (isinstance(source, ast.Call) and isinstance(source.func, ast.Name)
                and source.func.id == "enumerate" and "enumerate" not in self.functions
                and isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == 2):
            if any(self.visit(n) for n in [*source.args[1:], *source.keywords]):
                raise _Dynamic
            self.assign(target.elts[0], 0)
            target, source = target.elts[1], source.args[0]
        value = self.visit(source)
        if value & _SUBJECT:
            raise _Dynamic
        self.assign(target, _SUBJECT if value & _ROWS else 0)
        for statement in node.body:
            self.visit(statement)
        return 0

    def visit_Return(self, node):
        if node.value:
            self.result |= self.visit(node.value)
        return 0

    def visit_IfExp(self, node):
        if self.visit(node.test):
            raise _Dynamic
        return self.visit(node.body) | self.visit(node.orelse)

    def visit_Call(self, node):
        args = [self.visit(a) for a in node.args]
        kw = {k.arg: self.visit(k.value) for k in node.keywords}
        name = node.func.id if isinstance(node.func, ast.Name) else None
        if name in self.functions:
            fn = self.functions[name]
            params = [p.arg for p in fn.args.args]
            bound = dict(zip(params, args)) | kw
            # Defaults resolve at module scope and cannot capture a subject.
            if any(bound.values()):
                return self.analyze(fn, tuple(bound.get(p, 0) for p in params))
            return 0
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in self.local_lists and args == [_SUBJECT] and not kw):
            self.assign(node.func.value, _ROWS)
            return 0
        if name == "len" and len(args) == 1 and not args[0] & _SUBJECT:
            return 0
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else node.func
        if self.visit(receiver) or any(args) or any(kw.values()):
            raise _Dynamic
        return 0
