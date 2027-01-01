"""轮前控制。暂停和宏共享工作状态，预检通过后才交回业务调度。"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Condition, Event
from types import MappingProxyType
from weakref import ref

import ese_kernel as native
from ese.readonly import readonly_attributes, readonly_property

if __package__:
    from .edits import ControlError, WorkingState
else:
    from edits import ControlError, WorkingState

_active = ContextVar("ese_macro", default=None)
_paused = ContextVar("ese_paused", default=None)


@dataclass(frozen=True)
class Macro:
    kind: str
    when: object
    body: object


def _macro(kind, when):
    if not callable(when):
        raise TypeError("when 须为无参条件函数")

    def decorate(fn):
        if not callable(fn):
            raise TypeError("宏须为函数")
        return Macro(kind, when, fn)
    return decorate


def interrupt(*, when):
    return _macro("interrupt", when)


def terminate(*, when):
    return _macro("terminate", when)


def validate_macros(macros):
    from inspect import signature
    items = tuple(macros)
    for item in items:
        if not isinstance(item, Macro) or item.kind not in ("interrupt", "terminate"):
            raise ValueError("macros 须为已登记的中断或终止宏")
        for fn in (item.when, item.body):
            signature(fn).bind()
    return items


def _context():
    # 经济回调在 Rust 中独立绑定。暂停的外层世界不能向嵌套策略泄露控制权限。
    if native.kernel._in_callback():
        return None
    if (runner := _active.get()) is not None:
        return runner
    if (binding := _paused.get()) is not None:
        runner = binding[0]()
        if runner is not None and runner.paused and runner._lease is binding[1]:
            return runner
    return None


@readonly_attributes(name="kernel")
class Kernel:
    __slots__ = ()

    def __getattr__(self, name):
        if (runner := _context()) is not None:
            if name == "mode":
                return runner.mode
            if name == "state":
                return runner.state
            if name == "tick":
                return runner.tick
            with runner._access():
                edits = runner._work()
                units = edits.units()
                if name == "units":
                    return units
                if name == "gov":
                    return MappingProxyType(dict(edits.raw(("gov",)), tax_ratio=tuple(edits.raw(("tax",)))))
                if name in ("mi", "gi"):
                    runner.policy._units = units
                    if name == "mi":
                        return runner.policy._market(edits.raw(("mi",)), edits.raw(("market",)))
                    return runner.policy._global(native.PublishedGlobal(json.dumps(edits.raw(("gi",)))))
            raise PermissionError(f"P0 不提供该策略通道 {name}")
        if name == "state":
            raise PermissionError("仅在 P0 中断期间可编辑状态")
        return getattr(native.kernel, name)

    def fixed(self, x, *, precision):
        """按输入精确值一次舍入到世界金额或利率精度。"""
        if precision not in ("p", "r"):
            raise ValueError("precision 须为 p 或 r")
        if type(x) not in (float, int) or (type(x) is float and not isfinite(x)):
            raise ValueError("fixed 需要有限数值")
        runner = _context()
        if runner is None:
            p, r = native.kernel._precisions()
        else:
            with runner._access():
                p, r = (runner._work().raw(("business", "definition", key))
                        for key in ("precision", "rate_precision"))
        digits = p if precision == "p" else r
        if type(digits) is not int or not 0 <= digits <= 38:
            raise ValueError("世界精度无效")
        value = round(Fraction(x) * 10 ** digits)
        if not -(2**63) <= value < 2**63:
            raise OverflowError("定点转换超出 i64")
        if self.units is not None:
            from ese.units import _Fixed
            return _Fixed(value, digits)
        return value

    def switch(self, mode, *, pending):
        runner = _context()
        if runner is None:
            return native.kernel.switch(mode, pending=pending)
        if mode not in ("market", "allocate") or pending not in ("keep", "cancel"):
            raise ValueError("mode 或 pending 无效")
        if _active.get() is not runner and runner._control is not None:
            return runner._control.switch(mode, pending=pending)
        try:
            runner._switch((mode == "allocate", pending == "cancel"))
        except BaseException:
            runner._conflict = True
            if _active.get() is not runner:
                runner._abort()
            raise

    def save_as(self, path):
        runner = _context()
        if runner is None:
            raise PermissionError("仅在 P0 中断或终止时另存")
        runner.save_as(path)

    def _request(self, action):
        runner = _active.get()
        if runner is None or native.kernel._in_callback() or not runner._body:
            raise PermissionError("仅在 P0 控制函数内可申请控制动作")
        if runner._action not in (None, action):
            runner._conflict = True
            raise ValueError("同一控制函数的暂停、继续或终止请求冲突")
        runner._action = action

    def pause(self):
        self._request("pause")

    def stop(self):
        self._request("stop")

    def run(self):
        runner = _context()
        if runner is None:
            raise PermissionError("仅在 P0 中断期间可恢复")
        if _active.get() is runner:
            return self._request("resume")
        if runner._control is not None:
            return runner._control.resume()
        return runner.step()


kernel = Kernel()


def atomic_save(target, data):
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_bytes(data)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


class Control:
    """暂停后保留当前轮的宏元组和下一条宏的位置。"""

    def _init_control(self, macros, on_terminate):
        self.macros = validate_macros(macros)
        self._source = None
        self._saves = []
        self._on_terminate = Path(on_terminate) if on_terminate is not None else None
        self._manual = Event()
        self._gate = Condition()
        self._control = self._lease = None
        self._body = False
        self._running = False
        self.paused = self.terminated = False
        self._in_control = self.failed = False
        self._edited = None
        self._cursor = 0
        self._position = self.tick

    def interrupt(self):
        with self._gate:
            if self._control is not None:
                return self._control.pause()
            if not self.paused:
                self._manual.set()

    @contextmanager
    def _access(self, lease=None):
        with self._gate:
            active = _active.get()
            if (self._lease is None or lease is not None and self._lease is not lease
                    or not (active is self or active is None and self.paused)
                    or active is None and self._control is not None and self._control._state != "paused"
                    or native.kernel._in_callback()):
                raise ControlError("ACCESS_DENIED", self._position, "过期或越权的 P0 编辑句柄")
            yield

    def _work(self):
        if self._edited is None:
            self._edited = WorkingState(self)
        return self._edited

    @readonly_property
    def state(self):
        with self._access():
            return self._work().view(self._lease)

    def _flush_edits(self):
        if self._edited is not None and self._edited.dirty:
            candidate = self._edited.raw()
            # 错误的轮次也会使统计版本和排程不符，先定位暂停位置本身。
            if candidate.get("tick") != self.tick:
                raise ValueError("state.tick 与暂停位置不一致")
            if candidate.get("mode") != self.mode:
                raise ValueError("state.mode 与当前策略模式不一致")
            self.engine._edit(json.dumps(candidate, allow_nan=False))
            if self.policy._units is not None:
                self.policy._units = type(self.policy._units)(*self.engine._precisions())
        self._edited = None

    def _wake(self):
        # 只在提交候选状态后撤销权限。预检错误不能进入 step 的失败收尾。
        try:
            if self._edited is None or not self._edited.dirty:
                self.engine.verify()
            self._flush_edits()
        except (TypeError, ValueError, ArithmeticError) as error:
            path = self._edited.error_path(error) if self._edited is not None else None
            raise ControlError("VALIDATION_FAILED", self.tick, error, path=path) from error
        self._lease = None
        self.paused = False

    def _start(self):
        self._in_control = True
        self._applied = None
        self._conflict = False
        self._sequence = self.macros
        self._cursor = 0

    @readonly_property
    def mode(self):
        return "allocate" if self.policy.allocate_mode else "market"

    def _switch(self, signal):
        if self._applied is not None:
            if self._applied != signal:
                raise ValueError("同一轮次的模式切换请求冲突")
            return
        allocate_mode, clear = signal
        if allocate_mode != self.policy.allocate_mode:
            policy = type(self.policy)(self.policy.functions, allocate_mode=allocate_mode)
            edits = self._edited
            if edits is not None and edits._changed(("book", "orders")):
                orders = edits.raw(("book", "orders"))
                edits._put(("book", "orders"), [row for row in orders if row["status"] != "Open"], [])
            policy._units = self.policy._units
            self.engine._switch(policy, self.version, clear)
            self.policy = policy
            if edits is not None and edits.dirty:
                edits.switched(clear)
        self._applied = signal

    def _bind_pause(self):
        _paused.set((ref(self), self._lease))

    def _pause(self):
        with self._gate:
            self._manual.clear()
            self._lease = object()
            self._position = self.tick
            self.paused = True
            self._bind_pause()

    def _stopping(self):
        return self._control is not None and self._control.stopping

    def _p0(self):
        if not self._in_control:
            pending = self.engine._pending_switch()
            if not (self.macros or self._manual.is_set() or pending or self._stopping()):
                return True
            self._start()
            if pending is not None:
                self._switch(pending)
                self.engine._consume_switch()
            if self._manual.is_set() and not self._stopping():
                self._pause()
                return False
        if self._stopping():
            self._finish()
            return False
        return native.kernel._isolated(self._run_macros)

    def _run_macros(self):
        token = _active.set(self)
        try:
            while self._cursor < len(self._sequence):
                if self._stopping():
                    self._finish()
                    return False
                macro = self._sequence[self._cursor]
                self._cursor += 1
                self._lease = object()
                self._action = "stop" if macro.kind == "terminate" else None
                try:
                    triggered = macro.when()
                    if triggered:
                        self._body = True
                        macro.body()
                    if self._conflict:
                        raise ValueError("同一轮次的控制请求冲突")
                finally:
                    self._body = False
                    self._lease = None
                if not triggered:
                    continue
                for path in self._saves:
                    self._write_control(path)
                self._saves.clear()
                if self._action == "stop" or self._stopping():
                    self._finish()
                    return False
                if self._action != "resume":
                    self._pause()
                    return False
                self._flush_edits()
            if self._stopping():
                self._finish()
                return False
            self._flush_edits()
            return True
        finally:
            _active.reset(token)

    def _finish(self, *, round_end=False):
        if self._on_terminate:
            if round_end:
                self._protect(self._on_terminate)
                atomic_save(self._on_terminate, self.engine.snapshot().encode())
            else:
                self._write_control(self._on_terminate)
        self._lease = None
        self.paused = False
        self.terminated = True

    def save_as(self, path):
        if not self.paused and _active.get() is not self:
            raise PermissionError("仅在 P0 中断或终止时另存")
        target = Path(path).absolute()
        if _active.get() is self:
            # 在宏返回后捕获本宏的最终编辑和下一条宏的序号。
            self._saves.append(target)
        else:
            with self._access():
                self._write_control(target)
        return target

    def _write_control(self, target):
        self._protect(target)
        document = dict(completed_tick=self.tick-1, control_tick=self.tick, next_macro=self._cursor,
                        applied_switch=self._applied, state=self._work().raw())
        atomic_save(target, json.dumps(document, allow_nan=False, ensure_ascii=False).encode())

    def _restore_control(self, saved):
        completed, tick, cursor = (saved.get(k) for k in ("completed_tick", "control_tick", "next_macro"))
        if (any(type(v) is not int or v < 0 for v in (completed, tick, cursor))
                or tick != completed + 1 or tick != self.tick):
            raise ValueError("P0 存档轮次或宏位置无效")
        applied = saved.get("applied_switch")
        if applied is not None:
            if (not isinstance(applied, list) or len(applied) != 2 or
                    any(type(v) is not bool for v in applied) or applied[0] != self.policy.allocate_mode):
                raise ValueError("P0 已处理切换无效")
            applied = tuple(applied)
        if self.engine._pending_switch() is not None:
            raise ValueError("P0 待生效信号不一致")
        self._in_control = True
        self._cursor = cursor
        self._applied = applied
        self._sequence = self.macros
        self._conflict = False
        self._pause()

    def _require_live(self):
        if self.failed:
            raise RuntimeError("运行已失败，请从有效存档恢复")

    def _abort(self):
        self.engine._abort()
        self._lease = None
        self.failed = True
        self.paused = self._in_control = False
        self._saves.clear()
        self._edited = None

    def _advance(self):
        if self.terminated:
            return None
        if self._running:
            raise RuntimeError("禁止递归运行同一个世界")
        self._running = True
        self._phase = "P0"
        try:
            if not self._p0():
                return None
            token = _active.set(None)
            try:
                self._phase = "P1.1"
                result = self.engine.run_tick(reports=self.reports, moves=bool(self.log) or (self.reports and self._include_moves),
                                              defaults=self.reports or self.default_log is not None)
            finally:
                _active.reset(token)
            self._in_control = False
            return result
        finally:
            self._running = False
