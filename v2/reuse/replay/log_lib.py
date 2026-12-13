"""日志与重放骨架。

来源：v2/tools/run_gates.py、v2/kernel/src/lib.rs 的日志/重放思路
保留：默认关、开关不改结果、落盘可重放、改一笔再重放、两次重放一致
删除：9 列整数日志、事件码、do/zst/压缩格式、任何经济口径
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


def log_path(directory: str | Path, name: str) -> Path:
    p = Path(directory)
    p.mkdir(parents=True, exist_ok=True)
    return p / name


def log_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_log(path: str | Path, payload: Any) -> str:
    """日志格式留给新设计；这里只保证可序列化、可读回、字节稳定。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return log_hash(p)


def read_log(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def replay_twice(replay_fn: Callable[[Any], dict[str, Any]], payload: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    a = replay_fn(payload)
    b = replay_fn(payload)
    if a != b:
        raise AssertionError("同一日志重放两次结果不一致")
    return a, b


def assert_log_switch_neutral(result_off: dict[str, Any], result_on: dict[str, Any]) -> None:
    """日志开/关只影响日志产物，不影响模拟结果。"""
    if result_off != result_on:
        raise AssertionError("日志开关改变了模拟结果")


def replace_one(payload: Any, index: int, new_value: Any) -> Any:
    """改一笔：只替换指定位置的事件载荷；具体字段由新设计决定。"""
    if not isinstance(payload, list):
        raise TypeError("payload 必须是 list")
    if index < 0 or index >= len(payload):
        raise IndexError("事件下标越界")
    out = list(payload)
    out[index] = new_value
    return out
