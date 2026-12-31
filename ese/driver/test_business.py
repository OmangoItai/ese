"""按已明确的合约金额、还款日期与实际开工量验收。"""
from ese_driver import kernel
from market_fixture import sample_market, switch_engine
from hashlib import sha256
import json
import pytest

from failure_fixture import assert_failed
from ese_driver import run, replay, ledger
from test_allocation import direct
from tick_runner import TickRunner, Listing, Fill


def world(**params):
    base = dict(n_entities=9, bank_id=1, government_id=2, goods=[(2, [], 0), (3, [], 4)],
                entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3 + ["Household"] * 2 + ["Enterprise"],
                enterprises={4: ([3], 5), 5: ([3], 5)}, household_count=2, households={6: (2, 0), 7: (1, 0)}, pay_period=1,
                labels={}, holdings=[], initial_mi={2: 1, 3: 1}, precision=0, rate_precision=6, tax_ratio=(0, 1),
                recipes={8: ({2: 2}, {3: 3}, 1, 3)})
    result = dict(base, **params)
    # 3 和 8 是只做交易的企业。
    result["enterprises"] = {3: ([], 0), 8: ([], 0), **result["enterprises"]}
    return result


def state(r):
    return json.loads(r.engine.snapshot())


def runner(w, decide, **hooks):
    return TickRunner(w, dict(dict(decide=decide, admit=lambda f: True,
                                  market=sample_market), **hooks), check=True, mode="market", runtime="hot", reports=True)


def submit(c, plan, listings=(), *, layoffs=0, production=()):
    """业务用例每轮将当轮指令分别加入相应队列。"""
    entity = c.self_["entity_id"]
    for order in listings:
        queue = {0: plan.loan_orders, 1: plan.labor_orders}.get(order["good_id"], plan.goods_orders)
        queue[c.t].append(order)
    if layoffs:
        plan.layoffs[c.t].append(entity_id=entity, count=layoffs)
    for recipe, batches in production:
        plan.production[c.t].append(entity_id=entity, recipe=recipe, batches=batches)
    return plan, 1


def orders(group):
    def decide(c, plan):
        return submit(c, plan, group.get(c.self_["entity_id"], [])) if c.t == 1 else (plan, 1)
    return decide


def ask(e, g, q, p):
    return Listing(g, q, p, p, 10, seller_id=e, duration=10 if g == 0 else None)


def bid(e, g, q, p, deleted_at=10, *, duration=1):
    return Listing(g, q, p, p, deleted_at, buyer_id=e, duration=duration if g == 0 else None)


@pytest.mark.parametrize("side", ["seller_id", "buyer_id"])
@pytest.mark.parametrize("duration", [None, 0, -1, True, 2**32])
def test_cash_duration_required(side, duration):
    r = runner(world(), orders({3: [Listing(0, 1, 0, 1, 5, duration=duration, **{side: 3})]}))
    with pytest.raises((TypeError, ValueError)):
        r.step()


def test_goods_duration_is_kernel_owned():
    r = runner(world(), orders({4: [Listing(3, 1, 0, 5, 5, buyer_id=4, duration=1)]}))
    with pytest.raises(ValueError, match="duration"):
        r.step()


def test_labor_listing_uses_wage_and_ignores_duration():
    # 直接 dict 绕过 Python 便利声明，验证绑定同样忽略劳动力期限。
    buyer = dict(Listing(1, 1, 100, 200, 5, buyer_id=4), duration=37)
    group = {4: [buyer],
             5: [Listing(1, 1, 100, 200, 5, buyer_id=5, duration=38)],
             6: [Listing(1, 1, 5, 8, 5, seller_id=6, duration=39)]}
    w = world(enterprises={4: ([3], 6), 5: ([3], 9)})
    r = runner(w, orders(group), admit=lambda _: False)
    out = r.step()
    assert out["proposed"] == 1 and not out["accepted"], "只有工资 6 与家庭 [5, 8] 相交"
    actual = {o["seller_id"] or o["buyer_id"]:
              (o["price_min"], o["price_max"], o["duration"])
              for o in state(r)["book"]["orders"]}
    assert actual == {4: (6, 6, 0), 5: (9, 9, 0), 6: (5, 8, 0)}


@pytest.mark.parametrize("field", ["price_min", "price_max"])
def test_archive_rejects_changed_labor_buyer_wage(tmp_path, field):
    r = runner(world(), orders({4: [bid(4, 1, 1, 999)]}))
    r.step()
    saved = state(r)
    order, = saved["book"]["orders"]
    assert (order["price_min"], order["price_max"]) == (5, 5)
    order[field] += -1 if field == "price_min" else 1
    path = tmp_path / "invalid_labor_wage"
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError):
        TickRunner.load(path, r.policy.functions)


