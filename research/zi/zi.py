"""零智能双向拍卖。每场独立建世界，每轮随机报价，最多成交一件。"""

import argparse
import csv
import json
import random
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from fractions import Fraction
from itertools import product
from pathlib import Path
from tempfile import mkdtemp

from driver.tick_runner import Fill, TickRunner, decide, kernel
from ese.loader import World

from . import figures, theory


# 每行依次为每名买方的逐件估值、每名卖方的逐件成本。
MARKETS = {
    "A": ((102, 97, 92, 87, 82, 77), (34, 46, 58, 70, 82, 94)),
    "B": ((117, 105, 93, 81, 69, 57), (49, 54, 59, 64, 69, 74)),
    "C": ((133, 95, 90), (90, 95, 100)),
    "D": ((180, 175, 170, 165, 160), (90, 140, 170, 190, 199)),
}
GROUPS = ("ZI-U", "ZI-C")
CASES = tuple(product(MARKETS, GROUPS, range(6)))
REFERENCE = Path(__file__).with_name("data")
BUYERS = range(3, 9)
SELLERS = range(9, 15)
TRADERS = (*BUYERS, *SELLERS)
ITEM = 2  # ESE 中第一种一般商品的编号
MIN_PRICE, MAX_PRICE = 1, 200


def new_world(seed: int, capacity: int) -> World:
    """先登记银行和政府，再登记 6 名持币买方和 6 名持货卖方。"""
    world = World(
        seed=seed, precision=0, rate_precision=6, pay_period=1,
        tax_ratio=(0, 1), initial_mi={"item": 100},
    )
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("item", delivery=0)
    for trader in TRADERS:
        world.enterprise(
            products=[], labels=["trader"], wage=0,
            money=MAX_PRICE * capacity if trader in BUYERS else 0,
            stock={"item": capacity} if trader in SELLERS else {},
        )
    return world


def first_match(orders):
    """按到达顺序寻找首对可成交的订单。同价保留先到单，按先到价成交。"""
    bid = ask = None
    for order in orders:
        if order["buyer_id"]:
            if bid is None or order["max_price"] > bid["max_price"]:
                bid = order
        elif ask is None or order["min_price"] < ask["min_price"]:
            ask = order

        if bid is None or ask is None or bid["max_price"] < ask["min_price"]:
            continue
        bid_first = bid["order_id"] < ask["order_id"]
        price = bid["max_price"] if bid_first else ask["min_price"]
        return bid, ask, price
    return None


