import json
from hashlib import sha256

import pytest

from driver.ese_driver import experiment, ledger, replay, run
from driver.tick_runner import TickRunner


def config(make):
    return dict(world=dict(initial_mi={71: 1}, household_count=0, households={}, recipes={}, precision=0, rate_precision=6, pay_period=1,
                           entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3,
                           enterprises={e: ([], 0) for e in range(3, 6)},
                           tax_ratio=(0, 1), labels={}, n_entities=6, goods=[(71, [], 1)], bank_id=1,
                           government_id=2, holdings=[(3,71,20),(4,0,200)]),
                strategies=make().policy.functions, ticks=4)


def reference(world, strategies, ticks, seed):
    runner = TickRunner(world, strategies, seed=seed, mode="market", runtime="hot", reports=True, hashes=True)
    # 单次运行的报告在单步字段之外还需保留资产流水和违约事件。
    runner._include_moves = True
    snapshots = [runner.engine.snapshot()]
    reports = []
    for _ in range(ticks):
        reports.append(runner.step())
        snapshots.append(runner.engine.snapshot())
    hashes = [sha256(s.encode("utf8")).digest() for s in snapshots]
    report = dict(seed=seed, ticks=ticks, reports=reports, state_hash=[h.hex() for h in hashes],
                  fingerprint=sha256(b"".join(hashes)).hexdigest(),
                  replay_match=None, defaults=[], bankrupt={})
    return report, snapshots[0], snapshots[-1]


def test_debug_only_applies_to_compilation(make):
    options = dict(config(make), seeds=[2, 1], entry="admit", alternatives={}, mode="market")
    with pytest.raises(ValueError, match="debug"):
        experiment(**options, runtime="hot", debug=True)
    with pytest.raises(TypeError, match="debug"):
        experiment(**options, runtime="compiled", debug="false")


def test_single_variable(make):
    cfg = config(make)
    seeds = [2, 1]
    alternatives = {"yes": lambda f: True, "no": lambda f: False, "same": lambda f: True}
    results = experiment(**cfg, seeds=seeds, entry="admit", alternatives=alternatives, mode="market", runtime="hot")
    assert results.keys() == alternatives.keys()
    for name, admit in alternatives.items():
        variant = dict(cfg, strategies=dict(cfg["strategies"], admit=admit))
        assert results[name] == [reference(**variant, seed=seed)[0] for seed in seeds]
    assert results["yes"] == results["same"]
    for a, b in zip(results["yes"], results["no"]):
        assert a["state_hash"][0] == b["state_hash"][0]
        assert a["state_hash"][1] != b["state_hash"][1]
        assert a["fingerprint"] != b["fingerprint"]


def test_report(make, tmp_path):
    kinds = []

    def kind(template):
        value = f"用户/{template}"
        kinds.append(value)
        return value

    cfg = config(make)
    cfg["strategies"]["kind"] = kind
    expected, initial, end = reference(**cfg, seed=1)
    assert run(**cfg, seed=1, mode="market", runtime="hot", reports=True, hashes=True) == expected
    path = tmp_path / "log"
    path.write_bytes('{"历史":true}\n'.encode())
    transit = [0, "in_transit"]
    moves = [
        (1, 0, 71, 10, [3, "hold"], transit),
        (1, 1, 0, 150, [4, "hold"], transit),
        (2, 0, 71, 10, transit, [4, "hold"]),
        (2, 1, 0, 150, transit, [3, "hold"]),
    ]
    for row in expected["reports"]:
        assert row["defaults"] == []
        assert [movement[1:] for movement in row["moves"]] == [
            [g, src, dst, q] for t, _, g, q, src, dst in moves if row["tick"] == t
        ]
    for _ in range(2):
        old = path.read_bytes()
        kinds.clear()
        assert run(**cfg, seed=1, log=path, mode="market", runtime="hot", reports=True, hashes=True) == dict(expected, replay_match=True)
        data = path.read_bytes()
        assert data.startswith(old)
        assert [json.loads(line) for line in data[len(old):].splitlines()] == [
            dict(tick=t, seq=i, kind=value, good_id=g, qty=q, src=src, dst=dst)
            for value, (t, i, g, q, src, dst) in zip(kinds, moves, strict=True)
        ]
        assert replay(path, initial, len(old)) == ledger(end) == replay(path, initial, len(old))
