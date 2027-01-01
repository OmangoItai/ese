"""实验挂载、独立启动与结果交接。"""
from collections.abc import Mapping
from contextlib import suppress
from contextvars import copy_context
from os import PathLike
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from threading import Lock, get_ident
from time import perf_counter, sleep

from driver.ese_driver import run as ese_run
from driver.native_control import NativeControl
from driver.scopes import DecisionTable
from driver.tick_runner import ControlError, TickRunner, interrupt, kernel
from ese.readonly import readonly_property

from .decisions import Registration
from .names import Names
from .policies import context, external_only, strategies
from .results import Output

_UNSET = object()
_MODES = {"market": "market", "central": "allocate"}


def _interval(every):
    if type(every) is not int or not 0 < every < 2**32:
        raise ValueError("every 必须是正整数")
    return every


def _mode(mode):
    if mode not in _MODES:
        raise ValueError("mode 只接受 market 和 central")
    return _MODES[mode]


def _mount(mapping, key, fn, value=None):
    if not callable(fn):
        raise TypeError("须挂载可调用函数")
    if key in mapping:
        raise ValueError(f"重复挂载 {key}")
    mapping[key] = fn if value is None else value
    return fn


def _hook(key):
    def register(self, fn):
        self._ready()
        return _mount(self._policies, key, fn)
    return register


class Market:
    def __init__(self, experiment):
        self._experiment = experiment

    def __call__(self, fn):
        x = self._experiment
        x._ready()
        return _mount(x._policies, "market", fn)

    def _register(self, queue, fn):
        x = self._experiment
        x._ready()
        if fn.__name__ == "match":
            raise ValueError("match 是内置撮合函数")
        return _mount(x._custom[queue], fn.__name__, fn)

    def goods(self, fn):
        return self._register("goods", fn)

    def loans(self, fn):
        return self._register("loans", fn)

    def labor(self, fn):
        return self._register("labor", fn)


class Control:
    """仅在当前轮前函数中有效。"""
    def __init__(self, run, ctx):
        self._run = run
        self._ctx = ctx
        self.request = None

    def _active(self):
        if self._run is None:
            raise RuntimeError("控制函数已返回")
        self._ctx.check()
        return self._run

    def _request(self, name):
        self._active()
        if self.request not in (None, name):
            raise ValueError("暂停与终止请求冲突")
        self.request = name

    def pause(self):
        self._request("paused")

    def stop(self):
        self._request("terminated")

    def save(self, path):
        target = Path(path)
        self._active().output.check(target)
        kernel.save_as(target)

    def switch(self, mode, *, pending):
        target = self._active().exp._switch_target(mode, pending)
        kernel.switch(target, pending=pending)


class Run:
    def __init__(self, exp, n, output, *, debug=False, extensions=None, reuse_build=False):
        self.exp = exp
        self.names = exp._names.for_run()
        self.output = output
        self.target = n
        self.debug = debug
        self.extensions = extensions
        self.reuse_build = reuse_build
        self.runner = None
        self.stop_requested = False
        self.pause_requested = False
        self.owner = get_ident()
        self.edit = None

    def macro(self, fn):
        @interrupt(when=lambda: True)
        def invoke():
            if self.stop_requested:
                kernel.stop()
                return
            with context(self.names) as ctx:
                control = Control(self, ctx)
                try:
                    fn(control, ctx)
                finally:
                    control._run = control._ctx = None
            # 外部停止可在控制函数内到达。ESE 先写本宏的另存，再结束本次运行。
            if self.stop_requested or control.request == "terminated":
                kernel.stop()
            elif control.request == "paused":
                kernel.pause()
            elif not control.request:
                kernel.run()
        return invoke

    def start(self, settings):
        x = self.exp
        callbacks = strategies(x._groups, x._policies, x._custom, self.names, x._priority)
        options = self.output.options()
        options["macros"] = tuple(self.macro(fn) for fn in x._controls)
        if x._snapshot:
            return TickRunner.load(x._snapshot, callbacks, **options)
        return TickRunner(x._names.initial, callbacks, mode=x._mode, runtime="hot",
                          **settings, **options)

    def pause(self):
        self.runner.interrupt()

    def stop(self):
        self.stop_requested = True

    def save(self, path):
        return self.runner.save_as(path)

    def switch(self, target, pending):
        self.binding.run(kernel.switch, target, pending=pending)

    def wake(self):
        # TickRunner.step performs the hot preflight on its owning thread.
        pass

    def wait(self):
        runner = self.runner
        while runner.completed < self.target and not self.stop_requested:
            before = len(runner.defaults)
            row = runner.step()
            if row is None:
                break
            if self.output.memory:
                row["defaults"] = runner.defaults[before:]
                self.output.append(row)

    def result(self, event):
        runner = self.runner
        status = ("terminated" if self.stop_requested or runner.terminated else
                  "paused" if runner.paused and runner.completed < self.target else "completed")
        if status == "paused":
            self.binding = copy_context()
        return self.output.result(status, runner.completed, runner.tick, runner.mode)

    def close(self, failed=False):
        self.runner = self.edit = None


