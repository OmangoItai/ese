"""Scarf 规格 §4–7 的手算例、引擎实验和独立重演。"""
import csv
import json
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from fractions import Fraction as F

import pytest

from research.scarf import analysis, audit, recording, scarf, theory
from research.scarf.cases import Case, PRICES, matrix


@pytest.mark.parametrize("group,z", [
    ("CCW", (0, F(1, 6), -F(1, 6))), ("CW", (0, -F(1, 6), F(1, 6))),
    ("CONV", (-F(1, 3), F(1, 3), F(1, 3))),
])
def test_budget_and_clearing(group, z):
    assert theory.equilibrium(group, (10, 10, 10)) == (
        (1, 1, 1), ((5, 5, 0), (0, 5, 5), (5, 0, 5)))
    assert theory.equilibrium(group, (10, 20, 400)) == (
        (40, 20, 1), ((5, 10, 0), (0, 10, 200), (5, 0, 200)))
    assert theory.excess(group, (1, 1, 1)) == (0, 0, 0)
    assert theory.excess(group, (2, 1, 1)) == z
    for p in ((1, 2, 7), (3, 9, 8), (10, 5, 1)):
        net = theory.excess(group, p)
        assert theory.dot(net, p) == 0
        if group != "CONV":
            assert sum(d / x for d, x in zip(net, p)) == 0


def test_midpoint_by_hand():
    first, second = theory.discrete("CCW", (2, 1, 1), "0.08", 2)
    assert first[1][0] == (F(20, 3) * 10**8, F(20, 3) * 10**8, 0)
    assert first[2][0] == (-333333333, 666666667, 0)
    assert second[0] == (200000000, 100666667, 99333333)
    with pytest.raises(ValueError, match="非正"):
        theory.excess("CCW", (1, 0, 1))


