"""v9 分配模式的向量、策略及预期摘要。"""
from pathlib import Path

from driver.ese_driver import kernel
from ese.loader import World


CHECKPOINT = Path(__file__).resolve().parents[2] / "docs/design/vectors/small-v9-t1.json"
OPTIONS = dict(mode="allocate", seed=42, mi_period=2, mi_noise="0.05", gi_noise="0.05")
HASHES = [
    "89259e2d55af3f91b0efaae696bc5fb442e1b75fffb4ae7251055007d29e3416",
    "4187168662d58ea8a8f9274a95a8f88f24c68f42c8ce81620dc3bdcb68d608d3",
    "bedb074735142be5d9c1f017a7169638b5975f5ba866b5c5f5e68700d9aec612",
]


def allocate():
    if kernel.tick == 1:
        kernel.plan.goods[1].add(seller_id=6, buyer_id=3, good_id=2, qty=100, price=250)
    return 30


def small():
    return World.preset("small", version=1, seed=42, precision=2, rate_precision=6)