class NativeRun(Run):
    """同一次启动只创建一个原生进程。只有 wait 在实验锁外阻塞。"""

    directory = None

    def start(self, settings):
        from .compiled import build
        x = self.exp
        start = perf_counter()
        program, self.remap = build(x._groups, x._policies, x._custom, x._controls,
                                    x._names, x._priority, debug=self.debug,
                                    extensions=self.extensions, reuse_build=self.reuse_build)
        self.output.build_seconds = perf_counter() - start
        # Windows 会锁定正在执行的文件，保留 Cargo 工程供下一个实验复用。
        self.directory = TemporaryDirectory(prefix="esey-run-")
        binary = copy2(program, Path(self.directory.name) / program.name)
        options = self.output.options(native_directory=self.directory.name)
        if not x._snapshot:
            return ese_run(world=x._names.initial, strategies=binary, mode=x._mode,
                           runtime="compiled", ticks=self.target, interactive=True,
                           **settings, **options)
        args = [binary, "--load", x._snapshot, "--ticks", str(self.target),
                "--units", "actual", "--hashes", "off"]
        if options["report_log"]:
            args.extend(["--log", options["report_log"]])
        else:
            args.extend(["--reports", "off"])
        if self.output.log:
            args.extend(["--moves", self.output.log])
        return NativeControl(args, actual=True)

    def pause(self):
        self.runner.pause()

    def stop(self):
        if self.runner is not None:
            self.runner.stop()
        self.stop_requested = True

    def save(self, path):
        self.runner.save(path)
        return Path(path).absolute()

    def switch(self, target, pending):
        self.runner.switch(target, pending=pending)

    def wake(self):
        self.runner.resume()

    def wait(self):
        try:
            return self.runner.wait()
        except ControlError:
            raise
        except ValueError as error:
            raise self.remap(error) from error

    def result(self, event):
        if event["status"] == "paused":
            tick = event["control_tick"]
            return self.output.result("paused", tick - self.names.start_tick, tick,
                                      self.runner.get(["mode"]))
        return self.output.result(event["status"], event["ticks"], event["tick"], event["mode"])

    def close(self, failed=False):
        # 宿主在处理停稳通知或报告时也可能失败，不能把子进程留在 P0。
        if failed and self.runner is not None:
            with suppress(ValueError, ConnectionError):
                self.runner.stop()
                self.runner.wait()
        super().close()
        if self.directory is not None:
            # Windows 在进程退出后可能短暂保留可执行文件的共享锁。
            for delay in (0.01, 0.05, 0.2, 0.5):
                try:
                    self.directory.cleanup()
                    return
                except PermissionError as error:
                    if getattr(error, "winerror", None) != 32:
                        raise
                    sleep(delay)
            self.directory.cleanup()


