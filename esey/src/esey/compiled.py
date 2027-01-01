"""Adapt experiment callbacks to ESE's public native builder.

Only the experiment protocol is lowered here. ESE still analyses every user
expression. No user function is executed to discover branches or types.
"""
from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
import inspect
from pathlib import Path, PurePath
import re
from tempfile import TemporaryDirectory
import textwrap
from threading import local
from time import sleep

from ese.compiler import CompileError, build_project
from ese.compiler.adapter import build_native

from .results import protect_loader_input


_FILENAME = "esey-adapted.py"
_session = local()


@dataclass(frozen=True)
class _Origin:
    filename: str
    function: str
    line: int
    column: int

    def error(self, reason):
        return CompileError(reason, filename=self.filename, function=self.function,
                            line=self.line, column=self.column)


def _read(fn):
    try:
        lines, first = inspect.getsourcelines(fn)
        path = inspect.getsourcefile(fn)
    except (OSError, TypeError) as error:
        raise CompileError(f"原生构建需要可读取的函数源码 {fn!r}") from error
    code = textwrap.dedent("".join(lines))
    tree = ast.parse(code).body[0]
    if not isinstance(tree, ast.FunctionDef):
        raise CompileError(f"无法提取策略函数 {fn!r}")
    stripped = code.splitlines()
    for node in ast.walk(tree):
        if hasattr(node, "lineno"):
            i = node.lineno - 1
            prefix = stripped[i].encode()[:node.col_offset].decode()
            indent = len(lines[i].rstrip("\r\n")) - len(stripped[i])
            node.origin = _Origin(path, fn.__name__, first + i, indent + len(prefix) + 1)
    tree.decorator_list = []
    return tree


def _positions(original, emitted, out, parent=None):
    """Pair the rewritten tree with the parsed builder input, using UTF-8 offsets."""
    origin = getattr(original, "origin", parent)
    if origin and hasattr(emitted, "lineno"):
        out[emitted.lineno, emitted.col_offset] = origin
    if type(original) is type(emitted):
        for left, right in zip(ast.iter_child_nodes(original), ast.iter_child_nodes(emitted)):
            _positions(left, right, out, origin)


def _expr(code):
    return ast.parse(code, mode="eval").body


def _call(name, *args, **kwargs):
    return ast.Call(_expr(name), list(args), [ast.keyword(k, v) for k, v in kwargs.items()])


def _attr(obj, key):
    return ast.Attribute(obj, key, ast.Load())


def _sub(obj, key):
    return ast.Subscript(obj, key, ast.Load())


def _literal(value):
    if type(value) in (bool, str, int, float, type(None)):
        return ast.Constant(value)
    if type(value) in (tuple, list):
        return (ast.Tuple if type(value) is tuple else ast.List)(
            [_literal(item) for item in value], ast.Load())
    if type(value) is dict:
        return ast.Dict([_literal(k) for k in value], [_literal(v) for v in value.values()])
    raise TypeError


