from ese_fixtures.market_fixture import sample_market
import json
from hashlib import sha256

import pytest

from driver.ese_driver import decide, kernel, ledger, replay
from ese_fixtures.business import append_all, ask, model, state, submit
from driver.tick_runner import Fill, Listing, RegulateDecl, TickRunner


def test_restore_after_listing_expiry_and_last_member_bankruptcy(tmp_path):
    calls = []

    @decide(entity_id=3)
    def seller(me, plan):
        calls.append(kernel.tick)
        if kernel.tick == 1:
            plan.goods_orders[1].append(Listing(2, 1, 1, 1, 3, seller_id=3))
            return plan, 1
        if kernel.tick == 2:
            plan.cancels[5].append(entity_id=3, order_id=0)
            plan.goods_orders[4].append(ask(3, 2, 1, 2))
            return plan, 2
        assert plan.cancels[5].query()[0]["order_id"] == 0
        return plan, 30

    @decide(entity_id=4)
    def firm(me, plan):
        assert kernel.tick == 1
        plan.production[5].append(entity_id=4, recipe=8, batches=1)
        return plan, 1

    policies = dict(decide=[firm, seller], market=sample_market,
                    declare_bankruptcy=lambda states: [4] if kernel.tick == 2 else [])
    r = TickRunner(model(), policies, mode="market", runtime="hot")
    r.run(3)
    saved = r.save(3, tmp_path / "expired")
    r = TickRunner.load(saved, policies)
    assert r.engine.snapshot().encode() == saved.read_bytes()
    assert not state(r)["schedule"]["queues"]
    r.run(2)
    assert calls == [1, 2, 4]
    assert [o["order_id"] for o in state(r)["book"]["orders"]] == [1]
    assert not state(r)["schedule"]["requests"]


@pytest.mark.parametrize("fields", [
    {}, {"mode": None}, {"mode": False}, {"mode": 0}, {"mode": "other"},
    {"mode": ["market"]}, {"mode": {"market": None}},
])
def test_restore_requires_explicit_mode(make, tmp_path, fields):
    runner = make()
    runner.step()
    archive = state(runner)
    assert archive["mode"] == "market"
    del archive["mode"]
    archive.update(fields)
    saved = tmp_path / "invalid-mode"
    saved.write_text(json.dumps(archive), encoding="utf8")
    with pytest.raises(ValueError, match="mode"):
        TickRunner.load(saved, runner.policy.functions)


@pytest.mark.parametrize("path,value", [
    (("scopes", 0), [3, 3]),
    (("next_decision",), []),
    (("next_decision", 0), 2),
    (("next_allocation",), 4),
    (("schedule", "queues", "4", "loans", 0, "duration"), 0),
    (("schedule", "queues", "4", "employment", 0, "price"), 6),
    (("schedule", "queues", "4", "goods", 0, "good_id"), 1),
    (("schedule", "queues", "4", "goods", 0, "buyer_id"), 9),
    (("schedule", "queues", "4", "production", 0, 1), 99),
    (("schedule", "queues", "4", "layoffs", 0, 1), -1),
    (("schedule", "requests", "4", "listings", 0, "deleted_at"), 4),
    (("schedule", "requests", "4", "listings", 0, "seller_id"), 9),
    (("schedule", "requests", "4", "listings", 0, "order_id"), 1),
    (("schedule", "requests", "4", "cancels", 0), [4, 0]),
    (("schedule", "requests", "4", "cancels", 0), [3, 1]),
])
def test_restore_rejects_inconsistent_schedule(tmp_path, path, value):
    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        if kernel.tick == 1:
            plan.goods_orders[1].append(ask(3, 2, 1, 1))
        else:
            append_all(plan, 4)
            plan.goods_orders[4].append(ask(3, 2, 1, 2))
            plan.cancels[4].append(entity_id=3, order_id=0)
        return plan, 1

    policies = dict(decide=group, market=sample_market)
    r = TickRunner(model(), policies, mode="market", runtime="hot")
    r.run(2)
    saved = r.save(2, tmp_path / "schedule")
    assert TickRunner.load(saved, policies).engine.snapshot() == r.engine.snapshot()
    archive = target = state(r)
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    saved.write_text(json.dumps(archive), encoding="utf8")
    with pytest.raises(ValueError):
        TickRunner.load(saved, policies)


