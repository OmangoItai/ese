"""用短场次检验零智能拍卖的成交、交收与复算。"""

import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.zi import auction, inputs, theory, zi


def test_first_crossing_keeps_time_priority():
    first = SimpleNamespace(order_id=0, buyer_id=3, max_price=102)
    same = SimpleNamespace(order_id=1, buyer_id=4, max_price=102)
    ask = SimpleNamespace(order_id=2, buyer_id=0, min_price=34)
    better = SimpleNamespace(order_id=3, buyer_id=5, max_price=120)
    assert auction.first_match([first, same]) is None
    assert auction.first_match([first, same, ask, better]) == (first, ask, 102)
    assert auction.first_match([ask, better]) == (better, ask, 34)


def test_zero_surplus_trade_remains_possible():
    # A 市场的第 5 件估值和成本同为 82。第 6 件估值 77，成本 94。
    class Market:
        units = 4

        def __getitem__(self, trader):
            stock = self.units if trader in zi.BUYERS else 6 - self.units
            return SimpleNamespace(inventory={auction.ITEM: stock})

    market = Market()
    values, costs = zi.MARKETS["A"]
    assert not auction.finished(market, values, costs, True)
    market.units = 5
    assert auction.finished(market, values, costs, True)
    assert not auction.finished(market, values, costs, False)
    market.units = 6
    assert auction.finished(market, values, costs, False)


def test_auction_settlements_and_independent_calculation(tmp_path):
    case = "A", "ZI-U", 0
    name, ticks, volume, build = zi.run_period(tmp_path, *case)
    assert (name, ticks, volume) == ("A-ZI-U-0", 43, 36)
    assert build > 0
    totals, trades = zi.read_period(tmp_path, *case)
    assert (totals["listings"], totals["surplus"], totals["maximum"],
            totals["efficiency_pct"]) == (378, 918, 1020, 90)
    expected = {case: list(theory.auction(*case))}
    assert expected[case][0] == (1, 5, 10, 73, 29, 39, 68)
    out = tmp_path / "trades.csv"
    zi.write_csv(out, trades)
    theory.check(expected, out)
    with (zi.REFERENCE / "trades.csv").open(encoding="utf-8") as source:
        reference = [row for row in csv.DictReader(source)
                     if (row["market"], row["group"], int(row["seed"])) == case]
    with out.open(encoding="utf-8") as result:
        assert list(csv.DictReader(result)) == reference

    # 只改一条交收记录，检查能否查出与成交价不符的付款。
    journal = tmp_path / trades[0]["log_file"]
    lines = journal.read_text(encoding="utf-8").splitlines()
    payment = json.loads(lines[1])
    payment["qty"] += 1
    lines[1] = json.dumps(payment)
    journal.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="A-ZI-U-0 tick 1"):
        zi.read_period(tmp_path, *case)


def test_compiled_restricted_auction_crosses_input_boundary(tmp_path):
    case = "A", "ZI-C", 1
    name, ticks, volume, build = zi.run_period(tmp_path, *case)
    assert (name, ticks, volume) == ("A-ZI-C-1", 13596, 30)
    assert build > 0
    totals, trades = zi.read_period(tmp_path, *case)
    assert (totals["listings"], totals["no_gain_tick"], totals["surplus"]) == (67145, 925, 1010)
    for table, data in (("trades.csv", trades), ("efficiency.csv", [totals])):
        with (zi.REFERENCE / table).open(encoding="utf-8") as source:
            expected = [row for row in csv.DictReader(source)
                        if (row["market"], row["group"], int(row["seed"])) == case]
        assert [{key: str(value) for key, value in row.items()} for row in data] == expected


def test_proposal_write_failure_stops_and_reports_io_error(tmp_path, monkeypatch):
    # 把本次实验新建的拟成交文件替换为目录，触发真实的原生写入失败。
    touch = Path.touch

    def block_output(path, *args, **kwargs):
        if path.name == "proposals.csv":
            return path.mkdir()
        return touch(path, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", block_output)
    with pytest.raises(OSError, match=r"A-ZI-U-0 tick 1 proposals\.csv: .*os error") as failure:
        zi.run_period(tmp_path, "A", "ZI-U", 0)
    folder = tmp_path / "A-ZI-U-0"
    assert (folder / "error.txt").read_text(encoding="utf8") in str(failure.value)
    assert not (folder / "orders.json").exists()
    assert not (folder / "final.json").exists()


def test_empty_proposal_file_identifies_missing_round(tmp_path, monkeypatch):
    perform = zi.auction

    def truncate(name, group, seed, folder):
        result = perform(name, group, seed, folder)
        (folder / "proposals.csv").write_bytes(b"")
        return result

    monkeypatch.setattr(zi, "auction", truncate)
    with pytest.raises(ValueError, match=r"A-ZI-U-0 tick 1 proposals\.csv 缺少拟成交记录"):
        zi.run_period(tmp_path, "A", "ZI-U", 0)


@pytest.mark.parametrize("stage", ["refill", "save"])
def test_failed_host_io_releases_paused_process(tmp_path, monkeypatch, stage):
    outcomes = []
    experiment = auction.esey.Experiment
    stop = experiment.stop
    write = inputs.write_block

    def collect_stop(self):
        result = stop(self)
        outcomes.append((result.status, result.ticks))
        return result

    def fail_refill(path, rng, traders, first):
        if first > 1:
            raise OSError("refill")
        write(path, rng, traders, first)

    def fail_save(self, path):
        raise OSError("save")

    monkeypatch.setattr(experiment, "stop", collect_stop)
    if stage == "refill":
        monkeypatch.setattr(inputs, "write_block", fail_refill)
        case, tick = ("A", "ZI-C", 1), inputs.BLOCK
    else:
        monkeypatch.setattr(experiment, "save", fail_save)
        case, tick = ("A", "ZI-U", 0), 43
    with pytest.raises(OSError, match=stage):
        zi.run_period(tmp_path, *case)
    assert outcomes == [("terminated", tick)]


def test_output_is_always_new(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first = zi.output_directory(None)
    second = zi.output_directory(None)
    assert first.is_dir() and second.is_dir() and first != second
    assert first.parent == second.parent == tmp_path / "reports/zi"
    monkeypatch.setattr(sys, "argv", ["zi", "--out", str(first)])
    with pytest.raises(SystemExit, match="2"):
        zi.main()
    assert not list(first.iterdir())
