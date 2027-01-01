"""主体和分配策略。排程、读写权限、定点编码和事务提交沿用 ESE 的 Plan。"""

from collections import defaultdict, deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction

from ese.readonly import readonly_attributes

_DIRECT = {"production", "layoffs", "goods", "loans", "employment"}
_REQUESTS = {"goods_orders", "loan_orders", "labor_orders", "cancels"}
_TRADES = {"goods", "loans", "employment"}
_SINGLE = {"production", "layoffs", "cancels"}
_UNSET = object()
_active = ContextVar("esey_plan", default=None)


class Registration:
    """挂载时增量检查竞争。运行时仍由 ESE 划分各决策作用域。"""

    def __init__(self, labels, priority):
        self._labels = labels
        self._priority = priority
        self._entities = set()
        self._members = None
        self._winner = {}

    def add(self, owner, tag):
        if owner is not None:
            if owner in self._entities:
                raise ValueError(f"专属 entity_id 无效或重复 {owner}")
            self._entities.add(owner)
            self._winner.pop(owner, None)
            return

        if self._members is None:
            members = defaultdict(list)
            for entity, tags in self._labels.items():
                for label in tags:
                    members[label].append(entity)
            self._members = members

        # 每项只挂一个标签。已有多项竞争的主体已检查过缺值和并列，
        # 新项只需要与当前胜出的一项比较。整批检查通过后才更改记录。
        members = self._members.get(tag, ())
        priority = self._priority
        for entity in members:
            previous = self._winner.get(entity)
            if previous is None:
                continue
            if previous not in priority or tag not in priority:
                missing = sorted({previous, tag} - priority.keys())
                raise ValueError(f"主体 {entity} 的竞争标签缺少 priority {missing}")
            if priority[previous] == priority[tag]:
                raise ValueError(f"主体 {entity} 的不同 decide 挂载项 priority 并列最高")
        for entity in members:
            if entity not in self._entities:
                previous = self._winner.get(entity)
                if previous is None or priority[previous] < priority[tag]:
                    self._winner[entity] = tag


def _tick(value, start):
    if type(value) is not int or not start <= value < 2**32:
        raise ValueError(f"执行轮次须为不早于 {start} 的 u32")
    return value


def _quote(value):
    pair = value if isinstance(value, (tuple, list)) else (value, value)
    if len(pair) != 2 or any(x is None for x in pair):
        raise ValueError("报价须为单值或完整闭区间")
    return dict(price_min=pair[0], price_max=pair[1])


class _Call:
    """只暂存尚可接 .to() 或 .at() 的动作。读写计划前依次交给 ESE。"""

    def __init__(self, resolve, plan=None, ctx=None, *, global_plan=False):
        self.resolve = resolve
        self.plan = plan
        self.ctx = ctx
        self.global_plan = global_plan
        self.pending = deque()

    def check(self):
        if self.resolve is None or _active.get() is not self:
            raise PermissionError("主体、原单或计划已失效，不能跨调用使用")

    def authorize(self, queue, *, write=False):
        self.check()
        if self.plan is None:
            raise PermissionError("试算不能操作计划")
        if self.global_plan and queue in _REQUESTS:
            raise PermissionError("分配函数不能操作主体挂撤单计划")
        if write and not self.global_plan and self.ctx.mode == "central" and queue in _DIRECT:
            raise PermissionError("自定义分配下主体只能提交挂撤单请求")

    def add(self, queue, **fields):
        self.authorize(queue, write=True)
        action = _Action(self, queue, fields)
        self.pending.append(action)
        return action

    def flush(self):
        self.check()
        while self.pending:
            self.pending[0]._submit()
            self.pending.popleft()

    @contextmanager
    def opened(self):
        token = _active.set(self)
        try:
            yield self
            self.flush()
        finally:
            _active.reset(token)
            self.pending.clear()
            self.plan = self.ctx = self.resolve = None


