"""C4 §1. Run the same world checks through both strategy runtimes and economic modes."""
from inspect import getsource

import pytest

from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import decide, kernel, run
from tools.fixtures.business import world
from ese_fixtures.native import build_debug_native, execute, read
from driver.tick_runner import RegulateDecl, TickRunner, build_world


def catalogue():
    labels = kernel.good.getLabelById(71)
    goods = kernel.good.getIdByLabel(8)
    labels.append(9)
    goods.append(99)
    return (labels == [2, 8, 9] and goods == [2, 71, 99]
            and kernel.good.getLabelById(71) == [2, 8] and kernel.good.getIdByLabel(8) == [2, 71]
            and kernel.good.getIdByLabel(2) == [71] and not kernel.good.getLabelById(0)
            and not kernel.good.getLabelById(99) and not kernel.good.getIdByLabel(99)
            and not kernel.good.getIdByLabel(9))  # Only entities have label 9.


def unquoted(row):
    return (row.volume is None and row.trades is None and row.demand is None
            and row.supply is None and row.unfilled_demand is None and row.unfilled_supply is None)


def published():
    g = kernel.gi
    m = kernel.mi
    if g.tick != kernel.tick - 1 or not catalogue():
        return False
    if kernel.tick == 1:
        for good in [2, 71]:
            q = m.goods[good]
            if (not unquoted(q) or q.price_low is not None or q.price_high is not None
                    or q.turnover is not None or q.price_avg != m[good]):
                return False
        c = m.loans
        h = m.labor
        if (not unquoted(c) or c.rate_low is not None or c.rate_high is not None
                or c.rate_avg is not None or c.duration_avg is not None or c.due_amount is not None
                or c.default_amount is not None or c.defaults is not None or not unquoted(h)
                or h.wage_avg is not None or h.wage_high is not None or h.wage_low is not None
                or h.layoffs is not None or m[71] != 10):
            return False
        if m[2] == 10:
            return (g.total("population") == 4 and g.households[6].population == 1
                    and g.households[7].available == 3 and g.total("employed") == 0
                    and g.entities[6].cash == 50000 and g.entities[7].cash == 80000
                    and g.total("cash") == 130000 and g.entities[4].inventory[2] == 12
                    and 71 in g.enterprises[4].products and g.enterprises[4].wage == 5
                    and g.enterprises[4].capacity[8] == 0 and g.enterprises[3].capacity[8] == 0
                    and not g.enterprises[4].bankrupt and not g.debts and not g.transit)
    if kernel.tick == 2 and kernel.gov["case"] == 10:
        return (m.goods[71].price_avg is None and m.goods[2].price_avg is None
                and m.goods[71].volume == 0 and m.goods[71].trades == 0
                and m.loans.volume == 0 and m.labor.volume == 0)
    return True


def regulate():
    case = kernel.mi[2] if kernel.tick == 1 else kernel.gov["case"]
    return RegulateDecl(gov_next={
        "case": case,
        "p_even": kernel.fixed(0.125, precision="p"),
        "p_odd": kernel.fixed(0.375, precision="p"),
        "r_even": kernel.fixed(0.0078125, precision="r"),
        "r_odd": kernel.fixed(0.0234375, precision="r"),
    })


def schedule(plan):
    # The price of good 2 selects a scenario in this single compiled program.
    case = kernel.mi[2]
    if case == 11:
        for principal, rate, term in [(10000, 100, 10), (1, 500000, 1), (3, 500000, 1)]:
            plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0,
                              qty=principal, price=rate, duration=term)
        plan.employment[1].add(seller_id=7, buyer_id=4, good_id=1, qty=2, price=5)
        plan.production[1].add(entity_id=4, recipe=8, batches=2)
    elif case == 12:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=10000, price=0,
                          duration=4294967295)
    elif case == 13 or case == 14:
        plan.loans[1].add(seller_id=3, buyer_id=4, good_id=0, qty=9223372036854775807,
                          price=1 if case == 13 else 9223372036854775807,
                          duration=1 if case == 13 else 10)
    elif case == 15:
        plan.production[2].add(entity_id=4, recipe=8, batches=1)
        kernel.fixed(9223372036854775807, precision="p")
    elif case == 16:
        plan.goods[1].add(seller_id=3, buyer_id=4, good_id=2, qty=10000, price=100)