def test_business_order_views():
    def decide(c, plan):
        if c.self_["entity_id"] != 4:
            return plan, 1
        if c.t == 1:
            return submit(c, plan, [bid(4, g, 2, 5) for g in (0, 1, 3)])
        cash, labor, goods = c.self_["orders"]
        assert cash["duration"] == 1 and cash["principal"] == 2
        assert labor["headcount"] == goods["quantity"] == 2
        assert "duration" not in labor and "duration" not in goods
        assert cash["max_rate"] == labor["min_wage"] == goods["max_price"] == 5
        with pytest.raises(TypeError):
            cash["principal"] = 0
        return plan, 1
    r = runner(world(), decide)
    r.step()
    assert [o["duration"] for o in state(r)["book"]["orders"]] == [1, 0, 4]
    r.step()


def test_loan_before_purchase_and_no_double_lending():
    w = world(holdings=[(3, 0, 50), (8, 2, 1)])
    seen = []
    r = runner(w, orders({3: [ask(3, 0, 50, 100000), ask(3, 0, 50, 100000)], 4: [bid(4, 0, 50, 100000, 2), bid(4, 2, 1, 50)],
                          5: [bid(5, 0, 50, 100000)], 8: [ask(8, 2, 1, 50)]}),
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
               admit=lambda f: allow, pricing=lambda *_: pytest.fail("工资不调用价格钩子"))
    out = r.step()
    assert out["proposed"] == 2 and len(out["accepted"]) == int(allow)
    assert state(r)["business"]["employment"] == ({"4": {"6": 2}} if allow else {})
    assert not state(r)["pending"] and not r.ledger_of(6) and not r.ledger_of(2)
    assert len(state(r)["book"]["orders"]) == (2 if allow else 3)


def test_wage_must_be_in_both_intervals():
    r = runner(world(), orders({6: [ask(6, 1, 1, 6)], 4: [bid(4, 1, 1, 6)]}))
    assert not r.step()["proposed"]


@pytest.mark.parametrize("expiry", [4, 7])
def test_delayed_loan_uses_trade_tick_after_restore(tmp_path, expiry):
    due = 5
    w = world(holdings=[(3, 0, 8)])

    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 1 and e == 4:
            return submit(c, plan, [bid(4, 0, 8, 0, deleted_at=expiry, duration=2)])
        if c.t == 3 and e == 3:
            return submit(c, plan, [ask(3, 0, 8, 0)])
        return plan, 1

    r = runner(w, decide)
    r.step()
    path = r.save(1, tmp_path / "loan")
    saved = state(r)
    order, = saved["book"]["orders"]
    assert (order["created_at"], order["deleted_at"]) == (1, expiry)
    assert "listed_until" not in order
    r = TickRunner.load(path, r.policy.functions)
    r.run(due - 2)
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
            order["price_min"], order["price_max"]) == (1, 1, 1, 10, 5, 5)


def test_combined_debt_service_arrears_and_late_cash():
    seen = []
    w = world(holdings=[(3, 0, 8), (4, 2, 1), (8, 0, 5)])
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 2 and e == 4:
            assert c.self_["ledger"][2]["hold"] == 1
            return submit(c, plan, [ask(4, 2, 1, 5)], layoffs=1)
        if c.t == 2 and e == 8:
            return submit(c, plan, [bid(8, 2, 1, 5)])
        return orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 2), bid(4, 1, 1, 5)],
                       6: [ask(6, 1, 1, 5)]})(c, plan)
    def pay(debts):
        ids = tuple(d.id for d in debts)
        seen.append(ids)
        if not ids:
            return []
        if ids == (0, 1):
            assert [(d.debtor_id, d.creditor_id, d.due_tick, d.is_wage, d.outstanding, d.cash)
                    for d in debts] == [(4, 3, 2, False, 8, 8), (4, 6, 2, True, 5, 8)]
            with pytest.raises((AttributeError, TypeError)):
                debts[0].cash = 9
            with pytest.raises(TypeError):
                debts[1] = {}
            return [(1, 5), (0, 3)]
        assert [(d.id, d.outstanding, d.cash) for d in debts] == [(0, 5, 5)]
        return [(0, 5)]

    r = runner(w, decide, order_debts=pay)
    r.run(2)
    assert seen == [(), (0, 1)]
    assert r.ledger_of(6)[0]["hold"] == 5 and r.ledger_of(3)[0]["hold"] == 3
    assert state(r)["business"]["debts"]["0"]["outstanding"] == 5
    r.step()
    assert seen[-1] == (0,) and not state(r)["business"]["debts"]
    assert r.ledger_of(3)[0]["hold"] == 8


def test_debt_callback_signature_and_lifetime(tmp_path):
    from ese.compiler import CompileError, generate_project

    with pytest.raises(ValueError, match="order_debts"):
        runner(world(), orders({}), order_debts=lambda ids, info: [])
    with pytest.raises(ValueError, match="order_debts"):
        runner(world(), orders({}), order_debts=lambda ids, info=None: [])
    with pytest.raises(CompileError, match="order_debts"):
        generate_project("def order_debts(ids, info): return []", tmp_path)
    held = []

    def pay(debts):
        if debts:
            held.extend([debts, debts[0]])
        return [(d.id, 0) for d in debts]

    r = runner(world(holdings=[(3, 0, 8)]),
               orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0)]}), order_debts=pay)
    r.run(2)
    with pytest.raises(RuntimeError, match="回调已结束"):
        len(held[0])
    with pytest.raises(RuntimeError, match="回调已结束"):
        _ = held[1].cash


