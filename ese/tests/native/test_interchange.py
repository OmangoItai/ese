"""Each v9 example in ese/docs/design/kernel/encoding.md is an interchange contract."""
from hashlib import sha256
from inspect import getsource
import json
from struct import pack

from ese.compiler.adapter import build_native
from driver.ese_driver import run
from ese_fixtures.native import execute
from driver.tick_runner import TickRunner, build_world
from tools.fixtures.interchange import admit, MARKET_CHECKPOINT, MARKET_END, market_world, schedule, market
from ese_fixtures.interchange import CHECKPOINT, OPTIONS, HASHES, allocate, small

FINGERPRINT = "c1ed7e4c1b07cf9eac1b087981e6e14bc429ea86ff1ce4404258c6dc4533a27f"


def encode_fixture(state):
    """Encode the reference v9 layout independently of the Loader and Rust."""
    catalogue = state["book"]["catalogue"]
    definition = state["business"]["definition"]
    rows = {}
    for entity, good, amount in state["initial_hold"]:
        rows.setdefault(entity, []).append((good, amount))

    out = bytearray(pack("<8sIII", b"ESEWRLD2", 9, len(definition["entity_kinds"]), catalogue["n_goods"]))
    for key, labels in catalogue["labels_by_good"].items():
        duration = catalogue["delivery_durations"][key]
        out.extend(pack("<III", int(key), duration, len(labels)))
        for label in labels:
            out.extend(pack("<I", label))
    out.extend(pack("<I", len(rows)))
    for entity, slots in rows.items():
        out.extend(pack("<II", entity, len(slots)))
        for good, amount in slots:
            out.extend(pack("<Iqqq", good, amount, 0, 0))
    payload = json.dumps(definition, separators=(",", ":")).encode()
    return bytes(out) + pack("<Q", len(payload)) + payload


def test_world_and_hot_checkpoint(tmp_path):
    draft = small()
    world = draft.build()
    blob = draft.export(tmp_path / "small.bin").read_bytes()
    assert blob == encode_fixture(json.loads(CHECKPOINT.read_bytes()))
    assert len(blob) == 671 and world.fingerprint == "fnv1a64:59399cc6c4d21910"
    assert sha256(blob).hexdigest() == "1fd7d68d25b3b31371601d5ff2df67c0449cc1789190d654ae0253031cfca1c5"
    strategies = dict(allocate=allocate, admit=admit)
    options = dict(world=world.world, strategies=strategies, runtime="hot", **OPTIONS)
    report = run(**options, ticks=2, hashes=True)
    assert report["state_hash"] == HASHES and report["fingerprint"] == FINGERPRINT

    runner = TickRunner(**options)
    runner.step()
    saved = runner.save(1, tmp_path / "first.json")
    assert sha256(saved.read_bytes()).hexdigest() == HASHES[1]
    assert saved.read_bytes() == CHECKPOINT.read_bytes()
    state = json.loads(saved.read_bytes())
    assert state["mode"] == "allocate"
    quote = state["market"]["goods"]["2"]
    assert (quote["volume"], quote["price_avg"], quote["turnover"]) == (96, 246, 250)
    assert state["gi"]["transit"]["0"]["qty"] == 96
    assert state["pending"]["0"] == {"goods": 100, "net": 250, "tax": 0}
    resumed = TickRunner.load(saved, strategies)
    assert runner.step() == resumed.step()
    assert runner.engine.snapshot() == resumed.engine.snapshot()
    assert resumed.ledger_of(3)[2]["hold"] == 100
    assert resumed.ledger_of(6)[0]["hold"] == 6250
    reference = TickRunner.load(CHECKPOINT, strategies)
    assert reference.engine.snapshot().encode() == CHECKPOINT.read_bytes()
    reference.step()
    assert reference.engine.snapshot() == resumed.engine.snapshot()
    assert sha256(reference.engine.snapshot().encode()).hexdigest() == HASHES[2]


def test_native_reads_and_writes_reference_checkpoint(tmp_path):
    source = "from ese import kernel\n" + getsource(allocate) + "\n" + getsource(admit)
    binary = build_native(source, tmp_path / "program", debug=True)
    world = small().export(tmp_path / "small.bin")
    path = tmp_path / "first.json"
    args = ["--world", world, "--mode", "allocate", "--seed", 42, "--mi-period", 2,
            "--mi-noise", "0.05", "--gi-noise", "0.05"]
    execute(binary, *args, "--ticks", 1, "--save", path)
    assert path.read_bytes() == CHECKPOINT.read_bytes()
    assert sha256(path.read_bytes()).hexdigest() == HASHES[1]
    result = execute(binary, *args, "--ticks", 2)
    assert result["state_hash"] == HASHES and result["fingerprint"] == FINGERPRINT
    end = tmp_path / "second.json"
    execute(binary, "--load", path, "--ticks", 1, "--save", end)
    assert sha256(end.read_bytes()).hexdigest() == HASHES[2]
    execute(binary, "--load", CHECKPOINT, "--ticks", 1, "--save", end)
    assert sha256(end.read_bytes()).hexdigest() == HASHES[2]


def test_market_debt_employment_and_schedule(tmp_path):
    strategies = dict(decide=schedule, market=market, admit=admit)
    runner = TickRunner(market_world(), strategies, mode="market", runtime="hot", seed=42)
    runner.step()
    raw = MARKET_CHECKPOINT.read_bytes()
    assert json.loads(raw)["mode"] == "market"
    assert sha256(raw).hexdigest() == "ff0a689de4c8b2be4fc480bf9ec243eae2daa8a9342f52176123fc10ba3c4e4c"
    assert runner.save(1, tmp_path / "first.json").read_bytes() == raw
    initial = tmp_path / "initial.bin"
    assert build_world(market_world()).write(str(initial)) == "fnv1a64:aa1a1d3a3a5972d2"
    assert initial.read_bytes() == encode_fixture(json.loads(raw))

    resumed = TickRunner.load(MARKET_CHECKPOINT, strategies)
    for tick in range(2, 11):
        assert runner.step() == resumed.step()
        assert runner.engine.snapshot() == resumed.engine.snapshot()
        state = json.loads(runner.engine.snapshot())
        if tick == 4:
            assert runner.ledger_of(5)[0]["hold"] == 2985
            assert state["business"]["payroll"][0]["earned"] == 1800
        if tick == 5:
            assert runner.ledger_of(5)[0]["hold"] == 785
            assert state["business"]["income"] == {"3": 2200}
        if tick == 7:
            assert not state["book"]["orders"]
    business = state["business"]
    assert business["outputs"] == {"2": 2400}
    assert [(d["creditor"], d["outstanding"], d["wage"]) for d in business["debts"].values()] == [
        (3, 1215, True), (4, 1000, True)]
    assert not resumed.defaults
    end = resumed.save(10, tmp_path / "end.json").read_bytes()
    assert sha256(end).hexdigest() == MARKET_END

    source = "from ese import kernel, decide\n" + "\n".join(getsource(f) for f in (schedule, market, admit))
    binary = build_native(source, tmp_path / "program")
    native = tmp_path / "native.json"
    execute(binary, "--world", initial, "--mode", "market", "--seed", 42, "--ticks", 1, "--save", native)
    assert native.read_bytes() == raw
    execute(binary, "--load", MARKET_CHECKPOINT, "--ticks", 9, "--save", native)
    assert native.read_bytes() == end