@decide(labels=[9], mode="once")
def group(subjects, plan):
    if kernel.mode == "market":
        schedule(plan)
    return plan, 30


def market():
    if not published():
        return None
    return [], [], []


def allocate():
    if not published():
        return 0
    if kernel.tick == 1:
        schedule(kernel.plan)
    return 1


def admit(fill):
    return True


POLICY = dict(decide=group, market=market, allocate=allocate, regulate=regulate, admit=admit)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    source = "from ese import decide, kernel, RegulateDecl\n" + "\n".join(
        getsource(fn) for fn in (catalogue, unquoted, published, schedule, *POLICY.values()))
    return build_debug_native(source, tmp_path_factory.mktemp("c4-world"))


@pytest.fixture(params=["market", "allocate"])
def mode(request):
    return request.param


def initial(tmp_path, case=10):
    holdings = [(4, 2, 12)]
    if case in (11, 12):
        holdings.append((3, 0, 10004))
    if case in (13, 14):
        holdings.append((3, 0, 2**63 - 1))
    if case == 16:
        holdings.extend([(3, 2, 10000), (4, 0, 20000)])
    definition = world(precision=2, rate_precision=6, pay_period=30,
                       goods=[(71, [8, 2, 8], 0), (2, [8], 0)], initial_mi={71: 10, 2: case},
                       labels={e: [9] for e in range(3, 9)}, holdings=holdings,
                       households={6: (1, 50000), 7: (3, 80000)} if case == 10
                       else {6: (1, 0), 7: (3, 0)},
                       enterprises={4: ([71], 5), 5: ([71], 5)},
                       recipes={8: ({2: 2}, {71: 3}, 1, 3)})
    path = tmp_path / "world.bin"
    build_world(definition).write(str(path))
    return definition, path


def test_catalogue_initial_publications_and_defaults(binary, mode, tmp_path):
    definition, path = initial(tmp_path)
    before = path.read_bytes()
    args = ["--world", path, "--mode", mode, "--seed", 42]
    saved, explicit = tmp_path / "saved", tmp_path / "explicit"
    default = execute(binary, *args, "--ticks", 2, "--save", saved)
    configured = execute(binary, *args, "--ticks", 2, "--mi-period", 1,
                         "--mi-noise", 0, "--gi-noise", 0, "--save", explicit)
    assert default == configured and saved.read_bytes() == explicit.read_bytes()
    assert all(not row["accepted"] for row in default["reports"])
    state = read(saved)
    assert state["gov"]["case"] == 10
    assert (state["seq"], state["mi_period"], state["mi_noise"], state["gi_noise"]) == (0, 1, 0, 0)
    for model in (definition, {"path": path}):
        assert run(runtime="compiled", mode=mode, seed=42, ticks=2, world=model, hashes=True, reports=True,
                   strategies=binary) == default
        for opts in ({}, dict(mi_period=1, mi_noise=0, gi_noise=0)):
            hot = TickRunner(model, POLICY, mode=mode, runtime="hot", seed=42, **opts)
            hot.run(2)
            assert hot.engine.snapshot().encode() == saved.read_bytes()
    assert path.read_bytes() == before


def test_invalid_options_never_start(binary, mode, tmp_path):
    _, path = initial(tmp_path)
    before = path.read_bytes()
    target = tmp_path / "failed"
    bad = [(key, v) for key in ("mi_noise", "gi_noise")
           for v in ("-0.000001", "1.000001", "0.0000001")]
    for key, value in [("mi_period", 0), *bad]:
        message = execute(binary, "--world", path, "--mode", mode, "--ticks", 1,
                          "--" + key.replace("_", "-"), value, "--save", target, fail=True)
        assert key in message and not target.exists()
        with pytest.raises(ValueError):
            TickRunner({"path": path}, POLICY, mode=mode, runtime="hot", **{key: value})
        assert path.read_bytes() == before


