"""按已明确的合约金额、还款日期与实际开工量验收。"""
from hashlib import sha256
import json
import pytest
from ese_driver import run, replay, ledger
from tick_runner import TickRunner, Listing, DecideDecl, Fill


def world(**params):
    base = dict(n_entities=9, bank_id=1, government_id=2, goods=[(2, [], 0), (3, [], 4)],
                enterprises=[4, 5], workers={6: 2, 7: 1}, wage_per_tick=5, pay_period=1,
                recipes={8: ({2: 2}, {3: 3}, 3)})
    return dict(base, **params)


def state(r):
    return json.loads(r.engine.snapshot())


def runner(w, decide, **hooks):
    return TickRunner(w, dict(dict(decide=decide, admit=lambda f: True,
                                  price=lambda a, b: (1, 2)), **hooks), check=True)


def orders(group):
    def decide(c):
        return DecideDecl(group.get(c.self_["entity_id"], [])) if not c.t else {}
    return decide


def ask(e, g, q, p):
    return Listing(g, q, p, p, 10, seller_id=e)


def bid(e, g, q, p, deleted_at=10):
    return Listing(g, q, p, p, deleted_at, buyer_id=e)


def test_loan_before_purchase_and_no_double_lending():
    w = world(holdings=[(3, 0, 50), (8, 2, 1)], loan_terms=[(3, 4, 50, 55)])
    seen = []
    r = runner(w, orders({3: [ask(3, 0, 100, 0)], 4: [bid(4, 0, 50, 0, 2), bid(4, 2, 1, 50)],
                          5: [bid(5, 0, 50, 0)], 8: [ask(8, 2, 1, 50)]}),
               admit=lambda f: seen.append(f["good_id"]) or True)
    out = r.step()
    assert seen == [0, 0, 2] and len(out["accepted"]) == 2
    assert len(out["cleared_now"]) == 1 and r.ledger_of(4)[2]["hold"] == 1
    assert r.ledger_of(8)[0]["hold"] == 50 and not r.ledger_of(5)
    assert state(r)["business"]["debts"]["0"]["outstanding"] == 55
    assert [o["qty"] for o in state(r)["book"]["orders"]] == [50, 50]


@pytest.mark.parametrize("allow", [True, False])
def test_competing_employers(allow):
    r = runner(world(), orders({6: [ask(6, 1, 3, 5)], 4: [bid(4, 1, 2, 5)],
                                5: [bid(5, 1, 1, 5)]}),
               admit=lambda f: allow, price=lambda *_: pytest.fail("工资不调用价格钩子"))
    out = r.step()
    assert out["proposed"] == 2 and len(out["accepted"]) == int(allow)
    assert state(r)["business"]["employment"] == ({"4": {"6": 2}} if allow else {})
    assert not state(r)["pending"] and not r.ledger_of(6) and not r.ledger_of(2)
    assert len(state(r)["book"]["orders"]) == (2 if allow else 3)


def test_wage_must_be_in_both_intervals():
    r = runner(world(), orders({6: [ask(6, 1, 1, 6)], 4: [bid(4, 1, 1, 6)]}))
    assert not r.step()["proposed"]


@pytest.mark.parametrize("due", [3, 6])
def test_delayed_loan_inherits_bid_expiry_after_restore(tmp_path, due):
    w = world(holdings=[(3, 0, 8)], loan_terms=[(3, 4, 8, 8)])

    def decide(c):
        e = c.self_["entity_id"]
        if c.t == 0 and e == 4:
            return DecideDecl([bid(4, 0, 8, 0, deleted_at=due)])
        if c.t == 2 and e == 3:
            return DecideDecl([ask(3, 0, 8, 0)])
        return {}

    r = runner(w, decide)
    r.step()
    path = r.save(0, tmp_path / "loan")
    saved = state(r)
    order, = saved["book"]["orders"]
    assert (order["created_at"], order["deleted_at"]) == (0, due)
    assert "listed_until" not in order
    r = TickRunner.load(path, r.policy.functions)
    r.run(due - 1)
    assert state(r)["business"]["debts"]["0"]["due"] == due
    assert r.ledger_of(4)[0]["hold"] == 8
    r.step()
    assert r.ledger_of(3)[0]["hold"] == 8
    saved["book"]["expiry"][0][0] += 1
    path.write_text(json.dumps(saved), encoding="utf8")
    with pytest.raises(ValueError, match="过期索引"):
        TickRunner.load(path, r.policy.functions)


