"""CP1f。内层控制宏和流水分类不能借用外层分配的写权限。"""
import pytest

from driver.ese_driver import decide, interrupt, kernel
from ese_fixtures.worlds import group_world
from ese_fixtures.business import state
from driver.tick_runner import TickRunner


def test_nested_python_callbacks_cannot_clear_outer_orders(tmp_path):
    seen = []

    def reject(source):
        with pytest.raises((PermissionError, RuntimeError)):
            clear()
        seen.append(source)
        return True

    @interrupt(when=lambda: reject("when"))
    def macro():
        reject("body")
        kernel.run()

    def kind(template):
        reject("kind")
        return template

    def produce():
        kernel.plan.production[1].add(entity_id=6, recipe=8, batches=1)
        return 30

    inner = TickRunner(group_world(), dict(allocate=produce, kind=kind), macros=[macro],
                       log=tmp_path / "moves", mode="allocate", runtime="hot")

    @decide(entity_id=6)
    def offer(me, plan):
        plan.goods_orders[1].add(seller_id=6, good_id=71, qty=1, price_min=2, price_max=2, deleted_at=3)
        return plan, 30

    clear = None

    def allocate():
        nonlocal clear
        clear = kernel.orders.clear
        inner.step()
        assert seen == ["when", "body", "kind"]
        assert len(kernel.orders.goods) == 1
        clear()
        return 30

    outer = TickRunner(group_world(), dict(decide=offer, allocate=allocate), mode="allocate", runtime="hot")
    outer.step()
    assert not state(outer)["book"]["orders"]
