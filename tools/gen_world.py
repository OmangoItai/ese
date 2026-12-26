"""生成 ESE 世界文件。

本脚本只做「登记商品、登记库存、交给内核编码」，不写任何字节布局：
世界文件格式只有一处定义（`kernel/src/world.rs` 的 `encode_world`）。

数值是调试用的最小骨架，不代表任何经济口径；换成真实世界时改本文件即可，内核不动。

用法:
  python tools/gen_world.py                     # 默认输出 worlds/dev_world.bin
  python tools/gen_world.py --out path --n 20 --goods 8
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "driver"))

import ese_kernel  # noqa: E402


def build(n_entities, n_goods, seed):
    """登记一个可跑通的最小世界。

    - 实体 0 是 sink（内核约定 id = 0），不给任何持有；
    - 用户商品 id 从 2 起连续；
    - 标签 id 由本脚本自己分配（内核不预设语义）。
    每个商品给两个标签：一个「类」（1..）一个「批次」（100+）。
    """
    wb = ese_kernel.WorldBuilder(n_entities)
    for g in range(1, n_goods + 1):
        wb.add_good(g + 1, [g, 100 + g], 0)
    # 库存：实体 i 持有商品 (i % n_goods)+2 的若干量，全部 > 0。
    for e in range(1, n_entities):
        g = (e % n_goods) + 2
        qty = 10 * ((e * 7 + seed) % 5 + 1)
        wb.set_holding(e, g, qty)
    # 开发模板显式给出各商品初始报价，内核不补价。
    initial_mi = {g: 1 for g in range(2, n_goods + 2)}
    enterprises = {e: ([], 0) for e in range(3, n_entities)}
    kinds = ["Sink", "Bank", "Government"] + ["Enterprise"] * len(enterprises)
    wb.configure(1, 2, {}, 0, {}, enterprises, {}, 0, 6, 1, (0, 1), initial_mi, kinds)
    return wb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "worlds" / "dev_world.bin"))
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--goods", type=int, default=4)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    if a.n < 3 or a.goods < 1:
        sys.exit("至少需要 sink、银行、政府和一种商品")
    wb = build(a.n, a.goods, a.seed)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fp = wb.write(a.out)
    print(f"{a.out}: entities={wb.n_entities()} goods={wb.n_goods()} version={ese_kernel.WORLD_VERSION} {fp}")


if __name__ == "__main__":
    main()
