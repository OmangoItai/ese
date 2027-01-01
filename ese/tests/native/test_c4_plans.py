"""C4 §2 and CP1. Mounted scopes, edits, failure recovery and independent clocks."""
from inspect import getsource
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from ese.compiler import CompileError, generate_project
from driver.ese_driver import decide, kernel
from ese_fixtures.native import build_debug_native, execute
from ese_fixtures.worlds import world
from driver.tick_runner import Fill, TickRunner, build_world


def reserve(plan):
    plan.goods_orders[2].add(buyer_id=4, good_id=71, qty=1, price_min=5, price_max=5, deleted_at=9)
    plan.loan_orders[2].add(seller_id=3, good_id=0, qty=1, price_min=0, price_max=0,
                            duration=2, deleted_at=9)
    plan.labor_orders[2].add(seller_id=4, good_id=1, qty=1, price_min=5, price_max=5, deleted_at=9)
    plan.production[2].add(entity_id=7, recipe=8, batches=4)
    plan.layoffs[2].add(entity_id=7, count=1)
    for firm, recipe, batches in [(6, 8, 1), (7, 8, 2), (6, 9, 3)]:
        plan.production[3].add(entity_id=firm, recipe=recipe, batches=batches)


def edit(plan):
    for queue in (plan.goods_orders, plan.loan_orders, plan.labor_orders):
        if queue.ticks() != (2,) or "order_id" in queue[2].find()[0]:
            return False
        if queue[2].delete() != 1 or queue.ticks():
            return False
    if plan.cancels.ticks() or plan.production.ticks() != (2, 3) or plan.production[2].delete() != 1:
        return False
    if plan.production.ticks() != (3,) or plan.layoffs.ticks() != (2,) or kernel.tick != 2:
        return False
    batch = plan.production[3]
    batch.add(entity_id=6, recipe=8, batches=5)
    first, last = batch.find(entity_id=6, recipe=8)
    if (first["batches"], last["batches"]) != (1, 5):
        return False
    if batch.update({"batches": 4}, entity_id=6, recipe=8) != 2:
        return False
    rows = []
    for r in batch.find():
        rows.append((r["entity_id"], r["recipe"], r["batches"]))
    if rows != [(6, 8, 4), (7, 8, 2), (6, 9, 3), (6, 8, 4)]:
        return False
    if batch.delete(entity_id=6, recipe=8) != 2 or batch.find(entity_id=6, recipe=8):
        return False
    plan.goods_orders[2].add(seller_id=6, good_id=71, qty=4, price_min=4, price_max=6, deleted_at=9)
    plan.goods_orders[2].add(buyer_id=3, good_id=71, qty=2, price_min=5, price_max=5, deleted_at=9)
    return batch.update({"batches": 9}, entity_id=6, recipe=8) == 0


def invalid_last_edit(plan, subjects, tag):
    # Dynamic queue arguments reach runtime validation even for missing or unknown fields.
    plan.goods[3].add(seller_id=6, buyer_id=3, good_id=71, qty=1, price=1)
    plan.production[3].update({"batches": 9}, entity_id=7)
    if tag == 11:
        plan.production[3].update({"entity_id": 8})
    elif tag == 12:
        plan.loans[3].add(seller_id=3, buyer_id=6, good_id=0, qty=1, price=0)
    elif tag == 13:
        plan.goods_orders[3].find(order_id=0)
    elif tag == 14:
        plan.cancels[3].add(entity_id=7, order_id=0)
    elif tag == 15:
        plan.cancels[3].add(entity_id=5, order_id=0)
    elif tag == 16:
        plan.production[2].delete()
    elif tag == 17:
        plan.production[3].find()[0]["batches"] = 0
    elif tag == 18:
        subjects[6]["ledger"][71]["hold"] = 0
    elif tag == 19:
        subjects[5]["orders"]


