"""P0 的稀疏工作状态。只有显式导出和恢复预检需要合成整个世界。"""
from collections.abc import Mapping, MutableMapping, MutableSequence, Sequence
from copy import deepcopy

from ese.units import Units


class ControlError(ValueError):
    """被拒绝的控制命令。执行失败仍保留原异常。"""

    def __init__(self, code, tick, message, *, path=None, index=None):
        self.code, self.tick, self.message = code, tick, str(message)
        self.path = None if path is None else list(path)
        self.index = index
        where = "" if path is None else f" path={self.path}"
        if index is not None:
            where += f" index={index}"
        super().__init__(f"tick={tick} P0 {code}{where} {self.message}")


def detached(value):
    if isinstance(value, Mapping):
        return {k: detached(v) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [detached(v) for v in value]
    return value


_INHERIT = object()
_PRECISION = ("business", "definition")


class _Patch:
    """A replacement masks earlier descendants. Later writes can refine it."""

    __slots__ = ("value", "children")

    def __init__(self, value=_INHERIT):
        self.value = value
        self.children = {}

    def apply(self, original):
        if self.value is not _INHERIT:
            original = deepcopy(self.value)
        for key, child in self.children.items():
            original[key] = child.apply(original[key] if child.value is _INHERIT else None)
        return original


def _shape(value):
    return type(value) if type(value) in (dict, list) else (None, value)


def _optional(shape):
    return isinstance(shape, tuple) and shape[0] == "optional"


def _child(value, key):
    if isinstance(value, dict) and type(key) is str or isinstance(value, list) and type(key) is int:
        return value[key]
    raise KeyError(key)


def _validate_wire(value, kind=None):
    if isinstance(value, dict):
        for k, v in value.items():
            if type(k) is not str:
                raise ValueError("对象键必须是字符串")
            _validate_wire(v)
    elif isinstance(value, list):
        for v in value:
            _validate_wire(v)
    elif type(value) is int:
        if not -(1 << 127) <= value < 1 << 127:
            raise ValueError("整数超出 i128 范围")
    elif value is not None and type(value) not in (bool, str):
        raise ValueError("状态值必须能按 v9 类型表示")
    if kind and kind[0] in "iu" and kind[1:].isdigit():
        bits = int(kind[1:])
        signed = kind[0] == "i"
        bound = 1 << (bits - signed)
        if type(value) is not int or not (-bound if signed else 0) <= value < bound:
            raise ValueError(f"需要 {kind} 整数")
    elif kind == "bool" and type(value) is not bool:
        raise ValueError("需要布尔值")
    elif kind == "&str" and type(value) is not str:
        raise ValueError("需要字符串")


def _check_balance(path, value, old):
    # 余额为三态数组。替换一行或整个账本时同样逐项检查 A4。
    if len(path) == 6:
        _validate_wire(value, "i64")
        if value < 0 or path[-1] == 2 and value < old:
            raise ValueError("A4 账格不能为负，gone 不得减少")
        return
    if len(path) == 5:
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError("账格须包含三态余额")
        for i, amount in enumerate(value):
            _check_balance((*path, i), amount, old[i])
    elif len(path) == 4:
        _check_balance((*path, "bal"), value["bal"], old["bal"])
    elif len(path) == 3:
        previous = {row["good_id"]: row for row in old}
        for i, row in enumerate(value):
            before = previous.pop(row["good_id"], {"bal": [0, 0, 0]})
            _check_balance((*path, i), row, before)
        if any(row["bal"][2] for row in previous.values()):
            raise ValueError("A4 不得移除非零 gone")
    elif len(path) == 2:
        for i in range(max(len(value), len(old))):
            _check_balance((*path, i), value[i] if i < len(value) else [], old[i] if i < len(old) else [])
    else:
        key = ("ledger", "rows")[len(path)]
        _check_balance((*path, key), value[key], old[key])


class WorkingState:
    def __init__(self, runner):
        self.runner = runner
        self.root = _Patch()

    @property
    def dirty(self):
        return bool(self.root.children) or self.root.value is not _INHERIT

    def raw(self, path=(), *, shallow=False):
        node = self.root
        value = node.value
        for key in path:
            node = node.children.get(key) if node else None
            if node and node.value is not _INHERIT:
                value = node.value
            elif value is not _INHERIT:
                value = _child(value, key)
        if value is _INHERIT:
            value = self.runner.engine._inspect(path, shallow)
            if shallow:
                return value[1] if _optional(value) else value
        elif shallow:
            return _shape(value)
        elif node is None:
            return deepcopy(value)
        return node.apply(value) if node else value

    def units(self):
        current = self.runner.policy._units
        if current is None:
            return None
        p, r = (self.raw((*_PRECISION, k)) for k in ("precision", "rate_precision"))
        return current if (current._p, current._r) == (p, r) else Units(p, r)

    def convert(self, path, value, write=False):
        if self.runner.policy._units is None:
            return value
        return self.units()._state_item(path, value, self.raw, write=write)

    def error(self, code, message, path=None, index=None):
        return ControlError(code, self.runner.tick, message, path=path, index=index)

    def error_path(self, error):
        """Locate a failed invariant without blaming an unrelated last write."""
        for marker, path in (("book.next_id", "book.next_id"), ("pending_switch", "pending_switch"),
                             ("allocate 调用轮次", "next_allocation"), ("state.tick", "tick"),
                             ("策略模式", "mode"), ("税率无效", "tax"),
                             ("发薪周期", "business.definition.pay_period")):
            if marker in str(error):
                return path.split(".")
        path, node = [], self.root
        while node.value is _INHERIT and len(node.children) == 1:
            key, node = next(iter(node.children.items()))
            path.append(key)
        return path or None

    def path(self, path, index):
        if not isinstance(path, (list, tuple)):
            raise self.error("INVALID_PATH", "路径需要字符串键或非负下标", index=index)
        if not all(type(k) is str or type(k) is int and k >= 0 for k in path):
            raise self.error("INVALID_PATH", "路径需要字符串键或非负下标", path, index)
        return tuple(path)

    def read(self, path, index=None):
        path = self.path(path, index)
        try:
            return detached(self.convert(path, self.raw(path)))
        except (KeyError, IndexError, OverflowError) as exc:
            raise self.error("INVALID_PATH", exc, path, index) from exc
        except (ValueError, TypeError) as exc:
            raise self.error("INVALID_VALUE", exc, path, index) from exc

    def _encode(self, path, value, index):
        try:
            if path:
                parent = self.raw(path[:-1], shallow=True)
                if parent is dict and type(path[-1]) is str:
                    pass  # 映射允许增加键。
                elif parent is list and type(path[-1]) is int:
                    self.raw(path, shallow=True)
                else:
                    raise KeyError("父节点与路径不匹配")
        except (KeyError, IndexError, OverflowError) as exc:
            raise self.error("INVALID_PATH", exc, path, index) from exc
        try:
            value = self.convert(path, detached(value), write=True)
            # 标量宽度以原位宽为准，即使前项刚改过相同路径。
            if path[:1] == ("gov",) and len(path) == 2:
                kind = "i64"
            else:
                try:
                    shape = self.runner.engine._inspect(path, True)
                except (KeyError, IndexError):
                    shape = None
                if _optional(shape):
                    shape = None if value is None else shape[1]
                if shape in (dict, list) and not isinstance(value, shape):
                    raise ValueError("须以相同类型的容器替换")
                kind = shape[0] if isinstance(shape, tuple) else None
            if path == ("next_allocation",):
                kind = "u32" if value is not None else None
            _validate_wire(value, kind)
            rules = value.get("gov") if not path else None
            if path == ("gov",):
                rules = value
            if rules is not None:
                if not isinstance(rules, dict):
                    raise ValueError("gov 须为映射")
                for rule in rules.values():
                    _validate_wire(rule, "i64")
            if len(path) == 5 and path[:2] == ("ledger", "rows") and path[4] == "good_id":
                if value != self.raw(path) and self.raw((*path[:4], "bal", 2)):
                    raise ValueError("A4 不得移除非零 gone")
            if (path[:2] == ("ledger", "rows") and (len(path) < 5 or path[4] == "bal")
                    or path in ((), ("ledger",))):
                _check_balance(path, value, self.raw(path))
            return value
        except (ArithmeticError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise self.error("INVALID_VALUE", exc, path, index) from exc

    def _changed(self, path):
        node = self.root
        for key in path:
            if node.value is not _INHERIT:
                return True
            node = node.children.get(key)
            if node is None:
                return False
        return True

    def switched(self, clear):
        # The engine applies the switch to the committed base. Mirror only
        # intersections with pending edits, without validating unrelated data.
        reset = [("mode",), ("scopes",), ("next_decision",), ("next_allocation",),
                 ("schedule", "requests"), ("book", "expiry")]
        if clear:
            reset.append(("schedule", "queues"))
        for path in reset:
            if self._changed(path):
                self._put(path, self.runner.engine._inspect(path, False), [])

    def _put(self, path, value, undo):
        change = _Patch(value)
        if not path:
            self.root = change
            return
        node = self.root
        for key in path[:-1]:
            if key not in node.children:
                undo.append((node, key, None))
                node.children[key] = _Patch()
            node = node.children[key]
        key = path[-1]
        undo.append((node, key, node.children.get(key)))
        node.children[key] = change

    def write(self, items, *, batch):
        # Only log the replaced edges. No world copy, and a later item sees prior writes.
        undo = []
        root = self.root
        try:
            for i, item in enumerate(items):
                index = i if batch else None
                if not isinstance(item, (tuple, list)) or len(item) != 2:
                    raise self.error("INVALID_COMMAND", "需要 (路径, 值)", index=index)
                path = self.path(item[0], index)
                self._put(path, self._encode(path, item[1], index), undo)
        except BaseException:
            for node, key, old in reversed(undo):
                if old is None:
                    del node.children[key]
                else:
                    node.children[key] = old
            self.root = root
            raise

    def view(self, lease, path=()):
        shape = self.raw(path, shallow=True)
        if shape is dict:
            return _Object(self, lease, path)
        if shape is list:
            return _Array(self, lease, path)
        return self.convert(path, shape[1])


class _View:
    def __init__(self, edits, lease, path):
        self._edits, self._lease, self._path = edits, lease, path

    def _access(self):
        return self._edits.runner._access(self._lease)

    def __len__(self):
        with self._access():
            return len(self._edits.raw(self._path))

    def __getitem__(self, key):
        with self._access():
            return self._edits.view(self._lease, (*self._path, key))

    def __setitem__(self, key, value):
        with self._access():
            self._edits.write([((*self._path, key), value)], batch=False)

    def _replace(self, operation):
        with self._access():
            value = self._edits.read(self._path)
            operation(value)
            self._edits.write([(self._path, value)], batch=False)

    def __delitem__(self, key):
        self._replace(lambda value: value.__delitem__(key))


class _Object(_View, MutableMapping):
    def __iter__(self):
        with self._access():
            return iter(self._edits.raw(self._path))

    def copy(self):
        return dict(self)


class _Array(_View, MutableSequence):
    def _index(self, key):
        if type(key) is not int:
            raise TypeError("数组下标须为整数")
        if key < 0:
            key += len(self)
            if key < 0:
                raise IndexError(key)
        return key

    def __getitem__(self, key):
        if isinstance(key, slice):
            return [self[i] for i in range(*key.indices(len(self)))]
        try:
            return super().__getitem__(self._index(key))
        except KeyError as exc:
            raise IndexError(key) from exc

    def __setitem__(self, key, value):
        if isinstance(key, slice):
            self._replace(lambda row: row.__setitem__(key, value))
        else:
            super().__setitem__(self._index(key), value)

    def insert(self, index, value):
        self._replace(lambda row: row.insert(index, value))

    def __eq__(self, other):
        return isinstance(other, Sequence) and list(self) == list(other)
