"""C4. One strategy source, both dispatch paths and both execution modes."""
from hashlib import sha256
from inspect import getsource
import json

import pytest

from ese_fixtures.failure_fixture import assert_failed

from ese.compiler.experiment import variants
from driver.ese_driver import decide, experiment, kernel
from tools.fixtures.business import world
from ese_fixtures.native import build_debug_native, execute
from driver.tick_runner import RegulateDecl, TickRunner, build_world


def schedule(plan):
    if kernel.tick == 1:
        plan.loans[1].add(seller_id=3, buyer_id=5, good_id=0, qty=2, price=0, duration=1)
        plan.goods[1].add(seller_id=3, buyer_id=5, good_id=2, qty=1, price=2)
        for t in range(1, 101):
            plan.goods[t].add(seller_id=3, buyer_id=4, good_id=2, qty=2, price=1)
            plan.goods[t].add(seller_id=3, buyer_id=4, good_id=3, qty=1, price=2)
            if t > 1:
                plan.layoffs[t].add(entity_id=4, count=1)
            plan.employment[t].add(seller_id=6, buyer_id=4, good_id=1,
                                   qty=2 if t == 1 else 1, price=5)
            if t % 3 == 0:
                plan.production[t].add(entity_id=4, recipe=8, batches=1)
    elif kernel.tick == 31:
        # Read and edit an existing plan on the first decision after restoration.
        if len(plan.production[33].find(entity_id=4)) != 1:
            return 0
        plan.production[33].update({"batches": 2}, entity_id=4)
    elif kernel.tick == 2 or kernel.tick == 3:
        # Only the switching case forces a new decision at these boundaries.
        return 30
    elif kernel.tick != 61 and kernel.tick != 91:
        return 0
    return 30


@decide(labels=[1], mode="once")
def group(subjects, plan):
    if (5 in kernel.subjects) != (kernel.tick == 1):
        return plan, 0
    if kernel.mode == "allocate":
        return plan, 30
    return plan, schedule(plan)


def market():
    return [], [], []


def allocate():
    if kernel.gi.tick != kernel.tick - 1:
        return 0
    return schedule(kernel.plan)


def regulate():
    if kernel.gi.households[7].population == 2 and kernel.tick <= 2:
        if kernel.mode == "market":
            kernel.switch("allocate", pending="keep")
        else:
            kernel.switch("market", pending="keep")
    return RegulateDecl()


def order_due(orders):
    ids = []
    for order in orders:
        ids.append(order.order_id)
    # The second receipt in tick 31 is the new, zero-duration shipment.
    if kernel.tick == 31 and kernel.gi.households[7].population == 3 and ids and ids[0] >= 60:
        return []
    return ids


def declare_bankruptcy(cases):
    if kernel.tick == 2:
        return [5]
    return []


def admit(fill):
    return True


POLICY = dict(decide=group, market=market, allocate=allocate, regulate=regulate, order_due=order_due,
              declare_bankruptcy=declare_bankruptcy, admit=admit)
SOURCE = "from ese import kernel, decide, RegulateDecl\n" + "\n".join(
    getsource(fn) for fn in (schedule, *POLICY.values()))


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    return build_debug_native(SOURCE, tmp_path_factory.mktemp("c4"))


def make_world(tmp_path, people):
    definition = world(labels={e: [1] for e in range(3, 9)}, pay_period=10,
                       holdings=[(3, 0, 10), (4, 0, 4000), (3, 2, 201), (3, 3, 100)])
    definition["households"][7] = (people, 0)
    path = tmp_path / "initial.bin"
    build_world(definition).write(str(path))
    return path


@pytest.fixture
def initial(tmp_path):
    return make_world(tmp_path, 1)


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_switch_both_ways_without_consuming_future_work_twice(binary, tmp_path, mode):
    path = make_world(tmp_path, 2)
    hot = TickRunner({"path": path}, POLICY, mode=mode, runtime="hot", check=True)
    new = ["--world", path, "--mode", mode]
    full = execute(binary, *new, "--ticks", 4)
    other = "allocate" if mode == "market" else "market"
    for tick, expected in enumerate((mode, other, mode, mode), 1):
        hot.step()
        saved = tmp_path / str(tick)
        result = execute(binary, *new, "--ticks", 1, "--save", saved)
        assert result["mode"] == expected
        assert saved.read_bytes() == hot.engine.snapshot().encode()
        assert result["reports"] == full["reports"][tick - 1:tick]
        hot = TickRunner.load(saved, POLICY, runtime="hot", check=True)
        new = ["--load", saved]


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_late_failure_after_edit_replays_from_saved_queues(binary, tmp_path, mode):
    path = make_world(tmp_path, 3)
    saved, output, log = (tmp_path / name for name in ("30", "31", "reports"))
    hot = TickRunner({"path": path}, POLICY, mode=mode, runtime="hot", check=True)
    hot.run(30)
    before = hot.engine.snapshot()
    execute(binary, "--world", path, "--mode", mode, "--ticks", 30, "--save", saved)
    assert saved.read_bytes() == before.encode()
    log.write_bytes(b"previous\n")
    for _ in range(2):
        with pytest.raises(ValueError, match="order_due"):
            hot.step()
        assert_failed(hot)
        hot = TickRunner.load(saved, POLICY)
        assert hot.engine.snapshot() == before
        message = execute(binary, "--load", saved, "--ticks", 1, "--save", output,
                          "--log", log, fail=True)
        assert "order_due" in message and not output.exists()
        assert saved.read_bytes() == before.encode() and log.read_bytes() == b"previous\n"


