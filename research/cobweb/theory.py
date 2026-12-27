"""从经济期独立算出理论解，也可从运行目录逐笔重放流水，核对账本和成交。"""
import argparse
import csv
from dataclasses import asdict, dataclass
from fractions import Fraction
import json
from pathlib import Path
import sys

REFERENCE = Path(__file__).with_name("data") / "trades.csv"
# 实验程序只将这些输入交给策略，理论路径在交收结束后计算。
SEED = 42
EQUILIBRIUM = 32_768
INITIAL_Q = 33_280
BUYER_CASH = 12_000_000_000


@dataclass(frozen=True)
class Case:
    name: str
    numerator: int
    denominator: int
    premium: int = 0

    @property
    def periods(self):
        return 2 if self.premium else 10

    @property
    def ticks(self):
        return 2 * self.periods - 1

    @property
    def key(self):
        return self.name + ("-intervention" if self.premium else "")


CASES = tuple(
    Case(name, num, den, premium)
    for premium in (0, 2)
    for name, num, den in (("convergent", 1, 2), ("constant", 1, 1), ("divergent", 3, 2))
)


def theory_path(case: Case) -> list[tuple[int, int]]:
    """按经济期返回理论上市量和成交单价。首期提价时保持上市量不变。"""
    r = Fraction(case.numerator, case.denominator)
    initial_gap = INITIAL_Q - EQUILIBRIUM
    first_price = EQUILIBRIUM - initial_gap + case.premium
    rows = [(INITIAL_Q, first_price)]
    for period in range(2, case.periods + 1):
        # 首期价格偏离均衡的相反数决定后续各期的振幅。
        gap = (initial_gap - case.premium) * (-r) ** (period - 1)
        if gap.denominator != 1:
            raise ValueError(f"{case.name} 第 {period} 期的理论产量不是整数")
        rows.append((EQUILIBRIUM + gap.numerator, EQUILIBRIUM - gap.numerator))
    return rows


def print_theory():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("case", "premium", "period", "quantity", "price"))
    for case in CASES:
        for period, (quantity, price) in enumerate(theory_path(case), start=1):
            writer.writerow((case.name, case.premium, period, quantity, price))


def _equal(actual, expected, label):
    if isinstance(expected, dict) and isinstance(actual, dict):
        if actual.keys() != expected.keys():
            raise ValueError(f"{label} 字段不符，差异为 {actual.keys() ^ expected.keys()}")
        for key, value in expected.items():
            _equal(actual[key], value, f"{label}.{key}")
    elif isinstance(expected, (list, tuple)) and type(actual) is type(expected):
        _equal(len(actual), len(expected), f"{label} 长度")
        for index, value in enumerate(expected):
            _equal(actual[index], value, f"{label}[{index}]")
    elif type(actual) is not type(expected) or actual != expected:
        raise ValueError(f"{label}不符。实测 {str(actual)[:240]}，应为 {str(expected)[:240]}")


def _replay(tick, moves, accounts, batches):
    """从两条成交扣账取量价。先核对搬运方向，再逐笔更新在途和双方账户。"""
    q, payment = moves[-4]["qty"], moves[-3]["qty"]
    if type(q) is not int or type(payment) is not int or q <= 0 or payment <= 0 or payment % q:
        raise ValueError(f"第 {tick} 轮成交量或货款无法还原正整数单价")
    seller, buyer, transit = [3, "hold"], [4, "hold"], [0, "in_transit"]
    expected = [
        ("t2_fill", 2, seller, transit, q),
        ("t2_fill", 0, buyer, transit, payment),
        ("t3_settle", 2, transit, buyer, q),
        ("t3_settle", 0, transit, seller, payment),
    ]
    if batches is not None:
        expected.insert(0, ("production", 2, None, seller, batches))
    for seq, (move, (kind, good, src, dst, qty)) in enumerate(zip(moves, expected, strict=True)):
        _equal(move, dict(tick=tick, seq=seq, kind=kind, good_id=good, src=src, dst=dst, qty=qty),
               f"第 {tick} 轮第 {seq} 号流水")
        if src is not None:
            accounts[src[0]][good] -= qty
            if accounts[src[0]][good] < 0:
                raise ValueError(f"第 {tick} 轮第 {seq} 号流水透支")
        accounts[dst[0]][good] += qty
    return q, payment // q, payment


