"""阻塞式热替换控制。控制线程始终通过同一 TickRunner 进入 P0。"""
from hashlib import sha256
from pathlib import Path
from threading import Thread

import ese_kernel as native
from ese.readonly import readonly_property

if __package__:
    from .control import _active
    from .edits import ControlError
    from .move_log import replay
    from .snapshot_reader import ledger
else:
    from control import _active
    from edits import ControlError
    from move_log import replay
    from snapshot_reader import ledger


class RunControl:
    """One run, one worker. Hold the gate for commands, never for a business tick."""

    def __init__(self, runner, ticks):
        self._runner = runner
        self._gate = runner._gate
        self._target = ticks
        self._first = runner.tick - 1
        self._completed = self._first
        self._state = "pause_requested" if runner._manual.is_set() else "running"
        self._single = self.stopping = False
        self._error = self._result = None
        self._thread = Thread(target=self._work, name="ese-hot", daemon=True)
        self._seed = runner.engine._seed()
        self._offset = len(runner.defaults)
        self._hash_start = runner.completed
        self._start = self._log_offset = None
        if runner.log:
            path = Path(runner.log)
            self._log_offset = path.stat().st_size if path.exists() else 0
            self._start = runner.engine.snapshot()
        runner._include_moves = True
        runner._control = self
        try:
            self._thread.start()
        except BaseException:
            runner._control = None
            raise

    def _reject(self, code, message):
        raise ControlError(code, self._completed + 1, message)

    def _check(self, *states):
        if native.kernel._in_callback() or _active.get() is not None:
            self._reject("ACCESS_DENIED", "策略或宏不能使用外部控制句柄")
        if self._error is not None:
            raise self._error
        if states and self._state not in states:
            self._reject("INVALID_STATE", f"当前状态 {self._state} 不允许该命令")

    def status(self):
        with self._gate:
            self._check()
            paused = self._state == "paused"
            if paused:
                self._runner._bind_pause()
            return dict(status=self._state, completed_tick=self._completed,
                        control_tick=self._completed + 1 if paused else None,
                        next_macro=self._runner._cursor if paused else None)

    @readonly_property
    def paused(self):
        return self.status()["status"] == "paused"

    def wait(self):
        with self._gate:
            self._check()
            self._gate.wait_for(lambda: self._state == "paused" or self._result is not None
                                or self._error is not None)
            self._check()
            return self.status() if self._state == "paused" else self._result

    def pause(self):
        with self._gate:
            self._check("running", "pause_requested", "paused")
            if self._state == "running":
                self._state = "pause_requested"
                self._runner._manual.set()

    def stop(self):
        with self._gate:
            self._check("running", "pause_requested", "paused", "stop_requested", "terminated")
            if self._state not in ("terminated", "stop_requested"):
                self.stopping = True
                self._state = "stop_requested"
                self._runner._lease = None
                self._gate.notify_all()

    def _continue(self, single):
        with self._gate:
            self._check("paused")
            self._runner._wake()
            self._single = single
            self._state = "running"
            self._gate.notify_all()

    def step(self):
        self._continue(True)

    def resume(self):
        self._continue(False)

    @readonly_property
    def state(self):
        with self._gate:
            self._check("paused")
            return self._runner.state

    def get(self, path):
        with self._gate:
            self._check("paused")
            return self._runner._work().read(path)

    def get_many(self, paths):
        with self._gate:
            self._check("paused")
            if not isinstance(paths, list):
                self._reject("INVALID_COMMAND", "paths 必须为列表")
            edits = self._runner._work()
            return [edits.read(path, i) for i, path in enumerate(paths)]

    def set(self, path, value):
        with self._gate:
            self._check("paused")
            self._runner._work().write([(path, value)], batch=False)

    def set_many(self, items):
        with self._gate:
            self._check("paused")
            if not isinstance(items, list):
                self._reject("INVALID_COMMAND", "items 必须为列表")
            self._runner._work().write(items, batch=True)

    def save(self, path):
        with self._gate:
            self._check("paused")
            try:
                self._runner.save_as(path)
            except (TypeError, ValueError, OSError, OverflowError) as error:
                raise ControlError("SAVE_FAILED", self._completed + 1, error) from error

    def switch(self, mode, *, pending=None):
        with self._gate:
            self._check("paused")
            if mode not in ("market", "allocate") or pending not in ("cancel", "keep"):
                self._reject("INVALID_COMMAND", "必须给出合法的 mode 和 pending")
            try:
                self._runner._switch((mode == "allocate", pending == "cancel"))
            except BaseException as error:
                error.args = (f"tick={self._completed + 1} P0 {error}",)
                self._fail(error)
                raise

    def _fail(self, error):
        self._runner._abort()
        self._error = error
        self._state = "failed"
        self._gate.notify_all()

    def _finish(self, reports):
        runner = self._runner
        if self.stopping and not runner.terminated:
            runner._finish(round_end=True)
        runner._lease = None
        runner.paused = False
        match = None
        if runner.log:
            path = Path(runner.log)
            path.touch(exist_ok=True)
            first = replay(path, self._start, self._log_offset)
            match = first == replay(path, self._start, self._log_offset) == ledger(runner.engine.snapshot())
        status = "terminated" if runner.terminated else "completed"
        hashes, fingerprint = runner.state_hash, runner.fingerprint
        if hashes and self._hash_start:
            hashes = hashes[self._hash_start:]
            digest = sha256()
            for value in hashes:
                digest.update(bytes.fromhex(value))
            fingerprint = digest.hexdigest()
        self._result = dict(status=status, mode=runner.mode, tick=runner.tick,
                            ticks=self._completed - self._first, seed=self._seed, reports=reports,
                            state_hash=hashes, fingerprint=fingerprint,
                            defaults=runner.defaults[self._offset:], bankrupt=runner.engine.bankrupt(),
                            replay_match=match)
        self._state = status
        self._gate.notify_all()

    def _work(self):
        runner = self._runner
        reports = []
        try:
            while self._completed - self._first < self._target:
                report = runner._step()
                with self._gate:
                    if report is not None:
                        self._completed += 1
                        if runner.retain_reports:
                            reports.append(report)
                        if self._single:
                            self._single = False
                            if self._completed - self._first < self._target:
                                runner._manual.set()
                        continue
                    if runner.terminated:
                        break
                    if not self.stopping:
                        runner._manual.clear()
                        self._state = "paused"
                        self._gate.notify_all()
                        self._gate.wait_for(lambda: self._state != "paused")
                    if self._error is not None:
                        return
                    if self.stopping:
                        runner._finish()
                        break
            with self._gate:
                self._finish(reports)
        except BaseException as error:
            with self._gate:
                self._fail(error)
