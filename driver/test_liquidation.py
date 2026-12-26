"""15d。银行读偿债后的真实账格，处置按顺序校验，失败不发布。"""
import json

import pytest

from ese_driver import decide, kernel, ledger, replay
from market_fixture import sample_market
from snapshot_reader import bankruptcy_report
from test_business import ask, state, world
from test_information import book, prices
from tick_runner import (AssignClaim, Auction, Fill, RegulateDecl, SettleInKind,
                         TickRunner, TransferAsset, WriteOff)


def launch(w, declare, *, mode="central", log=None, **hooks):
    policy = dict(market=sample_market, allocate=lambda: 1, admit=lambda f: True,
                  declare_bankruptcy=declare, kind=str)
    policy.update(hooks)
    return TickRunner(w, policy, runtime="hot", mode=mode, seed=42, log=log, check=True)


def lend():
    kernel.plan.loans[1].add(Fill(3, 4, 0, 100, 0, 1))
    return 30


def partial(ids, debts):
    return [(i, 40 if kernel.tick == 2 else debts[i]["outstanding"]) for i in ids]


def test_in_kind_write_off_preserve_default_and_rollback_bad_last_action(tmp_path):
    bad = True

    def declare(cases):
        if kernel.tick == 2:
            firm = cases[4]
            assert not firm["bankrupt"] and firm["cash"] == 60
            assert firm["inventory"][2] == 7
            debt = firm["debts"][0]
            assert debt == cases[3]["claims"][0] and debt["outstanding"] == 60
            assert kernel.gi.debts[0].outstanding == 100
            with pytest.raises(TypeError):
                debt["outstanding"] = 0
            return [4], [SettleInKind(4, 0, 2, 7, 35), WriteOff(4, 0, 26 if bad else 25)]
        if kernel.tick == 3:
            assert cases[4]["bankrupt"] and cases[4]["cash"] == 60 and not cases[4]["debts"]
            assert not kernel.gi.debts and kernel.gi.enterprises[4].bankrupt
            assert kernel.mi.goods[2].trades == 0
            assert kernel.mi.loans.defaults == 1 and kernel.mi.loans.default_amount == 60
            return [], [TransferAsset(4, 5, 0, 60)]
        if kernel.tick == 4:
            assert 4 not in cases
        return [], []

    w = world(holdings=[(3, 0, 100), (4, 2, 7)], tax_ratio=(1, 10))
    log = tmp_path / "moves.jsonl"
    runner = launch(w, declare, allocate=lend, order_debts=partial, log=log)
    start = runner.engine.snapshot()
    runner.step()
    before, moves = runner.engine.snapshot(), log.read_bytes()
    with pytest.raises(ValueError):
        runner.step()
    assert runner.engine.snapshot() == before and log.read_bytes() == moves and not runner.defaults
    bad = False
    assert not runner.step()["accepted"]
    assert runner.defaults == [dict(tick=2, debt_id=0, creditor_id=3, debtor_id=4, default_amount=60)]
    assert runner.ledger_of(3)[0]["hold"] == 40 and runner.ledger_of(3)[2]["hold"] == 7
    assert not runner.ledger_of(2)
    assert bankruptcy_report(runner.engine.snapshot())[4] == dict(cash=60, inventory={}, outstanding=0)
    runner.run(2)
    assert state(runner)["business"]["closed"] == [4]
    assert runner.ledger_of(5)[0]["hold"] == 60
    assert replay(log, start) == ledger(runner.engine.snapshot())


