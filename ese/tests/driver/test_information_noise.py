"""15b。发布时按基础值取样，窗口、查询和续跑复用同一份贡献。"""
import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel
from ese_fixtures.business import ask, bid, state
from tools.fixtures.business import world
from ese_fixtures.information import book, prices, read
from driver.tick_runner import Fill, RegulateDecl, TickRunner, build_world


@pytest.mark.parametrize("field", ["mi_noise", "gi_noise"])
@pytest.mark.parametrize("bad", ["-0.000001", "1.000001", "0.0000001", "NaN", "Infinity"])
def test_invalid_noise_keeps_world_unchanged(tmp_path, field, bad):
    path = tmp_path / "world.bin"
    build_world(world()).write(str(path))
    before = path.read_bytes()
    with pytest.raises(ValueError):
        TickRunner({"path": path}, {"allocate": lambda: 1}, runtime="hot", mode="allocate", **{field: bad})
    assert path.read_bytes() == before


def test_zero_noise_is_default():
    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 1, 10))
        return 30

    w = world(holdings=[(3, 2, 1), (4, 0, 10)])
    policy = dict(allocate=allocate, admit=lambda f: True)

    def trace(**config):
        runner = TickRunner(w, policy, mode="allocate", runtime="hot", **config)
        runner.step()
        assert state(runner)["seq"] == 0
        return runner.engine.snapshot()

    assert trace() == trace(mi_period=1, mi_noise=0, gi_noise=0) == trace(mi_noise="0", gi_noise="0.000000")


def simulate(tmp_path, *, mi_noise, gi_noise, restore=False, reverse=False, seed=43):
    readings = []

    @decide(labels=[1], mode="once")
    def group(subjects, plan):
        plan.goods[1].add(Fill(3, 4, 2, 1_000_000, 1_000_000))
        plan.goods_orders[1].add(ask(3, 2, 1_000_000, 100))
        plan.goods_orders[1].add(bid(4, 2, 1_000_000, 10))
        plan.loans[1].add(Fill(3, 4, 0, 1_000_000, 10_000, 1))
        for household in (6, 7):
            plan.employment[1].add(Fill(household, 4, 1, 1_000, 1_000_000))
        plan.layoffs[2].add(entity_id=4, count=200)
        return plan, 30

    def regulate():
        mi = kernel.mi
        if reverse:
            assert mi.labor.trades == kernel.mi.labor.trades
            assert mi.loans.rate_avg == kernel.mi.loans.rate_avg
        readings.append(read(mi, 2))
        assert readings[-1] == read(kernel.mi, 2)
        return RegulateDecl()

    w = world(labels={e: [1] for e in (3, 4, 6, 7)}, holdings=[(3, 2, 1_000_000),
              (3, 0, 1_000_000), (4, 0, 10**12)], pay_period=30,
              households={6: (1_000, 0), 7: (1_000, 0)}, enterprises={4: ([3], 1_000_000), 5: ([3], 5)})
    policy = dict(decide=group, regulate=regulate, market=lambda: ([], [], []), admit=lambda f: True,
                  order_debts=lambda debts: [(d.id, 0) for d in debts])
    runner = TickRunner(w, policy, runtime="hot", mode="market", seed=seed,
                        mi_period=2, mi_noise=mi_noise, gi_noise=gi_noise)
    for tick in range(1, 6):
        runner.step()
        if restore and tick in (1, 2):
            saved = runner.save(tick, tmp_path / f"noise-{tick}")
            runner = TickRunner.load(saved, policy)
            assert runner.engine.snapshot().encode() == saved.read_bytes()
    return readings, state(runner)


