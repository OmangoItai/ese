"""C4 §3. The bank orders each old or immediate delivery batch independently."""
from inspect import getsource
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from tools.fixtures.business import world
from ese_fixtures.native import build_debug_native, execute
from driver.tick_runner import TickRunner, build_world


def schedule(plan):
    for t, good in [(1, 3), (2, 2)]:
        for buyer in [4, 5]:
            plan.goods[t].add(seller_id=3, buyer_id=buyer, good_id=good, qty=1, price=5)


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mode == "market":
        schedule(plan)
    return plan, 30


def allocate():
    schedule(kernel.plan)
    return 30


def market():
    return [], [], []


def admit(fill):
    return True


def order_due(orders):
    if not orders:
        return []
    first, second = orders
    a, b = first.order_id, second.order_id
    for order in orders:
        if (order.seller_id != 3 or order.buyer_id not in [4, 5] or order.qty != 1
                or order.price_min != 5 or order.price_max != 5 or order.deleted_at != kernel.tick
                or order.status != "成交" or order.created_at + order.duration != kernel.tick
                or order.good_id != 2 + order.duration):
            return []
    # The two uninvolved households select the fault and the target batch.
    fault = kernel.gi.households[6].population
    old = kernel.gi.households[7].population == 1
    if old == (a == 0):
        if fault == 1:
            return [a]
        if fault == 2:
            return [a, a]
        if fault == 3:
            return [a, b, 99]
        if fault == 4:
            return [a, 2 if old else 0]
        if fault == 5:
            first.qty = 3
    return [b, a]


POLICY = dict(decide=group, allocate=allocate, market=market, admit=admit)


@pytest.fixture(scope="module")
def programs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("c4-delivery")
    source = "from ese import decide, kernel\n" + "\n".join(
        getsource(fn) for fn in (schedule, *POLICY.values()))
    default = build_debug_native(source, folder)
    # Reuse the Cargo target when adding the callback for the second build.
    original = default.rename(folder / ("default" + default.suffix))
    return original, build_debug_native(source + "\n" + getsource(order_due), folder)


def initial(path, fault=0, batch=1):
    definition = world(labels={3: [1], 4: [1], 5: [1]}, goods=[(2, [], 0), (3, [], 1)],
                       holdings=[(3, 3, 2), (3, 2, 2), (4, 0, 10), (5, 0, 10)],
                       households={6: (fault, 0), 7: (batch, 0)})
    build_world(definition).write(str(path))
    return path


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_default_and_reverse_both_batches_leave_no_sort_key(programs, tmp_path, mode):
    path = initial(tmp_path / "world")
    states = []
    for reverse, binary in enumerate(programs):
        policy = dict(POLICY, order_due=order_due) if reverse else POLICY
        hot = TickRunner({"path": path}, policy, mode=mode, runtime="hot", check=True)
        end = tmp_path / f"end-{reverse}"
        reports = execute(binary, "--world", path, "--mode", mode, "--ticks", 2, "--save", end)["reports"]
        assert reports == json.loads(json.dumps([hot.engine.run_tick() for _ in range(2)]))
        assert reports[1]["cleared_past"] == ([1, 0] if reverse else [0, 1])
        assert reports[1]["cleared_now"] == ([3, 2] if reverse else [2, 3])
        assert end.read_bytes() == hot.engine.snapshot().encode()
        states.append(end.read_bytes())
    assert states[0] == states[1]


@pytest.mark.parametrize("mode", ["market", "allocate"])
@pytest.mark.parametrize("batch", [1, 2], ids=["past", "now"])
@pytest.mark.parametrize("fault", [1, 2, 3, 4], ids=["missing", "duplicate", "extra", "other batch"])
def test_invalid_permutation_stops_either_batch(programs, tmp_path, mode, batch, fault):
    path = initial(tmp_path / "world", fault, batch)
    hot = TickRunner({"path": path}, dict(POLICY, order_due=order_due), mode=mode, runtime="hot")
    hot.step()
    before = hot.engine.snapshot()
    assert hot.due_at(2) == [0, 1]
    with pytest.raises(ValueError, match="order_due"):
        hot.step()
    assert_failed(hot)
    checkpoint, end, log = (tmp_path / p for p in ("day1", "day2", "reports"))
    execute(programs[1], "--world", path, "--mode", mode, "--ticks", 1, "--save", checkpoint)
    log.write_bytes(b"previous\n")
    error = execute(programs[1], "--load", checkpoint, "--ticks", 1, "--log", log,
                    "--save", end, fail=True)
    assert "order_due" in error and not end.exists()
    assert checkpoint.read_bytes() == before.encode() and log.read_bytes() == b"previous\n"


@pytest.mark.parametrize("batch", [1, 2])
def test_bank_cannot_rewrite_terms(programs, tmp_path, batch):
    path = initial(tmp_path / "world", 5, batch)
    hot = TickRunner({"path": path}, dict(POLICY, order_due=order_due), mode="market", runtime="hot")
    hot.step()
    with pytest.raises(AttributeError, match="只读"):
        hot.step()
    assert_failed(hot)
    end = tmp_path / "end"
    error = execute(programs[1], "--world", path, "--mode", "market", "--ticks", 2, "--save", end, fail=True)
    assert "只读" in error and not end.exists()
