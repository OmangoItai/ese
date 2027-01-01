"""RC1f，模拟损坏应答、异常退出和断连，无须编译策略。"""
from contextlib import ExitStack, contextmanager
import sys
from threading import Timer

import pytest

from driver.native_control import NativeControl


PAUSED = b'{"event":"paused","completed_tick":0,"control_tick":1,"next_macro":0}\n'
RESULT = (b'{"event":"result","result":{"status":"completed","mode":"market","seed":7,'
          b'"tick":2,"ticks":1,"defaults":[],"reports":[],"state_hash":[],"bankrupt":{},'
          b'"replay_match":null,"fingerprint":null}}\n')


@contextmanager
def host(output, *, command=False, diagnostic="", code=0):
    """可选先发停稳通知，等收到命令才返回测试应答，确保请求仍在途。"""
    script = "import sys\n"
    if command:
        script += f"sys.stdout.buffer.write({PAUSED!r})\nsys.stdin.buffer.readline()\n"
    script += (f"sys.stdout.buffer.write({output!r})\n"
               f"sys.stderr.write({diagnostic!r})\nsys.exit({code})")
    inputs, released = ExitStack(), []
    inputs.callback(released.append, True)
    c = NativeControl([sys.executable, "-I", "-S", "-u", "-c", script], inputs=inputs)
    p = c._process
    deadline = Timer(15, p.kill)
    deadline.start()
    try:
        yield c
        assert p.poll() == code
        assert p.stdin.closed and p.stdout.closed and p.stderr.closed
        assert not c._thread.is_alive() and not c._stderr_thread.is_alive()
        assert released == [True]
    finally:
        deadline.cancel()
        deadline.join()
        if p.poll() is None:
            p.kill()
            p.wait(timeout=5)


@pytest.mark.parametrize("reply", [
    b"",
    b"not json\n",
    b"\xff\n",
    b'{"id":1,"ok":true,"value":[1]}',
    b'{"id":2,"ok":true,"value":[1]}\n',
    b'{"id":true,"ok":true,"value":[1]}\n',
    b'{"id":1,"id":1,"ok":true,"value":[1]}\n',
    b'{"id":1,"ok":true}\n',
    b'{"id":1,"ok":true,"value":[NaN]}\n',
    b'{"id":1,"ok":true,"value":[]}\n',
    b'{"id":1,"ok":false,"error":{"code":"INVALID_PATH"}}\n',
    PAUSED,
    RESULT,
])
def test_rc1f_corrupt_response_preserves_pending_id(reply):
    with host(reply, command=True) as c:
        assert c.wait()["status"] == "paused"
        for action in (lambda: c.get_many([["tick"]]), c.wait, c.status):
            with pytest.raises(ConnectionError, match="CONTROL_IO") as error:
                action()
            assert error.value.request_id == 1
            if reply:
                assert error.value.__cause__ is not None


def test_rc1f_complete_result_and_clean_exit():
    with host(RESULT) as c:
        assert c.wait()["status"] == "completed"
        assert c.status()["completed_tick"] == 1


@pytest.mark.parametrize("output,code", [
    (b"", 0),
    (b'{"event":"paused","completed_tick":1,"control_tick":1,"next_macro":0}\n', 0),
    (b'{"event":"result","result":{}}\n', 0),
    (RESULT + RESULT, 0),
    (RESULT, 3),
])
def test_rc1f_requires_one_valid_result_and_successful_exit(output, code):
    with host(output, diagnostic="CONTROL_IO write" if code else "", code=code) as c:
        for action in (c.wait, c.status):
            with pytest.raises(ConnectionError, match="CONTROL_IO") as error:
                action()
            assert error.value.request_id is None


def test_rc1f_execution_error_is_preserved_without_result():
    with host(b"", diagnostic="tick=7 P3.2 market failed", code=1) as c:
        for action in (c.wait, c.status):
            with pytest.raises(ValueError, match=r"tick=7 P3\.2 market failed"):
                action()