@decide(labels=[1, 2], mode="once")
def group(subjects, plan):
    if kernel.mode == "allocate":
        t = kernel.tick
        if kernel.subjects != (3, 4, 6, 7) or (t - 1) % 3 != 0:
            return plan, 0
        tag = subjects[3]["labels"][-1]
        deadline = 5 if tag == 21 and t < 5 else 20
        plan.goods_orders[t].add(buyer_id=3, good_id=71, qty=100, price_min=0, price_max=5, deleted_at=deadline)
        if t == 1:
            plan.goods_orders[2].add(buyer_id=3, good_id=71, qty=100, price_min=0, price_max=5, deleted_at=deadline)
        if t == 4 and tag >= 20:
            plan.cancels[7].add(entity_id=3, order_id=0)
            plan.cancels[8].add(entity_id=3, order_id=1)
            if tag == 20:
                plan.loan_orders[7].add(seller_id=4, good_id=0, qty=1, price_min=0, price_max=0,
                                        duration=2, deleted_at=9)
        if t == 7 and plan.cancels.ticks():
            return plan, 0
        return plan, 3
    if kernel.subjects == (3, 4, 5) or kernel.subjects == (3, 4):
        return plan, 7
    if kernel.subjects != (3, 4, 6, 7) or 5 in subjects or 8 in subjects:
        return plan, 0
    for e in kernel.subjects:
        if subjects[e]["entity_id"] != e:
            return plan, 0
    if kernel.tick == 1:
        reserve(plan)
    elif kernel.tick == 2:
        if not edit(plan):
            return plan, 0
    elif kernel.tick == 3:
        remaining, ticket = subjects[6]["orders"]
        if (remaining["order_id"], remaining["quantity"], ticket["order_id"]) != (0, 2, 2):
            return plan, 0
        tag = subjects[3]["labels"][-1]
        if tag > 10:
            invalid_last_edit(plan, subjects, tag)
        else:
            plan.cancels[3].add(entity_id=6, order_id=remaining["order_id"])
    elif kernel.tick == 4:
        if plan.production.ticks() or plan.production[4].delete() or not subjects[6]["production"]:
            return plan, 0
        return plan, 30
    return plan, 1


@decide(labels=[3, 4], mode="each")
def each(me, plan):
    if kernel.subjects != (me["entity_id"],):
        return plan, 0
    return plan, 5


@decide(entity_id=8)
def special(me, plan):
    if kernel.subjects != (8,) or me["entity_id"] != 8:
        return plan, 0
    if kernel.mode == "market":
        plan.production[2].add(entity_id=8, recipe=8, batches=1)
    return plan, 30


def market():
    if kernel.orders.loans or kernel.orders.labor:
        return None
    if kernel.tick == 2:
        ask, bid = kernel.orders.goods
        if (ask["order_id"], bid["order_id"], kernel.gi.tick) == (0, 1, 1):
            return [Fill(6, 3, 71, 2, 5, ask_order=0, bid_order=1)], [], []
        return None
    if kernel.orders.goods:
        return None
    return [], [], []


def admit(fill):
    if kernel.tick == 3:
        # A bad final edit must abort before the otherwise valid goods proposal reaches the bank.
        return 1 // 0
    return True


def allocate():
    orders = kernel.orders
    expected = {1: 1, 6: 3, 11: 2, 16: 4}
    count = len(orders.goods)
    if kernel.tick == 6:
        orders.clear()
        if len(kernel.orders.goods) != count:
            return 0
    elif count != expected[kernel.tick]:
        return 0
    return 5


PRIORITY = {1: 8, 2: 8, 3: -1, 4: 8}
POLICY = dict(decide=[group, each, special], market=market, allocate=allocate, admit=admit, priority=PRIORITY)
SOURCE = f"from ese import decide, kernel, Fill\npriority = {PRIORITY}\n" + "\n".join(
    getsource(fn) for fn in (reserve, edit, invalid_last_edit, group, each, special, market, allocate, admit))


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_debug_native(SOURCE, tmp_path_factory.mktemp("c4-plans"))


def start(tmp_path, labels):
    definition = world(labels)
    definition["goods"] = [(71, [], 3)]
    definition["recipes"][9] = ({}, {71: 1}, 0, 2)
    path = tmp_path / "world"
    build_world(definition).write(str(path))
    return path


