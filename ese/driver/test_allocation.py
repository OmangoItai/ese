from market_fixture import sample_market, switch_engine
import json
import pytest

from failure_fixture import assert_failed

from ese_driver import decide, kernel, ledger, replay
from tick_runner import Fill, Listing, RegulateDecl, TickRunner


def direct(*fills):
    """为逐轮直接成交测试构造 allocate 策略。"""
    def allocate():
        plan = kernel.plan
        for fill in fills:
            good = fill.get("good_id") if isinstance(fill, dict) else None
            queue = {0: plan.loans, 1: plan.employment}.get(good, plan.goods)
            queue[kernel.tick].append(fill)
        return 1

    return allocate


def forbidden(*args):
    pytest.fail("allocate 模式不应走 market 路径")


def test_allocate_only_reads_lagged_mi_and_preserves_order(make):
    views, seen = [], []

    def allocate():
        plan = kernel.plan
        mi = kernel.mi
        with pytest.raises(TypeError):
            mi[71] = 0
        views.append(dict(mi))
        if mi == {71: 1}:
            for price in (12, 10, 11):
                plan.goods[kernel.tick].append(Fill(3, 4, 71, 1, price))
        return 1

    def admit(f):
        assert set(f) == {"seller_id", "buyer_id", "good_id", "qty", "price"}
        seen.append(f["price"])
        return f["price"] != 10

    runner = make(allocate=allocate, admit=admit,
                  market=forbidden, pricing=forbidden, duration=0)
    first, second = runner.run(2)
    assert seen == [12, 10, 11]
    assert [x["price"] for x in first["accepted"]] == [12, 11]
    assert first["cleared_now"] == [0, 1]
    assert second["proposed"] == 0
    assert len(views) == 2 and views[0] == {71: 1} and views[1][71] in (10, 11, 12)
    assert runner.ledger_of(4)[0]["hold"] == 177
    runner.engine.verify()


@pytest.mark.parametrize("bad", [
    None, (), {}, [None], [dict(ask_order=1, bid_order=2, **Fill(3, 4, 71, 1, 5))],
    [Fill(0, 4, 71, 1, 5)], [Fill(3, 6, 71, 1, 5)], [Fill(3, 4, 0, 1, 5)],
    [Fill(3, 4, 72, 1, 5)], [Fill(3, 4, 71, 0, 5)], [Fill(3, 4, 71, True, 5)],
    [Fill(3, 4, 71, 1, -1)], [Fill(3, 4, 71, 2**62, 3)],
    [Fill(3, 4, 71, 1, 5), {}],
])
def test_invalid_plan_aborts_before_admission(make, bad):
    allocate = direct(*bad) if isinstance(bad, list) else lambda: bad
    r = make(allocate=allocate, admit=forbidden)
    with pytest.raises(ValueError):
        r.step()
    assert_failed(r)


def test_switch_releases_only_unfilled_remainder(make, tmp_path):
    def decide(c, plan):
        e = c.self_["entity_id"]
        if c.t != 1 or e not in (3, 4):
            return plan, 1
        side = {"seller_id": 3} if e == 3 else {"buyer_id": 4}
        plan.goods_orders[1].append(Listing(71, 10 if e == 3 else 5, 10, 10, 8, **side))
        price = 30 if e == 3 else 1
        plan.goods_orders[1].append(Listing(71, 1, price, price, 8, **side))
        return plan, 1

    log = tmp_path / "moves"
    r = make(decide=decide, log=log, duration=2)
    market = r.policy.functions
    before = r.engine.snapshot()
    order = r.step()["accepted"][0]["order_id"]
    allocate_policy = dict(allocate=direct(), kind=str)
    switch_engine(r, allocate_policy, "2", allocate_mode=True)
    assert replay(log, before) == ledger(r.engine.snapshot())
    r.mount(allocate_policy, "2")
    assert r.step()["expired"] == 0
    assert r.step()["cleared_past"] == [order]
    assert r.ledger_of(3)[71]["hold"] == 15
    assert r.ledger_of(4)[0]["hold"] == 150
    assert r.ledger_of(4)[71]["hold"] == 5
    switch_engine(r, dict(market, market=lambda: ([], [], []) if not any((kernel.orders.goods, kernel.orders.loans, kernel.orders.labor)) else forbidden()), "3", allocate_mode=False)
    assert r.step()["proposed"] == 0
    assert replay(log, before) == ledger(r.engine.snapshot())


