"""通用验收骨架。

来源：v2/tools/run_gates.py
保留：结果可区分、换遍历序逐字节一致、canonical JSON 快照
删除：旧门禁编号、旧组名、旧指标表、旧世界、旧策略口径
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Iterable


def canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(obj: Any) -> str:
    return hashlib.sha256(canon(obj).encode("utf-8")).hexdigest()


def run_cases(run_fn: Callable[[dict[str, Any]], dict[str, Any]], cases: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for case in cases:
        result = run_fn(case)
        if not isinstance(result, dict):
            raise TypeError("run_fn 必须返回 dict")
        out.append(result)
    return out


def assert_identical(results: Iterable[dict[str, Any]], label: str = "identical") -> str:
    hashes = [digest(r) for r in results]
    if len(hashes) < 2:
        raise AssertionError(f"{label}: 至少需要两个结果")
    if len(set(hashes)) != 1:
        raise AssertionError(f"{label}: 结果不一致 -> {hashes}")
    return hashes[0]


def assert_diff(results: Iterable[dict[str, Any]], label: str = "diff") -> list[str]:
    hashes = [digest(r) for r in results]
    if len(set(hashes)) < 2:
        raise AssertionError(f"{label}: 结果全同，策略没有产生真实差异")
    return hashes


def diff_paths(a: Any, b: Any, path: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(a, dict) and isinstance(b, dict):
        keys = sorted(set(a) | set(b))
        for key in keys:
            p = f"{path}.{key}" if path else str(key)
            if key not in a or key not in b:
                out.append(p)
            else:
                out.extend(diff_paths(a[key], b[key], p))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}.length" if path else "length")
        for i, (x, y) in enumerate(zip(a, b)):
            p = f"{path}[{i}]"
            out.extend(diff_paths(x, y, p))
        return out
    if a != b:
        out.append(path or "root")
    return out
