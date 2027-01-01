"""两部门投入产出实验。用新目录核对公开结果，保留失败时的记录。"""
import csv
from dataclasses import replace
from fractions import Fraction
import json
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest
import esey

from research.leontief import leontief, report, theory
from research.leontief.theory import PAPER, Row, Table

EXPECTED = Table((Row(25, 20, 45, 55, 100, 0), Row(14, 6, 20, 30, 50, 0)), (50, 10, 60))


def test_esey_solves_one_declaration_twice(tmp_path, monkeypatch):
    worlds = []
    solve = esey.solve_industry

    def observe(world, **options):
        worlds.append(world)
        assert options["final_demand"] == {2: 55, 3: 30}
        return solve(world, **options)

    monkeypatch.setattr(esey, "solve_industry", observe)
    out = leontief.run(tmp_path / "annual")
    assert len(worlds) == 2 and worlds[0] is worlds[1]
    record = json.loads((out / "records.json").read_bytes())
    raw = record["first"]
    assert raw == record["second"]
    assert raw["status"] == "solved" and raw["precision"] == 2
    assert raw["period"] == [1, 2] and raw["goods"] == [2, 3]
    assert raw["opening"] == raw["closing_on_hand"] == {"2": 0, "3": 0}
    assert raw["recipes"]["0"]["inputs"] == {"2": 25, "3": 14}
    assert raw["recipes"]["1"]["inputs"] == {"2": 40, "3": 12}
    assert raw["recipes"]["0"]["outputs"] == {"2": 100}
    assert raw["recipes"]["1"]["outputs"] == {"3": 100}
    assert raw["final_demand"] == {"2": 5500, "3": 3000}
    assert raw["output"] == {"2": 10000, "3": 5000}
    assert raw["consumption"] == {"2": 4500, "3": 2000}
    assert raw["multiples"] == {"0": 100, "1": 50}


def test_three_way_comparison_and_emissions_bar(tmp_path):
    out = leontief.run(tmp_path / "report")
    summary = out / "summary.csv"
    assert summary.read_bytes().splitlines() == report.REFERENCE.read_bytes().splitlines()
    with summary.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 15 and sum(r["source"] == "由表11-1计算" for r in rows) == 4
    assert all(r["paper"] == r["theory"] == r["ese"] and r["passed"] == "yes" for r in rows)
    svg = out / "figures/emissions.svg"
    assert svg.read_bytes() == (report.HERE / "figures/emissions.svg").read_bytes()
    farm, factory = ET.parse(svg).findall(".//{*}g/{*}rect")
    assert float(farm.get("width")) == 5 * float(factory.get("width"))
    assert float(farm.get("x")) + float(farm.get("width")) == float(factory.get("x"))


def test_fractional_batches_and_changed_emission_rate():
    data = replace(PAPER, demand=(1, 0), coefficients=(("0.25", "0.50"), PAPER.coefficients[1]),
                   emissions=("0.50", "0.25"))
    raw = leontief.solve(leontief.declare(data), data.demand)
    assert raw.multiples == {0: Fraction(88, 59), 1: Fraction(14, 59)}
    assert raw.output[2] == Fraction(8800, 59)
    table = leontief.accounts(raw, data)
    assert table == theory.solve(data)
    assert table.rows[0].manufacturing == Fraction(7, 59)
    assert table.emissions == (Fraction(44, 59), Fraction(7, 118), Fraction(95, 118))


def test_infeasible_records_survive_retry(tmp_path):
    data = replace(PAPER, coefficients=(("1.00", "0.40"), PAPER.coefficients[1]))
    out = tmp_path / "impossible"
    with pytest.raises(ValueError, match="infeasible"):
        leontief.run(out, data)
    with pytest.raises(FileExistsError):
        leontief.run(out)
    raw = json.loads((out / "records.json").read_bytes())
    assert raw["inputs"]["coefficients"][0][0] == "1.00"
    assert raw["first"]["status"] == raw["second"]["status"] == "infeasible"
    assert raw["first"]["signed_status"] == "unique" and raw["first"]["signed_output"]
    assert not (out / "summary.csv").exists()


def test_theory_without_site_packages():
    output = subprocess.check_output([sys.executable, "-S", "-m", "research.leontief.theory"],
                                     cwd=report.HERE.parents[1])
    result = json.loads(output)
    assert [row["output"] for row in result["rows"]] == [100, 50]
    assert result["emissions"] == [50, 10, 60]
    assert theory.solve() == EXPECTED
    with pytest.raises(ValueError, match="没有唯一解"):
        theory.solve(replace(PAPER, coefficients=(("1", "0"), ("0", "1"))))


def test_failed_comparison_keeps_signed_errors(tmp_path):
    dest = tmp_path / "comparison"
    with pytest.raises(ValueError, match="农业"):
        leontief.run(dest, replace(PAPER, emissions=("0.49", "0.21")))
    with (dest / "summary.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["ese_minus_paper"] for r in rows[-3:]] == ["-1", "1/2", "-1/2"]
    assert all(r["passed"] == "no" for r in rows[-3:])
    assert not (dest / "figures").exists()


def test_reject_different_second_solve(tmp_path, monkeypatch):
    solve = leontief.solve
    world = leontief.declare(PAPER)
    results = iter([solve(world, PAPER.demand), solve(world, (56, 30))])
    monkeypatch.setattr(leontief, "solve", lambda world, demand: next(results))
    with pytest.raises(ValueError, match="两次求解"):
        leontief.run(tmp_path / "different")


def test_reject_damaged_reference(tmp_path, monkeypatch):
    lines = report.REFERENCE.read_bytes().splitlines()
    target = tmp_path / "reference.csv"
    monkeypatch.setattr(report, "REFERENCE", target)
    for i, damaged in enumerate([lines[:-1], lines + [lines[-1]], lines[:-1] + [lines[-2]]]):
        target.write_bytes(b"\n".join(damaged))
        with pytest.raises(ValueError, match="随附"):
            leontief.run(tmp_path / str(i))


def test_default_runs_create_independent_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "REPORTS", tmp_path / "reports")
    first, second = leontief.run(), leontief.run()
    assert first != second and first.parent == second.parent == report.REPORTS
    assert (first / "records.json").read_bytes() == (second / "records.json").read_bytes()
