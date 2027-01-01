"""串行运行 Scarf 各期并按实际交收导出记录。这里不决定价格、申报或撮合。"""
import argparse
import csv
import json
import os
import platform
import random
from contextlib import ExitStack, contextmanager
from fractions import Fraction as F
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from .cases import HEADERS, PARAMETERS, PILOTS, SAMPLING, matrix


def require(condition, message):
    if not condition:
        raise ValueError(message)


@contextmanager
def period_inputs(case, folder, rng, memory):
    # 每期有独立的原生进程。只传本期的外生抽样、时长、步长和上期价格记忆。
    with (folder / "inputs").open("x", encoding="ascii") as out:
        print(case.ticks, int(F(case.h or "0") * 100), file=out)
        if not case.h:
            for e in case.ids:
                print(*memory.get(e, (0, 0)), file=out)
            for _ in range(case.ticks):
                for e in case.ids:
                    for _ in range(2):
                        print(rng.getrandbits(64), rng.randrange(-4, 5), file=out)
    key = "ESEY_SCARF_PERIOD"
    previous = os.environ.get(key)
    os.environ[key] = str(folder.resolve())
    try:
        yield
    finally:
        if previous is None:
            del os.environ[key]
        else:
            os.environ[key] = previous


def record_trades(write, case, period, folder, result, status):
    """按本期的原生提案逐笔核对实际成交。未获批或未交收都停止。"""
    lines = 0
    moves = result.moves()
    transit = (0, "in_transit")
    with (folder / "proposals").open(encoding="ascii") as stream:
        proposals = csv.reader(stream)
        for report in result.reports:
            tick = status["tick"] = report.tick
            accepted = report.accepted
            debits, credits, trades = [], [], []
            require(not report.skipped and not report.cleared_past and not report.defaults
                    and report.proposed == len(accepted)
                    and list(report.cleared_now) == [r.order_id for r in accepted],
                    "拒绝、漏单或交收遗漏")
            for i, row in enumerate(accepted):
                t, good, seller, buyer, ask, bid, qty, price = map(int, next(proposals))
                require(t == row.due_at == tick and not row.tax and
                        (row.quantity*10000, row.price*10000) == (qty, price),
                        "实际量价、税款或到期轮不符")
                paid, rem = divmod(qty * price, 10000)
                require(not rem and paid > 0, "货款精度异常")
                first = lines + 2*i + 1
                settle = first + 2*len(accepted)
                debits.extend([("t2_fill", good, (seller, "hold"), transit, qty),
                               ("t2_fill", 0, (buyer, "hold"), transit, paid)])
                credits.extend([("t3_settle", good, transit, (buyer, "hold"), qty),
                                ("t3_settle", 0, transit, (seller, "hold"), paid)])
                trades.append((case.key, period, row.order_id, tick, good, seller, buyer, ask, bid,
                               qty, price, paid, case.directory(period) + "/moves.jsonl",
                               first, first + 1, settle, settle + 1))
            # 批准单没有商品和双方编号，在传递期末价格前用实际扣款、交货等流水补核。
            for seq, expected in enumerate(debits + credits):
                move = next(moves, None)
                require(move is not None and (move["tick"], move["seq"]) == (tick, seq)
                        and (move["kind"], move["good_id"], tuple(move["src"]), tuple(move["dst"]),
                             move["qty"] * 10000) == expected, f"交收流水不符 {tick} {seq}")
            for trade in trades:
                write(trade)
            lines += 4 * len(accepted)
        require(next(moves, None) is None, "多余交收流水")
        require(next(proposals, None) is None and status["tick"] == case.ticks, "多余拟单或轮报缺失")


def record_holdings(write, case, period, folder, temp):
    saved = json.loads((folder / "final.json").read_bytes())
    state = saved["state"]
    require(saved["completed_tick"] == case.ticks and not state["pending"]
            and not state["clearing"]["entries"], "期末尚有未交收交易")
    rows = state["ledger"]["rows"]
    require(len(rows) == case.ids.stop, "期末户数不符")
    holdings, carried = {}, {}
    for e, row in enumerate(rows):
        values = {}
        for cell in row:
            good, (held, *other) = cell["good_id"], cell["bal"]
            require(not any(other) and held >= 0 and (not held or e >= 3 and good in case.goods),
                    f"非法余额或在途未清 {e} {cell}")
            values[good] = held
        if e >= 3:
            holdings[e] = tuple(values.get(g, 0) for g in case.goods)
    require(tuple(map(sum, zip(*holdings.values()))) == tuple(map(sum, zip(*case.initial().values()))),
            "期末资产总量不符")
    if not case.h:
        with (temp / "carry").open(encoding="ascii") as stream:
            feedback = [tuple(map(int, row)) for row in csv.reader(stream)]
        require(len(feedback) == 2 * len(case.ids), "期末价格记忆缺失")
    for i, (e, v) in enumerate(holdings.items()):
        sizes = (10, 10, 10) if case.h else (10, 20, 400)
        utility = min(F(v[g], sizes[g]) for g in (case.family(e), (case.family(e)+1) % 3))
        utility *= F(1, 10**8) if case.h else F(40, 10000)
        prices = clips = (None, None)
        if not case.h:
            prices, clips = zip(*feedback[2*i:2*i+2])
            carried[e] = prices
        write((case.key, period, e, *v, utility.numerator, utility.denominator, *prices, *clips))
    return carried


