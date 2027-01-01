"""15c。全局信息的发布时点、查询权限、基础值复用和续跑。"""
import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.market_fixture import sample_market
from ese_fixtures.business import ask, bid, state
from tools.fixtures.business import world
from ese_fixtures.information import prices, read
from driver.tick_runner import Fill, RegulateDecl, TickRunner, build_world


def check_totals(g):
    for rows in (g.households, g.enterprises, g.entities, g.recipes, g.debts, g.transit):
        assert list(rows) == sorted(rows)
        with pytest.raises(KeyError):
            _ = rows[999]
    assert g.total("cash") == sum(g.entities[e].cash for e in g.entities if e)
    for good in (2, 3):
        assert g.total("inventory", good_id=good) == sum(g.entities[e].inventory[good] for e in g.entities if e)
    assert g.total("population") == sum(g.households[e].population for e in g.households)
    assert g.total("employed") == sum(g.households[e].employed for e in g.households)
    assert g.total("employed") == sum(g.enterprises[e].employed for e in g.enterprises)
    for h in g.households:
        row = g.households[h]
        assert row.population == row.available + row.employed


@pytest.mark.parametrize("mode", ["market", "allocate"])
@pytest.mark.parametrize("from_file", [False, True])
def test_initial_state_and_capacity(mode, from_file, tmp_path):
    w = world(holdings=[(3, 0, 100), (4, 2, 12), (4, 0, 50), (5, 3, 6)],
              households={6: (3, 30), 7: (2, 20)},
              recipes={8: ({2: 2}, {3: 3}, 1, 3), 10: ({}, {3: 1}, 0, 1), 13: ({2: 2}, {3: 5}, 0, 4)})
    if from_file:
        path = tmp_path / "world.bin"
        build_world(w).write(str(path))
        w = {"path": path}

    def check():
        g = kernel.gi
        assert kernel.tick == 1 and g.tick == 0
        check_totals(g)
        assert g.total("population") == 5 and g.total("employed") == 0
        assert g.total("cash") == 200 and g.entities[6].cash == 30
        assert g.total("inventory", good_id=2) == 12 and g.entities[4].inventory[3] == 0
        assert g.total("inventory", good_id=3) == 6 and g.entities[5].inventory[3] == 6
        e = g.enterprises[4]
        assert tuple(e.products) == (3,) and e.wage == 5 and not e.bankrupt
        assert e.capacity[8] == 0 and e.capacity[10] is None and e.capacity[13] == 6
        assert g.enterprises[3].capacity[10] == 0
        r = g.recipes[8]
        assert r.inputs[2] == 2 and r.outputs[3] == 3 and (r.workers, r.duration) == (1, 3)
        assert not g.transit and not g.debts and not g.production[4]
        with pytest.raises((TypeError, AttributeError)):
            e.wage = 99
        with pytest.raises(TypeError):
            g.entities[4].inventory[2] = 0
        with pytest.raises(KeyError):
            _ = g.entities[4].inventory[999]
        with pytest.raises(KeyError):
            _ = e.capacity[999]
        with pytest.raises((KeyError, ValueError)):
            g.total("inventory", good_id=999)

    policy = dict(market=lambda: check() or ([], [], []), allocate=lambda: check() or 1)
    runner = TickRunner(w, policy, mode=mode, runtime="hot")
    assert state(runner)["seq"] == 0
    runner.step()
    assert state(runner)["seq"] == 0


