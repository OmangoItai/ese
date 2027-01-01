"""暂停控制状态与原生交互协议。"""
from contextlib import contextmanager
import json
import os
import subprocess
from threading import Timer


A = ["ledger", "rows", 3, 0, "bal", 0]
B = ["ledger", "rows", 6, 0, "bal", 0]
WATER = ["book", "next_id"]


def paused(control, completed=0, cursor=0):
    expected = dict(status="paused", completed_tick=completed, control_tick=completed+1, next_macro=cursor)
    assert control.wait() == control.wait() == control.status() == expected
    assert control.paused


def initial(world, ticks=20, mode="market"):
    return ["--world", world, "--mode", mode, "--seed", "42", "--ticks", str(ticks)]


@contextmanager
def wire(binary, *args):
    """No interpreter on PATH. A blocked read must fail the test, not hang the gate."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    env["PATH"] = os.environ["SystemRoot"] + r"\System32" if os.name == "nt" else ""
    with subprocess.Popen([binary, "--interactive", *map(str, args)], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        deadline = Timer(30, p.kill)
        deadline.start()
        try:
            yield p
        finally:
            deadline.cancel()
            deadline.join()
            if p.poll() is None:
                p.kill()


def send(p, raw):
    p.stdin.write(raw)
    p.stdin.flush()


def receive(p):
    raw = p.stdout.readline()
    assert raw, (p.wait(timeout=5), p.stderr.read().decode("utf8", errors="replace"))
    assert raw.endswith(b"\n")
    return json.loads(raw)


def command(p, request_id, cmd, **fields):
    send(p, json.dumps(dict(id=request_id, cmd=cmd, **fields)).encode() + b"\n")
    reply = receive(p)
    assert reply["id"] == request_id and reply["ok"] is True, reply
    assert set(reply) == ({"id", "ok", "value"} if cmd in ("status", "get", "get_many") else {"id", "ok"})
    return reply.get("value")


def event(completed=0, cursor=0):
    return dict(event="paused", completed_tick=completed, control_tick=completed + 1, next_macro=cursor)


def finish(p):
    response = receive(p)
    assert set(response) == {"event", "result"} and response["event"] == "result"
    assert p.wait(timeout=10) == 0 and not p.stdout.read()
    assert not p.stderr.read()
    return response["result"]