def test_loan_defaults_commit_once_and_stay_external(tmp_path):
    events = tmp_path / "defaults.jsonl"
    moves = tmp_path / "moves.jsonl"
    w = world(holdings=[(3, 0, 300)])
    decide = orders({3: [ask(3, 0, 300, 0)], 4: [bid(4, 0, 100, 0) for _ in range(3)]})
    fail = False

    def pay(debts):
        if len(debts) == 3:
            return [(2, 100), (1, 0), (0, 60)]
        return [(d.id, d.outstanding) for d in debts]

    def market():
        groups = (kernel.orders.goods, kernel.orders.loans, kernel.orders.labor)
        if fail:
            raise RuntimeError("after repayment")
        return sample_market(*groups)

    strategies = dict(decide=decide, market=market, admit=lambda f: True,
                      order_debts=pay, kind=str)
    with pytest.raises(ValueError, match="不同文件"):
        TickRunner(w, strategies, log=moves, default_log=moves, mode="market", runtime="hot", reports=True)
    r = TickRunner(w, strategies, log=moves, default_log=events, mode="market", runtime="hot", reports=True)
    start = r.engine.snapshot()
    r.step()
    checkpoint = r.save(1, tmp_path / "before-repayment")
    assert not r.defaults
    fail = True
    with pytest.raises(RuntimeError, match="after repayment"):
        r.step()
    assert_failed(r)
    assert not r.defaults and not events.exists()
    fail = False
    r = TickRunner.load(checkpoint, strategies, log=moves, default_log=events, reports=True)
    r.step()
    expected = [dict(tick=2, debt_id=i, creditor_id=3, debtor_id=4, default_amount=q)
                for i, q in enumerate((40, 100))]
    assert sorted(r.defaults, key=lambda e: e["debt_id"]) == expected
    assert r.ledger_of(4)[0]["hold"] == 140
    assert replay(moves, start) == ledger(r.engine.snapshot())
    saved = r.save(2, tmp_path / "checkpoint")
    # 存档保留窗口合计，逐笔违约事件仍只进入日志。
    assert state(r)["market"]["loans"]["default_amount"] == 140
    assert '"debt_id"' not in saved.read_text()
    assert all(d["due"] == 2 for d in state(r)["business"]["debts"].values())
    restored = TickRunner.load(saved, strategies, default_log=events)
    restored.step()
    r.step()
    assert not restored.defaults and len(r.defaults) == 2
    assert not state(restored)["business"]["debts"]
    assert restored.engine.snapshot() == r.engine.snapshot()
    assert [json.loads(line) for line in events.read_text().splitlines()] == r.defaults
    assert run(seed=0, ticks=3, world=w, strategies=strategies, mode="market", runtime="hot", reports=True)["defaults"] == r.defaults


def test_bank_can_defer_and_partially_pay_despite_available_cash():
    w = world(holdings=[(3, 0, 8)])
    amounts = iter([0, 3, 5])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 2)]}),
               order_debts=lambda debts: [(d.id, next(amounts)) for d in debts])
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
def test_invalid_debt_payments_stop_run(payments, error):
    w = world(holdings=[(3, 0, 8)])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0, 2), bid(4, 1, 1, 5)],
                          6: [ask(6, 1, 1, 5)]}),
               order_debts=lambda debts: payments if debts else [])
    r.step()
    with pytest.raises(ValueError, match=error):
        r.step()
    assert_failed(r)


def company(c, plan):
    e = c.self_["entity_id"]
    if c.t == 2 and e == 4:
        return submit(c, plan, production=[(8, 1)])
    if c.t >= 3 and e == 4:
        pytest.fail("破产企业不能决策")
    return orders({4: [bid(4, 1, 3, 5), ask(4, 3, 2, 20)], 6: [ask(6, 1, 2, 5)],
                   7: [ask(7, 1, 1, 5)], 8: [bid(8, 3, 1, 20)]})(c, plan)


def insolvent(states):
    if 4 in states and not states[4]["bankrupt"]:
        with pytest.raises(TypeError):
            states[4]["cash"] = 2
        if states[4]["debts"]:
            assert states[4]["cash"] == 0
            return [4]
    return []


@pytest.mark.parametrize("ids", [[4, 4], [4, 6], [4, 99], {4, 5}, [True]])
def test_invalid_bankruptcy_sequence_stop_run(ids):
    r = runner(world(), orders({}), declare_bankruptcy=lambda states: ids)
    with pytest.raises(ValueError, match="declare_bankruptcy"):
        r.step()
    assert_failed(r)


