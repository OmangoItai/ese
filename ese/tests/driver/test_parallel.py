"""场景 2、4。通过同一轮内的回调同步验证重叠，超时只作死锁保护。"""
from threading import Barrier, Event

import pytest
from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.business import ask, bid, state
from tools.fixtures.business import world
from driver.tick_runner import Fill, RegulateDecl, TickRunner


def test_parallel_decisions_isolate_plans_and_merge_after_clearing():
    def simulate(completion_order):
        together = Barrier(3, timeout=10)
        checked = Barrier(2, timeout=10)
        done = Event()
        batches, finished, prices = {}, [], []

        def group(subjects, plan):
            key = min(subjects)
            seller, buyer = (3, 4) if key == 3 else (8, 5)
            if kernel.tick == 1:
                plan.goods[1].append(Fill(seller, buyer, 3, 1, 1))
                if key == 3:
                    plan.goods[2].append(Fill(3, 4, 2, 1, 1))
                return plan, 1

            # 两笔旧单均已交付，本轮新政策尚未生效。
            assert subjects[buyer]["ledger"][3]["hold"] == 1
            assert not subjects[seller]["orders"] and kernel.gov["round"] == 1
            batch = batches[key] = plan.goods[2]
            assert [row["price"] for row in batch] == ([1] if key == 3 else [])
            for price in ([3, 2] if key == 3 else [4]):
                batch.append(Fill(seller, buyer, 2, 1, price))
            plan.goods_orders[2].append(ask(3, 2, 1, 6) if key == 3 else bid(5, 2, 1, 6))
            together.wait()
            foreign = batches[5 if key == 3 else 3]
            with pytest.raises(PermissionError):
                foreign.query()
            with pytest.raises(PermissionError):
                foreign.clear()
            checked.wait()
            if key != completion_order[0]:
                assert done.wait(10)
            finished.append(key)
            done.set()
            return plan, 30

        def regulate():
            if kernel.tick == 2:
                together.wait()
                assert kernel.gov["round"] == 1
                finished.append("gov")
            return RegulateDecl(gov_next={"round": kernel.tick})

        def market():
            goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
            if kernel.tick == 2:
                assert [v for v in finished if v != "gov"] == completion_order
                assert finished.count("gov") == 1
                assert [o["order_id"] for o in goods] == [2, 3]
                assert goods[0]["seller_id"] == 3
            return sample_market(goods, loans, labor)

        w = world(goods=[(2, [], 0), (3, [], 1)], labels={3: [1], 4: [1], 5: [2], 8: [2]},
                  holdings=[(3, 2, 4), (3, 3, 1), (8, 2, 1), (8, 3, 1), (4, 0, 20), (5, 0, 20)])
        scopes = [decide(labels=[label], mode="once")(group) for label in (2, 1)]
        r = TickRunner(w, dict(decide=scopes, priority={1: 1, 2: 2}, regulate=regulate, market=market,
                               admit=lambda f: prices.append(f["price"]) or True), mode="market", runtime="hot")
        r.step()
        report = r.engine.run_tick()
        assert prices == [1, 1, 1, 3, 2, 4, 6]
        assert report["cleared_past"] == [0, 1] and report["cleared_now"] == list(range(4, 9))
        assert state(r)["gov"] == {"round": 2}
        for batch in batches.values():
            with pytest.raises(RuntimeError, match="失效"):
                batch.query()
        return report, r.engine.snapshot()

    assert simulate([5, 3]) == simulate([3, 5])