# These small helpers are ordinary ESE input, emitted only when referenced.
# They operate on the host's current views; a Fill always cites both originals.
_SUPPORT = """
def _ey_group(subjects):
    group = []
    for i in kernel.subjects:
        group.append(subjects[i])
    return group

def _ey_hold(ledger, good):
    return ledger[good].hold if good in ledger else 0

def _ey_record_id(row):
    # A local variable can hold a group member or a debt record.
    return row.id if "id" in row else row.entity_id

def _ey_debts(rows, owner, role):
    result = []
    for number in rows:
        debt = rows[number]
        if debt[role] == owner:
            result.append({"id": number, "debtor_id": debt.debtor, "creditor_id": debt.creditor,
                           "outstanding": debt.outstanding, "due_tick": debt.due, "is_wage": debt.wage})
    return result

def _ey_production(rows, recipe):
    result = []
    for job in rows:
        if recipe is None or job.recipe == recipe:
            result.append({"recipe": job.recipe, "batches": job.batches,
                           "workers": job.workers, "due_tick": job.due})
    return result

def _ey_employed(links):
    total = 0
    for firm, household, count in links:
        total += count
    return total

def _ey_occupied(jobs):
    total = 0
    for job in jobs:
        total += job.workers
    return total

def _ey_firm_available(subject):
    # Only a firm provides this field. Never silently use the firm formula
    # on a household whose population was not provided by the subject view.
    subject.wage_per_tick
    return _ey_employed(subject.employment) - _ey_occupied(subject.production)

def _ey_employment(links, payroll):
    # ESE emits employment as payroll filtered to positive counts in order.
    # A former employee can still have unpaid wages and a count of zero.
    result = []
    i = 0
    for row in payroll:
        count = 0
        if i < len(links):
            firm, household, active = links[i]
            if firm == row.enterprise and household == row.household:
                count = active
                i += 1
        result.append({"enterprise_id": row.enterprise, "household_id": row.household,
                       "count": count, "earned": row.earned})
    return result

def _ey_orders(orders):
    rows = []
    for row in orders:
        if row.status == "挂单":
            rows.append(row)
    return rows

def _ey_owner(rows, owner):
    out = []
    for row in rows:
        if ("buyer_id" in row and row.buyer_id == owner) or ("seller_id" in row and row.seller_id == owner):
            out.append(row)
    return out

def _ey_good(key):
    for name, number in _ey_good_aliases:
        if key == name:
            return number
    # Only an integer ID may bypass the roster. An unknown text key must
    # fail here instead of looking like an empty order book.
    kernel.good.getLabelById(key)
    return key

def _ey_book(rows, good):
    buys = []
    sells = []
    for row in rows:
        if good is None or row.good_id == good:
            if row.buyer_id:
                buys.append(row)
            else:
                sells.append(row)
    return {"buys": buys, "sells": sells}

def _ey_slot(amounts, key, create):
    # ESE's small ordered maps use linear searches. Split a u64 into at most
    # 16 nibbles, with disjoint branch [16,31] and leaf [0,15] keys.
    while key >= 16:
        branch = 16 + key % 16
        if branch not in amounts:
            if not create:
                return amounts, -2
            amounts[branch] = {-1: None}
        amounts = amounts[branch]
        key = key // 16
    return amounts, key

def _ey_left(row, amounts):
    table, key = _ey_slot(amounts, row.order_id, False)
    if key in table:
        return table[key]
    if row.good_id == 0:
        return row.principal
    if row.good_id == 1:
        return row.headcount
    return row.quantity

def _ey_goods_debit(qty, buy, sell):
    # Construct the exact lattice in actual units, including at precision 0.
    # ESE compares binary64 with a rational using the exact binary value.
    # Multiplying a float by the scale first would round a second time.
    if qty == buy.quantity:
        return buy.quantity
    if qty == sell.quantity:
        return sell.quantity
    unit = (buy.quantity / buy.quantity) / _ey_scale
    low = 0
    high = min(buy.quantity, sell.quantity) // unit + 1
    while low < high:
        middle = (low + high) // 2
        boundary = (2 * middle + 1) * unit / 2
        if qty < boundary or (qty == boundary and middle % 2 == 0):
            high = middle
        else:
            low = middle + 1
    return low * unit

def _ey_original(rows, proposed, debit, amounts):
    # ESE publishes each group by ascending u64 order_id. Check at most
    # 64 rows without indexing the whole book. Published order equality
    # checks both the original handle and the frame, not just the fields.
    number = proposed.order_id
    low, high = 0, len(rows)
    verified = ()
    while low < high:
        mid = (low + high) // 2
        row = rows[mid]
        if row.order_id == number:
            if row == proposed and 0 < debit <= _ey_left(row, amounts):
                verified = (row,)
            break
        if row.order_id < number:
            low = mid + 1
        else:
            high = mid
    # The ESE subset has no raise. Require exactly one valid source.
    original, = verified
    return original

def _ey_pair(buy, sell, qty, price, fills, amounts, debit=None):
    # Keep the user's proposal intact for the final ESE validation. Only
    # the in-round matching balance needs the encoded amount in advance.
    if debit is None:
        debit = qty
    for order in (buy, sell):
        table, key = _ey_slot(amounts, order.order_id, True)
        table[key] = _ey_left(order, amounts) - debit
    duration = buy.duration if buy.good_id == 0 else None
    fills.append(Fill(sell.seller_id, buy.buyer_id, buy.good_id, qty, price, duration,
                      ask_order=sell.order_id, bid_order=buy.order_id))

def _ey_custom(trades, fills, amounts, queue, rows):
    for trade in trades:
        if queue == "goods":
            buy, sell, qty, price = trade
            debit = _ey_goods_debit(qty, buy, sell)
        else:
            buy, sell, term = trade
            if queue == "loans":
                qty, price = buy.principal, term
            else:
                qty, price = term, buy.min_wage
            debit = qty
        buy = _ey_original(rows, buy, debit, amounts)
        sell = _ey_original(rows, sell, debit, amounts)
        _ey_pair(buy, sell, qty, price, fills, amounts, debit)

def _ey_first(side):
    return {"buy": "buy", "sell": "sell"}[side]

def _ey_price(buy, sell, trial):
    if buy.good_id == 0:
        if buy.duration <= sell.duration and max(buy.min_rate, sell.min_rate) <= min(buy.max_rate, sell.max_rate):
            if trial:
                return kernel.lending(buy, sell)
            return (max(buy.min_rate, sell.min_rate) + min(buy.max_rate, sell.max_rate)) / 2
    elif buy.good_id == 1:
        if sell.min_wage <= buy.min_wage <= sell.max_wage:
            return buy.min_wage
    elif max(buy.min_price, sell.min_price) <= min(buy.max_price, sell.max_price):
        if trial:
            return kernel.pricing(buy, sell)
        return (max(buy.min_price, sell.min_price) + min(buy.max_price, sell.max_price)) / 2
    return None

def _ey_books(rows):
    seen = {}
    books = []
    for row in rows:
        table, key = _ey_slot(seen, row.good_id, True)
        if key not in table:
            buys = []
            sells = []
            book = {"id": row.good_id, "buys": buys, "sells": sells}
            table[key] = book
            books.append(book)
        book = table[key]
        buys, sells = book.buys, book.sells
        if row.buyer_id:
            buys.append(row)
        else:
            sells.append(row)
    return books

def _ey_sorted(pairs):
    # Stable descending merge. Evaluate the user weight exactly once per row.
    width = 1
    n = len(pairs)
    while width < n:
        merged = []
        for base in range(0, n, 2 * width):
            mid = min(base + width, n)
            end = min(base + 2 * width, n)
            i, j = base, mid
            while i < mid or j < end:
                if j >= end or (i < mid and pairs[i][0] >= pairs[j][0]):
                    merged.append(pairs[i])
                    i += 1
                else:
                    merged.append(pairs[j])
                    j += 1
        pairs = merged
        width *= 2
    result = []
    for pair in pairs:
        result.append(pair[1])
    return result

def _ey_merge_prices(tree, node):
    left, right = tree[2 * node], tree[2 * node + 1]
    if left is None:
        tree[node] = right
    elif right is None:
        tree[node] = left
    else:
        tree[node] = (min(left[0], right[0]), max(left[1], right[1]))

def _ey_index(inner, amounts):
    width = 1
    while width < len(inner):
        width *= 2
    tree = []
    for i in range(2 * width):
        tree.append(None)
    for i, row in enumerate(inner):
        if _ey_left(row, amounts) > 0:
            tree[width + i] = (row.min_price, row.max_price)
    for node in range(width - 1, 0, -1):
        _ey_merge_prices(tree, node)
    return tree, width

def _ey_next(tree, width, start, lo, hi):
    # Leaves follow priority order. Pruning a subtree is safe only when the
    # envelope is disjoint; a match is returned only after testing the leaf.
    node = 1 if start == 0 else width + start
    while node:
        bounds = tree[node]
        if bounds is not None and lo <= bounds[1] and bounds[0] <= hi:
            if node >= width:
                return node - width
            node *= 2
        else:
            while node % 2 == 1:
                node = node // 2
            if node:
                node += 1
    return width

def _ey_match(buys, sells, fills, amounts, first, trial, indexed):
    outer = buys if first == "buy" else sells
    inner = sells if first == "buy" else buys
    n, m = len(outer), len(inner)
    good = outer[0].good_id
    can_index = good >= 2 and min(n, m) >= 512 and good not in indexed
    tree = None
    skipped = 0
    live = 0
    if can_index:
        for row in inner:
            if _ey_left(row, amounts) > 0:
                live += 1
    threshold = 32 * (n + m)
    start = 0
    for i, left in enumerate(outer):
        available = _ey_left(left, amounts)
        if available <= 0:
            continue
        while start < m and _ey_left(inner[start], amounts) == 0:
            start += 1
        if start == m:
            break
        index = start
        while index < m and available > 0:
            if tree is not None:
                index = _ey_next(tree, width, index, left.min_price, left.max_price)
                if index >= m:
                    break
            right = inner[index]
            index += 1
            other = _ey_left(right, amounts)
            if other <= 0:
                continue
            if good >= 2 and (left.min_price > right.max_price or left.max_price < right.min_price):
                skipped += 1
                continue
            buy, sell = (left, right) if first == "buy" else (right, left)
            qty = min(available, other)
            if buy.good_id == 0 and qty != buy.principal:
                continue
            price = _ey_price(buy, sell, trial)
            if price is not None:
                _ey_pair(buy, sell, qty, price, fills, amounts)
                available -= qty
                if other == qty:
                    live -= 1
                    if tree is not None:
                        node = width + index - 1
                        tree[node] = None
                        while node > 1:
                            node = node // 2
                            _ey_merge_prices(tree, node)
        if can_index and skipped >= threshold and (n - i - 1) * live > threshold:
            tree, width = _ey_index(inner, amounts)
            indexed[good] = True
            can_index = False

def _ey_ids(orders):
    ids = []
    for order in orders:
        ids.append(order.order_id)
    return ids

def _ey_cases(cases):
    firms = []
    for entity in cases:
        firms.append({"id": entity, "case": cases[entity]})
    return firms

def _ey_case_debts(rows):
    debts = []
    for key in rows:
        debt = rows[key]
        debts.append({"id": key, "creditor_id": debt.creditor_id, "debtor_id": debt.debtor_id,
                      "outstanding": debt.outstanding, "due_tick": debt.due_tick, "is_wage": debt.wage})
    return debts

def _ey_requested(flag, result):
    flag[0] = True
    return result

def _ey_mode(mode):
    if mode == "central":
        return "allocate"
    if mode == "market":
        return "market"
    return ""

def kind(template):
    return template
"""