def runner(path):
    return TickRunner({"path": path}, POLICY, mode="market", runtime="hot", check=True)


@pytest.mark.parametrize("tags,third,scopes,due", [
    ([1, 2, 3], 5, [[3, 4, 5], [8]], [8, 31]),
    ([3], 5, [[3], [4], [5], [8]], [6, 6, 6, 31]),
    ([1, 2, 3], 8, [[3, 4], [8]], [8, 31]),
])
def test_effective_label_priority_and_explicit_override(binary, tmp_path, tags, third, scopes, due):
    path = start(tmp_path, {3: tags, 4: tags, third: tags})
    hot = runner(path)
    hot.step()
    saved = tmp_path / "first"
    execute(binary, "--world", path, "--mode", "market", "--ticks", 1, "--save", saved)
    assert saved.read_bytes() == hot.engine.snapshot().encode()
    state = json.loads(saved.read_bytes())
    assert state["scopes"] == scopes and state["next_decision"] == due


def test_tied_mount_and_unresolved_label(binary, tmp_path):
    path = start(tmp_path, {3: [1, 4]})
    with pytest.raises(ValueError, match="并列"):
        runner(path)
    assert "并列" in execute(binary, "--world", path, "--mode", "market", "--ticks", 0, fail=True)
    with pytest.raises(CompileError, match="主体标签"):
        generate_project(SOURCE.replace("labels=[1, 2]", 'labels=["未知"]'), tmp_path / "unknown")


def scheduled(tmp_path, tag):
    return start(tmp_path, {3: [1, 2, tag], 4: [1, 3], 5: [3], 6: [1], 7: [2], 8: [1, 4]})


def test_cp1_exchange_checkpoints_before_and_after_clear(binary, tmp_path):
    path = scheduled(tmp_path, 10)
    args = ["--world", path, "--mode", "allocate", "--seed", 1]
    full = execute(binary, *args, "--ticks", 16)
    hot = TickRunner({"path": path}, POLICY, mode="allocate", runtime="hot", seed=1, check=True)
    states = {}
    for t in range(1, 17):
        end = tmp_path / f"native-{t}"
        result = execute(binary, *args, "--ticks", 1, "--save", end)
        assert result["reports"] == full["reports"][t-1:t] == [json.loads(json.dumps(hot.engine.run_tick()))]
        assert result["state_hash"] == full["state_hash"][t-1:t+1]
        assert end.read_bytes() == hot.engine.snapshot().encode()
        states[t] = json.loads(end.read_bytes())
        if t in (1, 4, 6):
            # 同一边界双向交接，连续原生路径独立作为逐轮对照。
            args = ["--load", hot.save(t, tmp_path / f"hot-{t}")]
            hot = TickRunner.load(end, POLICY, check=True)
        else:
            args = ["--load", end]
    assert [o["created_at"] for o in states[4]["book"]["orders"]] == [1, 2, 4]
    assert states[4]["next_decision"] == [7, 6, 31] and states[4]["next_allocation"] == 6
    assert states[6]["next_decision"] == [7, 11, 31] and states[6]["next_allocation"] == 11
    assert not states[6]["book"]["orders"] and states[6]["book"]["next_id"] == 3
    assert [(o["order_id"], o["created_at"]) for o in states[16]["book"]["orders"]] == [
        (3, 7), (4, 10), (5, 13), (6, 16)]