def test_bankruptcy_order_controls_random_layoffs_and_preserves_delivery():
    w = world(household_count=2, households={6: (2, 0), 7: (2, 0)}, pay_period=10,
              holdings=[(4, 2, 2), (5, 2, 2), (4, 3, 2), (5, 3, 2), (8, 0, 20)])

    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t < 3:
            if e == 5 + c.t:
                return submit(c, plan, [ask(e, 1, 2, 5)])
            if e in (4, 5):
                return submit(c, plan, [bid(e, 1, 1, 5)])
        if c.t == 3 and e in (4, 5):
            return submit(c, plan, [ask(e, 3, 2, 10)], production=[(8, 1)])
        if c.t == 3 and e == 8:
            return submit(c, plan, [bid(e, 3, 2, 10)])
        return plan, 1

    def simulate(sequence):
        def declare(states):
            return sequence if 4 in states and not states[4]["bankrupt"] and states[4]["production"] else []

        r = TickRunner(w, dict(decide=decide, declare_bankruptcy=declare,
                               admit=lambda f: True, market=sample_market), seed=12, mode="market", runtime="hot", reports=True)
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
    return world(holdings=[(4, 2, 2), (4, 3, 1), (8, 0, 20)], pay_period=3)


def test_bankruptcy_save_switch_completion_and_replay(tmp_path):
    path = tmp_path / "log"
    policies = dict(decide=company, declare_bankruptcy=insolvent, admit=lambda f: True,
                    market=sample_market, kind=str)
    r = TickRunner(scenario(), policies, seed=8, check=True, log=path, mode="market", runtime="hot", reports=True)
    start = r.engine.snapshot()
    r.run(3)
    s = state(r)
    b = s["business"]
    assert b["bankrupt"] == [4] and b["tasks"] and b["payroll"] and b["debts"]
    assert b["inputs"] == {"2": 2} and not b["outputs"]
    assert sum(b["employment"]["4"].values()) == 1
    assert len(s["book"]["orders"]) == len(s["pending"]) == 1
    saved = r.save(3, tmp_path / "tick3")
    copy = TickRunner.load(saved, policies, check=True)
    assert copy.save(3, tmp_path / "copy").read_bytes() == saved.read_bytes()
    r.run(5)
    resumed = TickRunner.resume(saved, 8, policies, check=True)
    assert r.engine.snapshot() == resumed.engine.snapshot()
    assert replay(path, start) == ledger(r.engine.snapshot()) == replay(path, start)
    end = state(r)["business"]
    assert end["outputs"] == {"3": 3} and not end["employment"] and not end["tasks"]
    assert sum(d["outstanding"] for d in end["debts"].values()) == 20
    assert r.ledger_of(4)[3]["hold"] == 3 and r.ledger_of(8)[3]["hold"] == 1
    switch_engine(copy, dict(allocate=direct()), "2", allocate_mode=True)
    copy.run(5)
    assert state(copy)["business"] == end
    allocate_save = copy.save(8, tmp_path / "allocate")
    copy.mount(dict(allocate=direct(Fill(4, 8, 3, 1, 0)), admit=lambda f: True), "3", schedule="inherit")
    with pytest.raises(ValueError, match="allocate"):
        copy.step()
    assert_failed(copy)
    copy = TickRunner.load(allocate_save, dict(allocate=direct()), version="2")
    switch_engine(copy, policies, "1", allocate_mode=False)
    copy.step()
    assert state(copy)["business"] == end
    report = run(world=scenario(), strategies=policies, ticks=8, seed=8,
                 log=tmp_path / "report", check=True, hashes=True, mode="market", runtime="hot", reports=True)
    assert report["replay_match"] and report["bankrupt"][4] == dict(cash=0, inventory={3: 3}, outstanding=20)
    assert report["state_hash"][-1] == sha256(r.engine.snapshot().encode()).hexdigest()


@pytest.mark.parametrize("delay", [0, 2])
def test_production_uses_new_hires_and_only_delivered_inputs(delay):
    def decide(c, plan):
        if c.self_["entity_id"] == 4:
            return submit(c, plan, [bid(4, 1, 1, 5), bid(4, 2, 2, 1), ask(4, 3, 1, 1)],
                              production=[(8, 1)])
        return orders({6: [ask(6, 1, 1, 5)], 8: [ask(8, 2, 2, 1), bid(8, 3, 1, 1)]})(c, plan)

    w = world(goods=[(2, [], delay), (3, [], 0)], holdings=[(4, 0, 2), (8, 2, 2), (8, 0, 1)],
              recipes={8: ({2: 2}, {3: 3}, 1, 0)})
    r = runner(w, decide)
    result = r.step()
    assert result["proposed"] == 3 and len(result["accepted"]) == 2
    assert state(r)["business"]["employment"] == {"4": {"6": 1}}
    assert len(result["cleared_now"]) == int(delay == 0)
    assert r.ledger_of(4).get(3, {}).get("hold", 0) == (0 if delay else 3)
    assert 3 not in r.ledger_of(8)
    r.engine.verify()


def test_rejected_loan_does_not_block_rehiring_without_cash():
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 1:
            return orders({4: [bid(4, 1, 1, 5)], 7: [ask(7, 1, 1, 5)]})(c, plan)
        if e == 4:
            return submit(c, plan, layoffs=1)
        return submit(c, plan, {3: [ask(3, 0, 8, 0)], 5: [bid(5, 0, 8, 0), bid(5, 1, 1, 5)],
                           7: [ask(7, 1, 1, 5)]}.get(e, []))

    r = runner(world(holdings=[(3, 0, 8)]), decide, admit=lambda f: f["good_id"] != 0)
    r.step()
    out = r.step()
    assert out["proposed"] == 2 and len(out["accepted"]) == 1
    assert not r.ledger_of(5) and state(r)["business"]["employment"] == {"5": {"7": 1}}


