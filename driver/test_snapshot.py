import json
from hashlib import sha256

import pytest

from ese_driver import kernel, ledger, replay
from tick_runner import DecideDecl, Fill, Listing, RegulateDecl, TickRunner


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
    with pytest.raises(ValueError):
        TickRunner.load(a, strategies, version="other")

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

    def decide(c):
        assert not hasattr(c, "noise")
        return {}
    decide.prng_use = True
    r = make(decide={"entities": {3: decide}})
    r.step()
    save = r.save(1, tmp_path / "rng")
    resumed = TickRunner.resume(save, 2, r.policy.functions)
    assert json.loads(resumed.engine.snapshot())["seq"] == 0
    trading = make()
    trading.step()
    assert json.loads(trading.engine.snapshot())["seq"] == 1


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

@pytest.mark.parametrize("custom", [False, True])
def test_hundred_ticks_match_resume_with_and_without_logging(tmp_path, custom):
    world = dict(n_entities=9, bank_id=1, government_id=2, labels={4: [9]},
                 goods=[(2, [], 0), (3, [], 10)],
                 holdings=[(3, 0, 100), (4, 0, 5000), (4, 2, 100), (5, 3, 100), (8, 0, 500)],
                 enterprises={4: ([3], 5)}, initial_mi={}, household_count=2, households={6: (1, 0), 7: (1, 0)},
                 recipes={8: ({2: 100}, {3: 300}, 1, 13)}, pay_period=40, precision=2, rate_precision=6,
                 tax_ratio=(1, 5))
    plans = {
        (1, 3): DecideDecl([Listing(0, 100, 1282, 1282, 50, seller_id=3, duration=39)]),
        (1, 4): DecideDecl([Listing(0, 100, 1282, 1282, 40, buyer_id=4, duration=39),
                            Listing(1, 2, 5, 5, 5, buyer_id=4)]),
        (1, 6): DecideDecl([Listing(1, 1, 5, 5, 5, seller_id=6)]),
        (1, 7): DecideDecl([Listing(1, 1, 5, 5, 5, seller_id=7)]),
        (27, 4): DecideDecl(production=[(8, 1)]),
        (30, 4): DecideDecl(layoffs=1),
        (30, 5): DecideDecl([Listing(3, 100, 100, 100, 32, seller_id=5)]),
        (30, 8): DecideDecl([Listing(3, 100, 100, 100, 32, buyer_id=8),
                             Listing(2, 100, 100, 100, 37, buyer_id=8)]),
        (41, 4): DecideDecl([Listing(3, 100, 100, 100, 45, seller_id=4)]),
        (41, 8): DecideDecl([Listing(3, 100, 100, 100, 45, buyer_id=8)]),
    }
    policy = dict(decide=lambda c: plans.get((c.t, c.self_["entity_id"]), {}),
                  admit=lambda f: True, pricing=lambda b, s: (1, 2), kind=str,
                  regulate=lambda c: RegulateDecl((1, 5) if c.t < 30 else (0, 1), {"phase": c.t}))
    def strategies():
        if not custom:
            return policy
        def allocate(plan):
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
            elif t == 41:
                plan.goods[t].append(Fill(4, 8, 3, 100, 100))
            return plan, 1

        return dict(policy, allocate=allocate)

    continuous = TickRunner(world, strategies(), seed=42, log=tmp_path / "continuous")
    initial = continuous.engine.snapshot()
    reports = continuous.run(100)
    expected = continuous.engine.snapshot()
    assert replay(continuous.log, initial) == ledger(expected)

    for log in (None, tmp_path / "resumed"):
        runner = TickRunner(world, strategies(), seed=42, log=log)
        assert runner.run(30) == reports[:30]
        path = runner.save(30, tmp_path / "checkpoint")
        saved = json.loads(path.read_bytes())
        b = saved["business"]
        assert b["debts"]["0"]["due"] == b["tasks"][0]["due"] == 40
        assert b["tasks"][0]["workers"] == 1
        assert sum(p["earned"] for p in b["payroll"]) == 29 * 5
        assert saved["mi"] and saved["seq"] == 2
        assert saved["gov"] == {"phase": 30} and saved["tax"] == [0, 1]
        assert (b["definition"]["precision"], b["definition"]["rate_precision"]) == (2, 6)
        assert b["debts"]["0"]["outstanding"] == 105
        assert len(saved["pending"]) == 1 and len(saved["book"]["orders"]) == (1 if custom else 2)
        resumed = TickRunner.load(path, strategies(), log=log)
        assert resumed.engine.snapshot().encode() == path.read_bytes()
        due = resumed.due_at(40)
        assert len(due) == 1
        assert resumed.run(10) == reports[30:40]
        assert reports[39]["cleared_past"] == due
        b = json.loads(resumed.engine.snapshot())["business"]
        assert not b["tasks"] and not b["debts"]
        assert sum(b["income"].values()) == (29 + 39) * 5
        assert resumed.ledger_of(4)[0]["hold"] == 5000 + 100 - 105 - 340
        assert resumed.ledger_of(3)[0]["hold"] == 105
        assert resumed.ledger_of(4)[3]["hold"] == 300
        assert resumed.ledger_of(8)[3]["hold"] == 100
        assert resumed.ledger_of(5)[0]["hold"] == 80
        assert resumed.ledger_of(2)[0]["hold"] == 20
        assert resumed.run(60) == reports[40:]
        resumed.engine.verify()
        actual = resumed.engine.snapshot()
        assert sha256(actual.encode()).digest() == sha256(expected.encode()).digest()
        if log:
            assert log.read_bytes() == continuous.log.read_bytes()
            assert replay(log, initial) == ledger(actual)