class _Policy(ast.NodeTransformer):
    """Lower one callback, retaining original nodes on each adapted expression."""

    def __init__(self, program, fn, role, entry, every=1, *, entity=None):
        self.program = program
        self.role = role
        self.entry = entry
        self.every = every
        self.entity = entity
        self.tree = _read(fn)
        self.names = [arg.arg for arg in self.tree.args.args]
        self.locals = set(self.names) | {n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name)}
        self.statements = {n.value for n in ast.walk(self.tree) if isinstance(n, ast.Expr)}
        self.temporary = 0
        self.context = None
        self.queue = None
        self.prefix = []
        self.finish = []
        self.used_queues = set()
        self.has_match = False
        self.case_names = set()
        self.selections = {}
        closure = inspect.getclosurevars(fn)
        self.captures = {**closure.globals, **closure.nonlocals}
        for name in fn.__code__.co_varnames:
            self.captures.pop(name, None)

    def visit(self, node):
        result = super().visit(node)
        if isinstance(result, ast.AST) and result is not node:
            result.origin = getattr(node, "origin", self.tree.origin)
        return result

    def arg(self, index):
        if len(self.names) <= index:
            raise self.tree.origin.error("策略函数形参数量不足")
        return self.names[index]

    def transform(self, *, decorator=None, together=False):
        tree = self.tree
        tree.name = self.entry
        if decorator:
            tree.decorator_list = [_expr(decorator)]
        if self.role == "helper":
            return self.visit(tree)
        if self.role in ("pricing", "lending"):
            return self.visit(tree)
        self.context = self.arg(2 if self.role == "allocate" else 1)
        first = self.arg(0)
        args = []
        if self.role == "decide":
            args = [first, "_ey_plan"]
            if together:
                self.prefix = ast.parse(f"{first} = _ey_group({first})").body
            self.finish = ast.parse(f"return _ey_plan, {self.every}").body
        elif self.role == "market":
            self.finish = ast.parse("return _ey_goods, _ey_loans, _ey_labor").body
        elif self.role in ("goods", "loans", "labor"):
            self.queue = self.role
            args = [first, "_ey_amounts", *self.names[2:]]
        elif self.role == "allocate":
            self.finish = ast.parse(f"return {self.every}").body
        elif self.role == "control":
            # ESE's interrupt pauses by default. Only request continuation
            # when the executed path made no explicit pause or stop request.
            if any(isinstance(n, ast.Attribute) and _named(n.value, first)
                   and n.attr in ("pause", "stop") for n in ast.walk(tree)):
                used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                self.flag = "_ey_action"
                while self.flag in used:
                    self.flag += "_"
                self.prefix = ast.parse(f"{self.flag} = [False]").body
                self.finish = ast.parse(f"if not {self.flag}[0]: kernel.run()").body
            else:
                self.finish = ast.parse("kernel.run()").body
        elif self.role == "declare_bankruptcy":
            args = [first]
            self.prefix = ast.parse(f"""
{first} = _ey_cases({first})
_ey_declared = []
_ey_actions = []
""").body
            self.finish = ast.parse("return _ey_declared, _ey_actions").body
        elif self.role == "regulate":
            self.prefix = ast.parse(f"""
_ey_tax = kernel.gov["tax_ratio"]
{first} = {{}}
for _ey_key in kernel.gov:
    if _ey_key != "tax_ratio":
        {first}[_ey_key] = kernel.gov[_ey_key]
""").body
            self.finish = ast.parse(f"return RegulateDecl(tax_ratio=_ey_tax, gov_next={first})").body
        else:
            args = [first]
        tree.args.args = [ast.arg(name) for name in args]
        body = []
        for statement in tree.body:
            result = self.visit(statement)
            body.extend(result if isinstance(result, list) else [result])
        if self.role == "market":
            if self.has_match:
                self.prefix.extend(ast.parse("_ey_indexed = {}").body)
            for queue in ("goods", "loans", "labor"):
                self.prefix.extend(ast.parse(f"_ey_{queue} = []").body)
                if queue in self.used_queues:
                    self.prefix.extend(ast.parse(f"_ey_{queue}_amounts = {{}}").body)
        tree.body = self.prefix + body + self.finish
        return tree

    def visit_Return(self, node):
        if self.role == "control":
            # A control's return value is ignored, but evaluating it may
            # request an action, e.g. `return ese.stop()`.
            effects = [ast.Expr(self.visit(node.value))] if node.value is not None else []
            return [*effects, *self.finish, ast.Return()]
        if node.value is None and self.finish:
            return self.finish
        if self.role == "order_deliveries":
            return ast.Return(_call("_ey_ids", self.visit(node.value)))
        if self.queue and isinstance(node.value, ast.List) and not node.value.elts:
            return ast.Return(ast.Tuple([], ast.Load()))
        return self.generic_visit(node)

    def visit_Name(self, node):
        if not isinstance(node.ctx, ast.Load):
            return node
        if self.role in ("market", "allocate") and node.id == self.arg(0):
            return _expr("kernel.orders")
        if self.role == "allocate" and node.id == self.arg(1):
            return _expr("kernel.plan")
        if node.id in self.selections:
            return self.query(self.selections[node.id])
        if node.id in self.captures:
            value = self.captures[node.id]
            if inspect.ismodule(value) and value.__name__.partition(".")[0] in ("numpy", "scipy"):
                return _expr(value.__name__)
            if inspect.isfunction(value):
                return _expr(self.program.helper(value))
            try:
                return _literal(value)
            except TypeError:
                pass
        return node

    def visit_For(self, node):
        if (self.role == "declare_bankruptcy" and _named(node.iter, self.arg(0))
                and isinstance(node.target, ast.Name)):
            self.case_names.add(node.target.id)
        return self.generic_visit(node)

    def identifier(self, kind, node):
        value = self.visit(node)
        if isinstance(value, ast.Constant):
            try:
                return ast.Constant(self.program.resolve(kind, value.value))
            except (KeyError, ValueError, TypeError) as error:
                raise node.origin.error(str(error)) from error
        if kind == "good" and self.role in ("goods", "market", "allocate"):
            return _call("_ey_good", value)
        return value

    def visit_Subscript(self, node):
        if isinstance(node.value, ast.Attribute):
            if self.role in ("decide", "pricing", "lending") and node.value.attr == "stock":
                if not isinstance(node.ctx, ast.Load):
                    raise node.origin.error("策略中的 self.stock 只读，不能直接修改库存")
                ledger = _attr(self.visit(node.value.value), "ledger")
                return _call("_ey_hold", ledger, self.identifier("good", node.slice))
            if node.value.attr == "mi" and _named(node.value.value, self.context):
                return _sub(_expr("kernel.mi.goods"), self.identifier("good", node.slice))
        return self.generic_visit(node)

    def subject_field(self, node):
        obj, key = node.value, node.attr
        if key == "orders":
            return _call("_ey_orders", _attr(self.visit(obj), "orders"))
        if key == "money":
            return _call("_ey_hold", _attr(self.visit(obj), "ledger"), ast.Constant(0))
        if key == "wage":
            return _attr(self.visit(obj), "wage_per_tick")
        if key == "id":
            if any(_named(obj, name) for name in self.names[:2]):
                return _attr(self.visit(obj), "entity_id")
            return _call("_ey_record_id", self.visit(obj))
        if key in ("debts", "claims"):
            subject = self.visit(obj)
            role = "debtor" if key == "debts" else "creditor"
            return _call("_ey_debts", _attr(subject, "debts"), _attr(subject, "entity_id"),
                         ast.Constant(role))
        if key == "production":
            return _call("_ey_production", _attr(self.visit(obj), "production"), ast.Constant(None))
        if key == "employed":
            return _call("_ey_employed", _attr(self.visit(obj), "employment"))
        if key == "occupied":
            return _call("_ey_occupied", _attr(self.visit(obj), "production"))
        if key in ("employees", "employers"):
            subject = self.visit(obj)
            return _call("_ey_employment", _attr(subject, "employment"), _attr(subject, "payroll"))
        if key in ("population", "available"):
            resolve = self.program.resolve
            if self.entity is not None and resolve("entity_kind", self.entity) == "household":
                population = ast.Constant(resolve("population", self.entity))
                if key == "population":
                    return population
                employed = _call("_ey_employed", _attr(self.visit(obj), "employment"))
                return ast.BinOp(population, ast.Sub(), employed)
            if key == "population":
                raise node.origin.error("ESE 原生主体未提供人口字段，家庭人口需要按 entity 挂载")
            return _call("_ey_firm_available", self.visit(obj))
        return None

    def visit_Attribute(self, node):
        key, obj = node.attr, node.value
        if self.role == "control" and _named(obj, self.arg(0)):
            raise node.origin.error(f"控制函数没有公开属性 ese.{key}")
        # 在把字段改写成读取表达式之前，拦截对回调只读入参的赋值和删除。
        if not isinstance(node.ctx, ast.Load):
            root = obj
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            if (_named(root, self.context) or self.is_case(obj)
                    or (self.role not in ("control", "regulate", "helper")
                        and isinstance(root, ast.Name) and root.id in self.names[:2])):
                raise node.origin.error(f"{ast.unparse(node)} 是只读属性")
        if self.role in ("decide", "allocate"):
            selection = self.selection(node)
            if selection is not None:
                return self.query(selection)
        if _named(obj, self.context):
            if key == "mode":
                return _expr("'central' if kernel.mode == 'allocate' else 'market'")
            if key not in ("tick", "mi", "gi", "gov", "goods"):
                raise node.origin.error(f"实验上下文没有公开 ctx.{key}")
            return _attr(_expr("kernel"), "good" if key == "goods" else key)
        if self.role in ("decide", "pricing", "lending"):
            root = obj
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            if not _named(root, self.context):
                adapted = self.subject_field(node)
                if adapted is not None:
                    return adapted
        if self.queue and key == "remaining":
            if not isinstance(node.ctx, ast.Load):
                raise node.origin.error("order.remaining 是只读属性")
            return _call("_ey_left", self.visit(obj), _expr("_ey_amounts"))
        if self.role == "admit" and key == "quantity" and _named(obj, self.arg(0)):
            return _attr(obj, "qty")
        if self.is_case(obj) and key != "id":
            field = _attr(_attr(self.visit(obj), "case"), key)
            return _call("_ey_case_debts", field) if key in ("debts", "claims") else field
        if self.role == "regulate" and _named(obj, self.arg(0)) and key == "tax":
            return ast.Name("_ey_tax", node.ctx)
        if key == "tax" and isinstance(obj, ast.Attribute) and obj.attr == "gov":
            return _expr("kernel.gov.tax_ratio")
        if key in ("buys", "sells"):
            if self.queue and _named(obj, self.arg(0)):
                return _attr(_call("_ey_book", obj, ast.Constant(None)), key)
            if (self.role in ("market", "allocate") and isinstance(obj, ast.Attribute)
                    and _named(obj.value, self.arg(0)) and obj.attr in ("goods", "loans", "labor")):
                return _attr(_call("_ey_book", self.visit(obj), ast.Constant(None)), key)
        return self.generic_visit(node)

    def visit_Assign(self, node):
        if self.role in ("decide", "allocate") and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            alias = node.targets[0].id
            selection = self.selection(node.value)
            if selection is not None:
                self.selections[alias] = selection
                return ast.Pass()
            self.selections.pop(alias, None)
        if self.role == "regulate" and any(
                isinstance(t, ast.Attribute) and t.attr == "tax" and _named(t.value, self.arg(0))
                for t in node.targets):
            try:
                value = ast.literal_eval(node.value)
                if type(value) in (int, float):
                    ratio = Fraction(str(value))
                elif (type(value) is tuple and len(value) == 2
                      and all(type(x) is int for x in value) and value[1] > 0):
                    ratio = Fraction(*value)
                else:
                    raise ValueError
                if not 0 <= ratio <= 1 or ratio.denominator >= 2**63:
                    raise ValueError
            except (TypeError, ValueError):
                raise node.origin.error("原生税率需要有效的常量或整数对") from None
            node.value = _literal((ratio.numerator, ratio.denominator))
        return self.generic_visit(node)

    def visit_Call(self, node):
        if self.role in ("decide", "allocate"):
            selection = self.selection(node)
            if selection is not None:
                return self.query(selection)
        if self.queue == "goods" and _named(node.func, self.arg(0)) and len(node.args) == 1:
            return _call("_ey_book", node.func, self.identifier("good", node.args[0]))
        if not isinstance(node.func, ast.Attribute):
            return self.generic_visit(node)
        obj, key = node.func.value, node.func.attr
        if self.role in ("decide", "pricing", "lending") and key == "production":
            if len(node.args) != 1 or node.keywords:
                raise node.origin.error("在制任务筛选需要一个配方")
            return _call("_ey_production", _attr(self.visit(obj), "production"),
                         self.identifier("recipe", node.args[0]))
        if self.is_case(obj):
            return self.liquidate(node, obj, key)
        if self.role in ("market", "allocate") and _named(obj, self.arg(0)) and key == "goods" and len(node.args) == 1:
            return _call("_ey_book", _expr("kernel.orders.goods"), self.identifier("good", node.args[0]))
        if (self.role == "market" and isinstance(obj, ast.Attribute) and
                obj.attr in ("goods", "loans", "labor") and _named(obj.value, self.arg(0))):
            return self.match(node, obj.attr, key)
        if self.role == "control" and _named(obj, self.arg(0)):
            return self.control_call(node, key)
        if self.role in ("decide", "allocate"):
            if key in ("update", "delete"):
                selection = self.selection(obj)
                if selection is not None:
                    if node.args or (key == "delete" and node.keywords):
                        raise node.origin.error(f"{key} 参数不符")
                    changes = ast.Dict([ast.Constant(k.arg) for k in node.keywords],
                                       [self.visit(k.value) for k in node.keywords])
                    return self.query(selection, key, changes)
            action = self.action(node)
            if action is not None:
                return action
        return self.generic_visit(node)

    def control_call(self, node, key):
        if key in ("pause", "stop"):
            if node.args or node.keywords:
                raise node.origin.error(f"{key} 不接受参数")
            # Keep the call in its original expression so short-circuiting,
            # repeated requests and conflicting actions follow ESE semantics.
            return _call("_ey_requested", _expr(self.flag), _call(f"kernel.{key}"))
        if key == "save":
            if len(node.args) == 1 and not node.keywords:
                path = node.args[0]
            elif not node.args and len(node.keywords) == 1 and node.keywords[0].arg == "path":
                path = node.keywords[0].value
            else:
                raise node.origin.error("save 需要一个存档路径")
            target = self.captures.get(path.id) if isinstance(path, ast.Name) else None
            path = ast.Constant(str(target)) if isinstance(target, PurePath) else self.visit(path)
            # 驻留程序只知道导出副本和本次日志。另核对可静态解析的 Loader 原件。
            if isinstance(path, ast.Constant) and isinstance(path.value, str):
                try:
                    protect_loader_input(Path(path.value))
                except ValueError as error:
                    raise node.origin.error(str(error)) from error
            return _call("kernel.save_as", path)
        if key == "switch":
            # ESE also accepts a positional pending, esey requires a keyword.
            if len(node.args) > 1 or not any(kw.arg == "pending" for kw in node.keywords):
                raise node.origin.error("switch 需要目标模式和 pending 关键字")
            node.args = [self.visit(arg) for arg in node.args]
            if node.args:
                node.args[0] = _call("_ey_mode", node.args[0])
            for kw in node.keywords:
                kw.value = self.visit(kw.value)
                if kw.arg == "mode":
                    kw.value = _call("_ey_mode", kw.value)
            node.func = _expr("kernel.switch")
            return node
        raise node.origin.error(f"控制函数没有公开方法 ese.{key}")

    def is_case(self, node):
        return self.role == "declare_bankruptcy" and (
            isinstance(node, ast.Name) and node.id in self.case_names
            or isinstance(node, ast.Subscript) and _named(node.value, self.arg(0)))

    def liquidate(self, node, obj, key):
        owner = _attr(self.visit(obj), "id")
        if key == "declare_bankruptcy" and not (node.args or node.keywords):
            return _call("_ey_declared.append", owner)
        args = node.args
        kw = {k.arg: k.value for k in node.keywords}
        try:
            if key == "settle_in_kind":
                debt, good, qty = args
                result = _call("SettleInKind", owner, _attr(self.visit(debt), "id"),
                               self.identifier("good", good), self.visit(qty), self.visit(kw.pop("amount")))
            elif key == "sell":
                good, qty = args
                result = _call("Auction", owner, self.identifier("entity", kw.pop("buyer")),
                               self.identifier("good", good), self.visit(qty), self.visit(kw.pop("price")))
            elif key == "write_off":
                debt, amount = args
                result = _call("WriteOff", owner, _attr(self.visit(debt), "id"), self.visit(amount))
            elif key == "transfer":
                good, qty = args
                result = _call("TransferAsset", owner, self.identifier("entity", kw.pop("to")),
                               self.identifier("good", good), self.visit(qty))
            elif key == "assign_claim":
                claim, = args
                result = _call("AssignClaim", owner, self.identifier("entity", kw.pop("to")),
                               _attr(self.visit(claim), "id"))
            else:
                return self.generic_visit(node)
            if kw:
                raise ValueError
        except (KeyError, ValueError):
            raise node.origin.error(f"{key} 参数不符") from None
        return _call("_ey_actions.append", result)

    def selection(self, node):
        """Identify a bound plan selection before lowering its owner to an ESE view."""
        if isinstance(node, ast.Name):
            return self.selections.get(node.id)
        filtered = isinstance(node, ast.Call)
        queue = node.func if filtered else node
        if not isinstance(queue, ast.Attribute) or not _method(queue.value, "at"):
            return None
        call = queue.value
        obj = call.func.value
        if self.role == "decide" and isinstance(obj, ast.Attribute) and obj.attr == "plan":
            owner = _attr(self.visit(obj.value), "entity_id")
        elif self.role == "allocate" and _named(obj, self.arg(1)):
            owner = None
        elif self.role == "allocate" and isinstance(obj, ast.Subscript) and _named(obj.value, self.arg(1)):
            owner = self.identifier("entity", obj.slice)
        else:
            return None
        if len(call.args) != 1 or call.keywords:
            raise node.origin.error("at 需要一个执行轮次")
        where = {}
        if filtered:
            if len(node.args) != 1 or node.keywords:
                raise node.origin.error("计划筛选需要一个参数")
            term = node.args[0]
            if queue.attr == "production":
                where["recipe"] = self.identifier("recipe", term)
            elif queue.attr in ("goods_orders", "goods"):
                where["good_id"] = self.identifier("good", term)
            elif queue.attr == "cancels":
                where["order_id"] = _attr(self.visit(term), "order_id")
            else:
                raise node.origin.error("该队列不接受指定的筛选条件")
        return queue.attr, self.visit(call.args[0]), owner, where

    def query(self, selection, method="find", changes=None):
        queue, tick, owner, where = selection
        root = _expr("kernel.plan" if self.role == "allocate" else "_ey_plan")
        batch = _sub(_attr(root, queue), tick)

        def invoke(**fields):
            args = [changes] if method == "update" else []
            return ast.Call(_attr(batch, method), args, [ast.keyword(k, v) for k, v in (where | fields).items()])

        if owner is None:
            return invoke()
        if queue in ("production", "layoffs", "cancels"):
            return invoke(entity_id=owner)
        if method == "find":
            return _call("_ey_owner", invoke(), owner)
        return ast.BinOp(invoke(seller_id=owner), ast.Add(), invoke(buyer_id=owner))

    def match(self, node, queue, key):
        self.used_queues.add(queue)
        orders = _expr(f"kernel.orders.{queue}")
        fills = _expr(f"_ey_{queue}")
        amounts = _expr(f"_ey_{queue}_amounts")
        if key == "match":
            self.has_match = True
            if node.args:
                raise node.origin.error("match 参数须按名称传入")
            first = ast.Constant("buy")
            trial = False
            weights = {}
            for kw in node.keywords:
                if ((kw.arg in ("goods", "pricing") and queue != "goods") or
                        (kw.arg == "lending" and queue != "loans")):
                    raise node.origin.error("撮合参数与市场类别不符")
                if kw.arg == "first":
                    first = self.visit(kw.value)
                    if isinstance(first, ast.Constant) and first.value not in ("buy", "sell"):
                        raise kw.value.origin.error("first 必须为 buy 或 sell")
                    if not isinstance(first, ast.Constant):
                        first = _call("_ey_first", first)
                        first.origin = kw.value.origin
                elif kw.arg in ("pricing", "lending") and isinstance(kw.value, ast.Name):
                    fn = self.captures.get(kw.value.id)
                    if not inspect.isfunction(fn):
                        raise node.origin.error(f"无法定位 {kw.arg} 函数")
                    self.program.price(kw.arg, fn)
                    trial = True
                elif kw.arg in ("buys", "sells", "goods"):
                    weights[kw.arg] = self.weight(kw.value)
                else:
                    raise node.origin.error(f"原生顺序撮合尚未接入参数 {kw.arg}")
            name = self.program.matcher(weights)
            return _call(name, orders, fills, amounts, first, ast.Constant(trial), _expr("_ey_indexed"))
        fn = self.program.custom.get(queue, {}).get(key)
        if fn is None:
            raise node.origin.error(f"未挂载 {queue}.{key}")
        name = self.program.custom_name(queue, fn)
        trades = _call(name, orders, amounts, *(self.visit(a) for a in node.args))
        trades.keywords = [self.visit(kw) for kw in node.keywords]
        return _call("_ey_custom", trades, fills, amounts, ast.Constant(queue), orders)

    def weight(self, expr):
        if isinstance(expr, ast.Lambda):
            name = f"_ey_weight_{len(self.program.functions)}"
            fn = ast.parse(f"def {name}(): pass").body[0]
            fn.origin = expr.origin
            fn.args = expr.args
            fn.body = [ast.Return(self.visit(expr.body))]
            self.program.functions.append(fn)
            return name
        if isinstance(expr, ast.Name) and inspect.isfunction(self.captures.get(expr.id)):
            return self.program.helper(self.captures[expr.id])
        raise expr.origin.error("撮合权重需要函数或 lambda")

    def visit_Expr(self, node):
        node.value = self.visit(node.value)
        if bindings := getattr(node.value, "bindings", None):
            return [*bindings, node]
        return node

    def listing(self, action, plan, queue, tick, values, order):
        # Evaluate the receiver, then the arguments in source order, then .at().
        # Keep bindings inside the original loop/branch. If the action is nested
        # in another expression, an ordinary helper keeps short-circuiting intact.
        bindings = {}

        def bind(key, expr):
            name = f"_ey_{key}_{self.temporary}"
            self.temporary += 1
            while name in self.locals:
                name += "_"
            self.locals.add(name)
            bindings[name] = expr
            return _expr(name)

        single = "price_min" in values and values["price_min"] is values["price_max"]
        literal = single and isinstance(values["price_min"], ast.Constant)
        scheduled = _method(action, "at")
        fields = {}
        for key, expr in sorted(values.items(), key=lambda item: order.get(item[1], -1)):
            if single and key == "price_max":
                fields[key] = fields["price_min"]
            elif single and key == "price_min":
                fields[key] = self.program.literal_quote(expr) if literal else bind("quote", expr)
            elif (single and not literal or scheduled) and not isinstance(expr, ast.Constant):
                fields[key] = bind(key, expr)
            else:
                fields[key] = expr
        if scheduled:
            tick = bind("tick", tick)
        fields.setdefault("deleted_at", ast.BinOp(tick, ast.Add(), ast.Constant(1)))
        batch = _sub(_attr(plan, queue), tick)
        add = ast.Call(_attr(batch, "add"), [], [ast.keyword(k, v) for k, v in fields.items()])
        if not bindings:
            return add
        if action in self.statements:
            add.bindings = []
            for name, expr in bindings.items():
                assignment = ast.Assign([ast.Name(name, ast.Store())], expr)
                assignment.origin = getattr(expr, "origin", action.origin)
                add.bindings.append(assignment)
            return add
        name = f"_ey_listing_{len(self.program.functions)}"
        while name in self.locals:
            name += "_"
        helper = ast.parse(f"def {name}(_ey_plan, {', '.join(bindings)}): pass").body[0]
        helper.origin = action.origin
        helper.body = [ast.Return(add)]
        self.program.functions.append(helper)
        return _call(name, plan, *bindings.values())

    def action(self, node):
        action = node
        tick = _expr("kernel.tick")
        buyer = None
        wage = None
        if _method(node, "at") and len(node.args) == 1:
            tick, node = self.visit(node.args[0]), node.func.value
        if _method(node, "to") and len(node.args) == 1:
            target = self.visit(node.args[0])
            buyer, wage = _attr(target, "entity_id"), _attr(target, "wage_per_tick")
            node = node.func.value
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            return None
        obj, key = node.func.value, node.func.attr
        if key == "cancel" and self.role == "decide" and not (node.args or node.keywords):
            order = self.visit(obj)
            owner = ast.BoolOp(ast.Or(), [_attr(order, "seller_id"), _attr(order, "buyer_id")])
            batch = _sub(_expr("_ey_plan.cancels"), tick)
            return ast.Call(_attr(batch, "add"), [], [ast.keyword("entity_id", owner),
                                                       ast.keyword("order_id", _attr(order, "order_id"))])
        if key not in ("produce", "fire", "buy", "sell", "borrow", "lend", "hire",
                       "offer_labor", "goods", "loan", "labor"):
            return None
        if self.role == "allocate":
            if not isinstance(obj, ast.Subscript) or not _named(obj.value, self.arg(1)):
                return None
            plan = _expr("kernel.plan")
            if isinstance(obj.slice, ast.Tuple):
                seller, buyer = [self.identifier("entity", x) for x in obj.slice.elts]
                if key == "labor" and isinstance(buyer, ast.Constant):
                    rate = self.program.resolve("wage", buyer.value)
                    wage = ast.Constant(str(rate.numerator)) if rate.denominator == 1 else None
                    if wage is None:
                        from decimal import Decimal, localcontext
                        with localcontext() as context:
                            context.prec = 64
                            wage = ast.Constant(str(Decimal(rate.numerator) / Decimal(rate.denominator)))
            else:
                seller = self.identifier("entity", obj.slice)
        else:
            plan = _expr("_ey_plan")
            if _method(obj, "to") and len(obj.args) == 1:
                target = self.visit(obj.args[0])
                buyer, wage = _attr(target, "entity_id"), _attr(target, "wage_per_tick")
                obj = obj.func.value
            seller = _attr(self.visit(obj), "entity_id")
        args = list(node.args)
        kw = {k.arg: k.value for k in node.keywords}
        order = {value: i for i, value in enumerate([*args, *kw.values()])}

        def take(name, kind=None):
            val = args.pop(0) if args else kw.pop(name, None)
            if val is None:
                raise node.origin.error(f"{key} 缺少参数 {name}")
            adapted = self.identifier(kind, val) if kind else self.visit(val)
            order[adapted] = order[val]
            return adapted

        if key == "produce":
            queue = "production"
            values = dict(entity_id=seller, recipe=take("recipe", "recipe"), batches=take("batches"))
        elif key == "fire":
            queue = "layoffs"
            values = dict(entity_id=seller, count=take("count"))
        else:
            if key in ("buy", "sell", "goods"):
                queue, good = "goods", take("good", "good")
                qty, field = take("quantity"), "price"
            elif key in ("borrow", "lend", "loan"):
                queue, good = "loans", ast.Constant(0)
                qty, field = take("principal"), "rate"
            else:
                queue, good = "employment", ast.Constant(1)
                qty, field = take("headcount"), "wage"
            values = dict(good_id=good, qty=qty)
            if queue == "loans":
                values["duration"] = take("duration")
            if buyer is not None:
                if queue == "employment" and wage is None:
                    raise node.origin.error("原生直接雇佣需要雇主登记工资")
                values.update(seller_id=seller, buyer_id=buyer, price=wage if queue == "employment" else take(field))
            elif key in ("goods", "loan", "labor"):
                raise node.origin.error("直接交易缺少对手主体")
            else:
                queue = {"goods": "goods_orders", "loans": "loan_orders",
                         "employment": "labor_orders"}[queue]
                values["buyer_id" if key in ("buy", "borrow", "hire") else "seller_id"] = seller
                if key != "hire":
                    if key in ("buy", "sell") and field not in kw and not args:
                        rate = _expr("0 if kernel.mode == 'allocate' else None")
                    else:
                        rate = take(field)
                    if isinstance(rate, (ast.Tuple, ast.List)) and len(rate.elts) == 2:
                        lo, hi = rate.elts
                        order[lo] = order[hi] = order[rate]
                    else:
                        lo = hi = rate
                    values.update(price_min=lo, price_max=hi)
                if "expires_at" in kw:
                    values["deleted_at"] = take("expires_at")
        if args or kw:
            raise node.origin.error(f"{key} 参数不符")
        if queue.endswith("_orders"):
            return self.listing(action, plan, queue, tick, values, order)
        batch = _sub(_attr(plan, queue), tick)
        return ast.Call(_attr(batch, "add"), [], [ast.keyword(k, v) for k, v in values.items()])


