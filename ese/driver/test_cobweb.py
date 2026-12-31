"""蛛网实验专项测试。每次模拟使用独立目录。"""
import json

import pytest

from research.cobweb.cobweb import initial_world, simulate
from research.cobweb.theory import BUYER_CASH, CASES, Case, check_case, theory_path


def lines(file):
    return [json.loads(line) for line in file.read_bytes().splitlines()]


@pytest.fixture
def world(tmp_path):
    return initial_world(tmp_path / "world.ese")


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.key)
def test_market_path(world, tmp_path, case):
    folder = tmp_path / "hot" / case.key
    simulate(case, world, folder)
    rows = check_case(tmp_path, case, ("hot",))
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


def test_fractional_batches_preserve_failure(world, tmp_path):
    case = Case("odd", 1, 2, 1)
    folder = tmp_path / case.key
    with pytest.raises(ValueError, match="整数"):
        theory_path(case)
    with pytest.raises(ValueError, match="整除"):
        simulate(case, world, folder)
    failure = json.loads((folder / "failure.json").read_bytes())
    first, second = lines(folder / "ticks.jsonl")
    assert first["report"]["tick"] == 1 and first["trace"]["fill"]["price"] == 32257
    assert failure["tick"] == second["report"]["tick"] == 2
    assert failure["trace"] == second["trace"]
    assert second["trace"]["price_avg"] == 32257 and second["trace"]["batches"] is None
    assert not json.loads((folder / "state-02.json").read_bytes())["business"]["tasks"]
    assert len(lines(folder / "moves.jsonl")) == 4


def test_reused_directory(world, tmp_path):
    folder = tmp_path / "result"
    simulate(CASES[-1], world, folder)
    reports = (folder / "ticks.jsonl").read_bytes()
    with pytest.raises(FileExistsError):
        simulate(CASES[0], world, folder)
    assert (folder / "ticks.jsonl").read_bytes() == reports


def test_native_matches_hot(world, tmp_path):
    case = CASES[-1]
    hot = tmp_path / "hot" / case.key
    native = tmp_path / "compiled" / case.key
    simulate(case, world, hot)
    simulate(case, world, native, build=tmp_path / "program")
    both = check_case(tmp_path, case, ("hot", "compiled"))
    assert both == check_case(tmp_path, case, ("hot",))
    single = check_case(tmp_path, case, ("compiled",))
    for row in single:
        assert row["ask_order"] is row["bid_order"] is None
        assert row["log_file"] == f"compiled/{case.key}/moves.jsonl"

    ticks = lines(native / "ticks.jsonl")
    ticks[0]["report"]["skipped"] += 1
    (native / "ticks.jsonl").write_text("\n".join(map(json.dumps, ticks)))
    with pytest.raises(ValueError, match="两端业务报告"):
        check_case(tmp_path, case, ("hot", "compiled"))