def test_labour_partial_fill_only_changes_qty():
    r = runner(world(), orders({6: [ask(6, 1, 2, 5)], 4: [bid(4, 1, 1, 5)]}))
    r.step()
    order, = state(r)["book"]["orders"]
    assert (order["order_id"], order["qty"], order["created_at"], order["deleted_at"],
            order["price_min"], order["price_max"]) == (1, 1, 0, 10, 5, 5)


def test_combined_debt_service_arrears_and_late_cash():
    seen = []
    w = world(holdings=[(3, 0, 8), (4, 2, 1), (8, 0, 5)], loan_terms=[(3, 4, 8, 8)])
    def decide(c):
        e = c.self_["entity_id"]
        if c.t == 1 and e == 4:
            assert c.self_["ledger"][2]["hold"] == 1
            return DecideDecl([ask(4, 2, 1, 5)], layoffs=[(6, 1)])
        if c.t == 1 and e == 8:
            return DecideDecl([bid(8, 2, 1, 5)])
        return orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 1), bid(4, 1, 1, 5)],
                       6: [ask(6, 1, 1, 5)]})(c)
    def pay(ids, debts):
        seen.append(ids)
        if not ids:
            return []
        if ids == (0, 1):
            assert debts == {0: {"outstanding": 8, "cash": 8}, 1: {"outstanding": 5, "cash": 8}}
            with pytest.raises(TypeError):
                debts[0]["cash"] = 9
            with pytest.raises(TypeError):
                debts[1] = {}
            return [(1, 5), (0, 3)]
        assert debts == {0: {"outstanding": 5, "cash": 5}}
        return [(0, 5)]

    r = runner(w, decide, order_debts=pay)
    r.run(2)
    assert seen == [(), (0, 1)]
    assert r.ledger_of(6)[0]["hold"] == 5 and r.ledger_of(3)[0]["hold"] == 3
    assert state(r)["business"]["debts"]["0"]["outstanding"] == 5
    r.step()
    assert seen[-1] == (0,) and not state(r)["business"]["debts"]
    assert r.ledger_of(3)[0]["hold"] == 8


def test_bank_can_defer_and_partially_pay_despite_available_cash():
    w = world(holdings=[(3, 0, 8)], loan_terms=[(3, 4, 8, 8)])
    amounts = iter([0, 3, 5])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 1)]}),
               order_debts=lambda ids, debts: [(i, next(amounts)) for i in ids])
    r.step()
    for remaining in (8, 5):
        r.step()
        assert r.ledger_of(4)[0]["hold"] == remaining
        assert state(r)["business"]["debts"]["0"]["outstanding"] == remaining
    r.step()
    assert not state(r)["business"]["debts"] and r.ledger_of(3)[0]["hold"] == 8


@pytest.mark.parametrize("payments, error", [
    ([], "排列"),
    ([(0, 9), (0, 0)], "排列"),  # 排列先于金额校验
    ([(0, 0), (2, 0)], "排列"),
    ([(0, -1), (1, 0)], "实付额"),
    ([(1, 6), (0, 0)], "实付额"),  # 现金足够，但工资只欠 5
    ([(1, 5), (0, 4)], "实付额"),  # 首笔支付后只剩 3
    ([0, 1], "order_debts"),
    ([(0, True), (1, 0)], "order_debts"),
])
def test_invalid_debt_payments_roll_back(payments, error):
    w = world(holdings=[(3, 0, 8)], loan_terms=[(3, 4, 8, 8)])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 1), bid(4, 1, 1, 5)],
                          6: [ask(6, 1, 1, 5)]}),
               order_debts=lambda ids, debts: payments if ids else [])
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match=error):
        r.step()
    assert r.engine.snapshot() == before


