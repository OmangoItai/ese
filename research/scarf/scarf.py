"""在 ESE 中运行 Scarf 交换经济。每期重建，逐轮输出报价、行情与实际交收。"""
import argparse
import csv
import json
import platform
import random
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from heapq import heappop, heappush
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from driver.tick_runner import Fill, TickRunner, decide, kernel
from .cases import HEADERS, PARAMETERS, PILOTS, SAMPLING, matrix


def require(condition, message):
    if not condition:
        raise ValueError(message)


def world(case):
    holdings, households = [], {}
    for e, row in case.initial().items():
        households[e] = (1, 0 if case.h else row[2])
        holdings.extend((e, g, amount) for g, amount in zip(case.goods, row) if g and amount)
    return dict(n_entities=len(case.ids) + 3, bank_id=1, government_id=2,
                entity_kinds=["Sink", "Bank", "Government"] + ["Household"] * len(case.ids),
                households=households, household_count=len(case.ids), enterprises={}, recipes={},
                labels={e: [1] for e in case.ids}, goods=[(g, [], 0) for g in case.goods if g],
                holdings=holdings, initial_mi=dict(zip(case.goods, case.prices)),
                precision=8 if case.h else 4, rate_precision=6, pay_period=1, tax_ratio=(0, 1))


def assets(ledger, goods):
    return tuple(ledger.get(g, {}).get("hold", 0) for g in goods)


def balance(runner, case):
    result = {}
    for e in range(case.ids.stop):
        ledger = runner.ledger_of(e)
        for g, cell in ledger.items():
            for state, n in cell.items():
                require(n == 0 or (e >= 3 and g in case.goods and state == "hold" and n > 0),
                        f"非法余额或在途未清 {e} {g} {cell}")
        if e >= 3:
            result[e] = assets(ledger, case.goods)
    actual = tuple(map(sum, zip(*result.values())))
    expected = (10**9,) * 3 if case.h else (500000, 1000000, 20000000)
    require(actual == expected, f"资产总量 {actual} != {expected}")
    return result


def targets(family, v, p, sizes):
    # 价格、持仓各按本世界精度存储。份数带一个缩放因子，结果仍用库存单位。
    cost = (sizes[family] * p[family] + sizes[(family + 1) % 3] * p[(family + 1) % 3])
    share = F(v[0]*p[0] + v[1]*p[1] + v[2]*p[2], cost)
    return tuple(share * (s if j != (family + 2) % 3 else 0) for j, s in enumerate(sizes))


@dataclass(frozen=True)
class Quote:
    price: int
    target: F
    signed: int
    limit: int
    arrival: int | None = None
    shock: int | None = None
    price_clip: int = 0
    limit_clip: int = 0
    reason: str = ""

    def bounds(self):
        if self.arrival is None:
            return self.price, self.price
        return (100, self.limit) if self.signed > 0 else (self.limit, 2000000)


class Households:
    """各回调只写自己的槽。市场和记录器在所有家庭返回后按编号读当轮数据。"""

    def __init__(self, case):
        self.ids = case.ids
        self.family = {e: case.family(e) for e in self.ids}
        self.goods = case.goods
        self.ordinary = tuple(g for g in self.goods if g)
        self.previous = {}

    def begin(self):
        self.current = {}
        self.reads = {}
        self.book = {}
        self.fills = []

    @decide(labels=["scarf"], mode="each")
    def submit(self, me, plan):
        e, t = me["entity_id"], kernel.tick
        require(not me["orders"], f"{e} 仍有旧单")
        v = assets(me["ledger"], self.goods)
        mi = kernel.mi.goods
        rows = [mi[g] for g in self.ordinary]
        signals = tuple((x.price_avg, x.demand, x.supply) for x in rows)
        self.reads[e] = signals
        quotes = self.offers(e, t, v, signals)
        self.current[e] = v, quotes
        for g, q in zip(self.ordinary, quotes, strict=True):
            if q.signed:
                low, high = q.bounds()
                who = "buyer_id" if q.signed > 0 else "seller_id"
                plan.goods_orders[t].add(good_id=g, qty=abs(q.signed), deleted_at=t + 1,
                                         price_min=low, price_max=high, **{who: e})
        return plan, 1

    def market(self):
        for row in kernel.orders.goods:
            owner = row["buyer_id"] or row["seller_id"]
            key = owner, row["good_id"]
            require(key not in self.book and row["created_at"] == kernel.tick
                    and row["deleted_at"] == kernel.tick + 1, f"异常订单 {key}")
            self.book[key] = dict(row)
        self.fills = self.match()
        return self.fills, [], []


