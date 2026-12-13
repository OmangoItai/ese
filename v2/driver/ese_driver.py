"""ESE v2 driver —— 施工中的占位。

新内核按 PLAN §5 分步重写，当前只完成第 1 步（商品目录 + 库存表 + 标签查询）。
旧的 `market/subject/pricing` 三回调、`specs/2x2` 规格目录、Arrow+zstd 日志口径
全部属于上一轮已删口径，本文件不再引用它们。

本步可用的入口：
    import ese_kernel as k
    v = k.GoodView.from_world_file("v2/worlds/dev_world.bin")
    v.getLabelById(good_id) / v.getIdByLabel(label_id) / v.inventory_of(entity_id)

后续步骤接回来后，`run()` 会以五阶段入口 `(t, ctx) -> None` 重新出现。
"""

from __future__ import annotations

import sys
from pathlib import Path

V2 = Path(__file__).resolve().parents[1]
if str(V2) not in sys.path:
    sys.path.insert(0, str(V2))

import ese_kernel  # noqa: E402,F401  （导出给上层使用）


class NotYetImplemented(NotImplementedError):
    """本步尚未接入的能力：显式报错，不做静默降级。"""


def run(*_args, **_kwargs):
    raise NotYetImplemented(
        "tick 主循环尚未接入（施工第 3 步起）。当前可用：ese_kernel.GoodView 查询面。"
    )