def company(c):
    e = c.self_["entity_id"]
    if c.t == 1 and e == 4:
        return DecideDecl(production=[(8, 1, 1)])
    if c.t >= 2 and e == 4:
        pytest.fail("破产企业不能决策")
    return orders({4: [bid(4, 1, 3, 5), ask(4, 3, 2, 20)], 6: [ask(6, 1, 2, 5)],
                   7: [ask(7, 1, 1, 5)], 8: [bid(8, 3, 1, 20)]})(c)


def insolvent(states):
    if 4 in states:
        with pytest.raises(TypeError):
            states[4]["cash"] = 2
        if states[4]["debts"]:
            assert states[4]["cash"] == 0
            return [4]
    return []


@pytest.mark.parametrize("ids", [[4, 4], [4, 6], [4, 99], {4, 5}, [True]])
def test_invalid_bankruptcy_sequence_rolls_back(ids):
    r = runner(world(), orders({}), declare_bankruptcy=lambda states: ids)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="declare_bankruptcy"):
        r.step()
    assert r.engine.snapshot() == before


def test_bankruptcy_order_controls_random_layoffs_and_preserves_delivery():
    w = world(workers={6: 2, 7: 2}, pay_period=10,
              holdings=[(4, 2, 2), (5, 2, 2), (4, 3, 2), (5, 3, 2), (8, 0, 20)])

    def decide(c):
        e = c.self_["entity_id"]
        if c.t < 2:
            if e == 6 + c.t:
                return DecideDecl([ask(e, 1, 2, 5)])
            if e in (4, 5):
                return DecideDecl([bid(e, 1, 1, 5)])
        if c.t == 2 and e in (4, 5):
            return DecideDecl([ask(e, 3, 2, 10)], production=[(8, 1, 1)])
        if c.t == 2 and e == 8:
            return DecideDecl([bid(e, 3, 2, 10)])
        return {}

    def simulate(sequence):
        def declare(states):
            return sequence if states and states[4]["production"] else []

        r = TickRunner(w, dict(decide=decide, declare_bankruptcy=declare,
                               admit=lambda f: True, price=lambda a, b: (1, 2)), seed=12)
        r.run(3)
        before = state(r)
        assert before["pending"] and len(before["book"]["orders"]) > len(before["pending"])
        r.step()
        after = state(r)
        assert after["seq"] == before["seq"] + 2
        assert after["pending"] == before["pending"]
        assert len(after["book"]["orders"]) == len(before["pending"])
        r.run(3)
        assert r.ledger_of(8)[3]["hold"] == 2
        return after["business"]["employment"]

    forward = simulate([4, 5])
    reverse = simulate((5, 4))
    assert forward["4"] != forward["5"]
    assert reverse == {"4": forward["5"], "5": forward["4"]}


def scenario():
    return world(holdings=[(4, 2, 2), (4, 3, 1), (8, 0, 20)], pay_period=2)