class _Action:
    __slots__ = "_call", "_queue", "_fields", "_tick"

    def __init__(self, call, queue, fields):
        self._call = call
        self._queue = queue
        self._fields = fields
        self._tick = call.ctx.tick

    def _check(self):
        self._call.check()
        if self._fields is None:
            raise ValueError("已写入计划，改期请先删除再追加")

    def at(self, tick):
        self._check()
        self._tick = _tick(tick, self._call.ctx.tick)
        return self

    def to(self, receiver):
        self._check()
        if self._queue not in _TRADES or "buyer_id" in self._fields:
            raise ValueError("只有尚未指定接受方的直接交易可以使用 to()")
        buyer_id = _receiver(self._call, receiver)
        self._fields["buyer_id"] = buyer_id
        if self._queue == "employment":
            self._fields["price"] = receiver.wage
        return self

    def _submit(self):
        fields = self._fields
        if self._queue in _TRADES and "buyer_id" not in fields:
            raise ValueError("直接交易须用 to() 指定同一作用域的接受方")
        if self._queue.endswith("_orders"):
            expiry = fields["deleted_at"]
            if expiry is _UNSET:
                expiry = self._tick + 1
            if type(expiry) is not int or not self._tick < expiry < 2**32:
                raise ValueError("expires_at 必须晚于登记轮次且在 u32 范围内")
            fields["deleted_at"] = expiry
        getattr(self._call.plan, self._queue)[self._tick].add(fields)
        self._fields = None


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Record:
    _call: _Call
    _row: object

    def __getattr__(self, name):
        self._call.check()
        try:
            return self._row[name]
        except KeyError:
            raise AttributeError(name) from None


class _Order(_Record):
    __slots__ = ()

    def cancel(self):
        return self._call.add("cancels", entity_id=self.seller_id or self.buyer_id,
                              order_id=self.order_id)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Debt(_Record):
    _id: int

    @property
    def id(self):
        self._call.check()
        return self._id

    debtor_id = property(lambda self: self.debtor)
    creditor_id = property(lambda self: self.creditor)
    due_tick = property(lambda self: self.due)
    is_wage = property(lambda self: self.wage)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Employment(_Record):
    _count: int

    @property
    def count(self):
        self._call.check()
        return self._count

    household_id = property(lambda self: self.household)
    enterprise_id = property(lambda self: self.enterprise)


class _Task(_Record):
    __slots__ = ()
    due_tick = property(lambda self: self.due)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Tasks:
    _call: _Call
    _rows: object

    def __call__(self, recipe):
        self._call.check()
        key = self._call.resolve("recipe", recipe)
        return tuple(task for task in self if task.recipe == key)

    def __iter__(self):
        self._call.check()
        return (_Task(self._call, row) for row in self._rows)

    def __len__(self):
        self._call.check()
        return len(self._rows)

    def __getitem__(self, index):
        self._call.check()
        if isinstance(index, slice):
            return tuple(_Task(self._call, row) for row in self._rows[index])
        return _Task(self._call, self._rows[index])


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Stock:
    _call: _Call
    _ledger: object

    def __getitem__(self, good):
        self._call.check()
        key = self._call.resolve("good", good)
        if key < 2:
            raise ValueError("库存只接受一般商品，现金请用 money")
        row = self._ledger.get(key)
        return Fraction(0) if row is None else row["hold"]

    def __setitem__(self, good, value):
        raise TypeError("策略中的 self.stock 只读，不能直接修改库存")

    def __delitem__(self, good):
        raise TypeError("策略中的 self.stock 只读，不能直接删除库存")


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Selection:
    _call: _Call
    _tick: int
    _owner: int | None
    _queue: str
    _filter: tuple = ()

    def __call__(self, key):
        self._call.check()
        if self._queue == "production":
            where = ("recipe", self._call.resolve("recipe", key))
        elif self._queue in ("goods", "goods_orders"):
            where = ("good_id", self._call.resolve("good", key))
        elif self._queue == "cancels":
            if not isinstance(key, _Order) or key._call is not self._call:
                raise PermissionError("须传入本次决策的有效挂单")
            if (key.seller_id or key.buyer_id) != self._owner:
                raise PermissionError("只能查询本主体的预约撤单")
            where = ("order_id", key.order_id)
        else:
            raise TypeError(f"{self._queue} 不接受该筛选条件")
        return _Selection(self._call, self._tick, self._owner, self._queue, (where,))

    def _batch(self, *, write=False):
        self._call.authorize(self._queue, write=write)
        self._call.flush()
        return getattr(self._call.plan, self._queue)[self._tick]

    def _rows(self):
        batch = self._batch()
        where = dict(self._filter)
        if self._owner is None:
            return batch.find(**where)
        if self._queue in _SINGLE:
            return batch.find(entity_id=self._owner, **where)
        # 同一队列可能同时含买方和卖方指令，只按原顺序遍历一次。
        return tuple(row for row in batch.find(**where)
                     if self._owner in (row.get("seller_id"), row.get("buyer_id")))

    def __len__(self):
        return len(self._rows())

    def __iter__(self):
        return (_Record(self._call, row) for row in self._rows())

    def __getitem__(self, index):
        rows = self._rows()[index]
        if isinstance(index, slice):
            return tuple(_Record(self._call, row) for row in rows)
        return _Record(self._call, rows)

    def _edit(self, changes):
        batch = self._batch(write=True)
        where = dict(self._filter)

        def apply(**owner):
            if changes is None:
                return batch.delete(**owner, **where)
            return batch.update(changes, **owner, **where)

        if self._owner is None:
            return apply()
        if self._queue in _SINGLE:
            return apply(entity_id=self._owner)
        if changes is None:
            return apply(seller_id=self._owner) + apply(buyer_id=self._owner)
        # 双方可指向同一指令。更新后即使双方 ID 改变，也按原匹配位置计数。
        count = len(self)
        apply(seller_id=self._owner)
        apply(buyer_id=self._owner)
        return count

    def update(self, **changes):
        return self._edit(changes)

    def delete(self):
        return self._edit(None)


