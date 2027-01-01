"""逐笔核对当前运行目录，避免依赖预先打包的原始记录。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from research.cobweb.theory import CASES, REFERENCE, check, check_case, compare


def test_rebuild_publication(cobweb_run):
    run_dir = cobweb_run
    rows = check(run_dir)
    assert len(rows) == 36 and all(r["quantity_error"] == r["price_error"] == 0 for r in rows)
    assert [(r["quantity"], r["price"]) for r in rows if r["period"] == 10] == [
        (32767, 32769), (32256, 33280), (13085, 52451)]
    sale = rows[1]
    assert (sale["previous_price"], sale["quantity"], sale["payment"]) == (32256, 32512, 1073676288)
    assert (sale["ask_order"], sale["bid_order"], sale["trade_id"]) == (3, 4, 5)
    assert (sale["log_file"], sale["first_line"], sale["last_line"]) == ("compiled/convergent/moves.jsonl", 5, 9)
    assert (run_dir / "trades.csv").read_text("utf-8") == REFERENCE.read_text("utf-8")
    figures = REFERENCE.parents[1] / "figures"
    expected = {p.name: p.read_text("utf-8") for p in figures.glob("*.svg")}
    assert len(expected) == 5
    assert {p.name: p.read_text("utf-8") for p in (run_dir / "figures").iterdir()} == expected


def test_standalone_check_and_output_protection(cobweb_run):
    run_dir = cobweb_run
    root = Path(__file__).resolve().parents[2]
    python = [sys.executable, "-B", "-m"]
    subprocess.run([sys.executable, "-I", "-S", "-B", "research/cobweb/theory.py", run_dir],
                   cwd=root, check=True)
    csv = (run_dir / "trades.csv").read_bytes()
    cmd = [*python, "research.cobweb.cobweb", "--out", run_dir]
    assert subprocess.run(cmd, cwd=root, capture_output=True).returncode == 2
    assert (run_dir / "trades.csv").read_bytes() == csv


def test_different_reference(cobweb_run):
    rows = check(cobweb_run)
    rows[0]["quantity"] -= 1
    with pytest.raises(ValueError, match="对照表第 1 笔成交.quantity"):
        compare(rows)


@pytest.mark.parametrize("fault,filename,reason", [
    ("payment", "moves.jsonl", "整数单价"),
    ("missing", "moves.jsonl", "流水行数"),
    ("start", "state-02.json", "实际开工批数"),
    ("price", "trace.jsonl", "生产决策"),
    ("order", "trace.jsonl", "原始挂单"),
    ("skip", "ticks.jsonl", "业务报告"),
    ("cursor", "state-01.json", "存档位置"),
])
def test_reject_corruption(cobweb_run, tmp_path, fault, filename, reason):
    folder = tmp_path / "compiled" / "convergent"
    shutil.copytree(cobweb_run / "compiled" / "convergent", folder)
    file = folder / filename
    lines = [json.loads(line) for line in file.read_bytes().splitlines()]
    if fault == "payment":
        lines[1]["qty"] += 1
    elif fault == "missing":
        lines.pop(3)
    elif fault == "start":
        lines[0]["state"]["business"]["tasks"][0]["batches"] -= 1
    elif fault == "price":
        lines[1][2] += 2
    elif fault == "order":
        lines[0][1] += 1
    elif fault == "skip":
        lines[0]["skipped"] += 1
    elif fault == "cursor":
        lines[0]["next_macro"] = 0
    file.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        check_case(tmp_path, CASES[0])