class Experiment:
    """从同一版 Loader 世界或 ESE 运行档独立启动。"""

    def __init__(self, world, *, mode="market", label=None):
        initial = world.build().world
        names = Names(world.roster(), initial.labels(), initial=initial)
        self._setup(names, _mode(mode), label)

    @classmethod
    def from_snapshot(cls, path, *, roster=None):
        path = Path(path).absolute()
        names, mode = Names.from_snapshot(path, roster)
        exp = cls.__new__(cls)
        exp._setup(names, mode, None)
        exp._snapshot = path
        exp._inputs.append(path)
        if isinstance(roster, (str, PathLike)):
            exp._inputs.append(Path(roster).absolute())
        return exp

    def _setup(self, names, mode, label):
        self._names = names
        self._mode = mode
        self._snapshot = None
        self._inputs = []
        self._policies = {}
        self._controls = []
        self._groups = []
        self._custom = {k: {} for k in ("goods", "loans", "labor")}
        self._lock = Lock()
        self._active = None
        self._status = "ready"
        if label is not None and not isinstance(label, Mapping):
            raise ValueError("label 必须是优先级映射")
        self._priority = {}
        for key, value in (label or {}).items():
            tag = names("label", key)
            if tag in self._priority and self._priority[tag] != value:
                raise ValueError("同一标签优先级冲突")
            self._priority[tag] = value
        DecisionTable([], self._priority, None)
        self._registration = Registration(names.labels, self._priority)

    @readonly_property
    def market(self):
        return Market(self)

    def _ready(self):
        if self._active is not None:
            raise RuntimeError("实验运行或暂停期间禁止重复启动或改变挂载")

    def decide(self, *, entity=None, label=None, together=False, every=1):
        if (entity is None) == (label is None):
            raise ValueError("请指定 entity 或 label 之一")
        if type(together) is not bool or (entity is not None and together):
            raise ValueError("together=True 仅限标签")
        owner = None if entity is None else self._names("entity", entity)
        tag = None if label is None else self._names("label", label)
        _interval(every)

        def register(fn):
            self._ready()
            if not callable(fn):
                raise TypeError("请挂载可调用函数")
            candidate = (owner, tag, together, fn, every)
            self._registration.add(owner, tag)
            self._groups.append(candidate)
            return fn
        return register

    def allocate(self, fn=None, *, every=1):
        _interval(every)

        def register(policy):
            self._ready()
            return _mount(self._policies, "allocate", policy, (policy, every))
        return register if fn is None else register(fn)

    regulate = _hook("regulate")
    admit = _hook("admit")
    order_deliveries = _hook("order_deliveries")
    order_debts = _hook("order_debts")
    declare_bankruptcy = _hook("declare_bankruptcy")

    def ese(self, fn):
        self._ready()
        if not callable(fn):
            raise TypeError("控制函数须可调用")
        self._controls.append(fn)
        return fn

    def run(self, n, *, seed=_UNSET, runtime="hot", debug=False, mi_period=_UNSET,
            mi_noise=_UNSET, gi_noise=_UNSET, reports=False, log=None,
            extensions=None, reuse_build=False):
        external_only()
        if type(n) is not int or not 0 <= n < 2**32:
            raise ValueError("轮数须为非负 u32")
        if runtime not in ("hot", "compiled"):
            raise ValueError("runtime 只接受 hot 和 compiled")
        if type(debug) is not bool:
            raise TypeError("debug 须为 bool")
        if debug and runtime != "compiled":
            raise ValueError("debug=True 仅适用于 compiled")
        if type(reuse_build) is not bool:
            raise TypeError("reuse_build 须为 bool")
        if extensions is not None and not isinstance(extensions, Mapping):
            raise TypeError("extensions 须为原生扩展映射")
        if runtime != "compiled" and (extensions is not None or reuse_build):
            raise ValueError("原生扩展和构建复用仅适用于 compiled")
        if self._mode not in self._policies:
            raise ValueError(f"缺少 {self._mode} 分配函数")
        settings = {}
        for key, param, default in (("seed", seed, 0), ("mi_period", mi_period, 1),
                                    ("mi_noise", mi_noise, 0), ("gi_noise", gi_noise, 0)):
            if self._snapshot and param is not _UNSET:
                raise ValueError(f"运行档不允许指定 {key}")
            settings[key] = default if param is _UNSET else param
        if type(settings["seed"]) is not int or not 0 <= settings["seed"] < 2**64:
            raise ValueError("seed 须为非负 u64")
        with self._lock:
            self._ready()
            run_type = NativeRun if runtime == "compiled" else Run
            current = run_type(self, n, Output(self._names, reports, log, self._inputs),
                               debug=debug, extensions=extensions, reuse_build=reuse_build)
            self._active, self._status = current, "running"
        return self._execute(current, settings)

    def _finish(self, current, status):
        self._active, self._status = None, status
        current.close(failed=status == "failed")

    def _execute(self, current, settings=None):
        try:
            if settings is not None:
                runner = current.start(settings)
                with self._lock:
                    current.runner = runner
                    if current.stop_requested:
                        current.stop()
                    elif current.pause_requested:
                        current.pause()
            while True:
                event = current.wait()
                with self._lock:
                    # 停稳通知与外部终止可能同时到达。终止已受理时只交付终态。
                    if current.stop_requested and event and event["status"] == "paused":
                        continue
                    result = current.result(event)
                    if result.status == "paused":
                        current.edit = None
                        current.tick = result.tick
                        self._status = "paused"
                    else:
                        self._finish(current, result.status)
                    return result
        except BaseException as error:
            with self._lock:
                if (isinstance(error, ControlError) and error.code == "VALIDATION_FAILED"
                        and current.runner is not None and current.runner.paused):
                    self._status = "paused"
                elif self._active is current:
                    self._finish(current, "failed")
            raise

    def _paused(self):
        external_only()
        if self._status != "paused":
            raise RuntimeError("当前实验未暂停")
        return self._active

    def _command(self, action, *args):
        """在锁内提交停稳命令。命令被拒可以重试，执行失败则释放实例。"""
        try:
            return action(*args)
        except ControlError:
            raise
        except BaseException:
            self._finish(self._active, "failed")
            raise

    def resume(self):
        with self._lock:
            current = self._paused()
            current.output.check_resume()
            if current.edit is not None:
                try:
                    current.edit._refresh(current.output, current.tick)
                except ConnectionError:
                    # 刷新改过的定义也可能访问驻留进程。断连后没有可修正的暂停点。
                    self._finish(current, "failed")
                    raise
            self._command(current.wake)
            current.owner = get_ident()
            self._status = "running"
        return self._execute(current)

    def _external(self):
        current = self._active
        if current is None or current.owner == get_ident():
            raise RuntimeError("仅允许外部请求控制运行中的实验")
        return current

    def pause(self):
        external_only()
        with self._lock:
            if self._status == "paused":
                return
            current = self._external()
            if current.stop_requested:
                raise RuntimeError("本次实验已请求终止")
            if current.runner is None:
                current.pause_requested = True
            else:
                current.pause()

    def stop(self):
        external_only()
        with self._lock:
            if self._status == "terminated":
                return
            if self._status != "paused":
                if self._active is None or not self._active.stop_requested:
                    self._external().stop()
                return
            current = self._paused()
            self._command(current.stop)
            self._status = "running"
        return self._execute(current)

    def save(self, path):
        with self._lock:
            current = self._paused()
            current.output.check(Path(path))
            try:
                return current.save(path)
            except ConnectionError:
                self._finish(current, "failed")
                raise

    def _switch_target(self, mode, pending):
        target = _mode(mode)
        if target not in self._policies or pending not in ("keep", "cancel"):
            raise ValueError("切换须有目标分配函数，并指定 keep 或 cancel")
        return target

    def switch(self, mode, *, pending):
        with self._lock:
            current = self._paused()
            target = self._switch_target(mode, pending)
            self._command(current.switch, target, pending)

    @readonly_property
    def world(self):
        from .paused import World
        with self._lock:
            current = self._paused()
            if current.edit is None:
                current.edit = World(current, current.names)
            return current.edit
