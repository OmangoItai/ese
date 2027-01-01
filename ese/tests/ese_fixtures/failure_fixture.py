"""R4.1 运行中失败后只能从独立状态重新启动。"""
import pytest


def assert_failed(runner):
    assert runner.failed
    with pytest.raises(RuntimeError, match="失败.*存档"):
        runner.step()
    with pytest.raises(ValueError, match="失败.*存档"):
        runner.engine.snapshot()