@pytest.mark.parametrize("mode", ["market", "allocate"])
def test_hundred_ticks_and_cross_runtime_restore(binary, initial, mode, tmp_path):
    hot = TickRunner({"path": initial}, POLICY, seed=42, mode=mode, runtime="hot", reports=True,
                     check=True, mi_period=7, mi_noise="0.05", gi_noise="0.05")
    states = [hot.engine.snapshot().encode()]
    for _ in range(100):
        hot.step()
        states.append(hot.engine.snapshot().encode())
    middle = json.loads(states[30])
    business = middle["business"]
    assert business["bankrupt"] == [5] and business["tasks"] and business["debts"]
    assert len(middle["pending"]) == 4
    assert hot.defaults[0]["tick"] == 2 and hot.defaults[0]["default_amount"] == 2
    changes = [sha256(state).digest() for state in states]
    new = ["--world", initial, "--mode", mode, "--seed", 42,
           "--mi-period", 7, "--mi-noise", "0.05", "--gi-noise", "0.05"]
    end = tmp_path / "end"
    full = execute(binary, *new, "--ticks", 100, "--save", end)
    assert end.read_bytes() == states[100]
    assert full["state_hash"] == [item.hex() for item in changes]
    assert full["fingerprint"] == sha256(b"".join(changes)).hexdigest()
    assert full["defaults"] == hot.defaults
    assert full["replay_match"] is None
    for day in (2, 4, 7, 9, 30):
        point, copy, final = (tmp_path / f"{name}-{day}" for name in ("point", "copy", "final"))
        first = execute(binary, *new, "--ticks", day, "--save", point)
        assert point.read_bytes() == states[day]
        execute(binary, "--load", point, "--ticks", 0, "--save", copy)
        assert point.read_bytes() == copy.read_bytes()
        resumed = TickRunner.load(point, POLICY, check=True, runtime="hot")
        assert resumed.save(day, tmp_path / "hot").read_bytes() == states[day]
        for tick in range(day + 1, 101):
            resumed.step()
            assert resumed.engine.snapshot().encode() == states[tick]
        last = execute(binary, "--load", tmp_path / "hot", "--ticks", 100 - day, "--save", final)
        assert final.read_bytes() == end.read_bytes()
        assert first["reports"] + last["reports"] == full["reports"]
        assert first["state_hash"] + last["state_hash"][1:] == full["state_hash"]


@pytest.mark.parametrize("mode,options", [("market", {}), ("allocate", {"debug": True})])
def test_admission_experiment(initial, mode, options):
    config = dict(world={"path": initial}, ticks=3, mode=mode, entry="admit", seeds=[42, 91])
    hot = experiment(**config, runtime="hot", strategies=POLICY,
                     alternatives={"yes": admit, "no": lambda fill: False})
    native = experiment(**config, runtime="compiled", strategies=SOURCE, **options,
                        alternatives={"yes": getsource(admit), "no": "def admit(fill): return False"})
    for seed_index in range(2):
        for variant in ("yes", "no"):
            report = native[variant][seed_index]
            for key in ("state_hash", "fingerprint", "seed", "ticks", "defaults", "replay_match"):
                assert report[key] == hot[variant][seed_index][key]
        assert native["yes"][seed_index]["state_hash"][1] != native["no"][seed_index]["state_hash"][1]


@pytest.mark.parametrize("replacement", [
    "def other(fill): return False",
    "def admit(fill): return False\nother = 3",
    "@decide(entity_id=7)\ndef admit(fill): return True",
])
def test_compiled_experiment_keeps_the_rest_of_the_program(replacement):
    with pytest.raises(ValueError, match="admit"):
        variants(SOURCE, "admit", {"bad": replacement})