@pytest.mark.parametrize("failure", ["decide", "regulate"])
def test_failed_parallel_decision_restarts_from_initial_world(failure):
    together = Barrier(3, timeout=10)
    calls, markets = [], []
    failing = True

    @decide(labels=[1])
    def each(me, plan):
        entity = me["entity_id"]
        calls.append(entity)
        assert not plan.production.ticks()
        plan.production[2].append(entity_id=entity, recipe=8, batches=1)
        plan.goods_orders[1].append(ask(entity, 3, 1, 1))
        together.wait()
        if failing and entity == 5 and failure == "decide":
            raise RuntimeError("decide")
        return plan, 30

    def regulate():
        if kernel.tick == 1:
            together.wait()
            if failing and failure == "regulate":
                raise RuntimeError("regulate")
        return RegulateDecl()

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        markets.append([o["order_id"] for o in goods])
        return [], [], []

    w = world(labels={4: [1], 5: [1]}, recipes={8: ({}, {3: 1}, 0, 0)})
    policy = dict(decide=each, regulate=regulate, market=market)
    r = TickRunner(w, policy, mode="market", runtime="hot")
    with pytest.raises(RuntimeError, match=failure):
        r.step()
    assert not markets
    assert_failed(r)
    failing = False
    r = TickRunner(w, policy, mode="market", runtime="hot")
    r.run(2)
    assert sorted(calls[:2]) == sorted(calls[2:]) == [4, 5]
    assert markets == [[0, 1], [0, 1]]
    assert r.ledger_of(4)[3]["hold"] == r.ledger_of(5)[3]["hold"] == 1


@pytest.mark.parametrize("failure", [0, 1])
def test_market_employment_overlaps_goods_and_can_fail_after_delivery(failure, tmp_path):
    together = Barrier(2, timeout=10)
    delivered = Event()
    failing = True
    calls = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        calls.append(kernel.tick)
        plan.employment[1].append(Fill(6, 4, 1, 2, 5))
        plan.layoffs[2].append(entity_id=4, count=1)
        plan.production[2].append(entity_id=4, recipe=8, batches=1)
        for queue, seller, good, price in [(plan.loan_orders, 3, 0, 0),
                                           (plan.goods_orders, 3, 2, 1)]:
            queue[2].append(ask(seller, good, 2, price))
            queue[2].append(bid(4, good, 2, price))
        plan.labor_orders[2].append(ask(6, 1, 3, 5))
        for _ in range(2):
            plan.labor_orders[2].append(bid(4, 1, 1, 5))
        return plan, 30

    def admit(fill):
        good = fill["good_id"]
        assert kernel.tick == 2
        if good == 0:
            if failing and failure == 0:
                raise RuntimeError("借贷")
        elif good == 2:
            together.wait()
        elif not delivered.is_set():
            together.wait()
            assert delivered.wait(10)
            if failing and failure == 1:
                raise RuntimeError("雇佣")
        return True

    def order_due(orders):
        if orders:
            delivered.set()
        return [o.order_id for o in orders]

    w = world(labels={e: [1] for e in (3, 4, 6)}, holdings=[(3, 0, 2), (3, 2, 2)],
              recipes={8: ({2: 2}, {3: 3}, 2, 0)}, pay_period=10)
    r = TickRunner(w, dict(decide=group, market=sample_market, admit=admit, order_due=order_due), mode="market", runtime="hot")
    r.step()
    saved = r.save(1, tmp_path / "start")
    with pytest.raises(RuntimeError, match="借贷" if failure == 0 else "雇佣"):
        r.step()
    assert_failed(r)
    delivered.clear()
    failing = False
    r = TickRunner.load(saved, r.policy.functions, reports=True)
    report = r.step()
    assert calls == [1] and report["cleared_now"] == [7]
    assert report["layoffs"] == [dict(entity_id=4, requested=1, actual=1)]
    assert report["proposed"] == 4 and len(report["accepted"]) == 3
    assert r.ledger_of(4)[3]["hold"] == 3
    after = state(r)
    assert after["seq"] == 1
    assert after["business"]["employment"] == {"4": {"6": 2}}
    assert [(o["order_id"], o["qty"]) for o in after["book"]["orders"]] == [(4, 2), (6, 1)]
    r.engine.verify()
