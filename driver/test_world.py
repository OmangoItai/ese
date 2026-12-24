"""世界定义在启动、文件读写和续跑时的校验。"""
import json
import pytest
import ese_kernel as k
from ese_driver import kernel
from test_allocation import direct
from tick_runner import DecideDecl, Listing, RegulateDecl, TickRunner, build_world


def definition():
    return dict(n_entities=5, bank_id=1, government_id=2, labels={3: [9]}, initial_mi={71: 10}, household_count=1, households={4: (2, 20)},
                enterprises={3: ([71], 7)}, recipes={1: ({}, {71: 1}, 1, 0)},
                goods=[(71, [], 0)], holdings=[(3, 71, 2)], precision=0, rate_precision=6,
                pay_period=3, tax_ratio=(1, 5))


@pytest.mark.parametrize("field", list(definition()))
def test_required_field(field):
    w = definition()
    del w[field]
    with pytest.raises(ValueError, match=field):
        TickRunner(w, {})


@pytest.mark.parametrize("change", [
    dict(initial_mi={72: 1}), dict(initial_mi={71: -1}),
    dict(recipes={1: ({}, {71: 1}, -1, 1)}),
    dict(household_count=2), dict(households={4: (1, -1)}), dict(holdings=[(4, 0, 20)]),
    dict(government_id=1), dict(bank_id=0), dict(labels={5: []}), dict(household_count=1, households={3: (2, 20)}),
    dict(holdings=[(3, 72, 1)]), dict(enterprises={1: ([], 7)}),
    dict(enterprises={3: ([72], 7)}), dict(enterprises={3: ([], -1)}),
    dict(recipes={}), dict(recipes={1: ({72: 1}, {71: 1}, 1, 1)}),
    dict(households={4: (-1, 0)}), dict(rate_precision=39), dict(precision=39), dict(pay_period=0),
    dict(tax_ratio=(1, 0)), dict(tax_ratio=(3, 2)),
])
def test_invalid_world(change):
    with pytest.raises(ValueError):
        TickRunner(dict(definition(), **change), {})


def test_file_world_preserves_definition_and_first_tax(tmp_path):
    path = tmp_path / "world.bin"
    build_world(definition()).write(str(path))

    def decide(c):
        e = c.self_["entity_id"]
        if e == 3:
            assert c.self_["production_goods"] == (71,)
            assert c.self_["wage_per_tick"] == 7 and c.self_["labels"] == (9,)
            return DecideDecl([Listing(71, 1, 10, 10, 3, seller_id=3)])
        assert "production_goods" not in c.self_ and "wage_per_tick" not in c.self_
        return DecideDecl([Listing(71, 1, 10, 10, 3, buyer_id=4)]) if e == 4 else {}

    policy = dict(decide=decide, pricing=lambda b, s: (0, 1), admit=lambda f: True,
                  regulate=lambda c: RegulateDecl((0, 1)))
    r = TickRunner(dict(path=path), policy)
    assert r.engine.snapshot() == TickRunner(definition(), policy).engine.snapshot()
    assert [step["accepted"][0]["tax"] for step in r.run(2)] == [2, 0]
    s = json.loads(r.engine.snapshot())
    assert s["business"]["definition"]["tax_ratio"] == [1, 5]
    assert s["tax"] == [0, 1]
    s["version"] -= 1
    with pytest.raises(ValueError, match="版本"):
        k.Engine.restore(json.dumps(s), r.policy, "1", False)


