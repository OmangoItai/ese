"""施工第 1 步验收：商品目录 + 库存表 + 标签查询（ACCEPTANCE §3 商品部分）。

跑法：uv run pytest driver/test_step1_goods.py -q
依赖：先 `python tools/gen_world.py`（或本测试内自建临时世界）。
判据来源：design 1.2、CONTRACT §1、ACCEPTANCE §3「商品是目录项 / 库存语义 / 标签查询」。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "driver"))

import ese_kernel  # noqa: E402


@pytest.fixture()
def world(tmp_path):
    wb = ese_kernel.WorldBuilder(9)
    # good 1: 标签乱序 + 重复，验证内核去重排序
    wb.add_good(1, [30, 10, 30], 0)
    wb.add_good(2, [20], 0)
    wb.add_good(3, [10, 20], 0)
    wb.set_holding(1, 1, 100)
    wb.set_holding(1, 3, 5)
    wb.set_holding(2, 2, 7)
    p = tmp_path / "w.bin"
    wb.write(str(p))
    return p


def test_labels_sorted_unique(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getLabelById(1) == [10, 30]   # 入参 [30, 10, 30] -> 去重后升序
    assert v.getLabelById(2) == [20]
    assert v.getLabelById(3) == [10, 20]


def test_reverse_lookup_sorted_and_complete(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getIdByLabel(10) == [1, 3]
    assert v.getIdByLabel(20) == [2, 3]
    assert v.getIdByLabel(30) == [1]


def test_missing_returns_empty_not_error(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getLabelById(0) == []       # 货币不参与目录
    assert v.getLabelById(999) == []     # 未登记
    assert v.getIdByLabel(999) == []
    assert v.is_registered(0) is False   # good_id 0 保留给货币
    assert v.is_registered(1) is True


def test_inventory_shape_is_good_id_to_qty(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.inventory_of(1) == {1: 100, 3: 5}
    assert v.inventory_of(2) == {2: 7}
    assert v.inventory_of(3) == {}


def test_query_is_pure_read(world):
    """查询不写状态、不消耗 PRNG：连续查两次结果一致，且读放大不改世界文件。"""
    before = Path(world).read_bytes()
    v = ese_kernel.GoodView.from_world_file(str(world))
    a = (v.getLabelById(1), v.getIdByLabel(10), v.inventory_of(1))
    b = (v.getLabelById(1), v.getIdByLabel(10), v.inventory_of(1))
    assert a == b
    assert Path(world).read_bytes() == before


def test_money_id_rejected_in_catalogue(tmp_path):
    wb = ese_kernel.WorldBuilder(2)
    with pytest.raises(ValueError):
        wb.add_good(0, [1], 0)


def test_sparse_good_ids_and_duplicate(tmp_path):
    wb = ese_kernel.WorldBuilder(2)
    wb.add_good(2, [1], 7)
    wb.add_good(1, [1], 0)
    with pytest.raises(ValueError):
        wb.add_good(2, [1], 0)
    path = str(tmp_path / "sparse.bin")
    wb.write(path)
    assert ese_kernel.GoodView.from_world_file(path).getIdByLabel(1) == [1, 2]


def test_money_id_rejected_in_inventory(tmp_path):
    wb = ese_kernel.WorldBuilder(2)
    wb.add_good(1, [1], 0)
    with pytest.raises(ValueError):
        wb.set_holding(1, 0, 5)


def test_old_world_file_rejected(tmp_path):
    p = tmp_path / "old.bin"
    p.write_bytes(b"ESEWRLD1" + b"\x00" * 64)
    with pytest.raises(ValueError):
        ese_kernel.GoodView.from_world_file(str(p))