def test_rejected_loan_keeps_principal_and_listings():
    w = world(holdings=[(3, 0, 9)])
    r = runner(w, orders({3: [ask(3, 0, 9, 0)], 4: [bid(4, 0, 9, 0)]}), admit=lambda _: False)
    assert r.step()["proposed"] == 1
    assert r.ledger_of(3)[0]["hold"] == 9 and not r.ledger_of(4)
    assert not state(r)["business"]["debts"] and len(state(r)["book"]["orders"]) == 2


def test_no_bank_loans():
    e = 1
    w = world(holdings=[(e, 0, 9)])
    r = runner(w, orders({e: [ask(e, 0, 9, 0)], 4: [bid(4, 0, 9, 0)]}))
    with pytest.raises(ValueError, match="银行|借贷"):
        r.step()
    assert_failed(r)


def test_last_declaration_precedes_layoffs_and_start():
    seen = []

    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 1:
            return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 1, 5)], 7: [ask(7, 1, 1, 5)]})(c, plan)
        seen.append(e)
        if e == 4:
            assert c.self_["employment"] == ((4, 6, 1), (4, 7, 1))
            return submit(c, plan, layoffs=2, production=[(8, 1)])
        if e == 6:
            assert c.self_["employment"] == ((4, 6, 1),)
        return plan, 1

    r = runner(world(holdings=[(4, 2, 2)]), decide)
    r.step()
    r.step()
    assert sorted(seen) == list(range(1, 9))
    assert not state(r)["business"]["employment"] and not state(r)["business"]["tasks"]
    assert r.ledger_of(4)[2]["hold"] == 2


def test_regular_completion_keeps_jobs_and_returns_inputs():
    w = world(holdings=[(4, 2, 2)], enterprises={4: ([2], 5), 5: ([], 5)}, recipes={8: ({2: 2}, {2: 2}, 1, 1)})

    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, production=[(8, 1)])
        return orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]})(c, plan)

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
    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, layoffs=1)
        return orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]})(c, plan)

    r = runner(world(holdings=[(4, 0, 20)], pay_period=3), decide)
    r.run(2)
    b = state(r)["business"]
    assert not b["employment"] and not b["debts"] and b["payroll"][0]["earned"] == 5
    r.run(4)
    assert r.ledger_of(6)[0]["hold"] == 5
    assert not state(r)["business"]["payroll"]


def test_policy_switch_does_not_drop_old_employment_or_debt():
    w = world(holdings=[(3, 0, 8)])
    r = runner(w, orders({3: [ask(3, 0, 8, 125000)], 4: [bid(4, 0, 8, 125000, 3, duration=2), bid(4, 1, 1, 5)],
                          6: [ask(6, 1, 1, 5)]}))
    r.step()
    switch_engine(r, dict(allocate=direct()), "2", allocate_mode=True)
    r.run(2)
    assert state(r)["business"]["employment"] == {"4": {"6": 1}}
    assert r.ledger_of(6)[0]["hold"] == 5
    assert r.ledger_of(3)[0]["hold"] == 3
    assert sum(d["outstanding"] for d in state(r)["business"]["debts"].values()) == 12


def test_missing_cash_duration_or_invalid_employment(make):
    for g in (0, 1):
        r = make(allocate=direct(Fill(3, 4, g, 1, 1)),
                 admit=lambda f: pytest.fail("非法方案不能进入准入"))
        with pytest.raises(ValueError, match="duration|allocate.*拟成交"):
            r.step()


def test_assigned_workers_cannot_be_laid_off():
    def decide(c, plan):
        if c.self_["entity_id"] == 4 and c.t > 1:
            if c.t == 2:
                return submit(c, plan, production=[(8, 1)])
            return submit(c, plan, layoffs=1)
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 1, 5)], 7: [ask(7, 1, 1, 5)]})(c, plan)

    r = runner(world(holdings=[(4, 2, 2)], recipes={8: ({2: 2}, {3: 3}, 2, 3)}), decide)
    r.run(2)
    before = state(r)
    assert r.step()["layoffs"] == [dict(entity_id=4, requested=1, actual=0)]
    after = state(r)
    for key in ("tasks", "employment"):
        assert after["business"][key] == before["business"][key]
    assert after["seq"] == before["seq"]


def test_bankrupt_workers_released_at_each_completion():
    w = world(holdings=[(4, 2, 6)], pay_period=3,
              recipes={8: ({2: 2}, {3: 3}, 1, 2), 9: ({2: 2}, {3: 1}, 1, 3)})

    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, production=[(8, 1), (9, 1)])
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 1, 5)], 7: [ask(7, 1, 1, 5)]})(c, plan)

    r = runner(w, decide, declare_bankruptcy=insolvent)
    r.run(3)
    assert state(r)["business"]["employment"] == {"4": {"6": 1, "7": 1}}
    r.step()
    assert r.ledger_of(4)[3]["hold"] == 3
    assert sum(state(r)["business"]["employment"]["4"].values()) == 1
    r.step()
    assert not state(r)["business"]["employment"]
    assert r.ledger_of(4)[3]["hold"] == 4
    r.step()  # 第 6 轮将两次完工前的工资全部入债
    assert sum(d["outstanding"] for d in state(r)["business"]["debts"].values()) == 35


