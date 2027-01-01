"""零智能双向拍卖。每场独立建世界，每轮随机报价，最多成交一件。"""

import argparse
import csv
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

from . import figures, theory
from .auction import BUYERS, CASES, GROUPS, MARKETS, SELLERS, auction


REFERENCE = Path(__file__).with_name("data")


def run_period(root: Path, name: str, group: str, seed: int):
    folder = root / f"{name}-{group}-{seed}"
    folder.mkdir()
    result = auction(name, group, seed, folder)
    state = json.loads((folder / "final.json").read_bytes())["state"]
    columns = ("tick", "bid_order", "ask_order", "bid", "ask", "buyer", "seller", "price")
    with (folder / "proposals.csv").open(encoding="ascii", newline="") as source:
        fills = [dict(zip(columns, map(int, row), strict=True)) for row in csv.reader(source)]
    check(result.status == "terminated", folder.name)
    # 每轮余单下轮到期，成交各耗一张买单和卖单。最后一轮的余单仍在簿上。
    listings = len(state["book"]["orders"])
    count = 0
    for row in result.reports:
        listings += row.expired
        if not row.proposed and not row.accepted:
            continue
        where = f"{folder.name} tick {row.tick}"
        check(count < len(fills), f"{where} proposals.csv 缺少拟成交记录")
        fill = fills[count]
        check(row.tick == fill["tick"] and row.proposed == len(row.accepted) == 1, where)
        trade = row.accepted[0]
        check(trade.price == fill["price"] and trade.quantity == 1, where)
        check(list(row.cleared_now) == [trade.order_id], where)
        fill["trade_id"] = trade.order_id
        listings += 2
        count += 1
    check(fills and count == len(fills) and result.ticks == fills[-1]["tick"],
          f"{folder.name} tick {result.ticks} proposals.csv 末笔或记录数不符")
    record = dict(market=name, group=group, seed=seed, ticks=result.ticks,
                  listings=listings, fills=fills)
    (folder / "orders.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return folder.name, result.ticks, len(fills), result.build_seconds


def check(condition, where):
    if not condition:
        raise ValueError(f"Inconsistent experiment record: {where}")


def read_period(root, name, group, seed):
    """从 ESE 交收流水逐笔计算利润，再用期末账本复核。"""
    case = f"{name}-{group}-{seed}"
    values, costs = MARKETS[name]
    maximum = sum(max(v - c, 0) for v, c in zip(
        sorted(values * 6, reverse=True), sorted(costs * 6), strict=True))
    folder = root / case
    trace = json.loads((folder / "orders.json").read_bytes())
    snapshot = json.loads((folder / "final.json").read_bytes())
    state = snapshot["state"]
    check(snapshot["completed_tick"] == trace["ticks"]
          and snapshot["control_tick"] == trace["ticks"] + 1, case)
    lines = (folder / "moves.jsonl").read_bytes().splitlines()
    check((trace["market"], trace["group"], trace["seed"]) == (name, group, seed), case)
    check(len(lines) == len(trace["fills"]) * 4 == state["ledger"]["move_count"], case)
    check(state["tick"] == trace["ticks"] + 1 and not state["clearing"]["entries"], case)
    count = Counter()
    cash = Counter({i: 200 * len(values) for i in BUYERS})
    trades = []
    total = 0
    no_gain_tick = None
    prefix = dict(market=name, group=group, seed=seed)
    for index, fill in enumerate(trace["fills"]):
        first = 4 * index
        legs = [json.loads(line) for line in lines[first:first+4]]
        tick = legs[0]["tick"]
        buyer = legs[1]["src"][0]
        seller = legs[0]["src"][0]
        qty = legs[0]["qty"]
        amount = legs[1]["qty"]
        where = f"{case} tick {tick}"
        check(buyer in BUYERS and seller in SELLERS and qty == 1 and amount > 0, where)
        price = amount // qty
        transit = [0, "in_transit"]
        expected = [
            ("t2_fill", 2, [seller, "hold"], transit, qty),
            ("t2_fill", 0, [buyer, "hold"], transit, amount),
            ("t3_settle", 2, transit, [buyer, "hold"], qty),
            ("t3_settle", 0, transit, [seller, "hold"], amount),
        ]
        for seq, (kind, good, src, dst, size) in enumerate(expected):
            check(legs[seq] == dict(tick=tick, seq=seq, kind=kind, good_id=good,
                                    src=src, dst=dst, qty=size), where)
        check(not trades or tick > trades[-1]["tick"], where)
        check((tick, buyer, seller, price) ==
              (fill["tick"], fill["buyer"], fill["seller"], fill["price"]), where)
        check(1 <= fill["ask"] <= price <= fill["bid"] <= 200, where)
        early, late = sorted((fill["bid_order"], fill["ask_order"]))
        previous = trades[-1]["trade_id"] if trades else -1
        check(previous < early < late < fill["trade_id"], where)
        check(price == (fill["bid"] if fill["bid_order"] < fill["ask_order"]
                        else fill["ask"]), where)
        value, cost = values[count[buyer]], costs[count[seller]]
        if group == "ZI-C":
            check(cost <= fill["ask"] <= fill["bid"] <= value, where)
        count[buyer] += 1
        count[seller] += 1
        if no_gain_tick is None:
            best_buyer = min(count[i] for i in BUYERS)
            best_seller = min(count[i] for i in SELLERS)
            if (best_buyer == len(values) or best_seller == len(costs)
                    or values[best_buyer] <= costs[best_seller]):
                no_gain_tick = tick
        cash[buyer] -= amount
        cash[seller] += amount
        check(cash[buyer] >= 0, where)
        total += value - cost
        trades.append(dict(**prefix, trade_no=index+1, **fill, qty=qty,
                           buyer_unit=count[buyer], seller_unit=count[seller],
                           value=value, cost=cost, buyer_profit=value-price,
                           seller_profit=price-cost, surplus=value-cost,
                           cumulative_surplus=total, log_file=case + "/moves.jsonl",
                           first_line=first+1, last_line=first+4))
    check(trades and trades[-1]["tick"] == trace["ticks"], case)
    check(state["book"]["next_id"] == trace["listings"] + len(trades), case)
    # 用初始持仓和逐笔交收独立重建期末余额。
    for who, row in enumerate(state["ledger"]["rows"]):
        items = count[who] if who in BUYERS else 0
        if who in SELLERS:
            items = len(costs) - count[who]
        expected = {g: [q, 0, 0] for g, q in ((0, cash[who]), (2, items)) if q}
        actual = {r["good_id"]: r["bal"] for r in row if any(r["bal"])}
        check(actual == expected and state["ledger"]["settled_count"][who] == count[who], case)
    buyers = [values[count[i]] for i in BUYERS if count[i] < len(values)]
    sellers = [costs[count[i]] for i in SELLERS if count[i] < len(costs)]
    check(no_gain_tick is not None, case)
    check(not buyers or not sellers or
          (group == "ZI-C" and max(buyers) < min(sellers)), case)
    bp = sum(t["buyer_profit"] for t in trades)
    sp = sum(t["seller_profit"] for t in trades)
    by_units = (sum(sum(values[:count[i]]) for i in BUYERS) -
                sum(sum(costs[:count[i]]) for i in SELLERS))
    check(bp + sp == total == by_units and total <= maximum and maximum > 0, case)
    losses = [max(0, -t["buyer_profit"]) + max(0, -t["seller_profit"]) for t in trades]
    rate = Fraction(100 * total, maximum)
    record = dict(**prefix, ticks=trace["ticks"], listings=trace["listings"],
                  volume=len(trades), buyer_profit=bp, seller_profit=sp, surplus=total,
                  maximum=maximum, efficiency_num=rate.numerator, efficiency_den=rate.denominator,
                  efficiency_pct=float(rate), loss_trades=sum(x > 0 for x in losses),
                  losses=sum(losses), negative_trades=sum(t["surplus"] < 0 for t in trades),
                  negative_surplus=sum(max(0, -t["surplus"]) for t in trades),
                  no_gain_tick=no_gain_tick)
    return record, trades


def write_csv(path, records):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def export(root):
    """按固定顺序读取各场结果，使输出不受并行任务完成顺序影响。"""
    periods, trades = [], []
    for case in CASES:
        row, settled = read_period(root, *case)
        periods.append(row)
        trades.extend(settled)
    write_csv(root / "trades.csv", trades)
    write_csv(root / "efficiency.csv", periods)
    figures.render(root / "figures", MARKETS, periods, trades)

    means = []
    for group in GROUPS:
        rates = [Fraction(p["efficiency_num"], p["efficiency_den"])
                 for p in periods if p["group"] == group]
        means.append(sum(rates) / len(rates))
    print(f"{len(periods)} 场，{len(trades):,} 笔成交。平均配置效率 "
          f"ZI-U {float(means[0]):.2f}%，ZI-C {float(means[1]):.2f}%，"
          f"提高 {float(means[1] - means[0]):.2f} 个百分点。", flush=True)


def verify(root):
    theory.verify(root / "trades.csv")
    for name in ("trades.csv", "efficiency.csv"):
        actual = (root / name).read_text(encoding="utf-8")
        if actual != (REFERENCE / name).read_text(encoding="utf-8"):
            raise ValueError(f"{root / name} 与随附的对照表不同")
        print(f"{name} 与随附的对照表一致。")


def output_directory(out):
    if out is not None:
        out.mkdir(parents=True, exist_ok=False)
        return out
    parent = Path("reports/zi")
    parent.mkdir(parents=True, exist_ok=True)
    return Path(mkdtemp(prefix="run-", dir=parent))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="输出到新目录，默认在 reports/zi/ 下创建")
    parser.add_argument("--workers", type=int, default=1, help="并行进程数，默认 1。每个进程独立构建")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers 必须为正整数")
    try:
        root = output_directory(args.out)
    except FileExistsError:
        parser.error(f"输出目录已存在，请换用新路径 {args.out}")
    print(f"结果目录 {root.resolve()}", flush=True)
    build_seconds = 0.0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(run_period, root, *case) for case in CASES]
        for i, job in enumerate(as_completed(jobs), 1):
            name, ticks, volume, build = job.result()
            build_seconds += build
            print(f"[{i}/{len(jobs)}] {name}，{ticks:,} 轮，{volume} 笔成交", flush=True)
    export(root)
    verify(root)
    (root / "build_seconds.txt").write_text(f"{build_seconds:.6f}\n", encoding="ascii")


if __name__ == "__main__":
    main()