def test_allocate_insufficient_funds_restore_and_resume(make, tmp_path):
    def allocate():
        plan = kernel.plan
        if not kernel.mi or kernel.mi == {71: 1}:
            plan.goods[kernel.tick].append(Fill(3, 4, 71, 5, 10))
        return 1

    policies = dict(allocate=allocate,
                    regulate=lambda c: RegulateDecl((1, 10)), admit=lambda f: True)
    r = make(duration=2, holdings=[(3, 71, 6), (4, 0, 70), (1, 71, 2), (1, 0, 10)],
             **policies)
    r.run(2)
    assert not r.step()["accepted"]
    path = r.save(3, tmp_path / "allocate")
    with pytest.raises(ValueError):
        TickRunner.load(path, dict(market=sample_market))
    loaded = TickRunner.load(path, policies)
    assert loaded.save(3, tmp_path / "again").read_bytes() == path.read_bytes()
    r.run(2)
    assert r.ledger_of(3)[0]["hold"] == 50
    assert r.ledger_of(4)[71]["hold"] == 5
    assert not r.ledger_of(2)
    assert TickRunner.resume(path, 5, policies, check=True).engine.snapshot() == r.engine.snapshot()


def test_unmount_restores_market_matching(make):
    r = make(allocate=direct())
    market = make().policy.functions
    with pytest.raises(ValueError):
        r.mount(dict(market, allocate=None), "bad")
    switch_engine(r, market, "1", allocate_mode=False)
    baseline = make()
    assert r.run(3) == baseline.run(3)
    assert r.engine.snapshot() == baseline.engine.snapshot()


def test_allocate_fills_use_queues_and_preserve_same_kind_order():
    w = dict(n_entities=6, initial_mi={71: 1}, household_count=1, households={5: (1, 0)}, bank_id=1, government_id=2, labels={},
             entity_kinds=["Sink", "Bank", "Government", "Enterprise", "Enterprise", "Household"],
             enterprises={3: ([], 0), 4: ([], 7)}, goods=[(71, [], 2)], recipes={}, precision=0, rate_precision=6,
             pay_period=2, tax_ratio=(0, 1), holdings=[(3, 71, 2), (4, 0, 30)])
    calls, seen = [], []

    def allocate():
        plan = kernel.plan
        calls.append(dict(kernel.mi))
        plan.goods[1].append(Fill(3, 4, 71, 1, 5))
        plan.employment[1].append(Fill(5, 4, 1, 1, 0))
        plan.goods[1].append(Fill(3, 4, 71, 1, 6))
        return 1

    def admit(f):
        seen.append((f["good_id"], f["price"]))
        return True

    r = TickRunner(w, dict(allocate=allocate, admit=admit, pricing=forbidden, market=forbidden), mode="allocate", runtime="hot", reports=True)
    assert len(r.step()["accepted"]) == 3
    # 跨类别按队列执行；两个商品 Fill 仍保持方案内的相对顺序。
    assert seen == [(71, 5), (71, 6)] and calls == [{71: 1}]
    switch_engine(r, dict(market=sample_market, admit=admit), "market", allocate_mode=False)
    r.run(2)
    assert r.ledger_of(4)[71]["hold"] == 2
    assert r.ledger_of(5)[0]["hold"] == 7
    r.engine.verify()


def test_allocate_invalid_last_job_prevents_all_admission(make):
    r = make(allocate=direct(Fill(3, 4, 71, 1, 5), Fill(3, 4, 1, 1, 1)), admit=forbidden)
    with pytest.raises(ValueError, match="allocate.*拟成交"):
        r.step()
    assert_failed(r)


@pytest.mark.parametrize("term", [None, 0, -1, True, 1.5, 2**32, 2**32-1])
def test_invalid_final_cash_precedes_admit(make, term):
    r = make(allocate=direct(Fill(3, 4, 71, 1, 5), Fill(3, 4, 0, 1, 5, term)), admit=forbidden)
    with pytest.raises(ValueError, match="duration|allocate"):
        r.step()
    assert_failed(r)


