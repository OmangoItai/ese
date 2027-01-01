"""Typed, immutable numeric expressions. Rust evaluates the resolved rules."""
from __future__ import annotations
from collections.abc import Mapping
from dataclasses import dataclass
import decimal
from heapq import heapify, heappop, heappush
import re

from ..readonly import readonly_attributes
from .errors import fail

U32 = (1 << 32) - 1
U64 = (1 << 64) - 1
I64 = (1 << 63) - 1
_LIMIT = 4096
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Decimal:
    negative: bool
    digits: str
    exponent: int


ZERO = Decimal(False, "0", 0)


def literal(value, path):
    """Parse the decimal text without applying a context precision or rounding."""
    if type(value) is float:
        value = repr(value)
    if type(value) is int:
        if value.bit_length() > 4 * _LIMIT:
            fail("NUMERIC", "字面量超过 4096 位", field_path=path)
    elif not isinstance(value, str) or not _NUMBER.fullmatch(value):
        fail("NUMERIC", "需要有限十进制数", field_path=path,
             actual=repr(value), expected="int / float / decimal string")
    try:
        sign, digits, exponent = decimal.Decimal(value).as_tuple()
    except (decimal.InvalidOperation, OverflowError):
        fail("NUMERIC", "无效十进制数", field_path=path)
    if len(digits) > _LIMIT:
        fail("NUMERIC", "字面量超过 4096 位", field_path=path)
    if digits == (0,):
        return ZERO
    if len(digits) + exponent > _LIMIT or exponent < 1 - _LIMIT:
        fail("NUMERIC", "有理数超过 4096 位", field_path=path)
    return Decimal(bool(sign), "".join(map(str, digits)), exponent)


def _nonnegative(value, path, precision, *, integer=False, positive=False):
    number = literal(value, path)
    # Check the representable interval exactly. Only Rust writes a rounded value.
    num = int(number.digits) * 10 ** max(0, number.exponent)
    den = 10 ** max(0, -number.exponent)
    scaled = num * 10 ** precision
    if number.negative or (integer and num % den) or (positive and 2 * scaled <= den):
        fail("NUMERIC", "数值不符合字段约束", field_path=path, actual=str(value),
             expected="非负整数" if integer else "正定点数" if positive else "非负定点数")
    if 2 * scaled >= (2 * I64 + 1) * den:
        fail("NUMERIC", "写入值超出 i64 范围", field_path=path)
    return number


def _uint(value, path, high=U32, low=0):
    if type(value) is not int or not low <= value <= high:
        fail("CAPACITY" if type(value) is int and value > high else "SCHEMA",
             "整数超出范围", field_path=path,
             actual=repr(value) if type(value) is not int or value.bit_length() < 100 else "超长整数",
             expected=f"{low}..{high}")
    return value


def _text(value, path):
    if not isinstance(value, str) or not value:
        fail("SCHEMA", "需要非空字符串", field_path=path)
    try:
        value.encode("utf-8")
    except UnicodeError:
        fail("SCHEMA", "需要有效 UTF-8 字符串", field_path=path)
    return value



class _Expression:
    __slots__ = ()

    def __add__(self, other):
        return _binary("Add", self, other)

    def __radd__(self, other):
        return _binary("Add", other, self)

    def __sub__(self, other):
        return _binary("Sub", self, other)

    def __rsub__(self, other):
        return _binary("Sub", other, self)

    def __mul__(self, other):
        return _binary("Mul", self, other)

    def __rmul__(self, other):
        return _binary("Mul", other, self)

    def __truediv__(self, other):
        return _binary("Div", self, other)

    def __rtruediv__(self, other):
        return _binary("Div", other, self)

    def __neg__(self):
        return _binary("Sub", 0, self)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Ref(_Expression):
    ref: str


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Binary(_Expression):
    op: str
    left: Decimal | Ref | Binary
    right: Decimal | Ref | Binary


class _Distribution(_Expression):
    """Distributions are only valid as roots. Expressions refer to named draws."""
    __slots__ = ()


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Uniform(_Distribution):
    low: Decimal
    high: Decimal


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Normal(_Distribution):
    mu: Decimal
    sigma: Decimal
    log: bool


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Choice(_Distribution):
    values: tuple[Decimal, ...]
    weights: tuple[Decimal, ...] | None


