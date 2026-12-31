"""C4. Replay the seven-column journal from each run's own byte offset."""
from hashlib import sha256
from inspect import getsource
import json

import pytest

from ese_driver import decide, kernel, ledger, replay, run
from test_native import build_debug_native, execute
from test_scopes import world
from tick_runner import build_world


def schedule(plan):
    if kernel.tick == 1:
        plan.loans[1].add(seller_id=3, buyer_id=6, good_id=0, qty=100, price=0, duration=1)
        plan.goods[1].add(seller_id=7, buyer_id=6, good_id=71, qty=1, price=40)
        plan.production[1].add(entity_id=7, recipe=8, batches=1)
        # A bankruptcy decision at the next clearing cancels this pending sale.
        plan.goods[2].add(seller_id=6, buyer_id=7, good_id=71, qty=1, price=40)


@decide(labels=[2], mode="once")
def group(subjects, plan):
    if kernel.mode == "market":
        schedule(plan)
    return plan, 1


def market():
    return [], [], []


def allocate():
    schedule(kernel.plan)
    return 1


def admit(fill):
    return True


def declare_bankruptcy(cases):
    if kernel.tick == 2:
        if kernel.gi.households[3].population == 2:
            return [99]
        if kernel.gi.households[3].population == 3:
            return [6]
    return []


def kind(template):
    return "用户/" + template


POLICY = dict(decide=group, market=market, allocate=allocate, admit=admit,
              declare_bankruptcy=declare_bankruptcy, kind=kind)
DEFAULT = dict(tick=2, debt_id=0, creditor_id=3, debtor_id=6, default_amount=40)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    source = "from ese import decide, kernel\n"
    source += "\n".join(getsource(fn) for fn in (schedule, *POLICY.values()))
    return build_debug_native(source, tmp_path_factory.mktemp("native-journals"))


@pytest.fixture
def definition():
    d = world({3: [2], 6: [2], 7: [2]})
    d["households"][3] = (1, 100)
    d["goods"] = [(71, [], 1)]
    d["holdings"] = [(6, 71, 4), (7, 71, 1)]
    return d


@pytest.mark.parametrize("mode", ["allocate", "market"])
def test_native_replay_and_defaults_match_hot(binary, definition, mode, tmp_path):
    path, initial, end, moves, defaults, reports = (tmp_path / s for s in
        ("world", "initial", "end", "moves", "defaults", "reports"))
    build_world(definition).write(str(path))
    args = ["--world", path, "--mode", mode, "--seed", 42]
    execute(binary, *args, "--ticks", 0, "--save", initial)
    quiet = execute(binary, *args, "--ticks", 3, "--save", end)
    assert quiet["replay_match"] is None and quiet["defaults"] == [DEFAULT]
    assert quiet["tick"] == 4 and quiet["ticks"] == 3 and quiet["seed"] == 42
    assert quiet["state_hash"][0] == sha256(initial.read_bytes()).hexdigest()
    assert quiet["state_hash"][-1] == sha256(end.read_bytes()).hexdigest()
    assert quiet["fingerprint"] == sha256(bytes.fromhex("".join(quiet["state_hash"]))).hexdigest()
    original = end.read_bytes()
    hot_moves = tmp_path / "hot"
    hot = run(world=definition, strategies=POLICY, seed=42, ticks=3, hashes=True, reports=True,
              mode=mode, runtime="hot", log=hot_moves)
    prefix = '{"历史":true}\n'.encode()
    moves.write_bytes(prefix)
    defaults.write_bytes(prefix)
    logged = execute(binary, *args, "--ticks", 3, "--moves", moves, "--default-log", defaults,
                     "--log", reports, "--save", end)
    assert logged == dict(quiet, replay_match=True, reports=[], defaults=[])
    assert json.loads(json.dumps(hot)) == {k: dict(quiet, replay_match=True)[k] for k in hot}
    assert original == end.read_bytes() and moves.read_bytes().startswith(prefix)
    assert [json.loads(b) for b in reports.read_bytes().splitlines()] == quiet["reports"]
    rows = [json.loads(b) for b in moves.read_bytes()[len(prefix):].splitlines()]
    assert rows == [json.loads(b) for b in hot_moves.read_bytes().splitlines()]
    assert any(m["kind"] == "用户/production" and m["src"] is None for m in rows)
    assert all(set(m) == {"tick", "seq", "kind", "good_id", "qty", "src", "dst"} for m in rows)
    for _ in range(2):
        assert replay(moves, initial.read_text(encoding="utf8"), len(prefix)) == ledger(original)
    assert run(world={"path": path}, strategies=binary, runtime="compiled", mode=mode,
               seed=42, ticks=3, log=moves, default_log=defaults) == dict(quiet, replay_match=True)
    assert [json.loads(b) for b in moves.read_bytes()[len(prefix):].splitlines()] == rows * 2
    assert defaults.read_bytes().startswith(prefix)
    assert [json.loads(b) for b in defaults.read_bytes()[len(prefix):].splitlines()] == [DEFAULT] * 2