class Probe(Households):
    def __init__(self, case):
        super().__init__(case)
        self.h = F(case.h)
        self.base = {}

    def offers(self, e, tick, v, signals):
        if tick == 1:
            prices = tuple(price for price, _, _ in signals)
        else:
            step = self.h / (10 if tick % 2 else 20)
            prices = tuple(round(p + step * (d - s))
                           for p, (_, d, s) in zip(self.base[e], signals))
        require(min(prices) > 0, "出现非正试探价")
        if tick % 2:
            self.base[e] = prices
        goal = targets(self.family[e], v, prices, (10, 10, 10))
        return [Quote(p, x, round(x - held), p, reason="" if round(x - held) else "zero")
                for p, x, held in zip(prices, goal, v)]

    def match(self):
        return []


def grid(value):
    """拍卖价格和数量每格 0.01，即 100 存储单位。价格先取偶，再截界。"""
    price = round(F(value) / 100) * 100
    limited = min(2000000, max(100, price))
    return limited, int(price != limited)


def buy_factor(net, limits, budget):
    cost = sum(max(0, d) * limit for d, limit in zip(net, limits))
    return min(F(1), F(max(0, budget) * 10000) / cost) if cost else F(0)


def auction_orders(family, v, prices, draws, clips):
    goal = targets(family, v, (*prices, 10000), (10, 20, 400))
    net = [goal[j] - v[j] for j in range(2)]
    limits = [grid(F(p * (100 + shock), 100)) for p, (_, shock) in zip(prices, draws)]
    factor = buy_factor(net, [x for x, _ in limits], v[2] - goal[2])
    quotes = []
    for j, d in enumerate(net):
        qty = (d * factor if d > 0 else min(v[j], -d)) // 100 * 100
        reason = "" if qty else "zero" if not d else "budget" if d > 0 and not factor else "grid"
        limit, clipped = limits[j]
        quotes.append(Quote(prices[j], goal[j], qty if d > 0 else -qty, limit,
                            *draws[j], clips[j], clipped, reason))
    return quotes


def match_orders(orders, arrivals):
    """按到达键、挂单号排序。两个市场各有买卖两堆，同价按到达序号。"""
    books = {(g, buy): [] for g in (2, 3) for buy in (True, False)}
    fills = []

    def priority(o):
        e = o["buyer_id"] or o["seller_id"]
        return arrivals[e, o["good_id"]], o["order_id"]

    for rank, order in enumerate(sorted(orders, key=priority)):
        buy = bool(order["buyer_id"])
        g = order["good_id"]
        price = order["max_price"] if buy else order["min_price"]
        left = order["quantity"]
        other = books[g, not buy]
        while left and other:
            best = abs(other[0][0])
            if (buy and price < best) or (not buy and price > best):
                break
            entry = other[0]
            qty = min(left, entry[2])
            bid, ask = (order, entry[3]) if buy else (entry[3], order)
            fills.append(Fill(ask["seller_id"], bid["buyer_id"], g, qty, best,
                              ask_order=ask["order_id"], bid_order=bid["order_id"]))
            left -= qty
            entry[2] -= qty
            if not entry[2]:
                heappop(other)
        if left:
            heappush(books[g, buy], [-price if buy else price, rank, left, order])
    return fills


class Auction(Households):
    def __init__(self, case, rng, memory):
        super().__init__(case)
        self.rng = rng
        self.memory = memory

    def begin(self):
        super().begin()
        # 在调用任何家庭之前分配全部位置，调度次序和零量都不影响随机流。
        self.draws = {e: [(self.rng.getrandbits(64), self.rng.randrange(-4, 5))
                          for _ in self.ordinary] for e in self.ids}

    def feedback(self, e, v, signals):
        before, orders = self.previous[e]
        prices, clips = [], []
        for j, q in enumerate(orders):
            average = signals[j][0]
            base = q.price if average is None else F(q.price + average, 2)
            left = abs(q.signed) - abs(v[j] - before[j])
            require(left >= 0, "实成交量超过申报")
            sign = 0 if not left else 1 if q.signed > 0 else -1
            price, clip = grid(base * F(50 + sign, 50))
            prices.append(price)
            clips.append(clip)
        return tuple(prices), tuple(clips)

    def offers(self, e, tick, v, signals):
        if tick == 1:
            prices = self.memory[e] if self.memory else tuple(row[0] for row in signals)
            clips = (0, 0)
        else:
            prices, clips = self.feedback(e, v, signals)
        return auction_orders(self.family[e], v, prices, self.draws[e], clips)

    def match(self):
        arrivals = {(e, g): self.draws[e][g - 2][0] for e, g in self.book}
        return match_orders(self.book.values(), arrivals)