def test_bankruptcy_save_switch_completion_and_replay(tmp_path):
    path = tmp_path / "log"
    policies = dict(decide=company, declare_bankruptcy=insolvent, admit=lambda f: True,
                    price=lambda a, b: (1, 2), kind=str)
    r = TickRunner(scenario(), policies, seed=8, check=True, log=path)
    start = r.engine.snapshot()
    r.run(3)
    s = state(r)
    b = s["business"]
    assert b["bankrupt"] == [4] and b["tasks"] and b["payroll"] and b["debts"]
    assert b["inputs"] == {"2": 2} and not b["outputs"]
    assert sum(b["employment"]["4"].values()) == 1
    assert len(s["book"]["orders"]) == len(s["pending"]) == 1
    saved = r.save(2, tmp_path / "tick2")
    copy = TickRunner.load(saved, policies, check=True)
    assert copy.save(2, tmp_path / "copy").read_bytes() == saved.read_bytes()
    r.run(5)
    resumed = TickRunner.resume(saved, 7, policies, check=True)
    assert r.engine.snapshot() == resumed.engine.snapshot()
    assert replay(path, start) == ledger(r.engine.snapshot()) == replay(path, start)
    end = state(r)["business"]
    assert end["outputs"] == {"3": 3} and not end["employment"] and not end["tasks"]
    assert sum(d["outstanding"] for d in end["debts"].values()) == 20
    assert r.ledger_of(4)[3]["hold"] == 3 and r.ledger_of(8)[3]["hold"] == 1
    copy.mount(dict(allocate=lambda mi: []), "2")
    copy.run(5)
    assert state(copy)["business"] == end
    copy.mount(dict(allocate=lambda mi: [Fill(4, 8, 3, 1, 0)], admit=lambda f: True), "3")
    with pytest.raises(ValueError, match="allocate"):
        copy.step()
    copy.mount(policies, "1")
    copy.step()
    assert state(copy)["business"] == end
    report = run(world=scenario(), strategies=policies, ticks=8, seed=8,
                 log=tmp_path / "report", check=True)
    assert report["replay_match"] and report["bankrupt"][4] == dict(cash=0, inventory={3: 3}, outstanding=20)
    assert report["state_hash"][-1] == sha256(r.engine.snapshot().encode()).hexdigest()


def test_hires_unavailable_to_same_tick_production():
    def decide(c):
        if c.self_["entity_id"] == 4:
            return DecideDecl([bid(4, 1, 1, 5)], production=[(8, 1, 1)])
        return orders({6: [ask(6, 1, 1, 5)]})(c)
    r = runner(world(holdings=[(4, 2, 2)]), decide)
    with pytest.raises(ValueError, match="员工不足"):
        r.step()
    assert not r.tick and r.ledger_of(4)[2]["hold"] == 2


def test_rejected_loan_keeps_principal_and_listings():
    w = world(holdings=[(3, 0, 9)])
    r = runner(w, orders({3: [ask(3, 0, 9, 0)], 4: [bid(4, 0, 9, 0)]}), admit=lambda _: False)
    assert r.step()["proposed"] == 1
    assert r.ledger_of(3)[0]["hold"] == 9 and not r.ledger_of(4)
    assert not state(r)["business"]["debts"] and len(state(r)["book"]["orders"]) == 2


@pytest.mark.parametrize("e", [1, 3])
def test_no_bank_loans_or_implied_terms(e):
    w = world(holdings=[(e, 0, 9)])
    r = runner(w, orders({e: [ask(e, 0, 9, 0)], 4: [bid(4, 0, 9, 0)]}))
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="银行|借贷"):
        r.step()
    assert r.engine.snapshot() == before


def test_last_declaration_precedes_layoffs_and_start():
    seen = []

    def decide(c):
        e = c.self_["entity_id"]
        if c.t == 0:
            return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 2, 5)]})(c)
        seen.append(e)
        if e == 4:
            assert c.self_["employment"] == ((4, 6, 2),)
            return DecideDecl(layoffs=[(6, 2)], production=[(8, 1, 1)])
        if e == 6:
            assert c.self_["employment"] == ((4, 6, 2),)
        return {}

    r = runner(world(holdings=[(4, 2, 2)]), decide)
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="员工不足"):
        r.step()
    assert seen[-1] == 8 and r.engine.snapshot() == before


def test_regular_completion_keeps_jobs_and_returns_inputs():
    w = world(holdings=[(4, 2, 2)], recipes={8: ({2: 2}, {2: 2}, 1)})

    def decide(c):
        if c.t == 1 and c.self_["entity_id"] == 4:
            return DecideDecl(production=[(8, 1, 1)])
        return orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]})(c)

    r = runner(w, decide)
    r.run(2)
    assert not r.ledger_of(4) and not r.ledger_of(0)
    r.step()
    b = state(r)["business"]
    assert b["inputs"] == b["outputs"] == {"2": 2}
    assert b["employment"] == {"4": {"6": 1}} and not b["tasks"]
    assert r.ledger_of(4)[2]["hold"] == 2