def test_allocate_plan_next_tick_and_three_kinds():
    w = dict(n_entities=6, initial_mi={71: 1, 72: 1}, household_count=1, households={5: (2, 0)},
             entity_kinds=["Sink", "Bank", "Government", "Enterprise", "Enterprise", "Household"],
             bank_id=1, government_id=2, labels={}, enterprises={3: ([], 0), 4: ([72], 7)},
             goods=[(71, [], 0), (72, [], 1)], recipes={8: ({71: 1}, {72: 2}, 1, 0)},
             precision=0, rate_precision=2, pay_period=4, tax_ratio=(0, 1),
             holdings=[(3, 71, 2), (3, 0, 30)])
    events = []

    def allocate():
        plan = kernel.plan
        events.append(("allocate", kernel.tick))
        plan.loans[1].append(Fill(3, 4, 0, 30, 5, 3))
        plan.employment[1].append(Fill(5, 4, 1, 2, 0))
        plan.goods[1].append(Fill(3, 4, 71, 2, 5))
        plan.layoffs[2].append(entity_id=4, count=1)
        plan.production[2].append(entity_id=4, recipe=8, batches=2)
        return 30

    def admit(f):
        events.append(f["good_id"])
        return True

    r = TickRunner(w, dict(allocate=allocate, admit=admit, pricing=forbidden,
                           lending=forbidden, market=forbidden), mode="allocate", runtime="hot", reports=True)
    assert len(r.step()["accepted"]) == 3
    assert r.ledger_of(4)[71]["hold"] == 2 and r.ledger_of(4)[0]["hold"] == 20
    assert 72 not in r.ledger_of(4)
    r.step()
    assert events == [("allocate", 1), 71]
    assert r.ledger_of(4)[71]["hold"] == 1 and r.ledger_of(4)[72]["hold"] == 2
    saved = json.loads(r.engine.snapshot())
    assert not saved["book"]["orders"]
    assert saved["business"]["employment"] == {"4": {"5": 1}}
    debt = saved["business"]["debts"]["0"]
    assert (debt["due"], debt["outstanding"]) == (4, 34)
    switch_engine(r, dict(market=sample_market), "market", allocate_mode=False)
    r.run(2)
    assert r.ledger_of(3)[0]["hold"] == 30
    r.engine.verify()


@pytest.mark.parametrize("clear", [False, True])
@pytest.mark.parametrize("approved", [False, True])
def test_direct_fill_never_consumes_a_declaration(make, clear, approved):
    @decide(entity_id=3)
    def declare(me, plan):
        plan.goods_orders[1].add(Listing(71, 100, 0, 0, 9, seller_id=3))
        return plan, 30

    def allocate():
        order, = kernel.orders.goods
        assert (order["quantity"], order["min_price"], order["max_price"]) == (100, 0, 0)
        kernel.plan.goods[1].add(Fill(3, 4, 71, 60, 10))
        if clear:
            kernel.orders.clear()
            assert kernel.orders.goods[0] is order
        return 30

    def admit(fill):
        assert dict(fill) == Fill(3, 4, 71, 60, 10)
        assert len(kernel.orders.goods) == int(not clear)
        return approved

    r = make(duration=0, holdings=[(3, 71, 100), (4, 0, 600)], decide=declare,
             allocate=allocate, market=forbidden, pricing=forbidden, lending=forbidden, admit=admit)
    first, second = r.run(2)
    assert [f["qty"] for f in first["accepted"]] == ([60] if approved else [])
    assert not second["proposed"]
    assert [o["qty"] for o in json.loads(r.engine.snapshot())["book"]["orders"]] == ([] if clear else [100])
    assert r.ledger_of(3)[71]["hold"] == (40 if approved else 100)


@pytest.mark.parametrize("fault", ["interval", "last", "callback", "admit"])
def test_failed_clear_replays_from_unchanged_checkpoint(make, tmp_path, fault):
    @decide(entity_id=3)
    def declare(me, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].add(Listing(71, 10, 1, 2, 8, seller_id=3))
            return plan, 1
        plan.cancels[4].add(entity_id=3, order_id=0)
        return plan, 30

    def allocate():
        if kernel.tick == 1:
            return 2
        assert len(kernel.orders.goods) == 1
        kernel.orders.clear()
        kernel.plan.goods[3].add(Fill(3, 4, 71, 1, 1))
        if fault == "callback":
            raise RuntimeError("allocation interrupted")
        if fault == "last":
            kernel.plan.goods[4].add(Fill(3, 4, 71, 0, 1))
        return 0 if fault == "interval" else 30

    def admit(fill):
        assert not kernel.orders.goods
        if fault == "admit":
            raise RuntimeError("admission interrupted")
        return True

    r = make(allocate=allocate, decide=declare, admit=admit, duration=0, log=tmp_path / "moves")
    r.run(2)
    checkpoint = r.save(2, tmp_path / "day2")
    before = checkpoint.read_bytes()
    assert json.loads(before)["schedule"]["requests"]["4"]["cancels"] == [[3, 0]]
    with pytest.raises(RuntimeError if fault in ("callback", "admit") else ValueError):
        r.step()
    assert_failed(r)
    assert checkpoint.read_bytes() == before
    assert not r.log.exists() or not r.log.read_bytes()
    fault = None
    replayed = TickRunner.load(checkpoint, r.policy.functions, reports=True)
    assert replayed.engine.snapshot().encode() == before
    assert len(replayed.step()["accepted"]) == 1
    after = json.loads(replayed.engine.snapshot())
    assert not after["book"]["orders"] and not after["schedule"]["requests"]