def test_segmented_pay_with_different_enterprise_wages():
    w = world(enterprises={4: ([], 7), 5: ([], 12)}, pay_period=4, precision=2,
              holdings=[(4, 0, 100), (5, 0, 100)])
    observed = {}

    def decide(c, plan):
        e = c.self_["entity_id"]
        if e == 6:
            observed[c.t] = c.self_["income"]
        if c.t == 1:
            return orders({4: [bid(4, 1, 1, 7)], 6: [ask(6, 1, 1, 7)]})(c, plan)
        if c.t == 3:
            if e == 4:
                return submit(c, plan, layoffs=1)
            if e == 5:
                return submit(c, plan, [bid(5, 1, 1, 12)])
            if e == 6:
                return submit(c, plan, [ask(6, 1, 1, 12)])
        return plan, 1

    r = runner(w, decide)
    r.run(3)
    assert [(p["last"], p["earned"]) for p in state(r)["business"]["payroll"]] == [(3, 14), (3, 0)]
    r.step()
    assert observed[4] == 26 == r.ledger_of(6)[0]["hold"]
    assert state(r)["business"]["income"] == {"6": 26}
    assert r.ledger_of(4)[0]["hold"] == 86 and r.ledger_of(5)[0]["hold"] == 88
    r.run(4)
    assert observed[8] == 74


def test_unpaid_wages_are_not_posted_twice():
    w = world(holdings=[(4, 0, 2)], pay_period=2)
    r = runner(w, orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]}))
    r.run(3)
    b = state(r)["business"]
    assert r.defaults == []
    assert b["income"] == {"6": 2}
    assert b["next_debt"] == 1 and b["debts"]["0"]["outstanding"] == 3
    r.step()
    b = state(r)["business"]
    assert b["next_debt"] == 2 and b["debts"]["1"]["outstanding"] == 10


def test_actual_batches_constrained_by_materials_and_people():
    w = world(holdings=[(4, 2, 7)], recipes={8: ({2: 2}, {3: 3}, 0, 0), 9: ({}, {3: 1}, 1, 2)})

    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, production=[(8, 0), (8, 9), (9, 5), (9, 1)])
        return orders({4: [bid(4, 1, 1, 5)], 6: [ask(6, 1, 1, 5)]})(c, plan)
    r = runner(w, decide)
    r.run(2)
    assert r.ledger_of(4)[2]["hold"] == 1 and r.ledger_of(4)[3]["hold"] == 9
    task, = state(r)["business"]["tasks"]
    assert task["workers"] == task["batches"] == 1
    r.run(2)
    assert r.ledger_of(4)[3]["hold"] == 10
    r.engine.verify()


def test_multiple_inputs_and_immediate_worker_reuse():
    w = world(goods=[(2, [], 0), (3, [], 4), (9, [], 0)], initial_mi={2: 1, 3: 1, 9: 1},
              holdings=[(4, 2, 11), (4, 9, 5)], pay_period=10,
              recipes={8: ({2: 2, 9: 2}, {3: 3}, 1, 0), 9: ({2: 2}, {3: 1}, 1, 2)})

    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, production=[(8, 5), (8, 1), (9, 5)])
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 2, 5)]})(c, plan)

    r = runner(w, decide)
    r.run(2)
    assert [r.ledger_of(4)[g]["hold"] for g in (2, 9, 3)] == [3, 1, 6]
    task, = state(r)["business"]["tasks"]
    assert (task["recipe"], task["workers"], task["due"]) == (9, 2, 4)
    r.run(2)
    assert r.ledger_of(4)[3]["hold"] == 8
    assert state(r)["business"]["employment"] == {"4": {"6": 2}}
    r.engine.verify()


def test_multi_output_recipe_requires_all_permissions():
    w = world(recipes={8: ({}, {2: 1, 3: 2}, 1, 0)})
    r = runner(w, lambda c, plan: submit(c, plan, production=[(8, 1)]) if c.self_["entity_id"] == 4 else (plan, 1))
    with pytest.raises(ValueError, match="生产范围"):
        r.step()
    assert_failed(r)


def test_random_layoff_preserves_work_in_progress():
    def decide(c, plan):
        if c.self_["entity_id"] == 4:
            if c.t == 2:
                return submit(c, plan, production=[(8, 1)])
            if c.t == 3:
                return submit(c, plan, layoffs=1)
        return orders({4: [bid(4, 1, 2, 5)], 6: [ask(6, 1, 1, 5)], 7: [ask(7, 1, 1, 5)]})(c, plan)
    r = runner(world(holdings=[(4, 2, 2)], pay_period=4), decide)
    r.run(3)
    s = state(r)
    assert s["seq"] == 1 and len(s["business"]["employment"]["4"]) == 1
    assert s["business"]["tasks"][0]["workers"] == 1
    r.run(2)
    assert r.ledger_of(4)[3]["hold"] == 3
    assert sorted(d["outstanding"] for d in state(r)["business"]["debts"].values()) == [10, 15]