def test_noise_isolation_window_reuse_and_recovery(tmp_path):
    exact, baseline = simulate(tmp_path, mi_noise=0, gi_noise=0)
    assert prices(exact[1][0]) == (1_000_000, 1, 10**12, 1_000_000, 1_000_000, 1_000_000)
    assert book(exact[1][0]) == (1_000_000,) * 4
    assert baseline["seq"] == 200
    noisy, original = simulate(tmp_path, mi_noise="0.05", gi_noise=0)
    assert (noisy, original) == simulate(tmp_path, mi_noise="0.05", gi_noise=0, restore=True, reverse=True)
    for error, expected in [(0, exact), ("0.05", noisy)]:
        readings, saved = simulate(tmp_path, mi_noise=error, gi_noise="0.03", restore=True)
        assert readings == expected
        for key in ("seq", "ledger", "business", "book"):
            assert saved[key] == baseline[key]

    assert noisy[0] == exact[0]
    goods, loans, labor = noisy[1]
    assert prices(goods) == prices(noisy[2][0]) and prices(goods) != prices(exact[1][0])
    assert goods.price_avg == goods.price_high == goods.price_low
    assert loans.rate_avg == loans.rate_high == loans.rate_low
    assert loans.duration_avg == (1, 1)
    assert (goods.trades, loans.trades, labor.trades) == (1, 1, 2)
    assert 950_000 <= goods.volume <= 1_050_000 and 950_000 <= goods.price_avg <= 1_050_000
    assert 950_000_000_000 <= goods.turnover <= 1_050_000_000_000
    assert 950_000 <= loans.volume <= 1_050_000 and 9_500 <= loans.rate_avg <= 10_500
    assert 1_900 <= labor.volume <= 2_100
    assert 950_000 <= labor.wage_low <= labor.wage_avg <= labor.wage_high <= 1_050_000
    assert all(950_000 <= v <= 1_050_000 for v in book(goods))
    assert len(set(book(goods))) > 1
    for _, loans, labor in noisy[2:4]:
        assert loans.defaults == 1
        assert 959_500 <= loans.due_amount <= 1_060_500
        assert 959_500 <= loans.default_amount <= 1_060_500
        assert 190 <= labor.layoffs <= 210
    # 两项独立抽样，本向量中违约额会超过应还额。恢复不能据此拒绝存档或裁剪。
    assert noisy[2][1].due_amount == noisy[3][1].due_amount < noisy[2][1].default_amount
    assert noisy[2][1].default_amount == noisy[3][1].default_amount
    assert noisy[2][2].layoffs == noisy[3][2].layoffs
    assert prices(noisy[3][0]) == (0, 0, 0, None, None, None)
    assert noisy[4][1].defaults == noisy[4][1].due_amount == noisy[4][1].default_amount == 0
    assert noisy[4][2].layoffs == 0


def test_positive_trade_weights_survive_rounding():
    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 1, 0))
        kernel.plan.loans[1].add(Fill(3, 4, 0, 1, 0, 3))
        kernel.plan.employment[1].add(Fill(6, 4, 1, 1, 5))
        return 30

    def regulate():
        if kernel.tick == 2:
            goods, loans, labor = read(kernel.mi, 2)
            assert all(1 <= row.volume <= 2 and row.trades == 1 for row in (goods, loans, labor))
            assert goods.price_avg == goods.turnover == loans.rate_avg == 0
            assert loans.duration_avg == (3, 1) and labor.wage_avg is not None
        return RegulateDecl()

    w = world(holdings=[(3, 2, 1), (3, 0, 1)])
    policy = dict(regulate=regulate, allocate=allocate, admit=lambda f: True)
    for seed in range(12):
        TickRunner(w, policy, runtime="hot", mode="allocate", seed=seed, mi_noise=1).run(2)


def test_noise_overflow_is_reproducible_and_stops_the_run():
    n = 2**63 - 1

    def allocate():
        kernel.plan.goods[1].add(Fill(3, 4, 2, 1, n))
        return 30

    w = world(holdings=[(3, 2, 1), (4, 0, n)])
    policy = dict(allocate=allocate, admit=lambda f: True)
    # 固定向量下商品单价的 k = 491138，放大后超出 i64。
    for _ in range(2):
        runner = TickRunner(w, policy, runtime="hot", mode="allocate", seed=43, mi_noise=1)
        with pytest.raises((ValueError, OverflowError), match="溢出"):
            runner.step()
        assert_failed(runner)