@readonly_attributes(name="plan")
@dataclass(frozen=True, slots=True)
class _Scheduled:
    _call: _Call
    _owner: int | None
    _tick: int

    def __getattr__(self, name):
        if name not in _DIRECT and name not in _REQUESTS:
            raise AttributeError(name)
        self._call.authorize(name)
        return _Selection(self._call, self._tick, self._owner, name)


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Plan:
    _call: _Call
    _owner: int | None

    def at(self, tick):
        self._call.check()
        if self._call.plan is None:
            raise PermissionError("试算不能读取主体计划")
        return _Scheduled(self._call, self._owner, _tick(tick, self._call.ctx.tick))


@readonly_attributes(name="producer")
@dataclass(frozen=True, slots=True)
class _Producer(_Plan):
    @property
    def id(self):
        self._call.check()
        return self._owner

    def produce(self, recipe, batches):
        self._call.check()
        return self._call.add("production", entity_id=self.id,
                              recipe=self._call.resolve("recipe", recipe), batches=batches)

    def fire(self, count):
        return self._call.add("layoffs", entity_id=self.id, count=count)


def _receiver(call, receiver):
    call.check()
    if not isinstance(receiver, _Subject) or receiver._call is not call:
        raise PermissionError("接受方必须属于同一次决策")
    return receiver.id


@readonly_attributes
@dataclass(frozen=True, slots=True)
class _Pair:
    _call: _Call
    _seller: int
    _buyer: int | None

    def _trade(self, queue, **fields):
        self._call.check()
        if self._buyer is not None:
            fields["buyer_id"] = self._buyer
            if queue == "employment":
                fields["price"] = self._call.resolve("wage", self._buyer)
        return self._call.add(queue, seller_id=self._seller, **fields)

    def goods(self, good, quantity, *, price):
        self._call.check()
        return self._trade("goods", good_id=self._call.resolve("good", good),
                           qty=quantity, price=price)

    def loan(self, principal, *, rate, duration):
        return self._trade("loans", good_id=0, qty=principal, price=rate, duration=duration)

    def labor(self, headcount):
        return self._trade("employment", good_id=1, qty=headcount)


class _GlobalPlan(_Plan):
    __slots__ = ()

    def __getitem__(self, key):
        self._call.check()
        resolve = self._call.resolve
        if isinstance(key, tuple):
            seller, buyer = key
            return _Pair(self._call, resolve("entity", seller), resolve("entity", buyer))
        return _Producer(self._call, resolve("entity", key))

    def label(self, key):
        self._call.check()
        firms = self._call.ctx.gi.enterprises
        return tuple(_Producer(self._call, entity)
                     for entity in sorted(self._call.resolve("members", key))
                     if entity not in firms or not firms[entity].bankrupt)


