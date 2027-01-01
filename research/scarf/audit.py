"""仅用标准库重建全部场次，与随附表或本地的逐轮原始记录对照。"""
import argparse
import csv
import json
import random
from contextlib import ExitStack
from decimal import Decimal as D, localcontext
from fractions import Fraction as F
from pathlib import Path

from . import analysis, theory
from .cases import HEADERS, PARAMETERS, SAMPLING, matrix


REFERENCE = Path(__file__).with_name("data")
DERIVED = ("probe", "periods", "summary", "paired")
TABLES = ("trades", "holdings", *DERIVED)


def equal(actual, expected, where):
    if actual != expected:
        raise ValueError(f"{where} 不符，实录 {str(actual)[:500]}，应为 {str(expected)[:500]}")


def fields(values):
    # 精确分数用 a/b 或整数，只有含超越函数的统计量按 12 位小数输出。
    return ["" if x is None else f"{x:.12f}" if isinstance(x, float) else str(x) for x in values]


class Tables:
    """只在生成时新建派生表。复算逐行比较，检查头、键、顺序和文件结尾。"""
    def __init__(self, stack, root, raw, derive):
        self.stack, self.root, self.raw, self.derive = stack, root, raw, derive
        self.readers, self.writers = {}, {}

    def row(self, name, values):
        if not self.raw and name in ("quotes", "reads"):
            return
        if name not in self.writers and name not in self.readers:
            path = self.root / f"{name}.csv"
            creating = self.derive and name in DERIVED
            file = self.stack.enter_context(path.open("x" if creating else "r", encoding="utf-8", newline=""))
            if creating:
                self.writers[name] = csv.writer(file, lineterminator="\n").writerow
            else:
                self.readers[name] = csv.reader(file)
            self.emit(name, HEADERS[name].split() if name in HEADERS else list(values))
        self.emit(name, fields(values.values() if isinstance(values, dict) else values))

    def emit(self, name, row):
        if name in self.writers:
            self.writers[name](row)
        else:
            reader = self.readers[name]
            equal(next(reader, None), row, f"{name}.csv 行 {reader.line_num}")

    def finish(self):
        if "trades" not in self.readers:
            # 零成交的场次也必须有表头且不能混入交易。
            reader = csv.reader(self.stack.enter_context((self.root / "trades.csv").open(encoding="utf-8")))
            equal(next(reader, None), HEADERS["trades"].split(), "trades.csv")
            self.readers["trades"] = reader
        for name, reader in self.readers.items():
            equal(next(reader, None), None, f"{name}.csv 多余记录")