def test_all_callbacks_see_prior_publication_across_switch_and_late_failure(tmp_path):
    called = set()
    fail = True

    def check(name):
        called.add(name)
        g = kernel.gi
        assert g.tick == kernel.tick - 1
        assert not kernel.subjects
        check_totals(g)
        if kernel.tick == 1:
            assert not g.transit and not g.debts and not g.enterprises[4].employed
            assert (g.entities[4].cash, g.entities[5].cash) == (100, 10)
            assert kernel.mi.goods[3].price_avg == 1
        elif kernel.tick == 2:
            assert kernel.mode == "allocate"
            assert (g.entities[4].cash, g.entities[5].cash) == (190, 10)
            assert g.entities[4].inventory[3] == 0 and not g.enterprises[5].bankrupt
            assert prices(kernel.mi.goods[3]) == (1, 1, 10, 10, 10, 10)
            assert kernel.mi.goods[2].volume == 0
            order, = g.transit
            shipment = g.transit[order]
            assert (shipment.seller_id, shipment.buyer_id, shipment.good_id, shipment.qty, shipment.due_tick) == (
                5, 4, 3, 1, 2)
            debt = g.debts[0]
            assert (debt.creditor_id, debt.debtor_id, debt.outstanding, debt.due_tick) == (3, 4, 100, 2)
            assert not g.production[4] and g.enterprises[4].capacity[8] == 2
        else:
            assert kernel.mode == "market"
            assert not g.transit and not g.debts
            assert (g.entities[4].cash, g.entities[5].cash) == (80, 20)
            assert g.enterprises[5].bankrupt and g.enterprises[5].capacity[8] == 0
            assert (g.entities[4].inventory[2], g.entities[4].inventory[3]) == (0, 1)
            assert (g.enterprises[4].employed, g.enterprises[4].occupied) == (3, 3)
            task, = g.production[4]
            assert (task.recipe, task.batches, task.occupied, task.due_tick) == (8, 3, 3, 5)
            assert prices(kernel.mi.goods[2]) == (2, 1, 10, 5, 5, 5)

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        called.add("decide")
        with pytest.raises(PermissionError):
            _ = kernel.gi
        if kernel.tick == 1:
            assert kernel.mi.goods[3].price_avg == 1
            plan.loans[1].add(Fill(3, 4, 0, 100, 0, 1))
            plan.employment[1].add(Fill(6, 4, 1, 3, 5))
            plan.goods_orders[1].add(ask(5, 3, 1, 10))
            plan.goods_orders[1].add(bid(4, 3, 1, 10))
        return plan, 30

    def market():
        check("market")
        if kernel.tick == 1:
            assert len(kernel.orders.goods) == 2 and not kernel.gi.transit
            kernel.switch("allocate", pending="keep")
        return sample_market()

    def allocate():
        check("allocate")
        assert kernel.gi.recipes[8].inputs[2] == 2 and 3 in kernel.gi.enterprises[4].products
        # 旧读数只够 2 批。新增的即时交付让本轮实际可开工 3 批。
        kernel.plan.goods[2].add(Fill(3, 4, 2, 2, 5))
        kernel.plan.production[2].add(entity_id=4, recipe=8, batches=3)
        kernel.switch("market", pending="keep")
        return 30

    def due(orders):
        ids = [o.order_id for o in orders]
        check("order_due")
        if fail and kernel.tick == 2 and ids and ids[0] not in kernel.gi.transit:
            raise RuntimeError("交付失败")
        return ids

    def bankruptcy(cases):
        check("declare_bankruptcy")
        if kernel.tick == 2:
            assert cases[4]["cash"] == 90 and cases[5]["cash"] == 20
            return [5]
        return []

    w = world(labels={e: [1] for e in (3, 4, 5, 6)}, goods=[(2, [], 0), (3, [], 1)],
              holdings=[(3, 0, 100), (3, 2, 2), (4, 2, 4), (4, 0, 100), (5, 0, 10), (5, 3, 3)],
              households={6: (4, 0), 7: (1, 0)}, pay_period=10)
    policy = dict(decide=group, market=market, allocate=allocate, order_due=due,
                  declare_bankruptcy=bankruptcy, regulate=lambda: check("regulate") or RegulateDecl(),
                  admit=lambda fill: check("admit") or True,
                  order_debts=lambda debts: check("order_debts") or [(d.id, d.outstanding) for d in debts])
    runner = TickRunner(w, policy, runtime="hot", mode="market")
    runner.step()
    checkpoint = runner.save(1, tmp_path / "before-delivery")
    with pytest.raises(RuntimeError, match="交付失败"):
        runner.step()
    assert_failed(runner)
    fail = False
    runner = TickRunner.load(checkpoint, policy)
    runner.run(2)
    assert called == set(policy)


def scenario(tmp_path):
    path = tmp_path / "world.bin"
    w = world(holdings=[(3, 0, 1_000_000), (3, 2, 100_000), (4, 0, 2_000_000), (4, 2, 80_000),
                        (5, 0, 1_000_000), (5, 3, 1_000)],
              enterprises={4: ([3], 100), 5: ([3], 100)}, pay_period=6,
              households={6: (20_000, 5_000), 7: (10_000, 20_000)},
              recipes={8: ({2: 2}, {3: 3}, 1, 7)})
    build_world(w).write(str(path))
    return path


