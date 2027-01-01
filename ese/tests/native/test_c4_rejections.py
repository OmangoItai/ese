"""C4 §5。清算、生产和还款指令在热端与原生端的原子性。"""
from inspect import getsource
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from ese.compiler.adapter import build_native
from driver.ese_driver import decide, kernel
from tools.fixtures.business import world
from ese_fixtures.native import execute
from driver.tick_runner import (AssignClaim, RegulateDecl, SettleInKind, TickRunner, TransferAsset,
                         WriteOff, build_world)


def schedule(plan):
    # 初始报价分别编码样本和参数。所有用例在第一轮提交完整计划。
    case = kernel.mi[3]
    if case == 116:
        qty = kernel.mi[2] - 1
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=2, price=5)
        if qty == 0:
            plan.production[1].add(entity_id=4, recipe=8, batches=1)
        else:
            plan.goods[1].add(seller_id=8, buyer_id=4, good_id=2, qty=qty, price=1)
            plan.goods[1].add(seller_id=4, buyer_id=8, good_id=3, qty=1, price=1)
            for t in [1, 3]:
                plan.production[t].add(entity_id=4, recipe=8, batches=0)
                plan.production[t].add(entity_id=4, recipe=8, batches=1)
                plan.production[t].add(entity_id=4, recipe=9, batches=9)
    elif case == 119:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=8, price=0, duration=1)
        plan.employment[1].add(seller_id=6, buyer_id=4, good_id=1, qty=1, price=5)
        plan.layoffs[2].add(entity_id=4, count=1)
        plan.goods[2].add(seller_id=4, buyer_id=8, good_id=2, qty=1, price=5)
    else:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=100, price=0, duration=1)


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mi[3] != 120 and kernel.mode == "market":
        schedule(plan)
    elif kernel.mi[3] == 120:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=100, price_min=0, price_max=5, deleted_at=9)
        if kernel.mi[2] == 1:
            plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=5)
        if kernel.mi[2] == 2:
            kernel.orders.clear()
    return plan, 30


def allocate():
    if kernel.mi[3] == 120:
        kernel.orders.clear()
        kernel.plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=5)
        if kernel.mi[2] == 3:
            return 0
        if kernel.mi[2] == 4:
            kernel.plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=0, price=5)
        if kernel.mi[2] == 5:
            return 1 // 0
        return 30
    schedule(kernel.plan)
    return 30


def market():
    if kernel.tick == 1 and kernel.mi[3] == 120:
        kernel.orders.clear()
    return [], [], []


def admit(fill):
    if kernel.tick == 1 and kernel.mi[3] == 120:
        return 1 // 0
    return True


def kind(template):
    return template


def regulate():
    if kernel.tick == 1:
        return RegulateDecl(gov_next={"case": kernel.mi[3], "choice": kernel.mi[2] - 1})
    return RegulateDecl()


def order_debts(debts):
    if not debts:
        return []
    if kernel.tick > 2:
        return [(debts[0].id, debts[0].outstanding)]
    if kernel.gov["case"] != 119:
        return [(0, 40)]
    choice = kernel.gov["choice"]
    if choice == 0:
        return [(1, 5), (0, 3)]
    if choice == 1:
        return [(1, 0), (0, 8)]
    if choice == 2:
        return []
    if choice == 3:
        return [(0, 9), (0, 0)]
    if choice == 4:
        return [(0, 0), (2, 0)]
    if choice == 5:
        return [(0, -1), (1, 0)]
    if choice == 6:
        return [(1, 6), (0, 0)]
    if choice == 7:
        return [(1, 5), (0, 4)]
    if choice == 8:
        return [0, 1]
    return [(0, True), (1, 0)]


def declare_bankruptcy(cases):
    if kernel.tick == 2:
        case = kernel.gov["case"]
        choice = kernel.gov["choice"]
        if case == 105:
            if (cases[4]["cash"] == 60 and cases[4]["debts"][0]["outstanding"] == 60
                    and kernel.gi.debts[0].outstanding == 100):
                return [4], [SettleInKind(4, 0, 2, 7, 35), WriteOff(4, 0, choice)]
        if case == 107 and cases[3]["claims"][0]["outstanding"] == 60:
            # 参数加 100 时，改在第二笔资产转移处检验接收方。
            if choice >= 100:
                return [3, 8], [TransferAsset(3, 5, 0, 40), TransferAsset(3, choice - 100, 2, 2)]
            return [3, 8], [TransferAsset(3, 5, 0, 40), TransferAsset(3, 5, 2, 2), AssignClaim(3, choice, 0)]
    if kernel.tick == 3 and 4 in cases and cases[4]["bankrupt"]:
        return [], [TransferAsset(4, 5, 0, 60)]
    return [], []