NumericRule = Decimal | Ref | Binary | Uniform | Normal | Choice


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Sample:
    k: int
    candidates: tuple | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class CandidateGood:
    good_id: int
    good_key: str


@readonly_attributes
@dataclass(frozen=True, slots=True)
class SamplePlan:
    k: int
    candidates: tuple[CandidateGood, ...]


@readonly_attributes
@dataclass(frozen=True, slots=True)
class Bounds:
    low: Decimal | None
    high: Decimal | None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class VariableDecl:
    key: str
    rule: NumericRule
    bounds: Bounds | None


def _value(number):
    """Construct an exact value for comparisons, independent of decimal context."""
    return decimal.Decimal((int(number.negative), tuple(map(int, number.digits)), number.exponent))


def _representable(number, places):
    return len(number.digits.rstrip("0")) <= len(number.digits) + number.exponent + places


def _operand(value):
    if isinstance(value, _Distribution):
        fail("SCHEMA", "分布只能作为根规则，请用 ref() 引用随机变量", field_path="expression")
    if isinstance(value, (Ref, Binary)):
        return value
    return literal(value, "expression")


def _binary(op, left, right):
    left, right = _operand(left), _operand(right)
    if op == "Div" and right == ZERO:
        fail("NUMERIC", "表达式除零", field_path="expression")
    return Binary(op, left, right)


def ref(key):
    return Ref(_text(key, "ref"))


def minimum(left, right):
    return _binary("Min", left, right)


def maximum(left, right):
    return _binary("Max", left, right)


def uniform(low, high):
    a, b = literal(low, "low"), literal(high, "high")
    if _value(a) > _value(b):
        fail("NUMERIC", "均匀分布下界大于上界", field_path="uniform")
    return Uniform(a, b)


def _normal(mu, sigma, log):
    mean, scale = literal(mu, "mu"), literal(sigma, "sigma")
    if scale.negative:
        fail("NUMERIC", "标准差不能为负", field_path="sigma")
    return Normal(mean, scale, log)


def normal(mu, sigma):
    return _normal(mu, sigma, False)


def lognormal(mu, sigma):
    return _normal(mu, sigma, True)


def choice(values, weights=None):
    if not isinstance(values, (list, tuple)) or not values:
        fail("SCHEMA", "choice 需要非空有序取值表", field_path="values")
    options = tuple(literal(v, "values") for v in values)
    if weights is not None:
        if not isinstance(weights, (list, tuple)) or len(weights) != len(options):
            fail("SCHEMA", "权重和取值长度不一致", field_path="weights")
        weights = tuple(literal(w, "weights") for w in weights)
        if any(w.negative for w in weights) or all(w == ZERO for w in weights):
            fail("NUMERIC", "权重须非负且总和大于零", field_path="weights")
    return Choice(options, weights)


def sample(k, candidates=None):
    if candidates is not None:
        if not isinstance(candidates, (list, tuple, set, frozenset)):
            fail("SCHEMA", "候选商品须为序列或集合", field_path="products")
        candidates = tuple(candidates)
    return Sample(_uint(k, "sample.k"), candidates)


def require_seed(seed):
    if seed is None:
        fail("SCHEMA", "追加随机规则须在 World.load() 显式提供 seed", field_path="seed")


def references(rule):
    pending = [rule]
    while pending:
        item = pending.pop()
        if isinstance(item, Ref):
            yield item.ref
        elif isinstance(item, Binary):
            pending.extend((item.right, item.left))


def check_field(rule, path, known, bounds=None, continuous=()):
    dependencies = set(references(rule))
    missing = dependencies - known
    if missing:
        fail("REFERENCE", "未定义的批内变量", field_path=path, actual=str(sorted(missing)))
    if path == "people_per_household":
        if isinstance(rule, Normal) or not dependencies.isdisjoint(continuous):
            fail("NUMERIC", "人口不能使用连续分布", field_path=path)
        if isinstance(rule, Uniform) and not all(_representable(n, 0) for n in (rule.low, rule.high)):
            fail("NUMERIC", "人口均匀分布端点须为整数", field_path=path)
        if isinstance(rule, Uniform) and int(_value(rule.high)) - int(_value(rule.low)) > U64:
            fail("CAPACITY", "人口均匀分布区间超过 2^64 个值", field_path=path)
        if isinstance(rule, Choice) and not all(_representable(n, 0) for n in rule.values):
            fail("NUMERIC", "人口候选值须为整数", field_path=path)
    if isinstance(rule, Decimal) and bounds is not None:
        if ((bounds.low is not None and _value(rule) < _value(bounds.low))
                or (bounds.high is not None and _value(rule) > _value(bounds.high))):
            fail("NUMERIC", "手工值越界，不能截取", field_path=path)