@pytest.mark.parametrize("issue", ["past", "missing", "due", "expired_request"])
def test_restore_rejects_invalid_allocate_schedule(tmp_path, issue):
    def allocate():
        plan = kernel.plan
        append_all(plan, 4)
        return 30

    policies = dict(allocate=allocate)
    r = TickRunner(model(), policies, mode="allocate", runtime="hot")
    r.step()
    archive = state(r)
    schedule = archive["schedule"]
    if issue == "past":
        schedule["queues"]["1"] = schedule["queues"].pop("4")
    elif issue == "missing":
        del archive["schedule"]
    elif issue == "due":
        archive["next_allocation"] = 1
    else:
        schedule["requests"]["4"] = dict(listings=[ask(3, 2, 1, 1) | dict(buyer_id=0, deleted_at=4)], cancels=[])
    saved = tmp_path / "allocate"
    saved.write_text(json.dumps(archive), encoding="utf8")
    with pytest.raises(ValueError):
        TickRunner.load(saved, policies)


@pytest.mark.parametrize("log_enabled", [True, False])
def test_save_with_pending_orders(make, tmp_path, log_enabled):
    r = make(duration=3, log=tmp_path/"moves" if log_enabled else None)
    r.step()
    a = r.save(1, tmp_path/"a")
    strategies = r.policy.functions
    restored = TickRunner.load(a, strategies)
    b = restored.save(1, tmp_path/"b")
    assert a.read_bytes() == b.read_bytes()
    r.run(4)
    other = TickRunner.resume(a, 5, strategies)
    assert other.engine.snapshot() == r.engine.snapshot()
    changed = TickRunner.load(a, strategies, version="other")
    assert changed.tick == 2 and changed.version == "other"

@pytest.mark.parametrize("mode", ["negative", "tax"])
def test_invalid_archive_rejected(make, tmp_path, mode):
    r = make()
    r.step()
    state = json.loads(r.engine.snapshot())
    if mode == "negative":
        row = state["ledger"]["rows"][3][0]["bal"]
        row[0] += row[1]+1
        row[1] = -1
    else:
        state["tax"] = [1,0]
    path = tmp_path/"invalid"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError):
        TickRunner.load(path, r.policy.functions)


def test_subject_cannot_consume_world_randomness(make, tmp_path):

    def decide(c, plan):
        assert not hasattr(c, "noise")
        return plan, 1
    decide.prng_use = True
    r = make(decide={"entities": {3: decide}})
    r.step()
    save = r.save(1, tmp_path / "rng")
    resumed = TickRunner.resume(save, 2, r.policy.functions)
    assert json.loads(resumed.engine.snapshot())["seq"] == 0
    trading = make()
    trading.step()
    assert json.loads(trading.engine.snapshot())["seq"] == 0


@pytest.mark.parametrize("issue", ["old_version", "missing_definition", "id", "created",
                                   "buyer", "settled", "catalogue", "duration", "rate_precision"])
def test_invalid_checkpoint_rejected_before_resume(make, tmp_path, issue):
    runner = make(duration=3)
    runner.step()
    state = json.loads(runner.engine.snapshot())
    order, = state["book"]["orders"]
    if issue == "old_version":
        state["version"] -= 1
        del state["business"]["definition"]
    elif issue == "missing_definition":
        del state["business"]["definition"]
    elif issue == "rate_precision":
        del state["business"]["definition"]["rate_precision"]
    elif issue == "duration":
        order["duration"] += 1
    elif issue == "id":
        state["book"]["next_id"] = order["order_id"]
    elif issue == "created":
        order["created_at"] = state["tick"]
    elif issue == "buyer":
        order["buyer_id"] = len(state["ledger"]["rows"])
    elif issue == "settled":
        state["ledger"]["settled_count"].pop()
    else:
        state["book"]["catalogue"]["goods_by_label"].clear()
    path = tmp_path / "invalid"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError, match="版本" if issue == "old_version" else None):
        TickRunner.load(path, runner.policy.functions)