@pytest.mark.parametrize("mode", ["market", "central"])
@pytest.mark.parametrize("cash,approved", [(20, True), (20, False), (19, True)])
def test_auction_tax_admission_and_single_delivery(mode, cash, approved, tmp_path):
    calls = []
    success = cash == 20 and approved

    def declare(cases):
        if kernel.tick == 1:
            return [4], [Auction(4, 5, 2, 2, 10)]
        assert cases[4]["bankrupt"]
        if kernel.tick == 2:
            assert cases[4]["cash"] == (18 if success else 0)
            assert kernel.gi.entities[4].cash == 0
            quote = kernel.mi.goods[2]
            assert book(quote) == ((0,) * 4 if mode == "market" else (None,) * 4)
            assert prices(quote) == ((2, 1, 20, 10, 10, 10) if success else (0, 0, 0, None, None, None))
        else:
            assert kernel.mi.goods[2].trades == 0
        return [], []

    def admit(fill):
        calls.append(dict(fill))
        return approved

    w = world(holdings=[(4, 2, 2), (5, 0, cash)], tax_ratio=(1, 10), goods=[(2, [], 1), (3, [], 4)])
    runner = launch(w, declare, mode=mode, admit=admit, regulate=lambda: RegulateDecl((1, 2)))
    first = runner.step()
    assert len(first["accepted"]) == int(success)
    assert len(calls) == 1 and calls[0] == Fill(4, 5, 2, 2, 10)
    if success:
        assert not runner.ledger_of(5)
        assert runner.ledger_of(2)[0]["hold"] == 2
        assert runner.ledger_of(0)[0]["in_transit"] == 18
        assert runner.ledger_of(0)[2]["in_transit"] == 2
    else:
        assert not runner.ledger_of(2) and not runner.ledger_of(0)
        assert runner.ledger_of(5)[0]["hold"] == cash and runner.ledger_of(4)[2]["hold"] == 2
    saved = runner.save(1, tmp_path / "auction")
    restored = TickRunner.load(saved, runner.policy.functions)
    runner.run(2)
    restored.run(2)
    assert runner.engine.snapshot() == restored.engine.snapshot() and len(calls) == 1
    if success:
        assert runner.ledger_of(5)[2]["hold"] == 2 and runner.ledger_of(4)[0]["hold"] == 18
        assert runner.ledger_of(2)[0]["hold"] == 2
    runner.engine.verify()


@pytest.mark.parametrize("operation", ["delete", "update", "catch"])
def test_allocate_cannot_modify_bank_auction(operation):
    def allocate():
        queue = kernel.plan.goods[1]
        assert len(queue.find(seller_id=4)) == 1
        if operation == "catch":
            try:
                queue.delete(seller_id=4)
            except (ValueError, PermissionError) as exc:
                assert "清算" in str(exc)
                return 1
            pytest.fail("删除清算拍卖应被拒绝")
        elif operation == "delete":
            queue.delete(seller_id=4)
        else:
            queue.update({"price": 2}, seller_id=4)
        return 1

    runner = launch(world(holdings=[(4, 2, 2), (5, 0, 20)]),
                    lambda _: ([4], [Auction(4, 5, 2, 2, 10)]), allocate=allocate)
    before = runner.engine.snapshot()
    with pytest.raises((ValueError, PermissionError), match="清算"):
        runner.step()
    assert runner.engine.snapshot() == before


@pytest.mark.parametrize("mode", ["market", "central"])
@pytest.mark.parametrize("second", [
    Auction(4, 5, 2, 1, 10), TransferAsset(4, 5, 2, 1), SettleInKind(4, 0, 2, 1, 1),
])
def test_auction_reservation_is_checked_before_admission(mode, second):
    def declare(cases):
        if kernel.tick == 2:
            return [4], [Auction(4, 5, 2, 2, 10), second]
        return [], []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        plan.loans[1].add(Fill(3, 4, 0, 100, 0, 1))
        return plan, 30

    w = world(holdings=[(4, 2, 2), (3, 0, 100), (5, 0, 100)], labels={3: [1], 4: [1]})
    runner = launch(w, declare, mode=mode, allocate=lend, decide=group, order_debts=partial,
                    admit=lambda f: pytest.fail("重复承诺的库存不应送审"))
    runner.step()
    before = runner.engine.snapshot()
    with pytest.raises(ValueError):
        runner.step()
    assert runner.engine.snapshot() == before and not runner.defaults