@pytest.mark.parametrize("custom", [True, False])
def test_fixed_point_wide_product_and_audit(custom):
    from tick_runner import Fill
    qty, price = 10**11, 10**9
    gross = 10**18
    w = dict(definition(), precision=2, goods=[(71, [], 2)],
             holdings=[(3, 71, qty)], households={4: (2, gross)})

    def decide(c):
        e = c.self_["entity_id"]
        if c.t != 1 or e not in (3, 4):
            return {}
        side = dict(seller_id=e) if e == 3 else dict(buyer_id=e)
        return DecideDecl([Listing(71, qty, price, price, 2, **side)])

    p = dict(admit=lambda f: True, pricing=lambda b, s: (1, 2))
    if custom:
        p["allocate"] = direct(Fill(3, 4, 71, qty, price))
    else:
        p["decide"] = decide
    r = TickRunner(w, p)
    assert r.step()["accepted"][0]["tax"] == gross // 5
    assert r.ledger_of(0)[0]["in_transit"] == gross * 4 // 5
    r.engine.verify()
    r.run(2)
    assert r.ledger_of(3)[0]["hold"] == gross * 4 // 5


@pytest.mark.parametrize("counter", ["move_count", "settled_count"])
def test_counter_overflow_rolls_back(make, counter):
    r = make(duration=0)
    s = json.loads(r.engine.snapshot())
    if counter == "move_count":
        s["ledger"][counter] = 2**64 - 1
    else:
        s["ledger"][counter][4] = 2**64 - 1
    r.engine = k.Engine.restore(json.dumps(s), r.policy, "1", False)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="溢出"):
        r.step()
    assert r.engine.snapshot() == before


def test_fixed_point_overflow_rejected_before_admission():
    from tick_runner import Fill
    p = dict(allocate=direct(Fill(3, 4, 71, 2**62, 300)),
             admit=lambda f: pytest.fail("金额溢出未被拦截"))
    r = TickRunner(dict(definition(), precision=2), p)
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="溢出"):
        r.step()
    assert r.engine.snapshot() == before


@pytest.mark.parametrize("price,gross,tax", [(50,0,0), (51,1,0), (150,2,1), (250,2,1), (299,3,1), (300,3,2)])
def test_round_gross_and_tax_independently(price, gross, tax):
    from tick_runner import Fill
    r = TickRunner(dict(definition(), precision=2, tax_ratio=(1, 2)),
                   dict(allocate=direct(Fill(3, 4, 71, 1, price)), admit=lambda f: True))
    assert r.step()["accepted"][0]["tax"] == tax
    assert r.ledger_of(4)[0]["hold"] == 20 - gross
    r.engine.verify()


@pytest.mark.parametrize("lo,expected", [(100,100), (101,102)])
def test_default_price_ties(lo, expected):
    def decide(c):
        e = c.self_["entity_id"]
        if e not in (3, 4):
            return {}
        side = dict(seller_id=e) if e == 3 else dict(buyer_id=e)
        return DecideDecl([Listing(71, 1, lo, lo+1, 2, **side)])
    r = TickRunner(dict(definition(), precision=2), dict(decide=decide, admit=lambda f: True))
    assert r.step()["accepted"][0]["price"] == expected


@pytest.mark.parametrize("custom", [False, True])
def test_initial_market_is_published_once(tmp_path, custom):
    path = tmp_path / "world.bin"
    build_world(definition()).write(str(path))
    seen = []

    def decide(c):
        if c.self_["entity_id"] == 3:
            seen.append((c.t, dict(c.mi)))
        return {}

    def allocate(plan):
        seen.append((kernel.tick, dict(kernel.mi)))
        return plan, 1

    policy = dict(allocate=allocate) if custom else dict(decide=decide)
    r = TickRunner(dict(path=path), policy)
    assert r.tick == 1
    assert json.loads(r.engine.snapshot())["seq"] == 0
    with pytest.raises(ValueError):
        r.save(0, tmp_path / "before")
    assert [out["tick"] for out in r.run(2)] == [1, 2]
    assert seen == [(1, {71: 10}), (2, {})]
    s = json.loads(r.engine.snapshot())
    assert s["mi"] == {} and s["seq"] == 0
    s["tick"] = 0
    with pytest.raises(ValueError, match="轮次"):
        k.Engine.restore(json.dumps(s), r.policy, "1", False)


def test_recipe_requires_explicit_workers():
    with pytest.raises((TypeError, ValueError)):
        build_world(dict(definition(), recipes={1: ({}, {71: 1}, 3)}))
