"""商品目录、库存与标签查询测试。

参见 ese/docs/design/kernel/kernel-world.md §1.2–1.3、kernel-state.md §2.3 和 ese/docs/design/ACCEPTANCE.md 第 1 节。
运行命令为 uv run --locked pytest ese/driver/test_goods.py -q。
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
    # good 11: 标签乱序 + 重复，验证内核去重排序
    wb.add_good(11, [30, 10, 30], 0)
    wb.add_good(2, [20], 0)
    wb.add_good(3, [10, 20], 0)
    wb.set_holding(1, 11, 100)
    wb.set_holding(1, 3, 5)
    wb.set_holding(2, 2, 7)
    p = tmp_path / "w.bin"
    wb.configure(1, 2, {}, 0, {}, {e: ([], 0) for e in range(3, 9)}, {}, 0, 6, 1, (0, 1),
                 {2: 2, 3: 3, 11: 11}, ["Sink", "Bank", "Government"] + ["Enterprise"] * 6)
    wb.write(str(p))
    return p


def test_labels_sorted_unique(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getLabelById(11) == [10, 30]   # 入参 [30, 10, 30] -> 去重后升序
    assert v.getLabelById(2) == [20]
    assert v.getLabelById(3) == [10, 20]


def test_reverse_lookup_sorted_and_complete(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getIdByLabel(10) == [3, 11]
    assert v.getIdByLabel(20) == [2, 3]
    assert v.getIdByLabel(30) == [11]


def test_missing_returns_empty_not_error(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.getLabelById(0) == []       # 货币不参与目录
    assert v.getLabelById(999) == []     # 未登记
    assert v.getIdByLabel(999) == []
    assert v.is_registered(0) is False   # good_id 0 保留给货币
    assert v.is_registered(11) is True


def test_inventory_shape_is_good_id_to_qty(world):
    v = ese_kernel.GoodView.from_world_file(str(world))
    assert v.inventory_of(1) == {11: 100, 3: 5}
    assert v.inventory_of(2) == {2: 7}
    assert v.inventory_of(3) == {}


def test_query_is_pure_read(world):
    """查询不写状态、不消耗 PRNG：连续查两次结果一致，且读放大不改世界文件。"""
    before = Path(world).read_bytes()
    v = ese_kernel.GoodView.from_world_file(str(world))
    a = (v.getLabelById(11), v.getIdByLabel(10), v.inventory_of(1))
    b = (v.getLabelById(11), v.getIdByLabel(10), v.inventory_of(1))
    assert a == b
    assert Path(world).read_bytes() == before


def test_money_id_rejected_in_catalogue(tmp_path):
    wb = ese_kernel.WorldBuilder(2)
    with pytest.raises(ValueError):
        wb.add_good(0, [1], 0)
    with pytest.raises(ValueError):
        wb.add_good(1, [], 0)


def test_sparse_good_ids_and_duplicate(tmp_path):
    wb = ese_kernel.WorldBuilder(3)
    wb.add_good(2, [1], 7)
    wb.add_good(11, [1], 0)
    with pytest.raises(ValueError):
        wb.add_good(2, [1], 0)
    wb.configure(1, 2, {}, 0, {}, {}, {}, 0, 6, 1, (0, 1), {2: 1, 11: 1},
                 ["Sink", "Bank", "Government"])
    path = str(tmp_path / "sparse.bin")
    wb.write(path)
    assert ese_kernel.GoodView.from_world_file(path).getIdByLabel(1) == [2, 11]


def test_money_id_rejected_in_inventory(tmp_path):
    wb = ese_kernel.WorldBuilder(2)
    wb.add_good(11, [1], 0)
    with pytest.raises(ValueError):
        wb.set_holding(1, 0, 5)


def test_old_world_file_rejected(tmp_path):
    p = tmp_path / "old.bin"
    p.write_bytes(b"ESEWRLD1" + b"\x00" * 64)
    with pytest.raises(ValueError):
        ese_kernel.GoodView.from_world_file(str(p))


def test_reserved_ids_and_incompatible_catalogue(world):
    assert (ese_kernel.MONEY_GOOD_ID, ese_kernel.LABOR_GOOD_ID,
            ese_kernel.USER_GOOD_ID_START) == (0, 1, 2)
    old = bytearray(world.read_bytes())
    old[8:12] = (ese_kernel.WORLD_VERSION - 1).to_bytes(4, "little")
    world.write_bytes(old)
    with pytest.raises(ValueError):
        ese_kernel.OrderBookView.from_world_file(str(world))