@pytest.mark.parametrize("recipient", [5, 0, 1, 3, 4, 8, 99])
def test_transfer_assets_and_assign_whole_partial_claim(recipient, tmp_path):
    def declare(cases):
        if kernel.tick == 2:
            assert cases[3]["claims"][0]["outstanding"] == 60
            return [3, 8], [TransferAsset(3, 5, 0, 40), TransferAsset(3, 5, 2, 2), AssignClaim(3, recipient, 0)]
        if kernel.tick == 3:
            assert 3 not in cases and 8 not in cases
            debt = kernel.gi.debts[0]
            assert (debt.creditor_id, debt.debtor_id, debt.outstanding, debt.due_tick) == (5, 4, 60, 2)
        return [], []

    w = world(holdings=[(3, 0, 100), (3, 2, 2)])
    runner = launch(w, declare, allocate=lend, order_debts=partial)
    runner.step()
    before = runner.engine.snapshot()
    if recipient != 5:
        with pytest.raises(ValueError):
            runner.step()
        assert runner.engine.snapshot() == before and not runner.defaults
        return
    runner.step()
    assert runner.ledger_of(5)[0]["hold"] == 40 and runner.ledger_of(5)[2]["hold"] == 2
    assert state(runner)["business"]["closed"] == [3, 8]
    assert runner.defaults == [dict(tick=2, debt_id=0, creditor_id=3, debtor_id=4, default_amount=60)]
    saved = runner.save(2, tmp_path / "assigned")
    restored = TickRunner.load(saved, runner.policy.functions)
    runner.step()
    restored.step()
    assert runner.engine.snapshot() == restored.engine.snapshot()
    assert restored.ledger_of(5)[0]["hold"] == 100 and not restored.ledger_of(3)
    assert not restored.defaults and not state(restored)["business"]["debts"]


@pytest.mark.parametrize("action,args", [
    (Auction, (4, 4, 2, 1, 10)), (Auction, (4, 5, 0, 1, 10)), (Auction, (4, 5, 2, 1, -1)),
    (Auction, (4, 5, 2, 0, 10)), (Auction, (4, 8, 2, 1, 10)), (Auction, (3, 5, 2, 1, 10)),
    (TransferAsset, (4, 0, 2, 1)), (TransferAsset, (4, 8, 2, 1)), (TransferAsset, (4, 4, 2, 1)),
    (TransferAsset, (4, 5, 0, 61)), (TransferAsset, (4, 5, 2, 0)), (TransferAsset, (3, 5, 2, 1)),
    (SettleInKind, (4, 0, 0, 1, 5)), (SettleInKind, (4, 0, 2, 0, 5)), (SettleInKind, (4, 0, 2, 1, 0)),
    (SettleInKind, (4, 0, 2, 1, 61)), (SettleInKind, (4, 0, 2, 3, 5)), (SettleInKind, (8, 0, 2, 1, 5)),
    (AssignClaim, (4, 5, 0)), (WriteOff, (4, 0, 0)), (WriteOff, (4, 1, 60)), (WriteOff, (8, 0, 60)),
])
def test_invalid_amount_ownership_or_recipient_is_atomic(action, args):
    w = world(holdings=[(3, 0, 100), (4, 2, 2), (3, 2, 1), (8, 2, 1), (5, 0, 100)])
    runner = launch(w, lambda _: ([4, 8], [action(*args)]) if kernel.tick == 2 else ([], []),
                    allocate=lend, order_debts=partial)
    runner.step()
    before = runner.engine.snapshot()
    with pytest.raises(ValueError):
        runner.step()
    assert runner.engine.snapshot() == before and not runner.defaults