def tick_trace(runner, count):
    trace = []
    for _ in range(count):
        report = runner.step()
        runner.engine.verify()
        snapshot = runner.engine.snapshot().encode()
        s = json.loads(snapshot)
        trace.append((report, s["book"]["next_id"], s["business"]["next_debt"],
                      s["seed"], s["seq"], sha256(snapshot).digest()))
    return trace


@pytest.mark.parametrize("allocate_mode", [False, True])
def test_hundred_ticks_match_resume_with_and_without_logging(tmp_path, allocate_mode):
    world = dict(n_entities=10, bank_id=1, government_id=2, labels={4: [9]},
                 goods=[(2, [], 0), (3, [], 10)],
                 holdings=[(3, 0, 100), (4, 0, 5000), (4, 2, 100), (5, 3, 100), (8, 0, 500)],
                 enterprises={3: ([], 0), 4: ([3], 5), 5: ([], 0), 8: ([], 0), 9: ([3], 5)},
                 initial_mi={2: 1, 3: 1},
                 entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3 + ["Household"] * 2 + ["Enterprise"] * 2,
                 household_count=2, households={6: (2, 500), 7: (1, 800)},
                 recipes={8: ({2: 100}, {3: 300}, 1, 13)}, pay_period=40, precision=2, rate_precision=6,
                 tax_ratio=(1, 5))
    plans = {
        (1, 3): dict(listings=[Listing(0, 100, 1282, 1282, 50, seller_id=3, duration=39)]),
        (1, 4): dict(listings=[Listing(0, 100, 1282, 1282, 40, buyer_id=4, duration=39),
                            Listing(1, 2, 5, 5, 5, buyer_id=4)]),
        (1, 6): dict(listings=[Listing(1, 1, 5, 5, 5, seller_id=6)]),
        (1, 7): dict(listings=[Listing(1, 1, 5, 5, 5, seller_id=7)]),
        (27, 4): dict(production=[(8, 1)]),
        (30, 4): dict(layoffs=1),
        (30, 5): dict(listings=[Listing(3, 100, 100, 100, 32, seller_id=5)]),
        (30, 8): dict(listings=[Listing(3, 100, 100, 100, 32, buyer_id=8),
                             Listing(2, 100, 100, 100, 37, buyer_id=8)]),
    }

    def decisions(c, plan):
        if kernel.mode == "allocate":
            return plan, 30
        entity = c.self_["entity_id"]
        if c.t == 30 and entity in (4, 8):
            side = {"seller_id": 4} if entity == 4 else {"buyer_id": 8}
            plan.goods_orders[41].append(Listing(3, 100, 100, 100, 45, **side))
        return submit(c, plan, **plans.get((c.t, entity), {}))

    policy = dict(decide=decisions,
                  declare_bankruptcy=lambda states: [9] if kernel.tick == 29 else [],
                  admit=lambda f: True, market=sample_market, kind=str,
                  regulate=lambda c: RegulateDecl((1, 5) if c.t < 30 else (0, 1), {"phase": c.t}))
    def strategies():
        if not allocate_mode:
            return policy
        def allocate():
            plan = kernel.plan
            t = kernel.tick
            if t == 1:
                plan.loans[t].append(Fill(3, 4, 0, 100, 1282, 39))
                for worker in (6, 7):
                    plan.employment[t].append(Fill(worker, 4, 1, 1, 5))
            elif t == 27:
                plan.production[t].append(entity_id=4, recipe=8, batches=1)
            elif t == 30:
                plan.layoffs[t].append(entity_id=4, count=1)
                plan.goods[t].append(Fill(5, 8, 3, 100, 100))
                plan.goods[41].append(Fill(4, 8, 3, 100, 100))
            return 1

        return dict(policy, allocate=allocate)

    continuous = TickRunner(world, strategies(), seed=42, log=tmp_path / "continuous", mode="allocate" if allocate_mode else "market", runtime="hot", reports=True)
    initial = continuous.engine.snapshot()
    trace = tick_trace(continuous, 100)
    expected = continuous.engine.snapshot()
    assert replay(continuous.log, initial) == ledger(expected)

    for log in (None, tmp_path / "resumed"):
        reversed_world = dict(world, holdings=world["holdings"][::-1], goods=world["goods"][::-1])
        runner = TickRunner(reversed_world, strategies(), seed=42, log=log, mode="allocate" if allocate_mode else "market", runtime="hot", reports=True)
        assert runner.engine.snapshot() == initial
        assert tick_trace(runner, 30) == trace[:30]
        path = runner.save(30, tmp_path / "checkpoint")
        saved = json.loads(path.read_bytes())
        b = saved["business"]
        assert b["bankrupt"] == [9]
        assert b["definition"]["households"] == {"6": [2, 500], "7": [1, 800]}
        assert sum(b["employment"]["4"].values()) == 1
        if allocate_mode:
            assert len(saved["schedule"]["queues"]["41"]["goods"]) == 1
        else:
            assert len(saved["schedule"]["requests"]["41"]["listings"]) == 2
            remaining, = [o for o in saved["book"]["orders"] if o["good_id"] == 2]
            assert (remaining["qty"], remaining["duration"], remaining["deleted_at"]) == (100, 0, 37)
        assert b["debts"]["0"]["due"] == b["tasks"][0]["due"] == 40
        assert b["tasks"][0]["workers"] == 1
        assert sum(p["earned"] for p in b["payroll"]) == 29 * 5
        assert saved["mi"] and saved["seq"] == 1
        assert saved["gov"] == {"phase": 30} and saved["tax"] == [0, 1]
        assert (b["definition"]["precision"], b["definition"]["rate_precision"]) == (2, 6)
        assert b["debts"]["0"]["outstanding"] == 105
        assert len(saved["pending"]) == 1 and len(saved["book"]["orders"]) == (1 if allocate_mode else 2)
        resumed = TickRunner.load(path, strategies(), log=log, reports=True)
        assert resumed.save(30, tmp_path / "again").read_bytes() == path.read_bytes()
        assert [resumed.ledger_of(h)[0]["hold"] for h in (6, 7)] == [500, 800]
        due = resumed.due_at(40)
        assert len(due) == 1
        assert tick_trace(resumed, 10) == trace[30:40]
        assert trace[39][0]["cleared_past"] == due
        b = json.loads(resumed.engine.snapshot())["business"]
        assert not b["tasks"] and not b["debts"]
        assert sum(b["income"].values()) == (29 + 39) * 5
        for h, deposit in ((6, 500), (7, 800)):
            assert resumed.ledger_of(h)[0]["hold"] == deposit + b["income"][str(h)]
        assert resumed.ledger_of(4)[0]["hold"] == 5000 + 100 - 105 - 340
        assert resumed.ledger_of(3)[0]["hold"] == 105
        assert resumed.ledger_of(4)[3]["hold"] == 300
        assert resumed.ledger_of(8)[3]["hold"] == 100
        assert resumed.ledger_of(5)[0]["hold"] == 80
        assert resumed.ledger_of(2)[0]["hold"] == 20
        tail = tick_trace(resumed, 60)
        assert tail == trace[40:]
        sale, = tail[0][0]["accepted"]
        assert sale["due_at"] == 51 and tail[10][0]["cleared_past"] == [sale["order_id"]]
        assert resumed.ledger_of(8)[3]["hold"] == 200
        assert resumed.ledger_of(2)[0]["hold"] == 20
        resumed.engine.verify()
        actual = resumed.engine.snapshot()
        assert sha256(actual.encode()).digest() == sha256(expected.encode()).digest()
        if log:
            assert log.read_bytes() == continuous.log.read_bytes()
            assert replay(log, initial) == ledger(actual)