def numeric(value, path, precision, seed):
    if isinstance(value, _Distribution):
        require_seed(seed)
    if isinstance(value, _Expression):
        return value
    integer = path == "people_per_household"
    return _nonnegative(value, path, 0 if integer else precision, integer=integer)


def _limits(value, name, precision, variable):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        fail("SCHEMA", "bounds 必须为上下界二元组", field_path=name)
    places = 0 if name == "people_per_household" and not variable else precision

    def endpoint(raw):
        if raw is None:
            return None
        number = literal(raw, name) if variable else _nonnegative(raw, name, places)
        if not _representable(number, places):
            fail("NUMERIC", "边界无法按目标精度精确表示", field_path=name)
        return number

    low, high = map(endpoint, value)
    if low is not None and high is not None and _value(low) > _value(high):
        fail("NUMERIC", "下界大于上界", field_path=name)
    return Bounds(low, high)


def _order(fields):
    """Canonical topological order: lexicographically first currently ready key."""
    remaining = {}
    outgoing = {key: [] for key in fields}
    for key, rule in fields.items():
        required = set(references(rule))
        missing = required - fields.keys()
        if missing:
            fail("REFERENCE", "未定义的批内变量", field_path=key, actual=str(sorted(missing)))
        remaining[key] = len(required)
        for dependency in required:
            outgoing[dependency].append(key)
    ready = [key for key, count in remaining.items() if not count]
    heapify(ready)
    while ready:
        key = heappop(ready)
        yield key
        for child in outgoing[key]:
            remaining[child] -= 1
            if not remaining[child]:
                heappush(ready, child)
    if any(remaining.values()):
        fail("REFERENCE", "变量依赖成环", field_path="variables",
             actual=str(sorted(key for key, n in remaining.items() if n)))


def batch_rules(kind, variables, bounds, precision, seed):
    variables = {} if variables is None else variables
    bounds = {} if bounds is None else bounds
    if not isinstance(variables, Mapping) or not isinstance(bounds, Mapping):
        fail("SCHEMA", "variables 和 bounds 须为映射", field_path="variables")
    values = {}
    for key, rule in variables.items():
        _text(key, "variables")
        if isinstance(rule, _Distribution):
            require_seed(seed)
        values[key] = rule if isinstance(rule, _Expression) else literal(rule, key)

    names = {"money", "people_per_household"} if kind == "Household" else {
        "money", "wage", "stock_per_product"}
    variable_bounds, field_bounds = {}, {}
    for raw, pair in bounds.items():
        _text(raw, "bounds")
        name = raw[2:] if raw.startswith(("v:", "f:")) else raw
        variable = raw.startswith("v:") or (not raw.startswith("f:") and name in values)
        if variable and name in names and not raw.startswith("v:"):
            fail("SCHEMA", "变量与字段重名，须用 v: 或 f: 区分界限", field_path=name)
        if variable:
            if name not in values:
                fail("REFERENCE", "未知变量界限", field_path=name)
        elif name not in names and not (kind == "Enterprise" and name.startswith("stock:")):
            fail("REFERENCE", "未知字段界限", field_path=name)
        limits = variable_bounds if variable else field_bounds
        if name in limits:
            fail("SCHEMA", "重复界限", field_path=name)
        limits[name] = _limits(pair, name, precision, variable)
    result = []
    for key in _order(values):
        b = variable_bounds.get(key)
        rule = values[key]
        if isinstance(rule, Decimal):
            check_field(rule, f"v:{key}", set(), b)
        result.append(VariableDecl(key, rule, b))
    return tuple(result), field_bounds