def test_cash_cannot_combine_lenders_or_split_a_loan():
    w = world(holdings=[(3, 0, 4), (5, 0, 4)])
    r = runner(w, orders({3: [ask(3, 0, 4, 0)], 5: [ask(5, 0, 4, 0)], 4: [bid(4, 0, 8, 0)]}),
               admit=lambda f: pytest.fail("不等额借款不得进入银行准入"))
    assert r.step()["proposed"] == 0
    assert [o["qty"] for o in state(r)["book"]["orders"]] == [4, 8, 4]
    assert not state(r)["business"]["debts"]


def test_cash_matching_skips_insufficient_candidate():
    w = world(holdings=[(3, 0, 12)])
    r = runner(w, orders({3: [ask(3, 0, 4, 0), ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0)]}))
    assert r.step()["proposed"] == 1
    assert r.ledger_of(4)[0]["hold"] == 8
    assert [o["qty"] for o in state(r)["book"]["orders"]] == [4]


def test_loan_and_debt_creation_are_atomic():
    w = world(holdings=[(3, 0, 8)])
    r = runner(w, orders({3: [ask(3, 0, 8, 0)], 4: [bid(4, 0, 8, 0)]}))
    s = state(r)
    s["business"]["next_debt"] = 2**64 - 1
    r.engine = type(r.engine).restore(json.dumps(s), r.policy, "1", False)
    with pytest.raises(ValueError, match="债务 ID 溢出"):
        r.step()
    assert_failed(r)


def test_same_household_headcount_changes_between_paydays():
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t in (1, 2):
            if e == 4:
                return submit(c, plan, [bid(4, 1, 1, 5)])
            if e == 6:
                return submit(c, plan, [ask(6, 1, 1, 5)])
        if c.t == 4 and e == 4:
            return submit(c, plan, layoffs=1)
        return plan, 1

    r = runner(world(holdings=[(4, 0, 100)], pay_period=5), decide)
    r.run(4)
    pay, = state(r)["business"]["payroll"]
    assert pay["earned"] == (1 + 2 * 2) * 5 and pay["last"] == 4
    r.step()
    assert r.ledger_of(6)[0]["hold"] == (1 + 2 * 2 + 1) * 5
    assert state(r)["business"]["income"] == {"6": 30}


def test_household_capacity_and_deposits_survive_resume(tmp_path):
    w = world(households={6: (1, 500), 7: (3, 800)}, holdings=[(4, 0, 100), (5, 0, 100)])

    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t == 1:
            return orders({7: [ask(7, 1, 2, 5)], 4: [bid(4, 1, 1, 5)],
                           5: [bid(5, 1, 1, 5)]})(c, plan)
        if c.t == 2:
            if e == 7:
                return submit(c, plan, [ask(7, 1, 2, 5)])
            if e == 4:
                return submit(c, plan, [bid(4, 1, 2, 5)])
        if c.t == 3 and e == 5:
            return submit(c, plan, layoffs=1)
        return plan, 1

    r = runner(w, decide)
    assert [r.ledger_of(h)[0]["hold"] for h in (6, 7)] == [500, 800]
    assert len(r.step()["accepted"]) == 2
    assert not r.step()["accepted"]
    assert state(r)["business"]["employment"] == {"4": {"7": 1}, "5": {"7": 1}}
    assert r.ledger_of(7)[0]["hold"] == 810
    copy = TickRunner.load(r.save(2, tmp_path / "families"), r.policy.functions, check=True, reports=True)
    assert copy.engine.snapshot() == r.engine.snapshot()
    assert len(copy.step()["accepted"]) == 1
    b = state(copy)["business"]
    assert b["employment"] == {"4": {"7": 3}}
    assert b["definition"]["households"] == {"6": [1, 500], "7": [3, 800]}


def test_recipe_workers_per_batch_and_snapshot(tmp_path):
    w = world(households={6: (5, 0), 7: (0, 0)}, holdings=[(4, 2, 10)],
              recipes={8: ({2: 2}, {3: 3}, 2, 3)})

    def decide(c, plan):
        if c.t == 2 and c.self_["entity_id"] == 4:
            return submit(c, plan, production=[(8, 4)])
        return orders({4: [bid(4, 1, 5, 5)], 6: [ask(6, 1, 5, 5)]})(c, plan)

    r = runner(w, decide)
    r.run(2)
    s = state(r)
    task, = s["business"]["tasks"]
    assert (task["batches"], task["workers"], task["due"]) == (2, 4, 5)
    assert r.ledger_of(4)[2]["hold"] == 6
    task["workers"] = 3
    path = tmp_path / "bad"
    path.write_text(json.dumps(s))
    with pytest.raises(ValueError, match="用工"):
        TickRunner.load(path, r.policy.functions)
    r.run(3)
    assert r.ledger_of(4)[3]["hold"] == 6