class Auction:
    """一场拍卖的策略和记录。交易者只用自己的持仓与当轮候选价。"""

    def __init__(self, name: str, group: str, seed: int):
        self.values, self.costs = MARKETS[name]
        self.capacity = len(self.values)
        self.restricted = group == "ZI-C"
        self.rng = random.Random(seed)
        self.listings = 0
        self.fills = []

    def draw_quotes(self):
        # 先打乱到达顺序，再按固定编号抽价。交易权用尽者也占一个抽数位置，
        # 两组在同一轮才能拿到完全相同的随机输入。
        arrival = list(TRADERS)
        self.rng.shuffle(arrival)
        prices = {trader: self.rng.randint(MIN_PRICE, MAX_PRICE) for trader in TRADERS}
        return arrival, prices

    @decide(labels=["trader"], mode="once")
    def submit(self, subjects, plan):
        """每人最多挂一单。ZI-C 跳过可能亏损的报价，不重抽。"""
        tick = kernel.tick
        orders = plan.goods_orders[tick]
        arrival, prices = self.draw_quotes()
        for trader in arrival:
            price = prices[trader]
            stock = subjects[trader]["ledger"].get(ITEM, {}).get("hold", 0)
            if trader in BUYERS:
                bought = stock
                if bought == self.capacity or (self.restricted and price > self.values[bought]):
                    continue
                orders.add(buyer_id=trader, good_id=ITEM, qty=1, deleted_at=tick + 1,
                           price_min=MIN_PRICE, price_max=price)
            else:
                sold = self.capacity - stock
                if stock == 0 or (self.restricted and price < self.costs[sold]):
                    continue
                orders.add(seller_id=trader, good_id=ITEM, qty=1, deleted_at=tick + 1,
                           price_min=price, price_max=MAX_PRICE)
            self.listings += 1
        return plan, 1

    def market(self):
        match = first_match(kernel.orders.goods)
        if match is None:
            return [], [], []

        bid, ask, price = match
        trade = Fill(
            seller_id=ask["seller_id"], buyer_id=bid["buyer_id"],
            good_id=ITEM, qty=1, price=price,
            ask_order=ask["order_id"], bid_order=bid["order_id"],
        )
        self.fills.append(dict(
            tick=kernel.tick, bid_order=bid["order_id"], ask_order=ask["order_id"],
            bid=bid["max_price"], ask=ask["min_price"],
            buyer=bid["buyer_id"], seller=ask["seller_id"], price=price,
        ))
        return [trade], [], []

    def finished(self, runner: TickRunner) -> bool:
        """估值递减、成本递增，交易件数最少的人有最高估值或最低成本。"""
        def stock(trader):
            return runner.ledger_of(trader).get(ITEM, {}).get("hold", 0)

        min_bought = min(stock(buyer) for buyer in BUYERS)
        min_sold = self.capacity - max(stock(seller) for seller in SELLERS)
        if min_bought == self.capacity or min_sold == self.capacity:
            return True
        # 估值等于成本时仍可成交，双方利润均为零。
        return self.restricted and self.values[min_bought] < self.costs[min_sold]

    def play(self, runner: TickRunner) -> int:
        """只在交收后检查是否结束。空轮不会改变任何人的交易权。"""
        while True:
            result = runner.step()
            if not result["accepted"]:
                if result["proposed"]:
                    raise ValueError("市场提出的成交被拒绝")
                continue

            tick = result["tick"]
            if len(result["accepted"]) != 1 or not self.fills or self.fills[-1]["tick"] != tick:
                raise ValueError(f"第 {tick} 轮的成交记录与撮合结果不符")
            match = self.fills[-1]
            trade = result["accepted"][0]
            if result["cleared_now"] != [trade["order_id"]]:
                raise ValueError(f"第 {tick} 轮未当轮交收")
            if trade["price"] != match["price"]:
                raise ValueError(f"第 {tick} 轮的交收价与撮合价不同")
            match["trade_id"] = trade["order_id"]
            if self.finished(runner):
                return tick


def run_period(root: Path, name: str, group: str, seed: int):
    folder = root / f"{name}-{group}-{seed}"
    folder.mkdir()
    auction = Auction(name, group, seed)
    world = new_world(seed, auction.capacity)
    roster = folder / "roster.csv"
    world.export(folder / "initial.bin")
    world.export_roster(roster)

    strategies = dict(
        decide=[auction.submit], roster=roster, market=auction.market,
        kind=str, admit=lambda fill: True,
    )
    runner = TickRunner(
        world.build().world, strategies, mode="market", runtime="hot",
        seed=seed, log=folder / "moves.jsonl", reports=True, hashes=False,
    )
    ticks = auction.play(runner)

    runner.save(ticks, folder / "final.json")
    record = dict(market=name, group=group, seed=seed, ticks=ticks,
                  listings=auction.listings, fills=auction.fills)
    (folder / "orders.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return folder.name, ticks, len(auction.fills)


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
    state = json.loads((folder / "final.json").read_bytes())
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
    parser.add_argument("--workers", type=int, default=4, help="并行进程数，默认 4")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers 必须为正整数")
    try:
        root = output_directory(args.out)
    except FileExistsError:
        parser.error(f"输出目录已存在，请换用新路径 {args.out}")
    print(f"结果目录 {root.resolve()}", flush=True)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(run_period, root, *case) for case in CASES]
        for i, job in enumerate(as_completed(jobs), 1):
            name, ticks, volume = job.result()
            print(f"[{i}/{len(jobs)}] {name}，{ticks:,} 轮，{volume} 笔成交", flush=True)
    export(root)
    verify(root)


if __name__ == "__main__":
    main()
