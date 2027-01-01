"""编译策略读取内核发布的统计信息，原生程序独立续跑。"""
import pytest

from driver.ese_driver import run
from ese_fixtures.native import build_debug_native, execute, read
from ese_fixtures.worlds import world
from driver.tick_runner import build_world


SOURCE = """
from ese import decide, kernel, RegulateDecl

def published():
    g = kernel.gi
    cash = 0
    stock = 0
    for e in g.entities:
        cash += g.entities[e].cash
        stock += g.entities[e].inventory[71]
    firm = g.enterprises[6]
    if (g.tick != kernel.tick - 1 or cash != g.total("cash") or kernel.gi != g
            or firm != kernel.gi.enterprises[6] or len(g.entities) != 8
            or stock != kernel.gi.total("inventory", good_id=71)
            or firm.bankrupt or 71 not in firm.products or firm.capacity[8] is not None
            or g.recipes[8].outputs[71] != 1 or len(g.production[6]) or len(g.transit)
            or g.total("population") != 3 or g.households[3].employed != firm.employed):
        return False
    if g.tick == 0:
        return not g.debts and g.total("employed") == 0 and firm.capacity[9] == 0
    return (g.total("employed") == 1 and firm.capacity[9] == 1 and len(g.debts) == 1
            and g.debts[0].creditor_id == 4 and g.debts[0].due_tick == 6)

def regulate():
    return RegulateDecl(gov_next={"checked": kernel.tick if published() else -1})

def schedule(plan):
    m = kernel.mi
    q = m.goods[71]
    if kernel.tick == 1:
        if (m == {71: 1} and m[71] == q.price_avg and q.volume is None
                and m.loans.duration_avg is None and m.labor.layoffs is None):
            plan.goods[1].add(seller_id=6, buyer_id=3, good_id=71, qty=2, price=5)
            plan.loans[1].add(seller_id=4, buyer_id=6, good_id=0, qty=20, price=30000, duration=5)
            plan.employment[1].add(seller_id=3, buyer_id=6, good_id=1, qty=1, price=5)
    elif (len(m) == 1 and m[71] == 5 and q.volume == 2 and q.turnover == 10
           and q.demand == (None if kernel.mode == "allocate" else 0)
           and m.loans.duration_avg == (5, 1) and m.loans.rate_avg == 30000
           and m.labor.wage_avg == 5 and m.labor.volume == 1):
        plan.production[kernel.tick].add(entity_id=6, recipe=8, batches=3)

@decide(labels=[2], mode="once")
def decide_group(subjects, plan):
    if kernel.mi.goods[71].price_avg == 99:
        return plan, kernel.gi.tick + 1
    if kernel.mode == "market":
        schedule(plan)
    return plan, 1

def market():
    if not published():
        return None
    return [], [], []

def allocate():
    if not published():
        return 0
    schedule(kernel.plan)
    return 1

def admit(fill):
    return kernel.mi.goods[71].price_low is None and published()
"""


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = tmp_path_factory.mktemp("native-information")
    path = folder / "initial.bin"
    definition = world({3: [2], 4: [2], 6: [2]})
    definition["recipes"][9] = ({}, {71: 1}, 1, 1)
    build_world(definition).write(str(path))
    return build_debug_native(SOURCE, folder), path


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_native_window_and_restore(native, mode, tmp_path):
    binary, path = native
    start = ["--world", path, "--mode", mode, "--mi-period", 2]
    first, last, replay = (tmp_path / name for name in ("first", "last", "replay"))
    result = execute(binary, *start, "--ticks", 4, "--save", last)
    assert len(result["reports"][0]["accepted"]) == 3
    assert [len(report["moves"]) for report in result["reports"][1:]] == [1, 1, 0]
    assert read(last)["business"]["outputs"] == {"71": 6}
    assert read(last)["gov"]["checked"] == 4
    assert run(world={"path": path}, mode=mode, runtime="compiled", strategies=binary,
               seed=0, ticks=4, mi_period=2) == result
    execute(binary, *start, "--ticks", 1, "--save", first)
    execute(binary, "--load", first, "--ticks", 3, "--save", replay)
    assert last.read_bytes() == replay.read_bytes()
    assert "统计配置" in execute(binary, "--load", first, "--mi-period", 1, fail=True)
    assert "mi_period" in execute(binary, "--world", path, "--mode", mode, "--mi-period", 0,
                                  fail=True)


def test_native_noise_options_and_replay(native, tmp_path):
    binary, path = native
    original = path.read_bytes()
    start = ["--world", path, "--mode", "allocate", "--seed", 42, "--mi-period", 7]
    checkpoint, last, replay = (tmp_path / name for name in ("checkpoint", "last", "replay"))
    for opt in ("--mi-noise", "--gi-noise"):
        for invalid in ("-0.2", "1.01", "0.0000001"):
            assert opt[2:].replace('-', '_') in execute(binary, *start, opt, invalid, fail=True)
    noisy = [*start, "--mi-noise", "0.05", "--gi-noise", "0.01"]
    execute(binary, *noisy, "--ticks", 1, "--save", checkpoint)
    result = execute(binary, *noisy, "--ticks", 3, "--save", last)
    assert read(last)["market"]["loans"] == read(checkpoint)["market"]["loans"]
    assert 28500 <= read(last)["market"]["loans"]["rate_avg"] <= 31500
    assert (read(last)["mi_noise"], read(last)["gi_noise"], read(last)["seq"]) == (50_000, 10_000, 0)
    execute(binary, "--load", checkpoint, "--ticks", 2, "--save", replay)
    assert replay.read_bytes() == last.read_bytes()
    assert run(world={"path": path}, mode="allocate", runtime="compiled", strategies=binary,
               seed=42, ticks=3, mi_period=7, mi_noise="0.05", gi_noise="0.01") == result
    assert path.read_bytes() == original


def test_native_decision_cannot_read_global(native, tmp_path):
    binary, _ = native
    definition = world({3: [2], 4: [2], 6: [2]})
    definition["initial_mi"][71] = 99
    definition["recipes"][9] = ({}, {71: 1}, 1, 1)
    path = tmp_path / "restricted.bin"
    build_world(definition).write(str(path))
    message = execute(binary, "--world", path, "--mode", "market", "--ticks", 1, fail=True)
    assert "decide" in message and "kernel.gi" in message