def _named(node, name):
    return isinstance(node, ast.Name) and node.id == name


def _method(node, key):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == key


class _Program:
    def __init__(self, custom, resolve, extensions=None):
        self.custom = custom
        self.resolve = resolve
        self.extensions = extensions or {}
        self.imports = {}
        self.dependency_root = None
        self.functions = []
        self.helpers = {}
        self.quotes = {}
        self.quote_literals = {}
        self.matchers = {}

    def literal_quote(self, expr):
        # Keep the original number/string intact for ESE's per-world encoding.
        # Share the name node until all local names are known.
        key = ast.dump(expr)
        if key not in self.quote_literals:
            self.quote_literals[key] = (expr, ast.Name("", ast.Load()))
        return self.quote_literals[key][1]

    def matcher(self, weights):
        key = tuple(sorted(weights.items()))
        if key in self.matchers:
            return self.matchers[key]
        name = f"_ey_clear_{len(self.matchers)}"
        self.matchers[key] = name
        code = f"def {name}(rows, fills, amounts, first, trial, indexed):\n    books = _ey_books(rows)\n"
        if "goods" in weights:
            names = {number: value for kind, number, value in self.resolve.roster.rows()
                     if kind == "good" and value}
            code += f"""
    names = {names or {-1: None}!r}
    ranked = []
    for book in books:
        good = {{"id": book.id, "name": names[book.id] if book.id in names else None}}
        ranked.append(({weights['goods']}(good), book))
    books = _ey_sorted(ranked)
"""
        code += """
    for book in books:
        if not book.buys or not book.sells:
            continue
        buys, sells = book.buys, book.sells
"""
        for side in ("buys", "sells"):
            if side in weights:
                code += f"""
        ranked = []
        for order in {side}:
            ranked.append(({weights[side]}(order), order))
        {side} = _ey_sorted(ranked)
"""
        code += "        _ey_match(buys, sells, fills, amounts, first, trial, indexed)\n"
        self.functions.extend(ast.parse(code).body)
        return name

    def helper(self, fn):
        full_name = f"{fn.__module__}.{fn.__name__}"
        if full_name in self.extensions:
            if fn.__qualname__ != fn.__name__ or not all(
                    part.isidentifier() for part in full_name.split(".")):
                raise CompileError(f"原生扩展须绑定模块顶层函数 {full_name}")
            folder = Path(inspect.getfile(fn)).resolve().parent
            if self.dependency_root not in (None, folder):
                raise CompileError("同一程序的原生扩展声明须位于同一目录")
            self.dependency_root = folder
            return self.imports.setdefault(full_name, f"_ey_ext_{len(self.imports)}")
        return self.custom_name("helper", fn)

    def custom_name(self, role, fn):
        key = role, fn
        if key not in self.helpers:
            name = f"_ey_{role}_{len(self.helpers)}"
            self.helpers[key] = name
            self.functions.append(_Policy(self, fn, role, name).transform())
        return self.helpers[key]

    def price(self, role, fn):
        if self.quotes.setdefault(role, fn) is not fn:
            raise CompileError(f"ESE 原生程序只能挂载一个 {role} 入口")
        if not any(tree.name == role for tree in self.functions):
            self.functions.append(_Policy(self, fn, role, role).transform())

    def source(self, groups, policies, controls, priority):
        header = ("from ese import decide, kernel, interrupt, Fill, RegulateDecl, "
                  "SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim\n")
        if priority:
            header += f"priority = {dict(priority)!r}\n"
        for i, (entity, label, together, fn, every) in enumerate(groups):
            mode = "once" if together else "each"
            target = f"entity_id={entity}" if entity is not None else f"labels=[{label}]"
            policy = _Policy(self, fn, "decide", f"_ey_decide_{i}", every, entity=entity)
            self.functions.append(policy.transform(
                decorator=f"decide({target}, mode={mode!r})", together=together))
        for role, fn in policies.items():
            if fn is None:
                continue
            every = 1
            if role == "allocate" and isinstance(fn, tuple):
                fn, every = fn
            entry = "order_due" if role == "order_deliveries" else role
            self.functions.append(_Policy(self, fn, role, entry, every).transform())
        if not policies.get("admit"):
            header += "def admit(fill):\n    return True\n"
        for i, fn in enumerate(controls):
            macro = _Policy(self, fn, "control", f"_ey_control_{i}")
            self.functions.append(macro.transform(decorator="interrupt(when=lambda: True)"))
        needed = {"kind"}
        for fn in self.functions:
            needed.update(n.id for n in ast.walk(fn) if isinstance(n, ast.Name))
        support = []
        for fn in reversed(ast.parse(_SUPPORT).body):
            if fn.name in needed:
                support.insert(0, fn)
                needed.update(n.id for n in ast.walk(fn) if isinstance(n, ast.Name))
        if "_ey_scale" in needed:
            header += f"_ey_scale = {10 ** self.resolve.precision}\n"
        if "_ey_good_aliases" in needed:
            aliases = tuple((name, ids[0]) for (kind, name), ids in self.resolve.by_name.items()
                            if kind == "good" and len(ids) == 1)
            header += f"_ey_good_aliases = {aliases!r}\n"
        reserved = needed | {p.arg for fn in self.functions for p in fn.args.args}
        constants = []
        for index, (value, reference) in enumerate(self.quote_literals.values()):
            name = f"_ey_quote_{index}"
            while name in reserved:
                name += "_"
            reference.id = name
            constants.append(ast.Assign([ast.Name(name, ast.Store())], value))
        for qualified, alias in self.imports.items():
            module, _, name = qualified.rpartition(".")
            header += f"from {module} import {name} as {alias}\n"
        tree = ast.Module(body=ast.parse(header).body + constants + support + self.functions,
                          type_ignores=[])
        source = ast.unparse(ast.fix_missing_locations(tree))
        positions = {}
        emitted = ast.parse(source)
        _positions(tree, emitted, positions)
        checks = {"_ey_original": "拟成交须引用本轮原单，数量须为正且不超过匹配剩余量",
                  "_ey_firm_available": "ESE 原生主体未提供人口字段，家庭可用人数需要按 entity 挂载",
                  "_ey_first": "first 必须为 buy 或 sell"}
        self.checks = {line: checks[fn.name] for fn in emitted.body
                       if isinstance(fn, ast.FunctionDef) and fn.name in checks
                       for line in range(fn.lineno, fn.end_lineno + 1)}
        lines = source.splitlines()
        index = {(line, len(lines[line - 1].encode()[:col].decode()) + 1): origin
                 for (line, col), origin in positions.items()}
        return source, index


