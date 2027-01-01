"""One interactive invocation of the compiled program, over its stdin and stdout."""
from collections.abc import Mapping, Sequence
from contextlib import contextmanager, ExitStack
from decimal import Decimal
from fractions import Fraction
from io import BufferedReader
import json
from math import isfinite
from pathlib import Path
from subprocess import PIPE, Popen, TimeoutExpired
from threading import Condition, RLock, Thread
from weakref import finalize

import ese_kernel as native
from ese.readonly import readonly_property

if __package__:
    from .control import _active
    from .edits import ControlError, _Array, _Object
    from .run_control import RunControl
else:
    from control import _active
    from edits import ControlError, _Array, _Object
    from run_control import RunControl


def _object(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("原生应答包含重复字段")
    return obj


def _invalid_number(text):
    raise ValueError(f"原生应答包含非法数值 {text}")


def _integer(value, bits=32):
    return type(value) is int and 0 <= value < 1 << bits


def _check_status(value):
    if (not isinstance(value, dict)
            or value.keys() != {"status", "completed_tick", "control_tick", "next_macro"}
            or not _integer(value["completed_tick"])):
        raise ValueError("原生控制状态无效")
    if value["status"] == "paused":
        if (_integer(value["control_tick"]) and value["control_tick"] == value["completed_tick"] + 1
                and _integer(value["next_macro"], 64)):
            return
    elif (value["status"] in ("running", "pause_requested", "stop_requested")
          and value["control_tick"] is None and value["next_macro"] is None):
        return
    raise ValueError("原生控制位置无效")


def _check_result(value):
    if (not isinstance(value, dict) or value.get("status") not in ("completed", "terminated")
            or value.get("mode") not in ("allocate", "market") or not _integer(value.get("seed"), 64)
            or not _integer(value.get("ticks")) or not _integer(value.get("tick"))
            or value["tick"] <= value["ticks"]
            or not all(isinstance(value.get(key), list) for key in ("defaults", "reports", "state_hash"))
            or not isinstance(value.get("bankrupt"), dict)
            or type(value["replay_match"]) not in (bool, type(None))
            or value["fingerprint"] is not None and not isinstance(value["fingerprint"], str)):
        raise ValueError("原生运行结果无效")


def _control_error(data):
    if (not isinstance(data, dict) or not _integer(data.get("tick"))
            or not isinstance(data.get("message"), str)
            or data.get("code") not in ("INVALID_COMMAND", "INVALID_STATE", "ACCESS_DENIED",
                                        "INVALID_PATH", "INVALID_VALUE", "SAVE_FAILED", "VALIDATION_FAILED")
            or "index" in data and not _integer(data["index"], 64)
            or "path" in data and not isinstance(data["path"], list)):
        raise ValueError("原生控制错误对象无效")
    return ControlError(data["code"], data["tick"], data["message"],
                        path=data.get("path"), index=data.get("index"))


def _wire(value, record):
    """Preserve binary64 vs decimal vs exact rationals. The host alone rounds."""
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float:
        if not isfinite(value):
            raise ValueError("浮点数须为有限值")
        return value
    if type(value) in (Decimal, Fraction):
        if record != "":
            raise ValueError("仅实际值定点字段可写十进制数或分数")
        if type(value) is Decimal:
            if not value.is_finite():
                raise ValueError("十进制数须为有限值")
            if value.is_zero():
                return {"num": 0, "den": 1}
            parts = value.as_tuple()
            if len(parts.digits) > 4096 or not -4095 <= parts.exponent <= 4096 - len(parts.digits):
                raise ValueError("十进制数超过 4096 位")
        num, den = value.as_integer_ratio()
        return {"num": num, "den": den}
    if isinstance(value, Mapping):
        if any(type(k) is not str for k in value):
            raise ValueError("状态映射键须为字符串")
        return {k: _wire(v, _child(record, k)) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [_wire(v, _child(record, i)) for i, v in enumerate(value)]
    raise TypeError("值不能按 v9 编码")


def _child(record, key):
    if not record:
        return None
    spec = native.Units.field(record, str(key))
    if spec is None:
        return None
    # Child records carry their own shape. Empty string denotes a known scalar.
    if record == "Order" and key == "status":
        return None
    return spec[0] or ""


def _actual(record, value):
    if record is None:
        return value
    if record == "":
        # Only fixed-point fields are strings on the actual-value wire.
        return Fraction(value) if isinstance(value, str) else value
    if isinstance(value, dict):
        return {k: _actual(_child(record, k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [_actual(_child(record, i), v) for i, v in enumerate(value)]
    return value


def _record(path):
    record = "Snapshot"
    for key in path:
        record = _child(record, key)
    return record


def _encode(message):
    return json.dumps(message, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def _encoding_error(tick, command, fields, reason):
    if command == "save":
        return ControlError("SAVE_FAILED", tick, reason)
    code = "INVALID_PATH" if command in ("get", "get_many") else "INVALID_VALUE"
    # Locate a Unicode or integer encoding failure without sending any prefix.
    for i, item in enumerate(fields.get("items", fields.get("paths", ()))):
        try:
            _encode(item)
        except (TypeError, ValueError, OverflowError, RecursionError):
            path = item["path"] if command == "set_many" else item
            return ControlError(code, tick, reason, path=path, index=i)
    return ControlError(code, tick, reason, path=fields.get("path"))


class _Replies(BufferedReader):
    """Disconnect both directions before waiting on a blocking readline lock."""

    def __init__(self, stdout, stdin):
        super().__init__(stdout)
        self._commands = stdin

    def close(self):
        self._commands.close()
        super().close()


def _abandon(process, reader):
    """Release just this process. Never send an implicit stop or save."""
    process.stdin.close()
    reader.join(timeout=2)
    if reader.is_alive():
        process.kill()
        reader.join()


class _Channel:
    """One request in flight. Waiting for an event never holds the command lock."""

    def __init__(self, command, actual, inputs):
        self._actual = actual
        self._inputs = inputs
        self.commands = RLock()
        self._gate = Condition()
        self._state = dict(status="running", completed_tick=0, control_tick=None, next_macro=None)
        self.lease = None
        self._id = 0
        self._pending = self._reply = None
        self._closing = False
        self._result = self._error = None
        self._diagnostic = bytearray()
        process = self.process = Popen(command, stdin=PIPE, stdout=PIPE, stderr=PIPE, bufsize=0)
        try:
            process.stdout = _Replies(process.stdout, process.stdin)
            self.stderr_thread = Thread(target=self._stderr, name="ese-stderr", daemon=True)
            self.thread = Thread(target=self._reader, name="ese-control", daemon=True)
            self.stderr_thread.start()
            self.thread.start()
        except BaseException:
            process.kill()
            process.wait()
            for pipe in (process.stdout, process.stdin, process.stderr):
                pipe.close()
            raise

    def _stderr(self):
        with self.process.stderr as stream:
            while block := stream.read(65536):
                self._diagnostic.extend(block)

    @readonly_property
    def tick(self):
        return self._state["completed_tick"] + 1

    def _ack(self, message):
        if not self._pending or not _integer(message.get("id"), 64) or message["id"] != self._id:
            raise ValueError("原生应答 ID 不匹配")
        command, fields = self._pending
        if message.get("ok") is False and message.keys() == {"id", "ok", "error"}:
            reply = _control_error(message["error"])
        else:
            expected = {"id", "ok"}
            if command in ("get", "get_many", "status"):
                expected.add("value")
            if message.get("ok") is not True or message.keys() != expected:
                raise ValueError("原生应答字段无效")
            reply = message.get("value")
            if command == "status":
                _check_status(reply)
                if (reply["status"] == "paused") != (self.lease is not None):
                    raise ValueError("原生停稳通知与状态不符")
                self._state = reply.copy()
            elif command == "get_many":
                if not isinstance(reply, list) or len(reply) != len(fields["paths"]):
                    raise ValueError("批量应答长度无效")
                if self._actual:
                    reply = [_actual(_record(path), item) for path, item in zip(fields["paths"], reply)]
            elif command == "get" and self._actual:
                reply = _actual(_record(fields["path"]), reply)
            elif command in ("resume", "step", "stop"):
                self.lease = None
                self._state.update(status="stop_requested" if command == "stop" else "running",
                                   control_tick=None, next_macro=None)
            elif command == "pause" and self._state["status"] == "running":
                self._state["status"] = "pause_requested"
        self._pending = None
        self._reply = reply

    def _receive(self, message):
        if self._closing or not isinstance(message, dict):
            raise ValueError("原生控制消息无效或重复结束")
        if message.get("event") == "paused" and "status" not in message:
            message["status"] = message.pop("event")
            _check_status(message)
            if self.lease is not None or self._state["status"] == "stop_requested":
                raise ValueError("重复或越序的停稳通知")
            self._state = message
            self.lease = object()
        elif message.get("event") == "result" and message.keys() == {"event", "result"}:
            if self.lease is not None:
                raise ValueError("原生程序未确认继续或停止即发送结果")
            _check_result(message["result"])
            self._closing = True
            return message["result"]
        else:
            self._ack(message)
        self._gate.notify_all()

    def _reader(self):
        child = self.process
        result = failure = None
        try:
            for line in child.stdout:
                if not line.endswith(b"\n"):
                    raise ValueError("原生控制行未完整接收")
                message = json.loads(line.decode("utf8"), object_pairs_hook=_object,
                                     parse_constant=_invalid_number)
                with self._gate:
                    result = self._receive(message)
                del line, message
        except Exception as exc:
            failure = exc
        with self._gate:
            self._closing = True
        # Drain the complete stream first. Only a valid result followed by a
        # successful process exit settles a run.
        try:
            child.stdout.close()
        except (OSError, ValueError) as exc:
            failure = failure or exc
        try:
            child.wait(timeout=2)
        except TimeoutExpired as exc:
            failure = failure or exc
            child.kill()
            child.wait()
        self.stderr_thread.join()
        try:
            self._inputs.close()
        except OSError as exc:
            failure = failure or exc
        diagnostic = self._diagnostic.decode("utf8", errors="replace").strip()
        with self._gate:
            self.lease = None
            if failure is None and child.returncode not in (0, 3) and diagnostic:
                self._error = ValueError(diagnostic)
            elif failure is not None or child.returncode or result is None:
                reason = failure or diagnostic or f"进程退出码 {child.returncode}，缺少最终结果"
                request_id = self._id if self._pending else None
                location = "" if request_id is None else f" id={request_id}"
                self._error = ConnectionError(f"CONTROL_IO{location} {reason}")
                self._error.request_id = request_id
                self._error.__cause__ = failure
            else:
                self._result = result
                self._state.update(status=result["status"], completed_tick=result["tick"] - 1,
                                   control_tick=None, next_macro=None)
            self._gate.notify_all()

    def _done(self):
        return self._error is not None or self._result is not None

    def _finished(self):
        self._gate.wait_for(self._done)
        self.thread.join()
        if self._error is not None:
            raise self._error
        return self._result

    def wait(self):
        # Observe the outcome of any earlier command before considering a
        # cached pause. Release the command lock before waiting for an event.
        with self.commands:
            with self._gate:
                if self.lease is not None and not self._closing and not self.process.stdin.closed:
                    return self._state.copy()
        with self._gate:
            self._gate.wait_for(lambda: self._done() or self.lease is not None)
            if self._done() or self._closing or self.process.stdin.closed:
                return self._finished()
            return self._state.copy()

    def _terminal(self, command):
        result = self._finished()
        if command == "status":
            return self._state.copy()
        if command == "stop" and result["status"] == "terminated":
            return None
        raise ControlError("INVALID_STATE", self.tick, "本次运行已结束")

    def request(self, command, **fields):
        with self.commands:
            with self._gate:
                if self._closing or self.process.stdin.closed:
                    return self._terminal(command)
                try:
                    data = _encode(dict(id=self._id + 1, cmd=command, **fields)) + b"\n"
                except (TypeError, ValueError, OverflowError, RecursionError) as exc:
                    raise _encoding_error(self.tick, command, fields, exc) from exc
                self._id += 1
                self._pending = command, fields
                self._reply = None
            try:
                remaining = memoryview(data)
                while remaining:
                    written = self.process.stdin.write(remaining)
                    if not written:
                        raise BrokenPipeError("未能写入控制命令")
                    remaining = remaining[written:]
            except (OSError, ValueError):
                # The worker may already have emitted the last result or a
                # strategy diagnostic. Let the reader classify the actual exit.
                self.process.stdin.close()
            with self._gate:
                self._gate.wait_for(lambda: self._pending is None or self._done())
                if self._pending is not None:
                    return self._terminal(command)
                reply, self._reply = self._reply, None
                if isinstance(reply, ControlError):
                    raise reply
                return reply


# Required v9 containers can be traversed without requesting their contents.
# Sparse entries and optional fields are resolved at the host, including misses.
_CONTAINERS = {
    (): ({"ledger", "book", "clearing", "pending", "schedule", "business", "gov", "mi",
          "gi", "basis", "market", "initial"}, {"scopes", "next_decision", "tax", "history", "initial_hold"}),
    ("ledger",): (set(), {"rows", "settled_count"}),
    ("book",): ({"catalogue"}, {"orders", "expiry"}),
    ("book", "catalogue"): ({"labels_by_good", "delivery_durations", "goods_by_label"}, set()),
    ("clearing",): (set(), {"entries"}),
    ("schedule",): ({"queues", "requests"}, set()),
    ("business",): ({"definition", "debts", "employment", "income", "inputs", "outputs"},
                    {"bankrupt", "closed", "payroll", "tasks"}),
    ("business", "definition"): ({"labels", "households", "enterprises", "recipes", "initial_mi"},
                                  {"entity_kinds", "tax_ratio"}),
    ("gi",): ({"entities", "households", "enterprises", "transit", "debts", "recipes", "production"},
              {"goods"}),
    ("basis",): ({"employment", "available", "outstanding"}, {"active"}),
    ("market",): ({"goods", "loans", "labor"}, set()),
}


class _RemoteState:
    """Use the same mutable views and lease checks as a paused TickRunner."""

    def __init__(self, control):
        self.runner = control

    def raw(self, path):
        return self.runner.get(path)

    read = raw

    def write(self, items, *, batch):
        if batch:
            self.runner.set_many(items)
        else:
            self.runner.set(*items[0])

    def view(self, lease, path=()):
        if not path:
            return _Object(self, lease, path)
        maps, arrays = _CONTAINERS.get(path[:-1], ((), ()))
        if path[-1] in maps:
            return _Object(self, lease, path)
        if path[-1] in arrays:
            return _Array(self, lease, path)
        try:
            value = self.raw(path)
        except ControlError as exc:
            if exc.code == "INVALID_PATH":
                raise KeyError(path[-1]) from exc
            raise
        if isinstance(value, dict):
            return _Object(self, lease, path)
        if isinstance(value, list):
            return _Array(self, lease, path)
        return value


class NativeControl(RunControl):
    """Control a single native process. No snapshots or restarts between pauses."""

    def __init__(self, command, *, actual=False, inputs=None):
        inputs = inputs if inputs is not None else ExitStack()
        try:
            channel = self._channel = _Channel([*command, "--interactive"], actual, inputs)
        except BaseException:
            inputs.close()
            raise
        self._process = channel.process
        self._thread = channel.thread
        self._stderr_thread = channel.stderr_thread
        finalize(self, _abandon, channel.process, channel.thread)

    def _guard(self):
        if native.kernel._in_callback() or _active.get() is not None:
            raise ControlError("ACCESS_DENIED", self._channel.tick, "策略或宏不能使用外部控制句柄")

    def _command(self, command, **fields):
        self._guard()
        return self._channel.request(command, **fields)

    def status(self):
        return self._command("status")

    def wait(self):
        self._guard()
        return self._channel.wait()

    def pause(self):
        self._command("pause")

    def stop(self):
        self._command("stop")

    def resume(self):
        self._command("resume")

    def step(self):
        self._command("step")

    @contextmanager
    def _access(self, lease=None):
        self._guard()
        channel = self._channel
        with channel.commands:
            if lease is not None and lease is not channel.lease:
                raise ControlError("ACCESS_DENIED", channel.tick, "过期的 P0 编辑句柄")
            if channel.lease is None or channel.process.stdin.closed:
                if channel._closing or channel.process.stdin.closed:
                    with channel._gate:
                        channel._finished()
                raise ControlError("INVALID_STATE", channel.tick, "仅在停稳后可执行该命令")
            yield

    @readonly_property
    def state(self):
        with self._access():
            return _RemoteState(self).view(self._channel.lease)

    def _path(self, path, index=None):
        if not isinstance(path, (tuple, list)):
            raise ControlError("INVALID_PATH", self._channel.tick, "路径须为列表", index=index)
        # The host must reject booleans, negative indices and missing keys
        # in batch order. Only reject unrepresentable paths locally.
        if any(type(key) not in (int, str, bool) for key in path):
            raise ControlError("INVALID_PATH", self._channel.tick, "路径需要字符串键或非负下标",
                               path=path, index=index)
        return list(path)

    def _item(self, path, value, index=None):
        path = self._path(path, index)
        try:
            return dict(path=path, value=_wire(value, _record(path) if self._channel._actual else None))
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            raise ControlError("INVALID_VALUE", self._channel.tick, exc, path=path, index=index) from exc

    def get(self, path):
        with self._access():
            return self._channel.request("get", path=self._path(path))

    def get_many(self, paths):
        with self._access():
            if not isinstance(paths, list):
                raise ControlError("INVALID_COMMAND", self._channel.tick, "paths 必须为列表")
            return self._channel.request("get_many", paths=[self._path(p, i) for i, p in enumerate(paths)])

    def set(self, path, value):
        with self._access():
            self._channel.request("set", **self._item(path, value))

    def set_many(self, items):
        with self._access():
            if not isinstance(items, list):
                raise ControlError("INVALID_COMMAND", self._channel.tick, "items 必须为列表")
            batch = []
            for i, item in enumerate(items):
                if not isinstance(item, (tuple, list)) or len(item) != 2:
                    raise ControlError("INVALID_COMMAND", self._channel.tick, "需要 (路径, 值)", index=i)
                batch.append(self._item(*item, i))
            self._channel.request("set_many", items=batch)

    def save(self, path):
        with self._access():
            try:
                path = str(Path(path))
            except (TypeError, ValueError) as exc:
                raise ControlError("SAVE_FAILED", self._channel.tick, exc) from exc
            self._channel.request("save", path=path)

    def switch(self, mode, *, pending=None):
        with self._access():
            if mode not in ("market", "allocate") or pending not in ("keep", "cancel"):
                raise ControlError("INVALID_COMMAND", self._channel.tick, "必须给出合法的 mode 和 pending")
            self._channel.request("switch", mode=mode, pending=pending)