@pytest.mark.parametrize("damage", ["worker", "debt", "task", "production"])
def test_restore_rejects_inconsistent_records(damage, tmp_path):
    r = runner(scenario(), company, declare_bankruptcy=insolvent)
    r.run(3)
    s = state(r)
    b = s["business"]
    if damage == "worker":
        b["employment"]["4"] = {"6": 3}
    elif damage == "debt":
        b["next_debt"] = 0
    elif damage == "task":
        b["tasks"][0]["recipe"] = 100
    else:
        b["inputs"]["2"] += 1
    path = tmp_path / "bad"
    path.write_text(json.dumps(s))
    with pytest.raises(ValueError):
        TickRunner.load(path, r.policy.functions)


def test_earned_pay_survives_release_before_payday():
    def decide(c):
        if c.t == 1 and c.self_["entity_id"] == 4:
            return DecideDecl(layoffs=[(6, 1)])
        return orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]})(c)

    r = runner(world(holdings=[(4, 0, 20)], pay_period=2), decide)
    r.run(2)
    b = state(r)["business"]
    assert not b["employment"] and not b["debts"] and b["payroll"][0]["earned"] == 5
    r.run(4)
    assert r.ledger_of(6)[0]["hold"] == 5
    assert not state(r)["business"]["payroll"]


def test_policy_switch_does_not_drop_old_employment_or_debt():
    w = world(holdings=[(3, 0, 8)], loan_terms=[(3, 4, 8, 10)])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 2), bid(4, 1, 1, 5)],
                          6: [ask(6, 1, 1, 5)]}))
    r.step()
    r.mount(dict(allocate=lambda mi: []), "2")
    r.run(2)
    assert state(r)["business"]["employment"] == {"4": {"6": 1}}
    assert r.ledger_of(6)[0]["hold"] == 5
    assert r.ledger_of(3)[0]["hold"] == 3
    assert sum(d["outstanding"] for d in state(r)["business"]["debts"].values()) == 12


def test_hot_switch_cannot_create_special_transactions(make):
    for g in (0, 1):
        r = make(allocate=lambda mi: [Fill(3, 4, g, 1, 1)],
                 admit=lambda f: pytest.fail("非法方案不能进入准入"))
        with pytest.raises(ValueError, match="allocate"):
            r.step()


def test_assigned_workers_cannot_be_laid_off():
    def decide(c):
        if c.self_["entity_id"] == 4 and c.t:
            if c.t == 1:
                return DecideDecl(production=[(8, 1, 2)])
            return DecideDecl(layoffs=[(6, 1)])
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 2, 5)]})(c)

    r = runner(world(holdings=[(4, 2, 2)]), decide)
    r.run(2)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="不可裁员"):
        r.step()
    assert r.engine.snapshot() == before


def test_bankrupt_workers_released_at_each_completion():
    w = world(holdings=[(4, 2, 6)], pay_period=2,
              recipes={8: ({2: 2}, {3: 3}, 2), 9: ({2: 2}, {3: 1}, 3)})

    def decide(c):
        if c.t == 1 and c.self_["entity_id"] == 4:
            return DecideDecl(production=[(8, 2, 1), (9, 1, 1)])
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 2, 5)]})(c)

    r = runner(w, decide, declare_bankruptcy=insolvent)
    r.run(3)
    assert state(r)["business"]["employment"] == {"4": {"6": 2}}
    r.step()
    assert r.ledger_of(4)[3]["hold"] == 6
    assert state(r)["business"]["employment"] == {"4": {"6": 1}}
    r.step()
    assert not state(r)["business"]["employment"]
    assert r.ledger_of(4)[3]["hold"] == 7
    assert sum(d["outstanding"] for d in state(r)["business"]["debts"].values()) == 35