def execute(root, case, period, rng, memory, status, streams, initial, roster, play):
    from tempfile import TemporaryDirectory
    path = root / case.directory(period)
    path.mkdir(parents=True)
    with TemporaryDirectory(dir=path) as temporary:
        temp = Path(temporary)
        try:
            with period_inputs(case, temp, rng, memory):
                result = play(case, initial, roster, path)
            if (temp / "error.txt").exists():
                raise ValueError((temp / "error.txt").read_text(encoding="utf-8"))
            for name in ("quotes", "reads"):
                with (temp / name).open(encoding="ascii") as source:
                    for row in source:
                        streams[name].write(f"{case.key},{period},{row}")
            record_trades(streams["trades"], case, period, temp, result, status)
            # 交收检查通过后才把 Rust 算出的期末预期价交给下一期。
            carry = record_holdings(streams["holdings"], case, period, path, temp)
            return carry, result.build_seconds
        except Exception as error:
            from shutil import copytree
            copytree(temp, path / "diagnostic")
            # 轮前准备失败时该轮未写报告，户内决策失败时却可能已写。只认实际轮次。
            marker = temp / "error_tick"
            if marker.exists():
                status["tick"] = int(marker.read_text(encoding="ascii"))
            failure = dict(key=[case.key, period, status["tick"]], error=repr(error))
            problem = temp / "error.txt"
            if problem.exists():
                failure["native"] = problem.read_text(encoding="utf-8")
            (path / "failure.json").write_text(json.dumps(failure, ensure_ascii=False), encoding="utf-8")
            raise


def run_batch(root, cases, batch, initialize, play):
    root.mkdir(parents=True, exist_ok=False)
    entries = [dict(**c.inputs(), status="pending") for c in cases]
    manifest = dict(batch=batch, spec="Scarf §2–7 v1", python=platform.python_version(),
                    system=platform.platform(), kernel=version("ese-kernel"), esey=version("esey"),
                    mode="market", runtime="compiled", profile="release",
                    rate_precision=6, mi_period=1, mi_noise=0, gi_noise=0, delivery=0, pay_period=1,
                    tax_ratio=[0, 1], price_grid="0.01", bounds=["0.01", "200"], feedback="0.02",
                    sampling=SAMPLING, parameters=PARAMETERS,
                    units="stored integers, including target and net fractions; utility in real units",
                    cases=entries)
    build_seconds = 0.0

    def save():
        (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
        (root / "build_seconds.txt").write_text(f"{build_seconds:.9f}\n", encoding="ascii")

    save()
    with ExitStack() as stack:
        streams = {}
        for name in ("quotes", "reads", "trades", "holdings"):
            stream = stack.enter_context((root / f"{name}.csv").open("x", newline="", encoding="utf-8"))
            write = csv.writer(stream, lineterminator="\n").writerow
            write(HEADERS[name].split())
            streams[name] = stream if name in ("quotes", "reads") else write
        for i, (case, status) in enumerate(zip(cases, entries), 1):
            print(f"[{i}/{len(entries)}] {case.key}", flush=True)
            rng = None if case.h else random.Random(case.seed)
            memory = {}
            try:
                status.update(status="running")
                save()
                folder = root / case.key
                folder.mkdir()
                initial = folder / "opening.json"
                roster, seconds = initialize(case, initial)
                roster.export(folder / "roster.csv")
                build_seconds += seconds
                for period in range(1, case.periods + 1):
                    status.update(period=period, tick=0)
                    memory, seconds = execute(root, case, period, rng, memory, status, streams,
                                              initial, roster, play)
                    build_seconds += seconds
                status.update(status="complete")
            except BaseException as ex:
                status.update(status="failed", error=repr(ex))
                raise
            finally:
                save()


def main(run):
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
