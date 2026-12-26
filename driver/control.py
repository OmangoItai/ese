"""轮前控制。仅在实际进入断点或访问可编辑状态时序列化世界。"""
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from types import MappingProxyType
from weakref import ref

import ese_kernel as native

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
    if (runner := _active.get()) is not None:
        return runner
    try:
        native.kernel.tick
    except RuntimeError:
        if (paused := _paused.get()) is not None:
            runner = paused()
            if runner is not None and runner.paused:
                return runner
    return None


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
            if name == "mi":
                return runner.policy._market(runner.state["mi"], runner.state["market"])
            if name == "gov":
                return MappingProxyType(dict(runner.state["gov"], tax_ratio=tuple(runner.state["tax"])))
            if name == "gi":
                return runner.policy._global(native.PublishedGlobal(json.dumps(runner.state["gi"])))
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
            definition = runner.state["business"]["definition"]
            p, r = definition["precision"], definition["rate_precision"]
        digits = p if precision == "p" else r
        if type(digits) is not int or not 0 <= digits <= 38:
            raise ValueError("世界精度无效")
        value = round(Fraction(x) * 10 ** digits)
        if not -(2**63) <= value < 2**63:
            raise OverflowError("定点转换超出 i64")
        return value

    def switch(self, mode, *, pending):
        runner = _context()
        if runner is None:
            return native.kernel.switch(mode, pending=pending)
        if mode not in ("market", "central") or pending not in ("keep", "cancel"):
            raise ValueError("mode 或 pending 无效")
        try:
            runner._switch((mode == "central", pending == "cancel"))
        except BaseException:
            runner._conflict = True
            if _active.get() is not runner:
                runner._rollback()
            raise

    def save_as(self, path):
        runner = _context()
        if runner is None:
            raise PermissionError("仅在 P0 中断或终止时另存")
        return runner.save_as(path)

    def run(self):
        runner = _context()
        if runner is None:
            raise PermissionError("仅在 P0 中断期间可恢复")
        if _active.get() is runner:
            runner._continue = True
            return None
        return runner.step()


kernel = Kernel()


class Control:
    """暂停后保留当前轮的宏元组和下一条宏的位置。"""

    def _init_control(self, macros, on_terminate):
        self.macros = validate_macros(macros)
        self._source = None
        self._saves = []
        self._on_terminate = Path(on_terminate) if on_terminate is not None else None
        self._manual = Event()
        self._running = False
        self.paused = self.terminated = False
        self._before = self._edited = None
        self._cursor = 0

    def interrupt(self):
        self._manual.set()

    @property
    def state(self):
        if self._before is None or not (self.paused or _active.get() is self):
            raise PermissionError("仅在 P0 中断期间可编辑状态")
        if self._edited is None:
            self._edited = json.loads(self.engine.snapshot())
        return self._edited

    def _flush_edits(self):
        if self._edited is not None:
            self.engine._edit(json.dumps(self._edited, allow_nan=False))
            self._edited = None

    def _start(self):
        # 仅控制生效时保留写时复制的轮初状态，避免每轮深拷贝排程。
        self._before = self.engine._fork(), self.policy, self.macros, self.version
        self._applied = None
        self._conflict = False
        self._sequence = self.macros
        self._cursor = 0

    @property
    def mode(self):
        return "central" if self.policy.custom else "market"

    def _switch(self, signal):
        if self._applied is not None:
            if self._applied != signal:
                raise ValueError("同一轮次的模式切换请求冲突")
            return
        central, clear = signal
        if central != self.policy.custom:
            policy = type(self.policy)(self.policy.functions, central=central)
            self._flush_edits()
            self.engine._switch(policy, self.version, clear)
            self.policy = policy
        self._applied = signal

    def _pause(self):
        self.paused = True
        _paused.set(ref(self))

    def _p0(self):
        if self._before is None:
            pending = self.engine._pending_switch()
            if not (self.macros or self._manual.is_set() or pending):
                return True
            self._start()
            if pending is not None:
                self._switch(pending)
                self.engine._consume_switch()
            if self._manual.is_set():
                self._manual.clear()
                self._pause()
                return False
        else:
            self._flush_edits()
            self.paused = False
        token = _active.set(self)
        try:
            while self._cursor < len(self._sequence):
                macro = self._sequence[self._cursor]
                self._cursor += 1
                self._continue = False
                triggered = macro.when()
                if self._conflict:
                    raise ValueError("模式切换冲突")
                if not triggered:
                    continue
                macro.body()
                if self._conflict:
                    raise ValueError("模式切换冲突")
                if self._saves:
                    for path in self._saves:
                        self._write_control(path)
                    self._saves.clear()
                if macro.kind == "terminate":
                    self._finish()
                    self.terminated = True
                    return False
                if not self._continue:
                    self._pause()
                    return False
            self._flush_edits()
            return True
        finally:
            _active.reset(token)

    def _finish(self):
        if self._on_terminate:
            self._write_control(self._on_terminate)
        self._flush_edits()

    def save_as(self, path):
        if not self.paused and _active.get() is not self:
            raise PermissionError("仅在 P0 中断或终止时另存")
        target = Path(path).absolute()
        if _active.get() is self:
            # 在宏返回后捕获本宏的最终编辑和下一条宏的序号。
            self._saves.append(target)
        else:
            self._write_control(target)
        return target

    def _write_control(self, target):
        if self._source and (target.resolve() == self._source or
                (target.exists() and self._source.exists() and target.samefile(self._source))):
            raise ValueError("另存路径不能指向原档")
        document = dict(completed_tick=self.tick-1, control_tick=self.tick, next_macro=self._cursor,
                        applied_switch=self._applied, state=self._edited if self._edited is not None
                        else json.loads(self.engine.snapshot()), before=json.loads(self._before[0].snapshot()))
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            temporary.write_text(json.dumps(document, allow_nan=False, ensure_ascii=False), encoding="utf8")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    def _restore_control(self, saved, before, policy):
        completed, tick, cursor = (saved.get(k) for k in ("completed_tick", "control_tick", "next_macro"))
        if (any(type(v) is not int or v < 0 for v in (completed, tick, cursor))
                or tick != completed + 1 or tick != self.tick or before.tick != tick):
            raise ValueError("P0 存档轮次或宏位置无效")
        applied = saved.get("applied_switch")
        if applied is not None:
            if (not isinstance(applied, list) or len(applied) != 2 or
                    any(type(v) is not bool for v in applied) or applied[0] != self.policy.custom):
                raise ValueError("P0 已处理切换无效")
            applied = tuple(applied)
        pending = before._pending_switch()
        if (self.engine._pending_switch() is not None or (pending and pending != applied)
                or (applied is None and policy.custom != self.policy.custom)):
            raise ValueError("P0 待生效信号不一致")
        self._before = before, policy, self.macros, self.version
        self._cursor = cursor
        self._applied = applied
        self._sequence = self.macros
        self._conflict = False
        self._pause()

    def _rollback(self):
        self._saves.clear()
        if self._before is not None:
            self.engine, self.policy, self.macros, self.version = self._before
        self._before = self._edited = None
        self.paused = self.terminated = False
        self._cursor = 0

    def _advance(self):
        if self.terminated:
            return None
        if self._running:
            raise RuntimeError("禁止递归运行同一个世界")
        self._running = True
        try:
            if not self._p0():
                return None
            token = _active.set(None)
            try:
                result = self.engine.run_tick()
            finally:
                _active.reset(token)
            self._before = None
            return result
        except BaseException:
            self._rollback()
            raise
        finally:
            self._running = False