def record_orders(write, prefix, policy, expected_reads):
    require(policy.reads.keys() == policy.current.keys() == set(policy.ids), "家庭调用不完整")
    require(all(row == expected_reads for row in policy.reads.values()), "行情与上轮记录不符")
    for g, values in zip(policy.ordinary, policy.reads[3]):
        write["reads"]((*prefix, g, *values))
    totals = {g: [0, 0] for g in policy.ordinary}
    for e in policy.ids:
        v, quotes = policy.current[e]
        for j, (g, q) in enumerate(zip(policy.ordinary, quotes)):
            if isinstance(policy, Probe):
                require(q.price == policy.current[3][1][j].price, "试探价不同")
            row = policy.book.pop((e, g), None)
            order_id, side = None, "none"
            require(bool(row) == bool(q.signed), f"挂单缺失或多余 {e} {g}")
            if row:
                buy = q.signed > 0
                require(row["quantity"] == abs(q.signed) and bool(row["buyer_id"]) == buy
                        and (row["min_price"], row["max_price"]) == q.bounds(), "实际挂单与决策不符")
                order_id, side = row["order_id"], "buy" if buy else "sell"
                totals[g][0 if buy else 1] += row["quantity"]
            net = q.target - v[j]
            write["quotes"]((*prefix, e, g, *v, q.price, q.target.numerator, q.target.denominator,
                             net.numerator, net.denominator, q.arrival, q.shock, abs(q.signed), q.limit,
                             side, order_id, q.reason, q.price_clip, q.limit_clip))
    require(not policy.book, "订单簿有未申报挂单")
    return totals


def settlement(write, prefix, folder, policy, report, offset, totals, before, after):
    accepted = report["accepted"]
    tick = prefix[-1]
    require(report["tick"] == tick and not report["skipped"] and not report["cleared_past"]
            and len(policy.fills) == report["proposed"] == len(accepted)
            and report["cleared_now"] == [r["order_id"] for r in accepted], "拒绝、漏单或交收遗漏")
    balances = {e: list(row) for e, row in before.items()}
    turnover = {g: [0, 0] for g in totals}
    for i, (fill, r) in enumerate(zip(policy.fills, accepted)):
        g, seller, buyer = fill["good_id"], fill["seller_id"], fill["buyer_id"]
        qty, price = r["qty"], r["price"]
        require((qty, price, r["tax"], r["due_at"]) == (fill["qty"], fill["price"], 0, tick),
                "实际量价、税款或到期轮不符")
        paid, rem = divmod(qty * price, 10000)
        require(not rem and paid > 0, "货款精度异常")
        balances[seller][g-2] -= qty
        balances[buyer][g-2] += qty
        balances[seller][2] += paid
        balances[buyer][2] -= paid
        turnover[g][0] += qty * price
        turnover[g][1] += qty
        # 同轮先逐笔入在途，再逐笔交收。两段各两行，不能读成连续四行。
        first = offset + 2*i + 1
        settle = first + 2*len(accepted)
        write["trades"]((*prefix[:2], r["order_id"], tick, g, seller, buyer, fill["ask_order"],
                         fill["bid_order"], qty, price, paid, folder + "/moves.jsonl",
                         first, first + 1, settle, settle + 1))
    require(all(tuple(row) == after[e] for e, row in balances.items()), "交收与实际余额不符")
    return tuple((round(F(amount, qty)) if qty else None, *totals[g])
                 for g, (amount, qty) in turnover.items())