def rows(folder, name):
    with (folder / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


@pytest.mark.parametrize("group", ["CCW", "CW", "CONV"])
@pytest.mark.parametrize("start", ["P1", "P0"])
def test_public_probe(tmp_path, monkeypatch, group, start):
    monkeypatch.setitem(PRICES, "P0", (10**8,) * 3)
    case = Case(group, start, 8, h="0.08")
    root = tmp_path / "sample"
    scarf.run(root, [case])
    readings = rows(root, "reads")
    quotes = rows(root, "quotes")
    assert all(x["demand"] == x["supply"] == "" for x in readings[:3])
    assert all(x["price_avg"] == "" for x in readings[3:])
    assert not rows(root, "trades")
    path = root / case.directory(1)
    assert not (path / "moves.jsonl").read_bytes()
    ticks = [json.loads(row) for row in (path / "ticks.jsonl").read_bytes().splitlines()]
    prev = 0
    for n, (p, _, orders) in enumerate(theory.discrete(
            group, (2, 1, 1) if start == "P1" else (1, 1, 1), case.h, 8)):
        batch = quotes[9*n:9*n+9]
        assert ticks[n]["expired"] == prev
        prev = sum(bool(r["order_id"]) for r in batch)
        assert ticks[n]["proposed"] == 0 and not ticks[n]["accepted"]
        for i, q in enumerate(batch):
            assert int(q["price"]) == int(q["limit"]) == p[i % 3]
            assert int(q["qty"]) * (-1 if q["side"] == "sell" else 1) == orders[i//3][i%3]
            assert tuple(int(q[k]) for k in "abc") == case.initial()[int(q["household"])]
        if start == "P0":
            assert prev > 0 and p == (10**8,) * 3
        if n < 7:
            for g, r in enumerate(readings[3*n+3:3*n+6]):
                assert int(r["demand"]) - int(r["supply"]) == sum(x[g] for x in orders)
    with pytest.raises(FileExistsError):
        scarf.run(root, [case])


@pytest.fixture(scope="module")
def policy_suite(tmp_path_factory):
    source = Path(__file__).parent / "native/src/lib.rs"
    binary = tmp_path_factory.mktemp("scarf") / "policy-tests.exe"
    subprocess.run(["rustc", "--edition=2021", "--test", source, "-o", binary], check=True)
    return binary


@pytest.mark.parametrize("rule", ["lagged_cash_and_joint_budget", "price_time_priority_and_separate_books",
                                  "probe_midpoint"])
def test_rust_rules(policy_suite, rule):
    result = subprocess.run([policy_suite, "--exact", f"model::tests::{rule}"], check=True,
                            capture_output=True)
    assert b"1 passed" in result.stdout


def test_reset_and_inputs(tmp_path):
    cases = [Case(g, "100", 5, 2) for g in ("CCW", "CW", "CONV")]
    root = tmp_path / "auction"
    scarf.run(root, cases)
    quotes, holdings = rows(root, "quotes"), rows(root, "holdings")
    draws = {}
    for case in cases:
        entries = [q for q in quotes if q["case"] == case.key]
        draws[case.key] = [(q["arrival"], q["shock"]) for q in entries]
        assert draws[case.key][:150] != draws[case.key][150:]
        for q in entries:
            if q["tick"] != "1":
                continue
            e = int(q["household"])
            assert tuple(int(q[k]) for k in "abc") == case.initial()[e]
            if q["period"] == "2":
                before = next(r for r in holdings if r["case"] == case.key and r["period"] == "1"
                              and r["household"] == str(e))
                assert q["price"] == before["next_a" if q["good_id"] == "2" else "next_b"]
        for n in (1, 2):
            path = root / case.directory(n)
            state = json.loads((path / "final.json").read_bytes())["state"]
            assert not state["pending"] and not state["clearing"]["entries"]
            assert state["ledger"]["move_count"] == len((path / "moves.jsonl").read_bytes().splitlines())
            for tick in map(json.loads, (path / "ticks.jsonl").read_bytes().splitlines()):
                assert tick["cleared_now"] == [f["order_id"] for f in tick["accepted"]]
    assert len(set(map(tuple, draws.values()))) == 1


def test_batches_and_denominators():
    formal = matrix("formal")
    assert len(formal) == len({c.key for c in formal}) == 39
    probes = [c for c in formal if c.h]
    assert len(probes) == 9 and {(c.h, c.ticks, c.seed) for c in probes} == {("0.08", 1000, 42)}
    assert sum(c.periods for c in formal if not c.h) == 450
    for group in ("CCW", "CW", "CONV"):
        assert [c.seed for c in formal if not c.h and c.group == group] == list(range(10))
        assert [c.seed for c in matrix("auction-100") if c.group == group] == [100, 101]
    a, b = analysis.Market(), analysis.Market()
    a.add(1, 100, 10000, 350000)
    a.add(90, 100, 30000, 1290000)
    assert a.price == 41 and a.late == 0
    period = analysis.period_row(formal[-1], 1, [a, b], 20, [0, 0])
    assert period["missing_b"] and period["inside"] is period["rho"] is period["price_num_b"] is None
    b.add(91, 100, 10000, 165000)
    assert analysis.period_row(formal[-1], 1, [a, b], 20, [0, 0])["inside"] == 1
    assert b.late == b.volume


def test_angle_boundaries_and_gaps():
    a, b, c, d = (1, 0), (0, 1), (-1, 0), (0, -1)
    assert analysis.angle(a, c) is analysis.angle((0, 0), d) is None
    assert analysis.angle(a, a) == 0
    r = analysis.motion([a, b, c, None, d, a, b, c, d, a], False)
    assert (r["segments"], r["positive"], r["negative"], r["longest"]) == (7, 7, 0, 5)
    assert (r["direction"], r["longest_turns"], r["full_turn"]) == ("CCW", 1.25, 1)
    split = analysis.motion([a, d, c, None, b, a, d], False)
    assert split["turns"] == -1 and split["full_turn"] == 0 and split["direction"] == "insufficient"
    missing = analysis.motion([None] * 4 + [a, b, c, d, a], False)
    assert missing["head_n"] == 1 and missing["closer"] is None
    assert analysis.motion([a, b, a, b, a, b, a, b, a], False)["direction"] == "zero"


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    cases = [Case("CCW", "P1", 6, h="0.08"), Case("CCW", "3", 4, 2), Case("CW", "3", 4, 2)]
    root = tmp_path_factory.mktemp("experiments") / "first"
    scarf.run(root, cases)
    audit.verify(root, cases=cases, derive=True)
    return root, cases


@pytest.fixture
def tiny_run(sample, tmp_path):
    root, cases = sample
    return shutil.copytree(root, tmp_path / "copy"), cases


def test_independent_and_repeat(tiny_run, tmp_path):
    root, cases = tiny_run
    other = tmp_path / "repeat"
    scarf.run(other, cases)
    expected = audit.verify(root, cases=cases)
    assert audit.verify(root, raw=False, cases=cases) == expected
    assert audit.verify(other, cases=cases, derive=True) == expected
    assert audit.compare(root, other, logs=True) == 30
    (other / "reads.csv").write_text("wrong\n")
    with pytest.raises(ValueError, match="reads.csv"):
        audit.compare(root, other, logs=True)
    with pytest.raises(ValueError, match="另一目录"):
        audit.compare(root, root)


@pytest.mark.parametrize("table,column,period", [
    ("trades", "price", 1), ("quotes", "c", 2), ("quotes", "arrival", 2),
    ("reads", "demand", 1), ("holdings", "utility_num", 1), ("periods", "price_num_a", 2),
    ("probe", "next_supply", 1), ("summary", "turns", 0),
])
def test_detect_changed_record(tiny_run, table, column, period):
    root, cases = tiny_run
    data = rows(root, table)
    row = next(r for r in data if int(r.get("period", 0)) == period and r[column])
    row[column] = str(float(row[column]) + 1) if column == "turns" else str(int(row[column]) + 1)
    with (root / f"{table}.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(row))
        writer.writeheader()
        writer.writerows(data)
    with pytest.raises(ValueError, match=f"{table}.csv"):
        audit.verify(root, cases=cases)


@pytest.mark.parametrize("problem", ["missing_period", "double_payment", "wrong_ledger", "extra_entry"])
def test_detect_broken_settlement(tiny_run, problem):
    root, cases = tiny_run
    path = root / cases[1].directory(2)
    log = path / "moves.jsonl"
    if problem == "missing_period":
        path.rename(path.parent / "03")
    elif problem == "double_payment":
        lines = log.read_text().splitlines()
        line = json.loads(lines[1])
        line["qty"] *= 2
        lines[1] = json.dumps(line)
        log.write_text("\n".join(lines) + "\n")
    elif problem == "wrong_ledger":
        final = path / "final.json"
        state = json.loads(final.read_bytes())
        state["state"]["ledger"]["rows"][3][0]["bal"][0] += 1
        final.write_text(json.dumps(state))
    else:
        with log.open("a") as file:
            file.write("{}\n")
    with pytest.raises(ValueError, match="期目录|流水|期末账"):
        audit.verify(root, cases=cases)


@pytest.mark.parametrize("kind,field", [("t2_fill", "good_id"), ("t3_settle", "dst")])
def test_reject_wrong_move_before_carry(tmp_path, monkeypatch, kind, field):
    root = tmp_path / "failure"
    case = Case("CCW", "3", 4, 2)
    run_period = scarf.play

    def corrupt(case, initial, roster, path):
        result = run_period(case, initial, roster, path)
        # 保持行长、量价、批准单和交收编号原样，只替换商品或收货人。
        log = path / "moves.jsonl"
        lines = log.read_bytes().splitlines(keepends=True)
        for i, raw in enumerate(lines):
            row = json.loads(raw)
            if row["kind"] == kind and row["good_id"] == 2:
                if field == "good_id":
                    row[field] = 3
                else:
                    row[field][0] += 1 if row[field][0] < 17 else -1
                lines[i] = json.dumps(row, separators=(",", ":")).encode() + b"\n"
                assert len(lines[i]) == len(raw) and row["tick"] == 1
                break
        else:
            pytest.fail("首轮没有 A 的交收流水")
        log.write_bytes(b"".join(lines))
        return result

    monkeypatch.setattr(scarf, "play", corrupt)
    with pytest.raises(ValueError, match="交收流水不符"):
        scarf.run(root, [case])
    failure = json.loads((root / case.directory(1) / "failure.json").read_bytes())
    assert failure["key"] == [case.key, 1, 1]
    assert not rows(root, "holdings") and not (root / case.directory(2)).exists()


@pytest.mark.parametrize("line,bad,reason,tick,reports", [
    (16, "0 5", "shock outside", 1, 0),
    (16 + 2*30, "0 5", "shock outside", 3, 2),
    (1, "10 0", "invalid expected price", 1, 1),
])
def test_preserve_failed_tick(tmp_path, monkeypatch, line, bad, reason, tick, reports):
    root = tmp_path / "failure"
    case = Case("CCW", "0", 8, 2)
    raw = recording.period_inputs

    @contextmanager
    def corrupt(case, folder, rng, memory):
        with raw(case, folder, rng, memory):
            path = folder / "inputs"
            rows = path.read_text().splitlines()
            rows[line] = bad
            path.write_text("\n".join(rows))
            yield

    monkeypatch.setattr(recording, "period_inputs", corrupt)
    with pytest.raises(ValueError, match=f"执行轮数不符|{reason}"):
        scarf.run(root, [case])
    entry = json.loads((root / "manifest.json").read_bytes())["cases"][0]
    assert (entry["status"], entry["period"], entry["tick"]) == ("failed", 1, tick)
    path = root / case.directory(1)
    failure = json.loads((path / "failure.json").read_bytes())
    assert failure["key"] == [case.key, 1, tick] and reason in failure["native"]
    diag = path / "diagnostic"
    assert (diag / "inputs").exists() and not rows(root, "trades")
    completed = (path / "ticks.jsonl").read_bytes().splitlines()
    assert len(completed) == reports
    assert len((diag / "quotes").read_bytes().splitlines()) == (tick-1)*30
    assert len((diag / "reads").read_bytes().splitlines()) == (tick-1)*2
    actual = sum(json.loads(row)["proposed"] for row in completed)
    assert len((diag / "proposals").read_bytes().splitlines()) == actual
    if tick > 1:
        assert actual > 0