def test_multi_firm_history_completion_accrual_and_terminal_restore(tmp_path):
    seen = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.employment[1].add(Fill(6, 4, 1, 2, 5))
            plan.employment[1].add(Fill(7, 5, 1, 1, 5))
            for recipe in (8, 9):
                plan.production[1].add(entity_id=4, recipe=recipe, batches=1)
            plan.goods[1].add(Fill(5, 8, 3, 1, 10))
            plan.goods_orders[1].add(ask(4, 3, 2, 10))
            plan.goods[3].add(Fill(4, 8, 3, 1, 10))
            plan.goods_orders[4].add(ask(5, 3, 1, 10))
        else:
            assert 4 not in subjects and 5 not in subjects
            assert not plan.goods.ticks() and not plan.goods_orders.ticks()
        return plan, 1

    def admit(fill):
        seen.append(dict(fill))
        return True

    def declare(cases):
        t = kernel.tick
        if t == 2:
            assert len(cases[4]["production"]) == 2 and cases[4]["employed"] == 2
            assert not cases[4]["bankrupt"] and not cases[5]["bankrupt"]
            return [5, 4], []
        if t in (3, 4):
            assert cases[4]["bankrupt"] and cases[5]["bankrupt"]
            assert cases[4]["employed"] == len(cases[4]["production"]) == 4 - t
            assert cases[4]["inventory"][3] == t - 2
            order, = cases[5]["pending_orders"].values()
            assert (order["seller_id"], order["buyer_id"], order["good_id"], order["qty"],
                    order["due_tick"], order["net"]) == (5, 8, 3, 1, 5, 10)
            assert cases[5]["employed"] == 0
            if t == 4:
                assert cases[4]["accrued_wages"] == 25
                return [], [TransferAsset(4, 3, 3, 2)]
        if t == 5:
            assert not cases[5]["pending_orders"] and cases[5]["cash"] == 10
            assert cases[4]["accrued_wages"] == 25 and cases[5]["accrued_wages"] == 5
            return [], [TransferAsset(5, 3, 0, 10)]
        if t in (6, 7):
            e = 4 if t == 6 else 5
            debt_id, = cases[e]["debts"]
            debt = cases[e]["debts"][debt_id]
            assert debt["wage"] and debt["due_tick"] == 6
            assert debt["outstanding"] == (25 if e == 4 else 5)
            if t == 7:
                assert 4 not in cases
            return [], [WriteOff(e, debt_id, debt["outstanding"])]
        if t == 8:
            assert 4 not in cases and 5 not in cases
        return [], []

    w = world(holdings=[(4, 2, 2), (5, 3, 1), (8, 0, 10)], pay_period=6,
              recipes={8: ({2: 1}, {3: 1}, 1, 2), 9: ({2: 1}, {3: 1}, 1, 3)},
              labels={e: [1] for e in (4, 5, 6, 7, 8)})
    runner = launch(w, declare, decide=group, admit=admit, mode="market")
    runner.run(2)
    assert len(state(runner)["book"]["orders"]) == 1 and state(runner)["pending"]
    restored = TickRunner.load(runner.save(2, tmp_path / "bankrupt"), runner.policy.functions)
    for t in range(3, 9):
        runner.step()
        restored.step()
        assert runner.engine.snapshot() == restored.engine.snapshot()
        saved = state(runner)
        business = saved["business"]
        assert business["bankrupt"] == [4, 5]
        assert business.get("closed", []) == ([] if t < 6 else [4] if t == 6 else [4, 5])
        if t == 6:
            assert bankruptcy_report(runner.engine.snapshot()) == {
                4: dict(cash=0, inventory={}, outstanding=0),
                5: dict(cash=0, inventory={}, outstanding=5),
            }
        if t in (4, 6, 7):
            restored = TickRunner.load(runner.save(t, tmp_path / str(t)), runner.policy.functions)
    assert seen == [Fill(5, 8, 3, 1, 10)] and not runner.defaults
    assert runner.ledger_of(3)[0]["hold"] == 10 and runner.ledger_of(3)[3]["hold"] == 2
    assert runner.ledger_of(8)[3]["hold"] == 1
    assert not runner.ledger_of(0) and business["inputs"] == {"2": 2}
    assert business["outputs"] == {"3": 2} and not business["debts"]


def test_assets_claims_and_pending_orders_independently_prevent_closure(tmp_path):
    def allocate():
        kernel.plan.loans[1].add(Fill(3, 8, 0, 10, 0, 3))
        kernel.plan.goods[1].add(Fill(4, 8, 3, 1, 10))
        return 30

    def declare(cases):
        if kernel.tick == 2:
            return [3, 4, 5], []
        if kernel.tick == 3:
            assert cases[3]["claims"] and cases[4]["pending_orders"] and cases[5]["inventory"]
            return [], [AssignClaim(3, 6, 0), TransferAsset(5, 6, 2, 1)]
        if kernel.tick == 5:
            return [], [TransferAsset(4, 6, 0, 10)]
        return [], []

    w = world(holdings=[(3, 0, 10), (4, 3, 1), (5, 2, 1), (8, 0, 10)])
    runner = launch(w, declare, allocate=allocate)
    runner.run(2)
    assert not state(runner)["business"].get("closed")
    path = runner.save(2, tmp_path / "open")
    runner.run(2)
    assert state(runner)["business"]["closed"] == [3, 5]
    runner.step()
    assert state(runner)["business"]["closed"] == [3, 4, 5]
    assert TickRunner.resume(path, 5, runner.policy.functions).engine.snapshot() == runner.engine.snapshot()