POLICY = dict(decide=group, allocate=allocate, market=market, admit=admit, kind=kind,
              regulate=regulate, order_debts=order_debts, declare_bankruptcy=declare_bankruptcy)
SOURCE = ("from ese import decide, kernel, RegulateDecl, SettleInKind, WriteOff, TransferAsset, AssignClaim\n"
          + "\n".join(getsource(fn) for fn in (schedule, *POLICY.values())))


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_native(SOURCE, tmp_path_factory.mktemp("c4-rejections"))


def records(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def compare(binary, tmp_path, mode, case, choice, ticks, *, error=None, **options):
    definition = world(labels={e: [1] for e in range(3, 9)}, initial_mi={2: choice + 1, 3: case}, **options)
    source = tmp_path / "world.bin"
    build_world(definition).write(str(source))
    logs = [tmp_path / name for name in ("hot.moves", "hot.defaults", "native.moves", "native.defaults")]
    for path in logs:
        path.touch()
    hot = TickRunner({"path": source}, POLICY, runtime="hot", mode=mode, seed=42, check=True, reports=True,
                     log=logs[0], default_log=logs[1])
    start = ["--world", source, "--mode", mode, "--seed", 42]
    states = {}
    for t in range(1, ticks + 1):
        end = tmp_path / str(t)
        args = [*start, "--ticks", 1, "--save", end, "--moves", logs[2], "--default-log", logs[3]]
        if error and t == ticks:
            protected = {p: p.read_bytes() for p in [source, *logs]}
            with pytest.raises(ValueError, match=error):
                hot.step()
            assert_failed(hot)
            assert not hot.defaults
            message = execute(binary, *args, fail=True)
            if error == "order_debts":
                # 错误的返回类型在原生端由反序列化拒绝，尚未进入内核。
                assert "invalid type" in message or "order_debts" in message
            else:
                assert error in message
            assert not end.exists() and all(p.read_bytes() == data for p, data in protected.items())
            return None
        hot.step()
        result = execute(binary, *args)
        assert result["replay_match"] and hot.engine.snapshot().encode() == end.read_bytes()
        assert records(logs[0]) == records(logs[2])
        assert records(logs[1]) == records(logs[3]) == hot.defaults
        states[t] = json.loads(end.read_bytes())
        source = end
        start = ["--load", source]
    return states, hot.defaults


pytestmark = pytest.mark.parametrize("mode", ["market", "allocate"])
DEFAULT = dict(tick=2, debt_id=0, creditor_id=3, debtor_id=4, default_amount=60)


def test_cp1_failed_submission_preserves_last_valid_state(binary, tmp_path, mode):
    if mode == "market":
        # market 模式下，主体或 market() 调用清空操作均越权。
        cases = [(1, "P3.2", PermissionError), (2, "P2.1", PermissionError)]
    else:
        cases = [(1, "P2.1", PermissionError), (2, "P2.1", PermissionError),
                 (3, "P3.2", ValueError), (4, "P3.2", ValueError),
                 (5, "P3.2", ZeroDivisionError), (6, "P3.3", ZeroDivisionError)]
    for choice, stage, exception in cases:
        data = world(labels={3: [1], 4: [1]}, initial_mi={2: choice, 3: 120},
                     holdings=[(3, 2, 100), (4, 0, 100)])
        path, point, end, log = (tmp_path / name for name in ("initial", "point", "end", "log"))
        build_world(data).write(str(path))
        hot = TickRunner(data, POLICY, runtime="hot", mode=mode)
        before = hot.engine.snapshot().encode()
        execute(binary, "--world", path, "--mode", mode, "--ticks", 0, "--save", point)
        assert point.read_bytes() == before
        with pytest.raises(exception) as error:
            hot.step()
        assert_failed(hot)
        log.write_bytes(b"before\n")
        message = execute(binary, "--load", point, "--ticks", 1, "--save", end, "--log", log, fail=True)
        prefix = f"tick=1 {stage}"
        assert prefix in str(error.value) and prefix in message
        assert not end.exists() and point.read_bytes() == before and log.read_bytes() == b"before\n"


@pytest.mark.parametrize("amount", [25, 26])
def test_final_write_off(binary, tmp_path, mode, amount):
    bad = amount == 26
    result = compare(binary, tmp_path, mode, 105, amount, 2 if bad else 3,
                     holdings=[(3, 0, 100), (4, 2, 7)], tax_ratio=(1, 10),
                     error="抵债或核销" if bad else None)
    if not bad:
        states, events = result
        s = states[2]
        assert events == [DEFAULT] and not s["business"]["debts"]
        assert s["market"]["loans"]["default_amount"] == 60
        assert s["market"]["goods"]["2"]["trades"] == 0
        e = s["gi"]["entities"]
        assert e["3"]["cash"] == 40 and e["3"]["inventory"]["2"] == 7
        assert e["4"]["cash"] == 60 and not e["4"]["inventory"]
        assert states[3]["business"]["closed"] == [4]
        assert states[3]["gi"]["entities"]["5"]["cash"] == 60


@pytest.mark.parametrize("recipient", [5, 0, 1, 3, 4, 8, 99])
def test_whole_claim_after_partial_repayment(binary, tmp_path, mode, recipient):
    error = None
    if recipient != 5:
        error = "受让方资格" if recipient in (1, 4) else "清算接收方"
    result = compare(binary, tmp_path, mode, 107, recipient, 2 if error else 3,
                     holdings=[(3, 0, 100), (3, 2, 2)], error=error)
    if not error:
        states, events = result
        b = states[2]["business"]
        assert events == [DEFAULT] and b["closed"] == [3, 8]
        assert b["debts"] == {"0": dict(creditor=5, debtor=4, outstanding=60, due=2, wage=False)}
        receiver = states[2]["gi"]["entities"]["5"]
        assert receiver["cash"] == 40 and receiver["inventory"]["2"] == 2
        assert not states[3]["business"]["debts"]
        assert states[3]["gi"]["entities"]["5"]["cash"] == 100


@pytest.mark.parametrize("recipient", [0, 3, 8, 99])
def test_invalid_stock_recipient_stops_after_cash_transfer(binary, tmp_path, mode, recipient):
    compare(binary, tmp_path, mode, 107, 100 + recipient, 2, holdings=[(3, 0, 100), (3, 2, 2)],
            error="清算接收方")


@pytest.mark.parametrize("allowed", [True, False])
def test_all_outputs_must_be_authorized(binary, tmp_path, mode, allowed):
    products = [2, 3] if allowed else [3]
    result = compare(binary, tmp_path, mode, 116, 0, 1, enterprises={4: (products, 5), 5: ([3], 5)},
                     recipes={8: ({}, {2: 1, 3: 2}, 1, 0)}, error=None if allowed else "生产范围")
    if allowed:
        states, events = result
        assert not events and states[1]["business"]["outputs"] == {"2": 1, "3": 2}


@pytest.mark.parametrize("delay", [0, 2])
@pytest.mark.parametrize("qty,batches", [(5, 1), (9, 2)])
def test_delivery_materials_workers_and_zero_duration(binary, tmp_path, mode, delay, qty, batches):
    states, events = compare(binary, tmp_path, mode, 116, qty, 1 + delay,
                             goods=[(2, [], delay), (3, [], 0)], pay_period=10,
                             holdings=[(4, 0, qty), (8, 2, qty), (8, 0, 1)],
                             recipes={8: ({2: 2}, {3: 3}, 0, 0), 9: ({2: 2}, {3: 1}, 1, 2)})
    assert not events and states[1]["business"]["employment"] == {"4": {"6": 2}}
    if delay:
        for t in (1, 2):
            assert not states[t]["business"]["outputs"] and not states[t]["business"]["tasks"]
    s = states[1 + delay]
    assert s["business"]["outputs"] == {"3": 3}
    task, = s["business"]["tasks"]
    assert task["workers"] == task["batches"] == batches
    assert s["gi"]["entities"]["4"]["inventory"] == {"2": qty - 2 - 2 * batches, "3": 3}
    assert not s["gi"]["entities"]["8"]["inventory"]
    assert states[1]["market"]["goods"]["3"]["trades"] == 0


@pytest.mark.parametrize("choice,error", [
    (0, None), (1, None), (2, "排列"), (3, "排列"), (4, "排列"), (5, "实付额"),
    (6, "实付额"), (7, "实付额"), (8, "order_debts"), (9, "order_debts"),
])
def test_bank_order_and_remaining_balance(binary, tmp_path, mode, choice, error):
    result = compare(binary, tmp_path, mode, 119, choice, 2 if error else 3,
                     holdings=[(3, 0, 8), (4, 2, 1), (8, 0, 5)], error=error)
    if not error:
        states, events = result
        assert events == ([] if choice else [dict(DEFAULT, default_amount=5)])
        creditor = 6 if choice else 3
        debt = dict(creditor=creditor, debtor=4, outstanding=5, due=2, wage=bool(choice))
        assert states[2]["business"]["debts"] == {str(choice): debt}
        assert states[2]["gi"]["entities"]["6"]["cash"] == (0 if choice else 5)
        assert not states[3]["business"]["debts"]
        assert [states[3]["gi"]["entities"][e]["cash"] for e in ("3", "6")] == [8, 5]
