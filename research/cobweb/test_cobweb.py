"""蛛网实验专项测试。每次模拟使用独立目录。"""
import json

import pytest

from research.cobweb.cobweb import experiment, initial_world
from research.cobweb.recording import simulate
from research.cobweb.theory import BUYER_CASH, CASES, Case, check_case, theory_path


def lines(file):
    return [json.loads(line) for line in file.read_bytes().splitlines()]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.key)
def test_market_path(cobweb_run, case):
    folder = cobweb_run / "compiled" / case.key
    rows = check_case(cobweb_run, case)
    assert [(r["quantity"], r["price"]) for r in rows] == theory_path(case)
    assert [r["sale_tick"] for r in rows] == list(range(1, case.ticks + 1, 2))
    assert rows[0]["batches"] is rows[-1]["next_start_tick"] is None
    assert all(m["tick"] % 2 == 1 for m in lines(folder / "moves.jsonl"))
    for previous, row in zip(rows, rows[1:]):
        assert row["previous_price"] == previous["price"]
        assert row["start_tick"] == previous["next_start_tick"] == row["sale_tick"] - 1
        assert row["batches"] == row["completed"] == row["ask_qty"] == row["quantity"] == row["delivered"]
    if case.premium:
        assert len(rows) == 2
        assert (rows[0]["quantity"], rows[0]["price"]) == (33280, 32258)
        assert rows[1]["quantity"] == {"convergent": 32513, "constant": 32258, "divergent": 32003}[case.name]
    else:
        assert len(rows) == 10
        stock, paid = {"convergent": (328021, 10737068715), "constant": (327680, 10734796800),
                       "divergent": (316075, 10040271075)}[case.name]
        assert sum(r["quantity"] for r in rows) == rows[-1]["buyer_stock"] == stock
        assert sum(r["payment"] for r in rows) == rows[-1]["seller_cash"] == paid
        assert rows[-1]["buyer_cash"] == BUYER_CASH - paid


def test_fractional_batches_preserve_failure(tmp_path):
    case = Case("odd", 1, 2, 1)
    folder = tmp_path / case.key
    with pytest.raises(ValueError, match="整数"):
        theory_path(case)
    with pytest.raises(ValueError, match="整除"):
        simulate(experiment(initial_world(), case), case, folder)
    failure = json.loads((folder / "failure.json").read_bytes())
    first, second = lines(folder / "ticks.jsonl")
    assert first["tick"] == 1 and first["accepted"][0]["price"] == 32257
    assert failure["tick"] == second["tick"] == 2
    assert lines(folder / "trace.jsonl")[1] == [2, 1, 32257, 0]
    assert not json.loads((folder / "state-02.json").read_bytes())["state"]["business"]["tasks"]
    assert len(lines(folder / "moves.jsonl")) == 4


def test_reused_directory(cobweb_run):
    folder = cobweb_run / "compiled" / CASES[-1].key
    reports = (folder / "ticks.jsonl").read_bytes()
    with pytest.raises(FileExistsError):
        simulate(experiment(initial_world(), CASES[0]), CASES[0], folder)
    assert (folder / "ticks.jsonl").read_bytes() == reports


def test_compiled_output(cobweb_run):
    assert float((cobweb_run / "build_seconds.txt").read_text()) > 0
    assert json.loads((cobweb_run / "inputs.json").read_bytes())["runtime"] == "compiled"
    folders = list((cobweb_run / "compiled").iterdir())
    assert {p.name for p in folders} == {case.key for case in CASES}
    assert sum(len(lines(p / "ticks.jsonl")) for p in folders) == 66
    assert sum(len(lines(p / "moves.jsonl")) for p in folders) == 174
    assert len(list(cobweb_run.glob("compiled/*/state-*.json"))) == 72
