"""将内核发布的只读统计值投影为策略字段和按 ID 索引的映射。"""
from collections import namedtuple
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from ese.readonly import readonly_attributes

_COMMON = "volume trades demand supply unfilled_demand unfilled_supply "
Goods = namedtuple("Goods", _COMMON + "price_avg price_high price_low turnover")
Loans = namedtuple("Loans", _COMMON + "rate_avg rate_high rate_low duration_avg due_amount default_amount defaults")
Labor = namedtuple("Labor", _COMMON + "wage_avg wage_high wage_low layoffs")


@readonly_attributes(name="mi")
@dataclass(frozen=True, slots=True, eq=False)
class Market(Mapping):
    goods: Mapping
    loans: Loans
    labor: Labor
    _prices: Mapping

    # 旧的 mi[id] / dict(mi) 仍只列出有均价的商品。
    def __getitem__(self, key):
        return self._prices[key]

    def __len__(self):
        return len(self._prices)

    def __iter__(self):
        return iter(self._prices)


def market_view(prices, data):
    goods = MappingProxyType({int(k): Goods(**v) for k, v in data["goods"].items()})
    loans = dict(data["loans"])
    if loans["duration_avg"] is not None:
        loans["duration_avg"] = tuple(loans["duration_avg"])
    return Market(goods, Loans(**loans), Labor(**data["labor"]),
                  MappingProxyType({int(k): v for k, v in prices.items()}))


Household = namedtuple("Household", "population employed available")
Enterprise = namedtuple("Enterprise", "products wage bankrupt employed occupied capacity")
Entity = namedtuple("Entity", "cash inventory")
Recipe = namedtuple("Recipe", "inputs outputs workers duration")
Debt = namedtuple("Debt", "creditor_id debtor_id outstanding due_tick")
Task = namedtuple("Task", "recipe batches occupied due_tick")
Transit = namedtuple("Transit", "seller_id buyer_id good_id qty due_tick")

for _row in (Goods, Loans, Labor, Household, Enterprise, Entity, Recipe, Debt, Task, Transit):
    readonly_attributes(_row)


@readonly_attributes
@dataclass(frozen=True, slots=True, eq=False)
class _Rows(Mapping):
    _data: object
    _group: str
    _owner: int | None = None

    def __iter__(self):
        return iter(self._data.keys(self._group))

    def __len__(self):
        return self._data.length(self._group)

    def __getitem__(self, key):
        name = self._group
        bits = 64 if name in ("debts", "transit") else 32
        if type(key) is not int or not 0 <= key < 1 << bits:
            raise KeyError(key)
        if self._owner is not None:
            if name == "inventory":
                return self._data.inventory(self._owner, key)
            return self._data.capacity(self._owner, key)
        row = self._data.row(name, key)
        if name == "entities":
            return Entity(row, _Rows(self._data, "inventory", key))
        if name == "enterprises":
            row["products"] = tuple(row["products"])
            return Enterprise(**row, capacity=_Rows(self._data, "recipes", key))
        if name == "recipes":
            for field in ("inputs", "outputs"):
                row[field] = MappingProxyType({int(k): v for k, v in row[field].items()})
            return Recipe(**row)
        if name == "production":
            return tuple(Task(**t) for t in row)
        return {"transit": Transit, "debts": Debt, "households": Household}[name](**row)


@readonly_attributes(name="gi")
@dataclass(frozen=True, slots=True)
class Global:
    _data: object

    @property
    def tick(self):
        return self._data.tick

    def __getattr__(self, name):
        if name in ("households", "enterprises", "entities", "recipes", "production", "transit", "debts"):
            return _Rows(self._data, name)
        raise AttributeError(name)

    def total(self, field, *, good_id=None):
        return self._data.total(field, good_id)