@readonly_attributes(name="self")
@dataclass(frozen=True, slots=True)
class _Subject(_Producer):
    _view: object

    def _read(self, key):
        self._call.check()
        return self._view[key]

    @property
    def plan(self):
        self._call.check()
        if self._call.plan is None:
            raise PermissionError("试算不能读取主体计划")
        return _Plan(self._call, self.id)

    @property
    def labels(self):
        return tuple(self._read("labels"))

    @property
    def stock(self):
        return _Stock(self._call, self._read("ledger"))

    @property
    def money(self):
        row = self._read("ledger").get(0)
        return Fraction(0) if row is None else row["hold"]

    @property
    def orders(self):
        # 策略视图使用用户侧状态名，存档中的枚举拼写仅用于序列化。
        return tuple(_Order(self._call, row) for row in self._read("orders")
                     if row["status"] == "挂单")

    def _debts(self, role):
        return tuple(_Debt(self._call, row, key)
                     for key, row in self._read("debts").items() if row[role] == self.id)

    @property
    def debts(self):
        return self._debts("debtor")

    @property
    def claims(self):
        return self._debts("creditor")

    def _require(self, field):
        self._call.check()
        if field not in self._view:
            raise PermissionError("主体类型不满足该操作的要求")

    @property
    def wage(self):
        self._require("wage_per_tick")
        return self._read("wage_per_tick")

    @property
    def population(self):
        self._require("income")
        return self._call.resolve("population", self.id)

    @property
    def employed(self):
        return sum(count for _, _, count in self._read("employment"))

    @property
    def occupied(self):
        return sum(job.workers for job in self.production)

    @property
    def available(self):
        self._call.check()
        if "income" in self._view:
            return self.population - self.employed
        return self.employed - self.occupied

    @property
    def production(self):
        self._require("wage_per_tick")
        return _Tasks(self._call, self._read("production"))

    def _links(self):
        counts = {(e, h): n for e, h, n in self._read("employment")}
        return tuple(_Employment(self._call, row,
                                 counts.get((row["enterprise"], row["household"]), 0))
                     for row in self._read("payroll"))

    @property
    def employees(self):
        self._require("wage_per_tick")
        return self._links()

    @property
    def employers(self):
        self._require("income")
        return self._links()

    def _goods_order(self, good, qty, price, expiry, **side):
        self._call.authorize("goods_orders", write=True)
        if price is _UNSET:
            if self._call.ctx.mode != "central":
                raise ValueError("市场商品挂单须指定 price")
            price = 0
        return self._call.add("goods_orders", good_id=self._call.resolve("good", good),
                              qty=qty, deleted_at=expiry, **side, **_quote(price))

    def buy(self, good, quantity, *, price=_UNSET, expires_at=_UNSET):
        return self._goods_order(good, quantity, price, expires_at, buyer_id=self.id)

    def sell(self, good, quantity, *, price=_UNSET, expires_at=_UNSET):
        return self._goods_order(good, quantity, price, expires_at, seller_id=self.id)

    def borrow(self, principal, *, rate, duration, expires_at=_UNSET):
        return self._call.add("loan_orders", buyer_id=self.id, good_id=0, qty=principal,
                              duration=duration, deleted_at=expires_at, **_quote(rate))

    def lend(self, principal, *, rate, duration, expires_at=_UNSET):
        return self._call.add("loan_orders", seller_id=self.id, good_id=0, qty=principal,
                              duration=duration, deleted_at=expires_at, **_quote(rate))

    def hire(self, headcount, *, expires_at=_UNSET):
        self._require("wage_per_tick")
        return self._call.add("labor_orders", buyer_id=self.id, good_id=1,
                              qty=headcount, deleted_at=expires_at)

    def offer_labor(self, headcount, *, wage, expires_at=_UNSET):
        self._require("income")
        if type(headcount) is not int or headcount <= 0:
            raise ValueError("求职人数须为正整数")
        return self._call.add("labor_orders", seller_id=self.id, good_id=1,
                              qty=headcount, deleted_at=expires_at, **_quote(wage))

    def to(self, receiver):
        return _Pair(self._call, self.id, _receiver(self._call, receiver))

    def goods(self, good, quantity, *, price):
        return _Pair(self._call, self.id, None).goods(good, quantity, price=price)

    def loan(self, principal, *, rate, duration):
        return _Pair(self._call, self.id, None).loan(principal, rate=rate, duration=duration)

    def labor(self, headcount):
        return _Pair(self._call, self.id, None).labor(headcount)


@contextmanager
def trial_subjects(buyer, seller, resolve):
    """交给定价或定息的两个私有视图只在本次试算有效。"""
    with _Call(resolve).opened() as call:
        yield (_Subject(call, buyer["entity_id"], buyer),
               _Subject(call, seller["entity_id"], seller))


def decide(subjects, plan, ctx, policy, resolve):
    """传入 ESE 已筛选和排序的各有效主体，仅提交一次本域的动作。"""
    with _Call(resolve, plan, ctx).opened() as call:
        if "entity_id" in subjects:
            argument = _Subject(call, subjects["entity_id"], subjects)
        else:
            argument = tuple(_Subject(call, key, subjects[key]) for key in subjects)
        policy(argument, ctx)


def allocate(orders, plan, ctx, policy, resolve):
    """申报和全局五队列各自保留 ESE 的权限与快照边界。"""
    from .market import allocation_orders

    with _Call(resolve, plan, ctx, global_plan=True).opened() as call:
        with allocation_orders(orders, resolve) as book:
            policy(book, _GlobalPlan(call, None), ctx)