@pytest.mark.parametrize("tag", [20, 21])
def test_cp1_clear_removes_live_and_stale_cancels(binary, tmp_path, tag):
    path = scheduled(tmp_path, tag)
    args = ["--world", path, "--mode", "allocate", "--seed", 1]
    hot = TickRunner({"path": path}, POLICY, mode="allocate", runtime="hot", seed=1, check=True)
    states = {}
    for day, ticks in ((5, 5), (6, 1), (8, 2)):
        hot.run(ticks)
        end = tmp_path / f"native-{day}"
        execute(binary, *args, "--ticks", ticks, "--save", end)
        assert end.read_bytes() == hot.engine.snapshot().encode()
        states[day] = json.loads(end.read_bytes())
        args = ["--load", hot.save(day, tmp_path / f"hot-{day}")]
        hot = TickRunner.load(end, POLICY, check=True)

    before = states[5]["schedule"]["requests"]
    assert before["7"]["cancels"] == [[3, 0]] and before["8"]["cancels"] == [[3, 1]]
    assert len(states[5]["book"]["orders"]) == (3 if tag == 20 else 0)
    assert not states[6]["book"]["orders"] and states[6]["book"]["next_id"] == 3
    remaining = states[6]["schedule"]["requests"]
    if tag == 20:
        assert len(before["7"]["listings"]) == 1
        assert remaining == {"7": dict(listings=before["7"]["listings"], cancels=[])}
    else:
        assert not remaining
    assert not states[8]["schedule"]["requests"]
    assert [o["order_id"] for o in states[8]["book"]["orders"]] == ([3, 4] if tag == 20 else [3])


def test_delete_per_scope_cancel_remainder_and_finish_delivery(binary, tmp_path):
    path = scheduled(tmp_path, 10)
    hot = runner(path)
    args = ["--world", path, "--mode", "market"]
    states, reports = {}, {}
    for tick in range(1, 6):
        saved = tmp_path / str(tick)
        report, = execute(binary, *args, "--ticks", 1, "--save", saved)["reports"]
        assert report == json.loads(json.dumps(hot.engine.run_tick()))
        assert saved.read_bytes() == hot.engine.snapshot().encode()
        states[tick], reports[tick] = json.loads(saved.read_bytes()), report
        args = ["--load", saved]
    assert states[1]["scopes"] == [[3, 4, 6, 7], [5], [8]]
    assert states[1]["book"]["next_id"] == 0
    assert states[2]["business"]["outputs"] == {"71": 1}
    assert reports[2]["layoffs"] == [dict(entity_id=7, requested=1, actual=0)]
    assert reports[2]["accepted"] == [dict(order_id=2, due_at=5, price=5, qty=2, tax=0)]
    assert [(o["order_id"], o["qty"]) for o in states[2]["book"]["orders"]] == [(0, 2), (2, 2)]
    assert [o["order_id"] for o in states[3]["book"]["orders"]] == [2]
    assert states[4]["next_decision"] == [34, 6, 31]
    assert reports[5]["cleared_past"] == [2] and not states[5]["book"]["orders"]
    assert [hot.ledger_of(e)[71]["hold"] for e in (3, 6, 7, 8)] == [2, 5, 2, 1]


@pytest.mark.parametrize("tag,exception,error", [
    (11, ValueError, "作用域"), (12, ValueError, "缺少计划字段 duration"), (13, ValueError, "order_id"),
    (14, ValueError, "只能撤自己的挂单"), (15, ValueError, "作用域"), (16, ValueError, "早于"),
    (17, TypeError, "只读"), (18, TypeError, "只读"), (19, KeyError, "找不到键"),
])
def test_final_edit_fails_before_admission(binary, tmp_path, tag, exception, error):
    path = scheduled(tmp_path, tag)
    hot = runner(path)
    hot.run(2)
    before = hot.engine.snapshot()
    point, output, log = (tmp_path / name for name in ("point", "output", "log"))
    execute(binary, "--world", path, "--mode", "market", "--ticks", 2, "--save", point)
    assert point.read_bytes() == before.encode()
    log.write_bytes(b"previous\n")
    for _ in range(2):
        with pytest.raises(exception):
            hot.step()
        assert_failed(hot)
        hot = TickRunner.load(point, hot.policy.functions)
        assert hot.engine.snapshot() == before
        message = execute(binary, "--load", point, "--ticks", 1, "--save", output,
                          "--log", log, fail=True)
        assert error in message and not output.exists()
        assert point.read_bytes() == before.encode() and log.read_bytes() == b"previous\n"
