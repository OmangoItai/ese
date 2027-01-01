"""15d 两种模式下原生策略裁决、持续清算与恢复。"""
from inspect import getsource

import pytest

from ese.compiler.adapter import build_native
from driver.ese_driver import decide, kernel, SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim
from ese_fixtures.native import execute, read
from ese_fixtures.worlds import world
from driver.tick_runner import TickRunner, build_world


def lend(plan):
    plan.loans[1].add(seller_id=4, buyer_id=6, good_id=0, qty=20, price=0, duration=5)
    plan.loans[1].add(seller_id=6, buyer_id=7, good_id=0, qty=10, price=0, duration=5)


@decide(labels=[2], mode="once")
def group(subjects, plan):
    if kernel.mode == "market" and kernel.tick == 1:
        lend(plan)
    return plan, 1


def market():
    return [], [], []


def allocate():
    if kernel.tick == 1:
        lend(kernel.plan)
    if kernel.tick == 2:
        if len(kernel.plan.goods[2].find(seller_id=6)) != 1:
            return 0
        if kernel.gi.households[3].population == 2:
            kernel.plan.goods[2].delete(seller_id=6)
    return 1


def declare_bankruptcy(cases):
    if kernel.tick == 2:
        b = cases[6]
        if (not b["bankrupt"] and b["cash"] == 10 and b["inventory"][71] == 4
                and b["debts"][0]["outstanding"] == 20 and b["claims"][1]["debtor_id"] == 7
                and b["employed"] == b["accrued_wages"] == 0 and not b["pending_orders"]):
            return [6], [
                SettleInKind(6, 0, 71, 1, 5),
                WriteOff(6, debt_id=0, amount=15),
                AssignClaim(6, 3, 1),
                TransferAsset(6, 3, 0, 10),
                Auction(6, 3, 71, 2, 10),
                TransferAsset(6, 3, 71, 1),
            ]
    if kernel.tick == 3:
        b = cases[6]
        if (b["bankrupt"] and b["cash"] == 20 and not b["debts"] and not b["claims"]
                and not b["pending_orders"]):
            return [], [TransferAsset(6, 4, 0, 20)]
    if kernel.tick == 4 and 6 in cases:
        return [6], []
    return [], []


def admit(fill):
    return kernel.tick == 2 and fill["seller_id"] == 6 and fill["price"] == 10


STRATEGIES = dict(decide=group, market=market, allocate=allocate,
                  declare_bankruptcy=declare_bankruptcy, admit=admit)


@pytest.fixture(scope="module")
def auction(tmp_path_factory):
    source = "from ese_driver import decide, kernel, SettleInKind, Auction, WriteOff, TransferAsset, AssignClaim\n"
    source += "\n".join(getsource(fn) for fn in (lend, *STRATEGIES.values()))
    return build_native(source, tmp_path_factory.mktemp("native-liquidation"))


@pytest.fixture
def definition():
    definition = world({4: [2], 6: [2], 7: [2]})
    definition["goods"] = [(71, [], 1)]
    return definition


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_native_liquidation_and_restore(auction, mode, tmp_path, definition):
    path, checkpoint, final, replay = (tmp_path / p for p in ("w", "day2", "day4", "replay"))
    build_world(definition).write(str(path))
    start = ["--world", path, "--mode", mode]
    execute(auction, *start, "--ticks", 2, "--save", checkpoint)
    saved = read(checkpoint)
    assert saved["market"]["goods"]["71"]["turnover"] == 20
    assert saved["gi"]["debts"]["1"]["creditor_id"] == 3
    assert len(saved["gi"]["transit"]) == 1
    execute(auction, "--load", checkpoint, "--ticks", 2, "--save", replay)
    execute(auction, *start, "--ticks", 4, "--save", final)
    assert replay.read_bytes() == final.read_bytes()
    state = read(final)
    assert state["business"]["closed"] == [6]
    assert state["gi"]["entities"]["4"]["cash"] == 40
    assert state["gi"]["entities"]["3"]["inventory"]["71"] == 3
    if mode == "allocate":
        definition["households"][3] = (2, 30)
        build_world(definition).write(str(path))
        assert "清算" in execute(auction, *start, "--ticks", 2, fail=True)


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_hot_and_native_liquidation_share_snapshot(auction, mode, tmp_path, definition):
    hot = TickRunner(definition, STRATEGIES, mode=mode, runtime="hot")
    hot.run(2)
    source = hot.save(2, tmp_path / "day2")
    resumed = tmp_path / "resumed"
    execute(auction, "--load", source, "--ticks", 2, "--save", resumed)
    hot.run(2)
    assert hot.engine.snapshot().encode() == resumed.read_bytes()
