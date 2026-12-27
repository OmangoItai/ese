"""用短场次检验零智能拍卖的成交、交收与复算。"""

import csv
import json
import sys

import pytest

from research.zi import theory, zi


def test_first_crossing_keeps_time_priority():
    first = dict(order_id=0, buyer_id=3, max_price=102)
    same = dict(order_id=1, buyer_id=4, max_price=102)
    ask = dict(order_id=2, buyer_id=0, min_price=34)
    better = dict(order_id=3, buyer_id=5, max_price=120)
    assert zi.first_match([first, same]) is None
    assert zi.first_match([first, same, ask, better]) == (first, ask, 102)
    assert zi.first_match([ask, better]) == (better, ask, 34)


def test_zero_surplus_trade_remains_possible():
    # A 市场的第 5 件估值和成本同为 82。第 6 件估值 77，成本 94。
    class Market:
        units = 4

        def ledger_of(self, trader):
            stock = self.units if trader in zi.BUYERS else 6 - self.units
            return {zi.ITEM: {"hold": stock}}

    market = Market()
    restricted = zi.Auction("A", "ZI-C", 0)
    unrestricted = zi.Auction("A", "ZI-U", 0)
    assert not restricted.finished(market)
    market.units = 5
    assert restricted.finished(market)
    assert not unrestricted.finished(market)
    market.units = 6
    assert unrestricted.finished(market)


def test_auction_settlements_and_independent_calculation(tmp_path):
    case = "A", "ZI-U", 0
    assert zi.run_period(tmp_path, *case) == ("A-ZI-U-0", 43, 36)
    totals, trades = zi.read_period(tmp_path, *case)
    assert (totals["surplus"], totals["maximum"], totals["efficiency_pct"]) == (918, 1020, 90)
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