def play(root, case, period, rng, memory, write, status):
    path = case.directory(period)
    folder = root / path
    folder.mkdir(parents=True)
    policy = Probe(case) if case.h else Auction(case, rng, memory)
    strategies = dict(decide=policy.submit, roster=root / "roster.csv", priority={"scarf": 1},
                      market=policy.market, admit=lambda fill: True, kind=str)
    runner = TickRunner(world(case), strategies, mode="market", runtime="hot", seed=case.seed,
                        mi_period=1, mi_noise=0, gi_noise=0, hashes=False, reports=True,
                        report_log=folder / "ticks.jsonl", log=folder / "moves.jsonl")
    current = balance(runner, case)
    require(current == case.initial() and runner.tick == 1, "期初账不符")
    signals = tuple((p, None, None) for p in case.prices)
    lines = 0
    for tick in range(1, case.ticks + 1):
        status["tick"] = tick
        prefix = case.key, period, tick
        policy.begin()
        before, report = current, None
        try:
            report = runner.step()
            require(report is not None and runner.completed == tick, "轮次未完成")
            totals = record_orders(write, prefix, policy, signals)
            current = balance(runner, case)
            require(all(policy.current[e][0] == before[e] for e in case.ids), "本人持仓与账本不符")
            signals = settlement(write, prefix, path, policy, report, lines, totals, before, current)
        except Exception as error:
            # 内核失败后世界已停用。保留本轮已有输入与拟单，不再读取视图或补写成交。
            diagnostic = dict(key=prefix, error=repr(error), before=before, reads=policy.reads,
                              draws=getattr(policy, "draws", {}), proposals=policy.fills, report=report,
                              quotes={e: [asdict(q) for q in qs] for e, (_, qs) in policy.current.items()})
            (folder / "failure.json").write_text(json.dumps(diagnostic, ensure_ascii=False, default=str),
                                                  encoding="utf-8")
            raise
        lines += 4 * len(report["accepted"])
        policy.previous = policy.current
    runner.save(case.ticks, folder / "final.json")
    carried = {}
    for e, v in current.items():
        sizes = (10, 10, 10) if case.h else (10, 20, 400)
        u = min(F(v[i], sizes[i]) for i in (case.family(e), (case.family(e)+1) % 3))
        u *= F(1, 10**8) if case.h else F(40, 10000)
        next_prices = clips = (None, None)
        if not case.h:
            next_prices, clips = policy.feedback(e, v, signals)
            carried[e] = next_prices
        write["holdings"]((case.key, period, e, *v, u.numerator, u.denominator, *next_prices, *clips))
    return carried


def run(root, cases, batch="test"):
    """目录由本次运行独占。即使在某轮失败，也保留此前记录和错误位置。"""
    root.mkdir(parents=True, exist_ok=False)
    (root / "roster.csv").write_text("kind,id,name\nentity_label,1,scarf\n", encoding="utf-8")
    entries = [dict(**c.inputs(), status="pending") for c in cases]
    manifest = dict(batch=batch, spec="Scarf §2–7 v1", python=platform.python_version(),
                    system=platform.platform(), kernel=version("ese-kernel"), mode="market", runtime="hot",
                    rate_precision=6, mi_period=1, mi_noise=0, gi_noise=0, delivery=0, pay_period=1,
                    tax_ratio=[0, 1], price_grid="0.01", bounds=["0.01", "200"], feedback="0.02",
                    sampling=SAMPLING, parameters=PARAMETERS,
                    units="stored integers, including target and net fractions; utility in real units",
                    cases=entries)

    def save():
        (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")

    save()
    with ExitStack() as stack:
        write = {}
        for name in ("quotes", "reads", "trades", "holdings"):
            stream = stack.enter_context((root / f"{name}.csv").open("x", newline="", encoding="utf-8"))
            write[name] = csv.writer(stream, lineterminator="\n").writerow
            write[name](HEADERS[name].split())
        for i, (case, status) in enumerate(zip(cases, entries), 1):
            print(f"[{i}/{len(entries)}] {case.key}", flush=True)
            rng = None if case.h else random.Random(case.seed)
            memory = {}
            try:
                status.update(status="running")
                save()
                for period in range(1, case.periods + 1):
                    status.update(period=period, tick=0)
                    memory = play(root, case, period, rng, memory, write, status)
                status.update(status="complete")
            except BaseException as ex:
                status.update(status="failed", error=repr(ex))
                raise
            finally:
                save()


def main():
    from .audit import REFERENCE, compare, verify
    from .figures import render

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=("formal", *PILOTS), default="formal")
    parser.add_argument("--out", type=Path, help="指定一个尚不存在的目录")
    args = parser.parse_args()
    root = args.out or Path("reports/scarf") / f"{args.batch}-{uuid4().hex[:12]}"
    print(f"结果目录 {root.resolve()}", flush=True)
    run(root, matrix(args.batch), args.batch)
    rows = verify(root, derive=True, progress=True)
    print(f"{len(rows)} 场，{sum(r['trades_a'] + r['trades_b'] for r in rows)} 笔成交，逐轮核对通过")
    if args.batch == "formal":
        count = compare(root, REFERENCE)
        render(root, root / "figures")
        print(f"{count} 张业务表与随附表一致，插图已生成。")


if __name__ == "__main__":
    main()