def _origin(index, line, column):
    return index.get((line, column)) or next(
        (v for (row, _), v in index.items() if row == line), None)


def remap_runtime(index, checks, error, *, filename=_FILENAME):
    """Keep ESE's tick, execution stage and reason while restoring input positions."""
    def replace(match):
        line, column = map(int, match.groups())
        origin = _origin(index, line, column)
        if origin:
            return f"{origin.filename}:{origin.line}:{origin.column} [{origin.function}]"
        return checks.get(line, match[0])

    return ValueError(re.sub(re.escape(filename) + r":(\d+):(\d+)", replace, str(error)))


def _retry_locked(build_fn, *args, **kwargs):
    # Cargo's previous output can remain briefly locked on Windows.
    # Retry only that sharing violation, never a source or linker diagnostic.
    for delay in (0.05, 0.25):
        try:
            return build_fn(*args, **kwargs)
        except CompileError as error:
            if error.filename is not None or not all(part in error.reason for part in (
                    "failed to remove file", "ese_strategy.exe", "(os error 32)")):
                raise
            sleep(delay)
    return build_fn(*args, **kwargs)


def _build_native(source, directory, *, debug=False, filename=_FILENAME, extensions=None):
    return _retry_locked(build_native, source, directory, filename=filename, debug=debug,
                         extensions=extensions)


