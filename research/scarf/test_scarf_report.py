"""从随附原始量价独立核算报告中的统计量。测试不调用实验策略和重放算法。"""
import csv
import json
import math
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path
from statistics import fmean

import pytest


ROOT = Path(__file__).resolve().parent


def table(name):
    with (ROOT / "data" / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        yield from csv.DictReader(file)


def check_path(row, points, width):
    assert len(points) == int(row["valid"]) == int(row["points"])
    distances = [math.hypot(x, y) for x, y in points]
    assert float(row["head_rho"]) == pytest.approx(fmean(distances[:width]), abs=1e-11)
    assert float(row["tail_rho"]) == pytest.approx(fmean(distances[-width:]), abs=1e-11)
    # 直接求两个极角的主值差，独立于复算程序的叉积和点积算法。
    polar = [math.atan2(y, x) for x, y in points]
    differences = [math.remainder(b-a, math.tau) for a, b in zip(polar, polar[1:])]
    assert float(row["turns"]) == pytest.approx(sum(differences)/math.tau, abs=1e-11)
    assert int(row["segments"]) == len(points)-1
    if width == 5:
        assert int(row["positive"]) == sum(d > 0 for d in differences)
        assert int(row["negative"]) == sum(d < 0 for d in differences)
        excursions = [sum(differences[i:j]) for j in range(1, 15) for i in range(j)]
        assert bool(int(row["full_turn"])) == (max(map(abs, excursions)) >= math.tau)
        assert float(row["max_arc_turns"]) == pytest.approx(max(excursions, key=abs)/math.tau, abs=1e-11)
        assert bool(int(row["closer"])) == (sum(distances[-5:]) < sum(distances[:5]))


def test_trial_paths():
    grouping = defaultdict(list)
    for row in table("probe"):
        grouping[row["case"]].append(row)
    assert len(grouping) == 9
    for s in table("summary"):
        if s["mode"] == "auction":
            continue
        data = grouping.pop(s["case"])
        assert len(data) == 3000 and s["numerical"] == s["predicted"] == "1"
        prices = []
        for j, r in enumerate(data):
            assert (int(r["tick"]), int(r["good_id"])) == (1+j//3, 2+j%3)
            assert int(r["demand"]) - int(r["supply"]) == int(r["net"])
            assert r["next_demand"] == (r["demand"] if j < 2997 else "")
            assert r["next_supply"] == (r["supply"] if j < 2997 else "")
            if j % 6 < 3:
                assert r["phase"] == "base" and float(r["error"]) < .001
                assert abs(float(r["theory"]) - int(r["price"])/10**8) == pytest.approx(float(r["error"]))
                prices.append(int(r["price"]))
            else:
                assert r["phase"] == "mid" and r["theory"] == r["error"] == ""
        assert max(float(r["error"]) for r in data if r["error"]) == float(s["max_error"])
        triples = list(zip(*[iter(prices)]*3, strict=True))
        check_path(s, [((a-c)/c, (b-c)/c) for a, b, c in triples], 50)
        if s["group"] == "CONV":
            assert float(s["tail_rho"]) < 2e-7
        else:
            assert s["direction"] == s["group"] and abs(float(s["turns"])) > 2
            assert float(s["tail_rho"]) > float(s["head_rho"])/4
    assert not grouping


def test_auction_data_and_results():
    totals = defaultdict(Counter)
    movements, lines, ids = Counter(), Counter(), set()
    for r in table("trades"):
        key = r["case"], int(r["period"])
        trade = (*key, int(r["trade_id"]))
        assert trade not in ids
        ids.add(trade)
        qty, paid = int(r["qty"]), int(r["payment"])
        assert qty * int(r["price"]) == paid * 10000 and paid > 0
        g = "a" if r["good_id"] == "2" else "b"
        assert int(r["good_id"]) in (2, 3)
        totals[key]["volume_"+g] += qty
        totals[key]["payment_"+g] += paid
        totals[key]["trades_"+g] += 1
        for party, sign in (("buyer", 1), ("seller", -1)):
            e = int(r[party])
            movements[key, e, g] += sign * qty
            movements[key, e, "c"] -= sign * paid
        assert r["log_file"] == f"{key[0]}/{key[1]:02d}/moves.jsonl"
        for col in ("first_line", "fill_last", "settle_first", "last_line"):
            lines[key, int(r[col])] += 1
    assert len(ids) == 38580 and len(lines) == 154320 and set(lines.values()) == {1}
    manifest = json.loads((ROOT / "data/manifest.json").read_bytes())
    initial = {c["case"]: {r["id"]: r["abc"] for r in c["households"]} for c in manifest["cases"]}
    utility = defaultdict(list)
    for r in table("holdings"):
        key, e = (r["case"], int(r["period"])), int(r["household"])
        if key[0].startswith("probe-"):
            assert int(r["utility_num"]) == 0
            continue
        for col, n in zip("abc", initial[key[0]][e]):
            assert int(r[col]) == n + movements[key, e, col]
        a, b, c = (F(int(r[col]), n) for col, n in zip("abc", (2500, 5000, 100000)))
        u = min(a, b) if e < 8 else min(b, c) if e < 13 else min(a, c)
        assert u == F(int(r["utility_num"]), int(r["utility_den"]))
        utility[key].append(u)
    assert len(utility) == len(totals) == 450
    points = defaultdict(list)
    for r in table("periods"):
        if not r["case"].startswith("auction-"):
            continue
        key = r["case"], int(r["period"])
        row = totals[key]
        assert len(utility[key]) == 15 and sum(utility[key])/15 == F(r["mean_utility"])
        assert all(int(r[k]) == row[k] for k in row)
        assert r["valid"] == "1" and r["missing_a"] == r["missing_b"] == "0"
        a, b = (F(row["payment_"+k], row["volume_"+k]) for k in "ab")
        points[key[0]].append((a/40 - 1, b/20 - 1))
        assert int(r["inside"]) == (abs(a-40) <= 3.5 and abs(b-20) <= 3.5)
    observed = Counter()
    for r in table("summary"):
        if r["mode"] != "auction":
            continue
        seq = points.pop(r["case"])
        assert len(seq) == 15
        check_path(r, seq, 5)
        assert int(r["inside7"]) == sum(abs(40*a) <= 3.5 and abs(20*b) <= 3.5 for a, b in seq[-7:])
        for k in ("inside7", "full_turn", "closer"):
            observed[r["group"], k] += int(r[k])
        if r["group"] != "CONV":
            assert r["direction"] == r["group"]
    assert not points
    assert [[observed[g, k] for k in ("inside7", "full_turn", "closer")]
            for g in ("CCW", "CW", "CONV")] == [[0, 9, 0], [0, 10, 0], [2, 4, 1]]


def test_paired_differences():
    cases = {(row["group"], row["run"]): row for row in table("summary") if row["mode"] == "auction"}
    keys = set()
    for row in table("paired"):
        left, right, seed = row["left"], row["right"], row["seed"]
        keys.add((left, right, seed))
        a, b = cases[left, seed], cases[right, seed]
        for k in ("volume_a", "volume_b", "inside7", "mean_utility"):
            assert F(row[k]) == F(a[k]) - F(b[k])
        for k in ("head_rho", "tail_rho", "turns"):
            assert float(row[k]) == pytest.approx(float(a[k])-float(b[k]), abs=2e-12)
    assert len(keys) == 30


def test_pilot_selection():
    trials = list(table("pilot-probe"))
    assert len(trials) == 3
    for r in trials:
        assert (r["h"], r["fine_h"], r["points"]) == ("0.08", "0.04", "500")
        assert max(float(r[k]) for k in ("gap", "max_error", "fine_error")) <= .01
        for prefix in ("", "fine_"):
            assert float(r[prefix+"rk_gap"]) <= 1e-6
            assert float(r[prefix+"norm_drift"]) <= .001
            assert float(r[prefix+"product_drift"] or 0) <= .001
    all_periods = list(table("pilot-periods"))
    assert len(all_periods) == 90
    activity = list(table("pilot-auction"))
    assert {r["case"] for r in activity} == {f"auction-{g}-{s}" for g in ("CCW", "CW", "CONV")
                                              for s in (100, 101)}
    for row in activity:
        group = [r for r in all_periods if r["case"] == row["case"]]
        assert [int(r["period"]) for r in group] == list(range(1, 16))
        assert sum(int(r["valid"]) for r in group) == int(row["valid"]) == 15
        for g in "ab":
            total = sum(int(r["volume_"+g]) for r in group)
            late = sum(int(r["late_"+g]) for r in group)
            assert F(late, total) == F(row["share_"+g]) <= F(1, 10)
            assert all(1 <= int(r["first_"+g]) <= int(r["last_"+g]) <= 100 for r in group)


def test_chart_reproduction(tmp_path):
    from research.scarf.figures import render

    output = tmp_path / "charts"
    render(ROOT / "data", output)
    charts = sorted(output.glob("*.svg"))
    assert [f.stem for f in charts] == ["activity", "auction", "deviation", "probe"]
    for file in charts:
        assert file.read_bytes() == (ROOT / "figures" / file.name).read_bytes()
    with pytest.raises(FileExistsError):
        render(ROOT / "data", output)


def test_delivery_includes_reproducible_material():
    from tools.verify_delivery import REQUIRED

    folders = ("leontief", "cobweb", "zi", "scarf")
    for study in folders:
        base = ROOT.parent / study
        for name in ("SPEC.md", "SUMMARY.md", "theory.py", "figures.py", f"{study}.py"):
            assert f"research/{study}/{name}" in REQUIRED
        for sub, pattern in (("data", "*.csv"), ("figures", "*.svg")):
            files = list((base / sub).glob(pattern))
            assert files and all(f"research/{study}/{sub}/{f.name}" in REQUIRED for f in files)
    paths = {"research/scarf/test_scarf.py", "research/scarf/test_scarf_report.py", "research/scarf/data/manifest.json",
             "research/zi/data/benchmark.json", "research/EVALUATION.md"}
    paths.update(f"research/scarf/{name}.py" for name in ("cases", "analysis", "audit", "pilot", "recording", "scarf_native"))
    paths.update(f"research/scarf/native/{name}" for name in ("Cargo.toml", "src/lib.rs", "src/model.rs"))
    assert paths <= REQUIRED
