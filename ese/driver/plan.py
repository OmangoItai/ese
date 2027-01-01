"""主体计划的业务字段筛选。内核持有底表和增量，Python 不持有可写排程。"""
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ese.readonly import readonly_attributes

_TRADE = {"seller_id", "buyer_id", "good_id", "qty", "price"}
_ORDER = {"seller_id", "buyer_id", "good_id", "qty", "price_min", "price_max", "deleted_at"}
_FIELDS = {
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


@readonly_attributes(name="plan")
@dataclass(frozen=True, slots=True)
class Plan:
    """仅本次回调有效。decide 返回 (原 plan, 间隔)，allocate 只返回间隔。"""
    _handle: object
    _units: object = None

    def __getattr__(self, name):
        if name not in _FIELDS:
            raise AttributeError(name)
        return _Queue(self._handle, name, self._units)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Queue:
    _handle: object
    name: str
    _units: object = None

    def ticks(self):
        """域内仍有指令的绝对轮次，按升序返回。"""
        return tuple(self._handle.ticks(self.name))

    def __getitem__(self, tick):
        if type(tick) is not int or not 1 <= tick < 2**32:
            raise ValueError("执行轮次须为正 u32")
        self._handle.check(self.name, tick)
        return _Batch(self._handle, self.name, tick, self._units)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Batch:
    _handle: object
    name: str
    tick: int
    _units: object = None

    def _encode(self, fields):
        if self._units is None or not isinstance(fields, Mapping):
            return fields
        return self._units._store("plan." + self.name, fields, f"plan.{self.name}[{self.tick}]")

    def _check(self, fields, *, visible=()):
        if not isinstance(fields, Mapping):
            raise ValueError(f"{self.name} 的计划字段无效")
        unknown = fields.keys() - _FIELDS[self.name]
        if unknown:
            raise ValueError(f"{self.name} 的计划字段无效 {unknown}")
        for field, value in fields.items():
            if type(value) is not int:
                raise ValueError(f"计划字段 {field} 必须是整数")
            if field in ("entity_id", "seller_id", "buyer_id"):
                if self.name.endswith("_orders") and value == 0:
                    continue
                if not 0 < value < 2**32:
                    raise ValueError(f"计划字段 {field} 必须是正 u32")
                # 继承的跨域交易可按双方筛选。追加和改写仍要求双方均在域内。
                if self.name in ("loans", "goods", "employment") and any(
                        row.get(field) == value for row in visible):
                    continue
                self._handle.check_entity(value)

    def _selected(self, where):
        rows = self._handle.rows(self.name, self.tick)
        where = self._encode(where)
        self._check(where, visible=rows)
        for pos, row in enumerate(rows):
            if self.name.endswith("_orders"):
                # 保持与声明相同的单边挂单形状，未登记的请求没有订单 ID。
                for key in ("seller_id", "buyer_id", "duration"):
                    if not row[key]:
                        del row[key]
            if all(row.get(key, 0 if key in ("seller_id", "buyer_id") else None) == value
                   for key, value in where.items()):
                yield pos, row

    def find(self, **where):
        rows = (MappingProxyType(row) for _, row in self._selected(where))
        if self._units is None:
            return tuple(rows)
        return tuple(self._units._view("plan." + self.name, row) for row in rows)

    def __iter__(self):
        return iter(self.find())

    def __len__(self):
        return len(self.find())

    def add(self, item=None, /, **fields):
        self._handle.check_write(self.name)
        if item is not None and fields:
            raise ValueError("请传一条指令或直接填写字段")
        row = self._encode(fields if item is None else item)
        self._check(row)
        self._handle.edit(self.name, self.tick, None, dict(row))

    def update(self, changes, /, **where):
        """原位更新匹配指令的指定字段，返回匹配数。"""
        self._handle.check_write(self.name)
        changes = self._encode(changes)
        self._check(changes)
        selected = list(self._selected(where))
        for pos, row in selected:
            self._handle.edit(self.name, self.tick, pos, {**row, **changes})
        return len(selected)

    def delete(self, **where):
        self._handle.check_write(self.name)
        selected = list(self._selected(where))
        for pos, _ in reversed(selected):
            self._handle.edit(self.name, self.tick, pos, None)
        return len(selected)

    # 旧驱动策略与新接口共用同一份增量和权限校验。
    append = add
    query = find
    replace = update
    clear = delete