def _signature(value):
    """Snapshot mutable C2 declarations without losing argument order or key types."""
    if isinstance(value, Mapping):
        return (Mapping, tuple((_signature(k), _signature(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return (type(value), tuple(map(_signature, value)))
    return (type(value), value)


def build(groups, policies, custom, controls, resolve, priority, *, debug=False,
          extensions=None, reuse_build=False):
    """Build in a thread-local temporary project so Cargo can reuse dependencies."""
    program = _Program(custom, resolve, extensions)
    source, positions = program.source(groups, policies, controls, priority)
    if not hasattr(_session, "directory"):
        _session.directory = TemporaryDirectory(prefix="esey-")
    directory = Path(_session.directory.name)
    filename = str(program.dependency_root / _FILENAME) if program.dependency_root else _FILENAME
    # Preserve parameter order in C2 signatures. Cargo still checks local crate sources.
    key = (source, filename, debug, _signature(extensions)) if reuse_build else None
    previous = getattr(_session, "last_build", None)
    _session.last_build = None
    try:
        if reuse_build and previous == key:
            binary = _retry_locked(build_project, directory, debug=debug)
        else:
            options = dict(filename=filename, extensions=extensions) if extensions is not None else {}
            binary = _build_native(source, directory, debug=debug, **options)
        _session.last_build = key
    except CompileError as error:
        origin = _origin(positions, error.line, error.column)
        if origin is not None:
            raise origin.error(error.reason) from error
        if filename in error.reason:
            diagnostic = remap_runtime(positions, program.checks, error.reason, filename=filename)
            raise CompileError(str(diagnostic)) from error
        raise
    # A paused invocation can outlive its build thread and other compilations.
    return binary, partial(remap_runtime, positions, program.checks, filename=filename)