def test_native_default_is_neither_repeated_on_resume_nor_logged_on_failure(binary, definition, tmp_path):
    path, checkpoint, defaults, moves = (tmp_path / s for s in ("w", "day2", "defaults", "moves"))
    build_world(definition).write(str(path))
    args = ["--world", path, "--mode", "allocate", "--ticks", 2, "--default-log", defaults]
    execute(binary, *args, "--save", checkpoint)
    original = defaults.read_bytes()
    assert json.loads(original) == DEFAULT
    resumed = execute(binary, "--load", checkpoint, "--ticks", 1, "--default-log", defaults,
                      "--moves", moves)
    assert resumed["defaults"] == [] and resumed["replay_match"]
    assert defaults.read_bytes() == original
    for population in (2, 3):
        definition["households"][3] = (population, 100)
        build_world(definition).write(str(path))
        if population == 2:
            assert "破产" in execute(binary, *args, fail=True)
            assert defaults.read_bytes() == original
        else:
            result = execute(binary, *args)
            assert result["bankrupt"] == {"6": {"cash": 0, "inventory": {"71": 5}, "outstanding": 40}}


def test_native_journals_protect_inputs_and_detect_aliases(binary, definition, tmp_path):
    path, log, alias = (tmp_path / s for s in ("w", "log", "alias"))
    build_world(definition).write(str(path))
    args = ["--world", path, "--mode", "market", "--ticks", 1]
    old = path.read_bytes()
    for option in ("--moves", "--default-log"):
        assert "来源" in execute(binary, *args, option, path, fail=True)
    assert path.read_bytes() == old
    log.write_bytes(b"old\n")
    alias.hardlink_to(log)
    for other in ("--log", "--default-log", "--save"):
        assert "不同文件" in execute(binary, *args, "--moves", alias, other, log, fail=True)
    assert log.read_bytes() == b"old\n"


def test_empty_ledger_and_zero_rounds(binary, definition, tmp_path):
    definition["holdings"] = []
    definition["households"] = {e: (1, 0) for e in (3, 4, 5)}
    path, moves, checkpoint = (tmp_path / s for s in ("empty", "moves", "saved"))
    build_world(definition).write(str(path))
    run_args = ["--world", path, "--mode", "allocate", "--moves", moves, "--save", checkpoint]
    zero = execute(binary, *run_args, "--ticks", 0)
    assert zero["state_hash"] == [sha256(checkpoint.read_bytes()).hexdigest()]
    assert zero["ticks"] == 0 and zero["replay_match"] and not moves.read_bytes()
    paused = execute(binary, *run_args, "--ticks", 1, "--interrupt")
    assert paused == dict(zero, status="paused")
    resumed = execute(binary, "--load", checkpoint, "--moves", moves, "--ticks", 1)
    assert resumed["replay_match"] and resumed["state_hash"][0] == zero["state_hash"][0]
    assert resumed["ticks"] == 1 and [json.loads(line)["kind"] for line in
                                      moves.read_bytes().splitlines()] == ["用户/production"]


@pytest.mark.parametrize("hashes", [True, False])
@pytest.mark.parametrize("reports", [True, False])
def test_independent_native_output_switches(binary, definition, tmp_path, hashes, reports):
    initial, end, reference, defaults, moves = (tmp_path / s for s in
                                                ("input", "end", "full", "defaults", "moves"))
    build_world(definition).write(str(initial))
    args = ["--world", initial, "--mode", "market", "--ticks", 3, "--seed", 1]
    full = execute(binary, *args, "--save", reference, "--reports", "on", "--hashes", "on")
    actual = execute(binary, *args, "--save", end, "--moves", moves, "--default-log", defaults,
                     "--reports", "on" if reports else "off", "--hashes", "on" if hashes else "off")
    assert end.read_bytes() == reference.read_bytes()
    assert actual["ticks"] == 3 and actual["replay_match"] is True
    assert actual["state_hash"] == (full["state_hash"] if hashes else [])
    assert actual["fingerprint"] == (full["fingerprint"] if hashes else None)
    assert actual["reports"] == (full["reports"] if reports else [])
    assert actual["defaults"] == ([DEFAULT] if reports else [])
    assert json.loads(defaults.read_bytes()) == DEFAULT
    via_driver = run(world={"path": initial}, strategies=binary, runtime="compiled", seed=1,
                     mode="market", ticks=3, hashes=hashes, reports=reports)
    assert via_driver == dict(actual, replay_match=None)


def test_native_switch_validation_and_checkpoint_protection(binary, definition, tmp_path):
    initial, target = tmp_path / "initial", tmp_path / "out"
    build_world(definition).write(str(initial))
    flags = ["--world", initial, "--mode", "market", "--ticks", 3]
    for invalid in (["--hashes", "true"], ["--reports", "2"], ["--checkpoint-every", "-1"],
                    ["--checkpoint-every", "1"], ["--reports", "off", "--log", target],
                    ["--checkpoint", target, "--checkpoint-every", "1", "--save", target],
                    ["--checkpoint", initial, "--checkpoint-every", "1"]):
        assert execute(binary, *flags, *invalid, fail=True)
        assert not target.exists()
    execute(binary, *flags, "--checkpoint", target, "--checkpoint-every", 0)
    assert not target.exists()
    run(strategies=binary, world={"path": initial}, runtime="compiled", mode="market", seed=1,
        ticks=3, hashes=False, reports=False, checkpoint_every=2, checkpoint=target)
    assert json.loads(target.read_bytes())["tick"] == 3
    alias = tmp_path / "alias"
    alias.hardlink_to(target)
    original = target.read_bytes()
    assert "不同文件" in execute(binary, *flags, "--checkpoint", target, "--checkpoint-every", 1,
                             "--log", alias, fail=True)
    assert target.read_bytes() == original