@pytest.mark.parametrize("later", [False, True])
def test_cash_seller_splits_across_buyers(later):
    calls = []

    def decide(c, plan):
        t, e = c.t, c.self_["entity_id"]
        if (t, e) == (1, 3):
            return submit(c, plan, [Listing(0, 12000, 90, 120, 4, seller_id=3, duration=10)])
        if (t, e) == (1, 4):
            return submit(c, plan, [Listing(0, 10000, 100, 150, 6, buyer_id=4, duration=10)])
        if (t, e) == (1 + later, 5):
            return submit(c, plan, [Listing(0, 2000, 95, 110, 5, buyer_id=5, duration=5)])
        return plan, 1

    def quote(buyer, seller, lo, hi):
        assert seller["seller_id"] == 3 and "ledger" not in seller
        with pytest.raises(TypeError):
            buyer["min_rate"] = 0
        calls.append(buyer["buyer_id"])
        return lo if len(calls) == 1 else hi

    r = runner(world(holdings=[(3, 0, 12000)], precision=2), decide, market=lambda: sample_market(quote=quote))
    r.step()
    if later:
        o, = state(r)["book"]["orders"]
        assert (o["qty"], o["duration"], o["deleted_at"], o["price_min"]) == (2000, 10, 4, 90)
        r.step()
    assert calls == [4, 5] and not state(r)["book"]["orders"]
    a, b = state(r)["business"]["debts"].values()
    assert (a["due"], a["outstanding"]) == (11, 10010)
    assert (b["due"], b["outstanding"]) == (6 + later, 2001)


@pytest.mark.parametrize("rate,duration,qty", [(9, 1, 4), (10, 3, 4), (10, 1, 5)])
def test_unmatched_cash_never_calls_lending(rate, duration, qty):
    r = runner(world(), orders({3: [Listing(0, 4, 10, 20, 5, seller_id=3, duration=2)],
                                4: [bid(4, 0, qty, rate, duration=duration)]}),
               lending=lambda *_: pytest.fail("不匹配"))
    assert not r.step()["proposed"]


@pytest.mark.parametrize("bad", [None, (-1, 2), (3, 2), (True, 2), (1, 0), 0.5])
@pytest.mark.parametrize("good", [0, 2])
def test_invalid_market_price_stop_run(bad, good):
    r = runner(world(), orders({3: [ask(3, good, 1, 1)], 4: [bid(4, good, 1, 1)]}),
               market=lambda: sample_market(quote=lambda *_: bad))
    with pytest.raises(ValueError):
        r.step()
    assert_failed(r)


def test_market_rate_before_rejection_and_midpoint():
    calls = []
    group = {3: [Listing(0, 3, 1, 4, 4, seller_id=3, duration=2)],
             4: [Listing(0, 3, 3, 5, 4, buyer_id=4, duration=2)]}
    r = runner(world(), orders(group), market=lambda: sample_market(quote=lambda *_: calls.append("rate") or 4),
               admit=lambda f: calls.append(f["price"]) or False)
    assert not r.step()["accepted"] and calls == ["rate", 4]
    r = runner(world(holdings=[(3, 0, 3)]), orders(group))
    assert r.step()["accepted"][0]["price"] == 4


@pytest.mark.parametrize("duration,rate", [(2**32-1, 0), (1, 1), (10, 2**63-1)])
def test_loan_overflow_is_atomic(duration, rate):
    qty = 2**63 - 1
    r = runner(world(holdings=[(3, 0, qty)]), orders({
        3: [Listing(0, qty, rate, rate, 3, seller_id=3, duration=duration)],
        4: [bid(4, 0, qty, rate, duration=duration)]}))
    with pytest.raises(ValueError, match="溢出"):
        r.step()
    assert_failed(r)


def test_resume_partial_loan_without_repricing(tmp_path):
    def decide(c, plan):
        e = c.self_["entity_id"]
        if (c.t, e) == (1, 3):
            return submit(c, plan, [Listing(0, 12, 10, 10, 8, seller_id=3, duration=4)])
        if (c.t, e) in ((1, 4), (3, 5)):
            return submit(c, plan, [bid(e, 0, 6, 10, duration=1)])
        return plan, 1

    policy = dict(market=sample_market, decide=decide, admit=lambda f: True,
                  order_debts=lambda debts: [(d.id, min(2, d.cash, d.outstanding)) for d in debts])
    r = TickRunner(world(holdings=[(3, 0, 12)], rate_precision=2), policy, mode="market", runtime="hot", reports=True)
    r.run(2)
    saved = r.save(2, tmp_path / "partial")
    s = state(r)
    assert s["business"]["debts"]["0"]["outstanding"] == 5
    order, = s["book"]["orders"]
    assert (order["duration"], order["qty"], order["deleted_at"]) == (4, 6, 8)
    other = TickRunner.load(saved, policy, reports=True)
    assert other.run(6) == r.run(6)
    assert other.engine.snapshot() == r.engine.snapshot()
    assert [row["outstanding"] for row in state(other)["business"]["debts"].values()] == [1, 1]
    order["duration"] = 0
    saved.write_text(json.dumps(s), encoding="utf8")
    with pytest.raises(ValueError):
        TickRunner.load(saved, policy)
