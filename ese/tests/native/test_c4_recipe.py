"""§4.7. A P0 recipe edit affects new starts, including after checkpoint recovery."""
from inspect import getsource
import json

import pytest

from driver.ese_driver import decide, interrupt, kernel
from ese_fixtures.native import build_debug_native, execute, read
from ese_fixtures.worlds import world
from driver.tick_runner import TickRunner, build_world


def schedule(plan):
    plan.production[1].add(entity_id=6, recipe=8, batches=2)
    plan.production[2].add(entity_id=6, recipe=8, batches=3)


@decide(entity_id=6)
def factory(me, plan):
    if kernel.mode == "market":
        schedule(plan)
    return plan, 30


def market():
    return [], [], []


def allocate():
    schedule(kernel.plan)
    return 30


@interrupt(when=lambda: kernel.tick == 2)
def revise():
    recipe = kernel.state["business"]["definition"]["recipes"]["8"]
    recipe[1]["71"] = 5
    recipe[3] = 2
    kernel.run()


POLICY = dict(decide=factory, market=market, allocate=allocate)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    source = "from ese import decide, kernel, interrupt\n" + "\n".join(
        getsource(fn) for fn in (schedule, factory, market, allocate, revise.body))
    return build_debug_native(source, tmp_path_factory.mktemp("c4-recipe"))


@pytest.fixture(params=["market", "allocate"])
def checkpoints(binary, tmp_path, request):
    definition = world()
    definition["recipes"][8] = ({}, {71: 1}, 0, 3)
    path, first, second, end = (tmp_path / p for p in ("world", "first", "second", "end"))
    build_world(definition).write(str(path))
    mode = request.param
    hot = TickRunner({"path": path}, POLICY, mode=mode, runtime="hot", macros=[revise])
    start = ["--world", path, "--mode", mode]
    for day, saved in ((1, first), (2, second), (4, end)):
        hot.run(day + 1 - hot.tick)
        execute(binary, *start, "--ticks", day, "--save", saved)
        assert saved.read_bytes() == hot.engine.snapshot().encode()
    return first, second, end


def replay(binary, checkpoint, ticks, end):
    hot = TickRunner.load(checkpoint, POLICY, macros=[revise])
    hot.run(ticks)
    replayed = checkpoint.with_suffix(".replay")
    result = execute(binary, "--load", checkpoint, "--ticks", ticks, "--save", replayed)
    assert hot.engine.snapshot().encode() == replayed.read_bytes() == end.read_bytes()
    assert [move[-1] for move in result["reports"][-1]["moves"]] == [2, 15]
    assert hot.ledger_of(6)[71]["hold"] == 4 + 2 + 15


def test_same_recipe_two_generations_finish_from_start_values(binary, checkpoints):
    first, second, end = checkpoints
    state = read(second)
    # Both tasks finish on tick 4. Reducing duration must not publish the older task a second time.
    old, new = state["business"]["tasks"]
    assert (old["due"], new["due"]) == (4, 4)
    assert old["started"] == dict(outputs={"71": 1}, workers=0, duration=3)
    assert new["started"] == dict(outputs={"71": 5}, workers=0, duration=2)
    assert [row["batches"] for row in state["gi"]["production"]["6"]] == [2, 3]
    assert not state["business"]["outputs"]
    assert read(end)["business"]["outputs"] == {"71": 17}
    assert not read(end)["business"]["tasks"]
    replay(binary, first, 3, end)
    replay(binary, second, 2, end)


def test_legacy_task_captures_recipe_before_next_macro(binary, checkpoints, tmp_path):
    first, _, end = checkpoints
    state = read(first)
    del state["business"]["tasks"][0]["started"]
    legacy = tmp_path / "legacy"
    legacy.write_text(json.dumps(state), encoding="utf8")
    replay(binary, legacy, 3, end)


def test_invalid_start_values_rejected_before_execution(binary, checkpoints, tmp_path):
    _, second, _ = checkpoints
    broken, output = tmp_path / "bad", tmp_path / "output"
    for key, value in [("duration", 0), ("duration", 99), ("workers", 1),
                       ("outputs", {}), ("outputs", {"71": 0}), ("outputs", {"72": 1})]:
        state = read(second)
        state["business"]["tasks"][0]["started"][key] = value
        broken.write_text(json.dumps(state), encoding="utf8")
        with pytest.raises(ValueError):
            TickRunner.load(broken, POLICY, macros=[revise])
        execute(binary, "--load", broken, "--ticks", 0, "--save", output, fail=True)
        assert not output.exists()