def test_interest_half_even_workers_and_batches(binary, mode, tmp_path):
    definition, path = initial(tmp_path, 11)
    saved = tmp_path / "saved"
    execute(binary, "--world", path, "--mode", mode, "--ticks", 1, "--save", saved)
    runner = TickRunner(definition, POLICY, runtime="hot", mode=mode, seed=0)
    runner.step()
    assert saved.read_bytes() == runner.engine.snapshot().encode()
    state = read(saved)
    assert state["gov"] == dict(case=11, p_even=12, p_odd=38, r_even=7812, r_odd=23438)
    business = state["business"]
    assert [(row["due"], row["outstanding"]) for row in business["debts"].values()] == [
        (11, 10010), (2, 2), (2, 4)]
    assert business["employment"] == {"4": {"7": 2}}
    assert business["tasks"] == [dict(enterprise=4, recipe=8, batches=2, workers=2, due=4,
                                      started=dict(outputs={"71": 3}, workers=1, duration=3))]


@pytest.mark.parametrize("case,reason", [(12, "还款时间溢出"), (13, "借贷本息溢出"),
                                         (14, "借贷本息溢出"), (15, "overflow")])
def test_overflow_preserves_start_and_logs(binary, mode, tmp_path, case, reason):
    definition, path = initial(tmp_path, case)
    checkpoint, target, log = (tmp_path / name for name in ("before", "after", "log"))
    execute(binary, "--world", path, "--mode", mode, "--ticks", 0, "--save", checkpoint)
    before = checkpoint.read_bytes()
    hot = TickRunner(definition, POLICY, runtime="hot", mode=mode, seed=0)
    assert hot.engine.snapshot().encode() == before
    log.write_bytes(b"prefix\n")
    for _ in range(2):
        with pytest.raises((ValueError, OverflowError), match=reason if case != 15 else "溢出|overflow|i64"):
            hot.step()
        assert_failed(hot)
        hot = TickRunner.load(checkpoint, POLICY)
        assert hot.engine.snapshot().encode() == before
        message = execute(binary, "--load", checkpoint, "--ticks", 1, "--save", target,
                          "--log", log, fail=True)
        assert reason in message and not target.exists()
        assert checkpoint.read_bytes() == before and log.read_bytes() == b"prefix\n"


def test_independent_windows_noise_and_restore(binary, mode, tmp_path):
    _, path = initial(tmp_path, 16)
    before = path.read_bytes()
    states = []
    for i, (period, mi, gi) in enumerate(((2, "0", "0"), (5, "0.10", "0"),
                                           (5, "0", "0.20"), (5, "0.10", "0.20"))):
        start = ["--world", path, "--mode", mode, "--seed", 42, "--mi-period", period,
                 "--mi-noise", mi, "--gi-noise", gi]
        first, copy, end, resumed = (tmp_path / f"{k}-{i}" for k in ("first", "copy", "end", "resumed"))
        execute(binary, *start, "--ticks", 1, "--save", first)
        execute(binary, "--load", first, "--ticks", 0, "--save", copy)
        assert copy.read_bytes() == first.read_bytes()
        execute(binary, *start, "--ticks", 3, "--save", end)
        execute(binary, "--load", first, "--ticks", 2, "--save", resumed)
        hot = TickRunner({"path": path}, POLICY, runtime="hot", mode=mode, seed=42,
                         mi_period=period, mi_noise=mi, gi_noise=gi)
        hot.run(3)
        assert end.read_bytes() == resumed.read_bytes() == hot.engine.snapshot().encode()
        assert path.read_bytes() == before
        states.append(read(end))
    plain, market_only, global_only, both = states
    assert (both["mi_period"], both["mi_noise"], both["gi_noise"], both["seq"]) == (5, 100000, 200000, 0)
    assert plain["market"]["goods"]["2"]["volume"] == 0
    assert global_only["market"]["goods"]["2"]["volume"] == 10000
    assert market_only["market"] == both["market"] != global_only["market"]
    assert global_only["gi"] == both["gi"] != market_only["gi"]