def trace(path, *, gi_noise=0, mi_noise=0, resume=False, split=False, reverse=False):
    readings = []

    def allocate():
        plan = kernel.plan
        plan.loans[1].add(Fill(3, 4, 0, 100_000, 10_000, 4))
        for size in ([3_000, 7_000] if split else [10_000]):
            plan.goods[1].add(Fill(3, 4, 2, size, 10))
        plan.goods[1].add(Fill(5, 4, 3, 1_000, 10))
        plan.employment[1].add(Fill(6, 4, 1, 3_000, 100))
        plan.employment[1].add(Fill(7, 4, 1, 2_000, 100))
        plan.production[1].add(entity_id=4, recipe=8, batches=2_000)
        return 30

    def regulate():
        if reverse:
            mi = read(kernel.mi, 2)
        g = kernel.gi
        assert g.tick == kernel.tick - 1
        check_totals(g)
        employer = g.enterprises[4]
        inventory = g.entities[4].inventory[2]
        assert employer.capacity[8] == min(inventory // 2, max(0, employer.employed - employer.occupied))
        assert tuple(employer.products) == (3,) and not employer.bankrupt
        assert (g.recipes[8].workers, g.recipes[8].duration) == (1, 7)
        assert g.recipes[8].inputs[2] == 2 and g.recipes[8].outputs[3] == 3
        if 1 <= g.tick <= 4:
            order, = g.transit
            shipment = g.transit[order]
            assert (shipment.seller_id, shipment.buyer_id, shipment.good_id, shipment.due_tick) == (5, 4, 3, 5)
            assert 950 <= shipment.qty <= 1_050
            assert g.debts[0].due_tick == 5 and 98_800 <= g.debts[0].outstanding <= 109_200
        else:
            assert not g.transit
        if 1 <= g.tick <= 7:
            task, = g.production[4]
            assert (task.recipe, task.due_tick) == (8, 8) and task.occupied == employer.occupied
            assert 1_900 <= task.batches <= 2_100
        else:
            assert not g.production[4]
        values = (g.entities[3].cash, g.entities[4].cash, inventory, employer.employed, employer.occupied,
                  g.households[6].available, g.households[7].available, g.total("cash"), g.total("population"),
                  tuple((i, g.debts[i].outstanding) for i in g.debts),
                  tuple(g.transit[i].qty for i in g.transit), tuple(task.batches for task in g.production[4]))
        if not reverse:
            mi = read(kernel.mi, 2)
        assert mi == read(kernel.mi, 2)
        assert kernel.gi.entities[4].cash == values[1] and kernel.gi.total("cash") == values[7]
        readings.append((values, mi))
        return RegulateDecl((1, 10))

    policy = dict(allocate=allocate, regulate=regulate, admit=lambda f: True)
    runner = TickRunner({"path": path}, policy, mode="allocate", runtime="hot", seed=42, mi_period=7,
                        gi_noise=gi_noise, mi_noise=mi_noise)
    for t in range(1, 11):
        runner.step()
        if t == 4:
            saved = state(runner)
            assert saved["tax"] == [1, 10] and len(saved["business"]["payroll"]) == 2
        if resume and t in (4, 7, 9):
            saved = runner.save(t, path.with_name(f"after-{t}"))
            runner = TickRunner.load(saved, policy)
            assert runner.engine.snapshot().encode() == saved.read_bytes()
    return readings, state(runner)


def test_details_aggregates_noisy_incremental_reuse_and_checkpoints(tmp_path):
    path = scenario(tmp_path)
    raw = path.read_bytes()
    exact, initial = trace(path)
    assert exact[0][0][:9] == (1_000_000, 2_000_000, 80_000, 0, 0, 20_000, 10_000, 4_025_000, 30_000)
    assert exact[1][0][:7] == (1_000_000, 1_990_000, 86_000, 5_000, 2_000, 17_000, 8_000)
    assert exact[1][0][9:] == (((0, 104_000),), (1_000,), (2_000,))
    assert exact[5][0][1] == 1_886_000 and not exact[5][0][9]
    assert exact[6][0][1] == 0 and sum(v for _, v in exact[6][0][9]) == 614_000
    assert exact[8][0][4] == 0
    noisy, end = trace(path, gi_noise="0.05", mi_noise="0.05")
    assert (noisy, end) == trace(path, gi_noise="0.05", mi_noise="0.05", resume=True, reverse=True)
    assert noisy[0][0] != exact[0][0] and noisy[1][0] != exact[1][0]
    assert 950_000 <= noisy[0][0][0] <= 1_050_000
    assert 1_890_500 <= noisy[1][0][1] <= 2_089_500
    assert noisy[0][0][0] == noisy[1][0][0]  # 轮内先放款再收等额货款，最终余额未变。
    assert noisy[1][0] == noisy[2][0] == noisy[3][0] == noisy[4][0]
    for key in ("seq", "business", "ledger", "tax"):
        assert end[key] == initial[key]
    for global_error, market_error, expected_gi, expected_mi in [
            (0, "0.05", exact, noisy), ("0.05", 0, noisy, exact)]:
        actual, _ = trace(path, gi_noise=global_error, mi_noise=market_error, resume=True)
        assert actual == [(g[0], m[1]) for g, m in zip(expected_gi, expected_mi)]
    split, _ = trace(path, gi_noise="0.05", split=True)
    assert split[1][0][:9] == noisy[1][0][:9]
    assert raw == path.read_bytes()


def test_edit_published_state_at_interrupt_and_resume(tmp_path):
    readings = []

    def regulate():
        readings.append((kernel.gi.tick, kernel.gi.entities[4].cash, kernel.mi.goods[2].turnover))
        return RegulateDecl()

    policy = dict(allocate=lambda: 1, regulate=regulate)
    runner = TickRunner({"path": scenario(tmp_path)}, policy, mode="allocate", runtime="hot", gi_noise="0.05")
    runner.step()
    original = runner.save(1, tmp_path / "original")
    raw = original.read_bytes()
    branch = TickRunner.load(original, policy)
    branch.interrupt()
    assert branch.step() is None
    branch.state["gi"]["entities"]["4"]["cash"] = 2_012_345
    branch.state["market"]["goods"]["2"]["turnover"] = 123
    copy = branch.save_as(tmp_path / "edited")
    restored = TickRunner.load(copy, policy)
    assert restored.paused and len(readings) == 1
    restored.step()
    assert readings[-1] == (1, 2_012_345, 123)
    runner.step()
    assert readings[-1] == (1, readings[0][1], 0)
    assert original.read_bytes() == raw