def validate_inputs(root, cases, batch):
    manifest = json.loads((root / "manifest.json").read_bytes())
    for key, value in dict(batch=batch, spec="Scarf §2–7 v1", mode="market", runtime="compiled",
                           profile="release",
                           rate_precision=6, mi_period=1, mi_noise=0, gi_noise=0, delivery=0,
                           pay_period=1, tax_ratio=[0, 1], price_grid="0.01", bounds=["0.01", "200"],
                           feedback="0.02", sampling=SAMPLING).items():
        equal(manifest[key], value, f"manifest {key}")
    if "parameters" in manifest:
        equal(manifest["parameters"], PARAMETERS, "固定参数")
    equal(len(manifest["cases"]), len(cases), "场数")
    equal(len({c.key for c in cases}), len(cases), "唯一场键")
    for c, entry in zip(cases, manifest["cases"]):
        equal(entry, dict(**c.inputs(), status="complete", tick=c.ticks, period=c.periods), c.key)
        unit = (10**9,)*3 if c.h else (100000, 200000, 4000000)
        for e, amounts in c.initial().items():
            owner = theory.OWNERSHIP[c.group][(e-3)//(1 if c.h else 5)]
            equal(amounts, tuple(n if j == owner else 0 for j, n in enumerate(unit)),
                  f"{c.key} 初始禀赋 {e}")
        if c.h:
            equal(c.prices, tuple(int(p*10**8) for p in theory.STARTS[c.run]), c.key)
        else:
            equal(c.prices, (320000, 240000), c.key)


def probe_orders(case, tick, step, fine, tables, bases):
    prices, targets, signed = step
    n, middle = divmod(tick-1, 2)
    if not middle:
        bases.append(prices)
    for j, p in enumerate(prices):
        demand = sum(max(row[j], 0) for row in signed)
        supply = sum(max(-row[j], 0) for row in signed)
        next_read = (demand, supply) if tick < case.ticks else (None, None)
        ref = error = None
        if not middle:
            ref = fine[n][j]
            with localcontext() as ctx:
                ctx.prec = 40
                error = abs(D(p) / 10**8 - ref)
        tables.row("probe", (case.key, 1, tick, j+2, n, "mid" if middle else "base",
                             D(case.h) * (tick-1) / 2, p, demand, supply, demand-supply,
                             *next_read, ref, error))
    return [theory.Order(i+3, j+2, p, targets[i][j], signed[i][j], p,
                         reason="" if signed[i][j] else "zero")
            for i in range(3) for j, p in enumerate(prices)]


def check_orders(tables, key, orders, balances, number, totals, clips):
    for item in orders:
        e, g, q = item.owner, item.good, item.signed
        if q:
            item.number = number
            number += 1
            totals[g][0 if q > 0 else 1] += abs(q)
        clips[0] += item.price_clip
        clips[1] += item.limit_clip
        x = item.target
        net = x - balances[e][g-2]
        side = "buy" if q > 0 else "sell" if q < 0 else "none"
        tables.row("quotes", (*key, e, g, *balances[e], item.price, x.numerator, x.denominator,
                              net.numerator, net.denominator, item.arrival, item.shock, abs(q),
                              item.limit, side, item.number, item.reason, item.price_clip, item.limit_clip))
    return number


def settle(tables, case, period, tick, matches, balances, counts, number, offset, markets):
    """实际扣款全部先于入账，逐笔核查两段流水，不能用本轮卖款弥补超买。"""
    accepted, debits, credits = [], [], []
    transit = [0, "in_transit"]
    for j, (ask, bid, qty, price) in enumerate(matches):
        seller, buyer, g = ask.owner, bid.owner, ask.good
        if not (ask.limit <= price <= bid.limit and g == bid.good and seller != buyer and qty > 0):
            raise ValueError("不相容挂单")
        payment, remainder = divmod(qty * price, 10000)
        equal(remainder, 0, "货款精度")
        markets[g-2].add(tick, case.ticks, qty, payment)
        accepted.append(dict(order_id=number+j, due_at=tick, tax=0, price=price, qty=qty))
        debits.extend([["t2_fill", g, [seller, "hold"], transit, qty],
                       ["t2_fill", 0, [buyer, "hold"], transit, payment]])
        credits.extend([["t3_settle", g, transit, [buyer, "hold"], qty],
                        ["t3_settle", 0, transit, [seller, "hold"], payment]])
        counts[buyer] += 1
        counts[seller] += 1
        start = offset + len(debits) - 1
        end = offset + 2*len(matches) + len(credits)
        tables.row("trades", (case.key, period, number+j, tick, g, seller, buyer, ask.number,
                              bid.number, qty, price, payment, case.directory(period) + "/moves.jsonl",
                              start, start+1, end-1, end))
    transit_balances = [0, 0, 0]
    for kind, g, src, dst, qty in debits + credits:
        idx = case.goods.index(g)
        source = balances[src[0]] if src[0] else transit_balances
        target = balances[dst[0]] if dst[0] else transit_balances
        source[idx] -= qty
        target[idx] += qty
        if source[idx] < 0:
            raise ValueError(f"{case.key} {period} {tick} {kind} 余额为负")
    equal(transit_balances, [0, 0, 0], "在途")
    expected = [10**9]*3 if case.h else [500000, 1000000, 20000000]
    equal(list(map(sum, zip(*balances.values()))), expected, "商品及现金总量")
    return accepted, debits + credits


def check_final(path, case, balances, counts, number, offset, orders, signals):
    saved = json.loads((path / "final.json").read_bytes())
    equal((saved["completed_tick"], saved["control_tick"]), (case.ticks, case.ticks+1), "期末停稳")
    state = saved["state"]
    equal((state["tick"], state["seed"], state["book"]["next_id"], state["pending"],
           state["clearing"]["entries"]), (case.ticks+1, case.seed, number, {}, []), str(path))
    equal(state["ledger"]["move_count"], offset, "账务条数")
    equal(state["ledger"]["settled_count"], counts, "逐户结算笔数")
    equal(len(state["ledger"]["rows"]), len(counts), "主体数")
    for e, row in enumerate(state["ledger"]["rows"]):
        actual = {r["good_id"]: r["bal"] for r in row if any(r["bal"])}
        expected = {g: [n, 0, 0] for g, n in zip(case.goods, balances.get(e, [])) if n}
        equal(actual, expected, f"期末账 {e}")
    expected = []
    for o in orders:
        if o.left:
            lo = o.limit if case.h or o.signed < 0 else 100
            hi = o.limit if case.h or o.signed > 0 else 2000000
            expected.append(dict(order_id=o.number, seller_id=o.owner if o.signed < 0 else 0,
                                 buyer_id=o.owner if o.signed > 0 else 0, good_id=o.good, qty=o.left,
                                 price_min=lo, price_max=hi, created_at=case.ticks, duration=0,
                                 deleted_at=case.ticks+1, status="Open"))
    equal(state["book"]["orders"], expected, "期末未成交余量")
    for g, signal in signals.items():
        last = state["market"]["goods"][str(g)]
        equal((last["price_avg"], last["demand"], last["supply"]), signal, f"末轮行情 {g}")


def check_tick(ticks, logs, tick, expired, accepted, moves):
    report = dict(tick=tick, expired=expired, cleared_past=[], skipped=0, proposed=len(accepted),
                  layoffs=[], accepted=accepted, cleared_now=[r["order_id"] for r in accepted],
                  moves=moves, defaults=[])
    equal(json.loads(next(ticks, b"null")), report, f"第 {tick} 轮报告")
    for seq, (kind, good, src, dst, qty) in enumerate(moves):
        equal(json.loads(next(logs, b"null")),
              dict(tick=tick, seq=seq, kind=kind, good_id=good, src=src, dst=dst, qty=qty),
              f"第 {tick} 轮流水 {seq}")


def replay_period(tables, case, period, rng, memory, fine, bases):
    path = tables.root / case.directory(period)
    balances = {e: list(v) for e, v in case.initial().items()}
    signals = {g: (p, None, None) for g, p in zip(case.goods, case.prices)}
    counts = [0] * (len(balances)+3)
    markets, clips = [analysis.Market(), analysis.Market()], [0, 0]
    if case.h:
        discrete = theory.discrete(case.group, theory.STARTS[case.run], case.h, case.ticks)
    number = offset = expired = 0
    with ExitStack() as stack:
        if tables.raw:
            ticks = stack.enter_context((path / "ticks.jsonl").open("rb"))
            logs = stack.enter_context((path / "moves.jsonl").open("rb"))
        for tick in range(1, case.ticks+1):
            key = case.key, period, tick
            for g, values in signals.items():
                tables.row("reads", (*key, g, *values))
            totals = {g: [0, 0] for g in signals}
            if case.h:
                orders = probe_orders(case, tick, next(discrete), fine, tables, bases)
                matches = []
            else:
                orders = [o for e in case.ids for o in theory.bids(e, balances[e], memory[e], rng)]
            number = check_orders(tables, key, orders, balances, number, totals, clips)
            if not case.h:
                matches = list(theory.clear(orders))
            accepted, moves = settle(tables, case, period, tick, matches, balances, counts,
                                     number, offset, markets)
            if tables.raw:
                check_tick(ticks, logs, tick, expired, accepted, moves)
            expired = sum(o.left > 0 for o in orders)
            number += len(accepted)
            offset += len(moves)
            for g, (demand, supply) in totals.items():
                sales = [(qty, price) for ask, _, qty, price in matches if ask.good == g]
                avg = round(F(sum(q*p for q, p in sales), sum(q for q, p in sales))) if sales else None
                signals[g] = (avg, demand, supply)
            if not case.h:
                for o in orders:
                    memory[o.owner][o.good-2] = theory.learn(o, signals[o.good][0])
        if tables.raw:
            equal(next(ticks, None), None, "多余轮次")
            equal(next(logs, None), None, "多余流水")
            check_final(path, case, balances, counts, number, offset, orders, signals)
    utility = F(0)
    for e, (a, b, c) in balances.items():
        if case.h:
            weights = [F(n, 10**9) for n in (a, b, c)]
            carried = (None,) * 4
        else:
            weights = [F(a, 2500), F(b, 5000), F(c, 100000)]
            (pa, ca), (pb, cb) = memory[e]
            carried = (pa, pb, ca, cb)
            clips[0] += ca + cb
            memory[e] = [(pa, 0), (pb, 0)]
        pair = theory.PAIRS[(e-3)//(1 if case.h else 5)]
        u = min(weights[i] for i in pair)
        utility += u
        tables.row("holdings", (case.key, period, e, a, b, c, u.numerator, u.denominator, *carried))
    return analysis.period_row(case, period, markets, utility / len(balances), clips)


def verify(root, *, raw=True, derive=False, cases=None, progress=False):
    """本地原始批次逐轮核对；随附表从同一输入全量重建，无需原始日志。"""
    root = Path(root)
    batch = json.loads((root / "manifest.json").read_bytes())["batch"]
    if cases is None:
        cases = matrix(batch)
    else:
        equal(batch, "test", "只有单测可自定场次")
    validate_inputs(root, cases, batch)
    if raw:
        expected = {c.directory(i) for c in cases for i in range(1, c.periods+1)}
        equal({p.parent.relative_to(root).as_posix() for p in root.glob("*/*/moves.jsonl")},
              expected, "期目录")
    summaries = []
    with ExitStack() as stack:
        tables = Tables(stack, root, raw, derive)
        for case in cases:
            if progress:
                print("核对", case.key, flush=True)
            bases, periods, info = [], [], {}
            rng = random.Random(case.seed)
            memory = {e: [(320000, 0), (240000, 0)] for e in case.ids}
            fine = None
            if case.h:
                fine, gap = theory.reference(case.group, theory.STARTS[case.run], case.h, case.ticks//2)
            for n in range(1, case.periods+1):
                try:
                    row = replay_period(tables, case, n, rng, memory, fine, bases)
                except (OSError, ValueError, KeyError) as error:
                    raise ValueError(f"{case.key} 第 {n} 期 {error}") from error
                periods.append(row)
                tables.row("periods", row)
            if case.h:
                info = theory.diagnostics(case.group, bases, fine, gap)
            summary = analysis.summary(case, periods, bases, info)
            summaries.append(summary)
            tables.row("summary", summary)
        for pair in analysis.paired(summaries):
            tables.row("paired", pair)
        tables.finish()
    return summaries


def compare(left, right, *, logs=False):
    """两份已核对批次逐项比对。环境元数据和输出目录不属于业务输入。"""
    left, right = Path(left), Path(right)
    if left.resolve() == right.resolve():
        raise ValueError("重放须来自另一目录")
    names = [f"{name}.csv" for name in TABLES]
    def business_inputs(folder):
        manifest = json.loads((folder / "manifest.json").read_bytes())
        # S5/S6 使用同一规格，清单中尚未单列全场共用常量。
        manifest.setdefault("parameters", PARAMETERS)
        excluded = {"system", "python", "kernel", "esey"}
        if not logs:
            # 迁移前唯一标签显式指定优先级 1，esey 同样只有该标签，无竞争。
            if manifest["runtime"] == "hot":
                decisions = manifest["parameters"]["decisions"]
                equal(decisions["priority"], 1, "历史标签优先级")
                decisions["priority"] = None
            excluded.update(("runtime", "profile"))
        return {k: v for k, v in manifest.items() if k not in excluded}

    equal(business_inputs(left), business_inputs(right), "manifest")
    if logs:
        names.extend(("reads.csv", "quotes.csv"))
        for sub in ("roster.csv", "opening.json"):
            paths = {p.relative_to(left) for p in left.glob(f"*/{sub}")}
            equal(paths, {p.relative_to(right) for p in right.glob(f"*/{sub}")}, sub)
            names.extend(sorted(paths))
        for sub in ("ticks.jsonl", "moves.jsonl", "final.json"):
            paths = {p.relative_to(left) for p in left.glob(f"*/*/{sub}")}
            equal(paths, {p.relative_to(right) for p in right.glob(f"*/*/{sub}")}, sub)
            names.extend(sorted(paths))
    for name in names:
        path, other = left / name, right / name
        if path.suffix == ".json":
            equal(json.loads(path.read_bytes()), json.loads(other.read_bytes()), name)
            continue
        with path.open(encoding="utf-8") as a, other.open(encoding="utf-8") as b:
            while True:
                chunk = a.read(1024*1024)
                if chunk != b.read(1024*1024):
                    raise ValueError(f"业务记录不同 {name}")
                if not chunk:
                    break
    return len(names) + int(logs)  # 整批重放另计清单，随附表仅报 CSV 张数


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", help="省略时重算随附表，给出时核对本地逐轮记录")
    parser.add_argument("--derive", action="store_true", help="只为新生成的原始批次创建派生表")
    parser.add_argument("--compare", type=Path, help="与另一次已核对的本地正式运行比较全部业务记录")
    args = parser.parse_args()
    if args.derive and args.path is None:
        parser.error("只在新运行的输出目录创建表")
    rows = verify(args.path or REFERENCE, raw=args.path is not None, derive=args.derive, progress=True)
    print(f"{len(rows)} 场，{sum(r['trades_a'] + r['trades_b'] for r in rows)} 笔成交，核对通过")
    if args.compare:
        if not args.path:
            parser.error("请同时指定两次本地运行的目录")
        count = compare(args.path, args.compare, logs=True)
        print(f"两批 {count} 份业务文件相同")


if __name__ == "__main__":
    main()
