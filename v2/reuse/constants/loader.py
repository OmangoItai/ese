"""地基常量读取。

只含 id 宽度、sink、整数类型、PRNG 形式。
不设金额单位，不设事件码，不写经济含义。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


PATH = Path(__file__).with_name("ground.json")


def load_ground(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else PATH
    return json.loads(p.read_text(encoding="utf-8"))
