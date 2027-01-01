from driver.ese_driver import replay


def test_log_independence_and_replay(make, tmp_path):
    log = tmp_path / "moves.jsonl"
    a, b = make(log=log), make()
    start = a.engine.snapshot()
    a.run(2)
    b.run(2)
    assert a.engine.snapshot() == b.engine.snapshot()
    assert replay(log, start) == replay(log, start)
    assert replay(log, start)[3, "hold", 0] == 150


def test_mi_is_lagged_and_shared(make):
    seen = []
    r = make()
    original = r.policy.functions["decide"]
    r.mount(dict(r.policy.functions, decide=lambda c, plan: seen.append(dict(c.mi)) or original(c, plan)), "2", schedule="inherit")
    r.run(2)
    assert seen[:5] == [{71: 1}]*5
    assert seen[5:] == [seen[5]]*5
    assert 71 in seen[5]

def test_initial_traversal_order_does_not_change_state(make):
    rows = [(3,71,20),(4,0,200),(3,0,50)]
    a = make(holdings=rows)
    b = make(holdings=rows[::-1])
    assert a.run(3) == b.run(3)
    assert a.engine.snapshot() == b.engine.snapshot()
