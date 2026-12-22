import pytest

from ese_driver import ledger, replay
from tick_runner import DecideDecl, Fill, Listing, RegulateDecl, TickRunner


def forbidden(*args):
    pytest.fail("自定义分配不应调用市场路径")


def test_custom_only_reads_lagged_mi_and_preserves_order(make):
    views, seen = [], []

    def allocate(mi):
        with pytest.raises(TypeError):
            mi[71] = 0
        views.append(dict(mi))
        return [] if mi else [Fill(3, 4, 71, 1, p) for p in (12, 10, 11)]

    def admit(f):
        assert set(f) == {"seller_id", "buyer_id", "good_id", "qty", "price"}
        seen.append(f["price"])
        return f["price"] != 10

    runner = make(allocate=allocate, admit=admit, decide=forbidden, deposit=forbidden,
                  rank_orders=forbidden, rank_goods=forbidden, price=forbidden, duration=0)
    first, second = runner.run(2)
    assert seen == [12, 10, 11]
    assert [x["price"] for x in first["accepted"]] == [12, 11]
    assert first["cleared_now"] == [0, 1]
    assert second["proposed"] == 0
    assert len(views) == 2 and views[0] == {} and views[1][71] in (10, 11, 12)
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
    r = make(allocate=lambda mi: bad, admit=forbidden, decide=forbidden)
    before = r.engine.snapshot()
    with pytest.raises(ValueError):
        r.step()
    assert r.engine.snapshot() == before


def test_switch_releases_only_unfilled_remainder(make, tmp_path):
    def decide(c):
        e = c.self_["entity_id"]
        if c.t or e not in (3, 4):
            return {}
        side = {"seller_id": 3} if e == 3 else {"buyer_id": 4}
        return DecideDecl([Listing(71, 10 if e == 3 else 5, 10, 10, 8, **side),
                           Listing(71, 1, 30 if e == 3 else 1, 30 if e == 3 else 1, 8, **side)])

    log = tmp_path / "moves"
    r = make(decide=decide, log=log, duration=2)
    market = r.policy.functions
    before = r.engine.snapshot()
    order = r.step()["accepted"][0]["order_id"]
    assert r.ledger_of(3)[71]["frozen"] == 4
    assert r.ledger_of(4)[0]["frozen"] == 10
    custom = dict(allocate=lambda mi: [], kind=str)
    r.mount(custom, "2")
    assert r.ledger_of(3)[71]["frozen"] == 1
    assert r.ledger_of(4)[0]["frozen"] == 5
    assert replay(log, before) == ledger(r.engine.snapshot())
    r.mount(custom, "2")
    assert r.step()["expired"] == 0
    assert r.step()["cleared_past"] == [order]
    assert r.ledger_of(3)[71]["hold"] == 15
    assert r.ledger_of(4)[0]["hold"] == 150
    assert r.ledger_of(4)[71]["hold"] == 5
    r.mount(dict(market, rank_goods=lambda ids: ids if not ids else forbidden()), "3")
    assert r.step()["proposed"] == 0
    assert replay(log, before) == ledger(r.engine.snapshot())


def test_custom_default_tax_restore_and_resume(make, tmp_path):
    policies = dict(allocate=lambda mi: [] if mi else [Fill(3, 4, 71, 5, 10)],
                    regulate=lambda c: RegulateDecl((1, 10)), admit=lambda f: True)
    r = make(duration=2, holdings=[(3, 71, 6), (4, 0, 70), (1, 71, 2), (1, 0, 10)],
             **policies)
    r.run(2)
    trade = r.step()["accepted"][0]
    assert trade["defaults"] == [True, True]
    assert trade["shortfall"] == (2, 20)
    assert trade["tax"] == 3
    path = r.save(2, tmp_path / "custom")
    with pytest.raises(ValueError):
        TickRunner.load(path, {})
    loaded = TickRunner.load(path, policies)
    assert loaded.save(2, tmp_path / "again").read_bytes() == path.read_bytes()
    r.run(2)
    assert r.ledger_of(3)[0]["hold"] == 77
    assert r.ledger_of(4)[71]["hold"] == 8
    assert r.ledger_of(2)[0]["hold"] == 3
    assert TickRunner.resume(path, 4, policies, check=True).engine.snapshot() == r.engine.snapshot()


def test_unmount_restores_market_matching(make):
    r = make(allocate=lambda mi: [])
    market = make().policy.functions
    with pytest.raises(ValueError):
        r.mount(dict(market, allocate=None), "bad")
    r.mount(market, "1")
    baseline = make()
    assert r.run(3) == baseline.run(3)
    assert r.engine.snapshot() == baseline.engine.snapshot()
