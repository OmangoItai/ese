"""ESE v2 门禁入口 —— 施工中的占位。

旧的 `specs/2x2` 规格目录、12 个旧指标表、`contract.yaml.a9_threshold.K` 阈值口径
全部属于上一轮已删口径，本文件不再引用。

现在的验收按步走：
    uv run pytest v2/driver/test_step1_goods.py -q     # 第 1 步
    cargo test --manifest-path v2/kernel/Cargo.toml                          # Rust 单元测试

后续步骤补上「换策略快照分叉」「换序遍历一致」「日志开关正交」「重放一致」等
ACCEPTANCE §7 / §8 判据后，本文件会按新口径重建为真正的门禁脚本。
"""

from __future__ import annotations


def main():
    raise NotImplementedError(
        "门禁脚本尚未按新口径重建（施工第 7 步）。当前验收走 pytest + cargo test。"
    )


if __name__ == "__main__":
    main()
