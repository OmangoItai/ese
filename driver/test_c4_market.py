"""C4 §3–4. Check the same market proposals on both sides of the native bridge."""
from inspect import getsource
import json

import pytest

from failure_fixture import assert_failed

from ese.compiler.adapter import build_native
from ese_driver import decide, kernel
from test_business import world
from test_native import execute
from tick_runner import Fill, RegulateDecl, TickRunner, build_world


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if kernel.mi[3] in [20, 21]:
        for e in [4, 5]:
            plan.labor_orders[1].add(buyer_id=e, good_id=1, qty=2, price_min=0, price_max=0, deleted_at=5)
        plan.labor_orders[1].add(seller_id=6, good_id=1, qty=2, price_min=5, price_max=8, deleted_at=5)
    else:
        plan.goods_orders[1].add(seller_id=3, good_id=2, qty=3, price_min=5, price_max=15, deleted_at=5)
        plan.goods_orders[1].add(buyer_id=4, good_id=2, qty=3, price_min=5, price_max=15, deleted_at=5)
    return plan, 30


def market():
    n = kernel.mi[3]
    if n in [20, 21]:
        a, b, c = kernel.orders.labor
        if ((a["min_wage"], a["max_wage"]) != (6, 6)
                or (b["min_wage"], b["max_wage"]) != (9, 9)
                or (c["min_wage"], c["max_wage"]) != (5, 8)):
            return None
        if n == 20:
            return [], [], [Fill(6, 4, 1, 1, 6, ask_order=2, bid_order=0)]
        return [], [], [Fill(6, 5, 1, 1, 9, ask_order=2, bid_order=1)]
    if len(kernel.orders.goods) != 2 or kernel.gi.tick != 0:
        return None
    first = Fill(3, 4, 2, 1, 8, ask_order=0, bid_order=1)
    if n == 1:
        return [first, Fill(3, 4, 2, 1, 10, ask_order=0, bid_order=1),
                Fill(3, 4, 2, 1, 12, ask_order=0, bid_order=1)], [], []
    if n in [2, 3, 4]:
        return [Fill(3, 4, 2, 3, 8, ask_order=0, bid_order=1)], [], []
    last = Fill(5 if n == 8 else 3, 4, 3 if n == 7 else 2, 3 if n == 10 else 1,
                16 if n == 9 else 12, ask_order=99 if n == 5 else 0, bid_order=0 if n == 6 else 1)
    return [first, last], [], []


def admit(fill):
    if kernel.mi[3] == 4:
        kernel.switch("central", pending="cancel")
    return kernel.mi[3] != 3 and fill["price"] != 10


def regulate():
    if kernel.mi[3] == 4:
        kernel.switch("central", pending="keep")
    return RegulateDecl()


def allocate():
    return 30


POLICY = dict(decide=group, market=market, admit=admit, regulate=regulate, allocate=allocate)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    source = "from ese import kernel, decide, RegulateDecl, Fill\n" + "\n".join(
        getsource(fn) for fn in POLICY.values())
    return build_native(source, tmp_path_factory.mktemp("c4-market"))


def compare(binary, tmp_path, number, *, stock=3, cash=24, fail=False):
    initial, saved, log = (tmp_path / key for key in ("world", "final", "log"))
    definition = world(labels={e: [1] for e in (3, 4, 5, 6)}, initial_mi={2: 1, 3: number},
                       holdings=[(3, 2, stock), (4, 0, cash)], enterprises={4: ([3], 6), 5: ([3], 9)})
    build_world(definition).write(str(initial))
    hot = TickRunner({"path": initial}, POLICY, mode="market", runtime="hot", check=True)
    args = ["--world", initial, "--mode", "market", "--ticks", 1, "--save", saved]
    if fail:
        with pytest.raises(ValueError) as expected:
            hot.step()
        assert_failed(hot)
        log.write_bytes(b"prefix\n")
        message = execute(binary, *args, "--log", log, fail=True)
        stage = "P3.3" if number == 4 else "P3.2"
        prefix = f"tick=1 {stage}"
        assert str(expected.value).startswith(prefix + " ")
        assert prefix in message and str(expected.value).removeprefix(prefix + " ") in message
        assert not saved.exists() and log.read_bytes() == b"prefix\n"
        return
    hot.step()
    report, = execute(binary, *args)["reports"]
    assert saved.read_bytes() == hot.engine.snapshot().encode()
    return report, json.loads(saved.read_bytes())


@pytest.mark.parametrize("number", [4, 5, 6, 7, 8, 9, 10, 21], ids=[
    "switch-conflict", "unknown", "direction", "other-good", "other-seller", "price", "total", "wage"])
def test_atomic_rejection(binary, tmp_path, number):
    compare(binary, tmp_path, number, fail=True)


def test_wage_and_household_range(binary, tmp_path):
    report, state = compare(binary, tmp_path, 20)
    assert [row["price"] for row in report["accepted"]] == [6]
    assert state["business"]["employment"] == {"4": {"6": 1}}


@pytest.mark.parametrize("number,stock,cash,ok", [
    (3, 3, 24, False), (2, 2, 24, False), (2, 3, 23, False), (2, 3, 24, True)])
def test_only_success_consumes_remainders_and_publishes(binary, tmp_path, number, stock, cash, ok):
    report, state = compare(binary, tmp_path, number, stock=stock, cash=cash)
    assert len(report["accepted"]) == int(ok)
    assert [o["qty"] for o in state["book"]["orders"]] == ([] if ok else [3, 3])
    row = state["market"]["goods"]["2"]
    assert (row["volume"], row["trades"], row["turnover"]) == ((3, 1, 24) if ok else (0, 0, 0))


def test_equal_quantities_rejected_middle_price(binary, tmp_path):
    report, state = compare(binary, tmp_path, 1)
    assert [f["price"] for f in report["accepted"]] == [8, 12]
    assert [o["qty"] for o in state["book"]["orders"]] == [1, 1]
    row = state["market"]["goods"]["2"]
    assert (row["price_low"], row["price_high"], row["price_avg"]) == (8, 12, 10)
