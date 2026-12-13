"""对比实验骨架。

来源：v2/tools/run_gates.py 的多 seed / 单一世界口径
保留：同一个世界、每次只改一处、多个种子、失败即停
删除：旧世界名、旧策略组名、旧指标表、显著差异判据
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any, Callable


def make_cases(
    world: Any,
    seeds: Iterable[Any],
    variants: Mapping[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for name, patch in variants.items():
        for seed in seeds:
            cases.append({
                "world": deepcopy(world),
                "seed": seed,
                "variant": name,
                "patch": deepcopy(patch),
            })
    return cases


def apply_patch(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for key, value in patch.items():
        out[key] = deepcopy(value)
    return out


def run_matrix(
    run_fn: Callable[[dict[str, Any]], dict[str, Any]],
    cases: Iterable[dict[str, Any]],
    base: dict[str, Any],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for case in cases:
        payload = dict(case)
        payload["config"] = apply_patch(base, case["patch"])
        results.append(run_fn(payload))
    return results


def assert_single_world(cases: Iterable[Mapping[str, Any]]) -> None:
    worlds = [case["world"] for case in cases]
    if not worlds or any(w != worlds[0] for w in worlds[1:]):
        raise AssertionError("对比实验必须共用同一个世界")