@pytest.mark.parametrize("error", ["A2", "A3"])
def test_bad_production_or_net_amount_is_rejected_on_restore(error, tmp_path):
    w = world(holdings=[(4, 3, 1), (5, 0, 10)])
    runner = launch(w, lambda cases: ([4], [Auction(4, 5, 3, 1, 10)]))
    runner.step()
    saved = state(runner)
    saved["business"]["outputs"]["3"] = 1
    if error == "A3":
        saved["pending"]["0"]["net"] -= 1  # 两种破坏并存时仍须先报 A3。
    path = tmp_path / "damaged"
    path.write_text(json.dumps(saved), encoding="utf8")
    with pytest.raises(ValueError, match=error):
        TickRunner.load(path, runner.policy.functions)


def test_immediate_auction_proceeds_wait_for_next_debt_service():
    def allocate():
        kernel.plan.loans[1].add(Fill(3, 4, 0, 100, 0, 1))
        kernel.plan.goods[1].add(Fill(5, 4, 2, 2, 50))
        return 30

    def declare(cases):
        if kernel.tick == 2:
            assert cases[4]["cash"] == 0 and cases[4]["debts"][0]["outstanding"] == 100
            return [4], [Auction(4, 5, 2, 2, 10)]
        if kernel.tick == 3:
            assert kernel.gi.entities[4].cash == 20 and kernel.gi.debts[0].outstanding == 100
            assert cases[4]["cash"] == 0 and cases[4]["debts"][0]["outstanding"] == 80
            return [], [WriteOff(4, 0, 80)]
        return [], []

    runner = launch(world(holdings=[(3, 0, 100), (5, 2, 2)]), declare, allocate=allocate)
    runner.run(2)
    assert runner.ledger_of(4)[0]["hold"] == 20 and not runner.ledger_of(3)
    runner.step()
    assert runner.ledger_of(3)[0]["hold"] == 20 and state(runner)["business"]["closed"] == [4]
    assert [row["default_amount"] for row in runner.defaults] == [100]


@pytest.mark.parametrize("result", [
    ([4, 4], []), ([4], {"unordered"}), ([4], [False]),
    ([4], [dict(kind="Pay", e=4, debt_id=0, amount=1)]),
    ([4], [TransferAsset(4, 5, 0, True)]),
])
def test_malformed_or_duplicate_declarations_do_not_commit(result):
    runner = launch(world(holdings=[(4, 0, 1)]), lambda _: result)
    before = runner.engine.snapshot()
    with pytest.raises(ValueError, match="declare_bankruptcy"):
        runner.step()
    assert runner.engine.snapshot() == before


def test_transfer_overflow_rolls_back_prior_inventory_move():
    w = world(holdings=[(4, 2, 1), (4, 0, 1), (5, 0, 2**63 - 1)])
    actions = [TransferAsset(4, 5, 2, 1), TransferAsset(4, 5, 0, 1)]
    runner = launch(w, lambda _: ([4], actions))
    before = runner.engine.snapshot()
    with pytest.raises((ValueError, OverflowError)):
        runner.step()
    assert runner.engine.snapshot() == before


@pytest.mark.parametrize("retain_stock", [False, True])
def test_restore_rejects_reopened_or_prematurely_closed_firm(retain_stock, tmp_path):
    actions = [] if retain_stock else [TransferAsset(4, 5, 2, 1)]
    runner = launch(world(holdings=[(4, 2, 1)]), lambda _: ([4], actions))
    runner.step()
    saved = state(runner)
    assert saved["business"].get("closed", []) == ([] if retain_stock else [4])
    saved["business"]["closed"] = [4] if retain_stock else []
    path = tmp_path / "invalid-closure"
    path.write_text(json.dumps(saved), encoding="utf8")
    with pytest.raises(ValueError, match="清算"):
        TickRunner.load(path, runner.policy.functions)