def _balance(state, accounts, output, tick):
    label = f"第 {tick} 轮"
    _equal(state["tick"], tick + 1, label + "存档轮次")
    _equal((state["tax"], state["book"]["catalogue"]["delivery_durations"]),
           ([0, 1], {"2": 0}), label + "税率与运输耗时")
    _equal(accounts[0], {0: 0, 2: 0}, label + "在途余额")
    _equal([sum(a[g] for a in accounts) for g in (0, 2)], [BUYER_CASH, INITIAL_Q + output], label + "资产守恒")
    rows = [[dict(good_id=g, bal=[v, 0, 0]) for g, v in a.items() if v] for a in accounts]
    _equal(state["ledger"]["rows"], rows, label + "重放账格")
    _equal(state["business"]["outputs"], {"2": output} if output else {}, label + "累计产出")
    _equal((state["business"]["inputs"], state["pending"], state["book"]["orders"]),
           ({}, {}, []), label + "生产投入、在途单或挂单")


def check_case(root: Path, case: Case, modes):
    """按流水还原交易。双端运行时也逐轮比较业务报告和存档。"""
    def read(mode, name):
        return (root / mode / case.key / name).read_bytes()

    def snapshot(tick):
        name = f"state-{tick:02}.json"
        state = json.loads(read(modes[0], name))
        for mode in modes[1:]:
            _equal(json.loads(read(mode, name)), state, f"第 {tick} 轮两端存档")
        return state

    def lines(mode, name):
        return [json.loads(line) for line in read(mode, name).splitlines()]

    mode = modes[0]
    ticks = lines(mode, "ticks.jsonl")
    moves = lines(mode, "moves.jsonl")
    _equal(len(ticks), case.ticks, "业务报告轮数")
    _equal(len(moves), 5 * case.periods - 1, "流水行数")
    for other in modes[1:]:
        _equal(lines(other, "moves.jsonl"), moves, "两端流水")
        reports = [row["report"] for row in lines(other, "ticks.jsonl")]
        _equal(reports, [row["report"] for row in ticks], "两端业务报告")

    initial = snapshot(0)
    _equal((initial["seed"], initial["mi_period"], initial["mi_noise"], initial["gi_noise"]),
           (SEED, 1, 0, 0), "种子与信息配置")
    _equal(initial["market"]["goods"]["2"]["price_avg"], EQUILIBRIUM, "初始参考单价")
    _equal(initial["business"]["tasks"], [], "初始在制任务")
    _equal(initial["business"]["definition"]["recipes"], {"0": [{}, {"2": 1}, 0, 1]}, "生产配方")
    accounts = [{0: 0, 2: 0} for _ in range(5)]
    accounts[3][2], accounts[4][0] = INITIAL_Q, BUYER_CASH
    _balance(initial, accounts, 0, 0)
    rows = []
    output = offset = 0
    batches = previous = None
    theory = theory_path(case)
    for tick, record in enumerate(ticks, 1):
        label = f"第 {tick} 轮"
        state = snapshot(tick)
        tasks, quote = state["business"]["tasks"], state["market"]["goods"]["2"]
        report, trace = record["report"], record["trace"]
        expected = dict(tick=tick, expired=0, cleared_past=[], skipped=0, proposed=tick % 2,
                        layoffs=[], accepted=[], cleared_now=[])
        # 偶数轮开工的商品在下一个奇数轮上市，两轮对应同一个理论产量。
        theory_q, theory_p = theory[tick // 2]
        if tick % 2 == 0:
            _equal(len(tasks), 1, label + "在制任务数")
            batches = tasks[0]["batches"]
            _equal(batches, theory_q, label + "实际开工批数")
            _equal(tasks[0], dict(enterprise=3, recipe=0, batches=batches, workers=0, due=tick + 1,
                                  started=dict(outputs={"2": 1}, workers=0, duration=1)), label + "开工记录")
            if mode == "hot":
                _equal(trace, dict(price_avg=previous, trades=1, batches=batches), label + "生产决策")
            q, p, payment = 0, None, 0
        else:
            _equal(tasks, [], label + "完工后在制任务")
            end = offset + (4 if tick == 1 else 5)
            q, p, payment = _replay(tick, moves[offset:end], accounts, batches)
            output += batches or 0
            _equal((q, p), (theory_q, theory_p), label + "成交量价与理论值")
            if rows and not case.premium:
                for field, value in (("quantity", q), ("price", p)):
                    old, new = rows[-1][field] - EQUILIBRIUM, value - EQUILIBRIUM
                    _equal(new * case.denominator, -old * case.numerator, label + field + "偏差反号和倍数")

            period = (tick + 1) // 2
            _equal(len(report["accepted"]), 1, label + "成交笔数")
            trade_id = report["accepted"][0]["order_id"]
            _equal(trade_id, 3 * period - 1, label + "成交单号")
            expected["accepted"] = [dict(order_id=trade_id, due_at=tick, tax=0, price=p, qty=q)]
            expected["cleared_now"] = [trade_id]
            # 原生记录提供成交单号与供需量，挂单号仅在 Python 回调中可读。
            ask_id = bid_id = None
            if mode == "hot":
                ask, bid = trace["orders"]
                for order, number, seller, buyer in ((ask, trade_id - 2, 3, 0), (bid, trade_id - 1, 0, 4)):
                    _equal(order, dict(order_id=number, seller_id=seller, buyer_id=buyer, good_id=2,
                                       quantity=q, min_price=1, max_price=65535, created_at=tick,
                                       deleted_at=tick + 1, status="挂单"), label + "原始挂单")
                _equal(trace["fill"], dict(seller_id=3, buyer_id=4, good_id=2, qty=q, price=p,
                                           ask_order=ask["order_id"], bid_order=bid["order_id"]), label + "撮合")
                ask_id, bid_id = ask["order_id"], bid["order_id"]
            row = dict(case=case.name, premium=case.premium, period=period,
                       source="生产" if rows else "期初库存", previous_price=previous,
                       start_tick=tick - 1 if rows else None, batches=batches,
                       completed=moves[offset]["qty"] if rows else None, sale_tick=tick,
                       ask_qty=quote["supply"], bid_qty=quote["demand"], trade_id=trade_id,
                       quantity=q, price=p, payment=payment, delivered=moves[end - 2]["qty"],
                       received=moves[end - 1]["qty"], seller_cash=accounts[3][0],
                       buyer_cash=accounts[4][0], buyer_stock=accounts[4][2],
                       next_start_tick=tick + 1 if tick < case.ticks else None,
                       theory_quantity=theory_q, theory_price=theory_p,
                       quantity_error=q - theory_q, price_error=p - theory_p)
            row.update(ask_order=ask_id, bid_order=bid_id,
                       log_file=f"{mode}/{case.key}/moves.jsonl", first_line=offset + 1, last_line=end)
            rows.append(row)
            previous, offset = p, end
        _equal(report, expected, label + "业务报告")
        _equal(quote, dict(volume=q, trades=tick % 2, demand=q, supply=q, unfilled_demand=0,
                           unfilled_supply=0, price_avg=p, price_high=p, price_low=p, turnover=payment),
               label + "公开行情")
        _balance(state, accounts, output, tick)
    return rows


def compare(rows, reference=REFERENCE):
    """与随文的 36 笔成交逐列核对。单跑原生时区分未导出的字段。"""
    with reference.open(encoding="utf-8-sig", newline="") as stream:
        expected = list(csv.DictReader(stream))
    _equal(len(rows), len(expected), "成交笔数")
    for index, (row, saved) in enumerate(zip(rows, expected), 1):
        if reference == REFERENCE and row["log_file"].startswith("compiled/"):
            saved.update(ask_order="", bid_order="", log_file=saved["log_file"].replace("hot/", "compiled/"))
        _equal({k: "" if v is None else str(v) for k, v in row.items()}, saved, f"对照表第 {index} 笔成交")


def check(root: Path):
    inputs = json.loads((root / "inputs.json").read_bytes())
    runtime = inputs["runtime"]
    if runtime not in {"hot", "compiled", "both"}:
        raise ValueError("未知运行方式")
    _equal(inputs, dict(runtime=runtime, seed=SEED, equilibrium=EQUILIBRIUM, initial_quantity=INITIAL_Q,
                        buyer_cash=BUYER_CASH, cases=[asdict(case) for case in CASES]), "实验参数")
    modes = ("hot", "compiled") if runtime == "both" else (runtime,)
    rows = []
    for case in CASES:
        try:
            rows.extend(check_case(root, case, modes))
        except (KeyError, IndexError, TypeError, OSError, ValueError) as error:
            raise ValueError(f"{case.key} 记录核对失败，{error}") from error
    compare(rows)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", help="实验输出目录。省略时只输出理论解。")
    args = parser.parse_args()
    if args.directory is None:
        print_theory()
    else:
        rows = check(args.directory)
        compare(rows, args.directory / "trades.csv")
        print(f"已核对 {len(rows)} 笔成交，理论值、实际流水和随附对照表一致。")
