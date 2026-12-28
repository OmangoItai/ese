"""运行一次丰收后的三组蛛网实验，并将实测量价与理论解和随附结果对照。"""
import argparse
import csv
from dataclasses import asdict
from functools import wraps
from inspect import getsource
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
from textwrap import dedent

from driver.tick_runner import Fill, TickRunner, decide, kernel
from ese.compiler.adapter import build_native
from ese.loader import World

from .figures import render
from .theory import BUYER_CASH, CASES, EQUILIBRIUM, INITIAL_Q, SEED, Case, check

ROOT = Path(__file__).resolve().parents[2]


def initial_world(path: Path):
    world = World(seed=SEED, precision=0, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"grain": EQUILIBRIUM})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    grain = world.good("grain", delivery=0)
    world.recipe({}, {grain: 1}, workers=0, duration=1)
    world.enterprise("producer", products=[grain], wage=0, money=0,
                     stock={grain: INITIAL_Q}, labels=["market"])
    world.enterprise("buyer", products=[], wage=0, money=BUYER_CASH, labels=["market"])
    return world.export(path)


def policies(case: Case, trace: dict) -> tuple[dict, str]:
    """返回热替换配置和原生策略源码。调用者在每轮开始前清空 trace。"""
    numerator, denominator, premium = case.numerator, case.denominator, case.premium
    priority = {0: 1}

    @decide(labels=[0], mode="once")
    def decide_trade(subjects, plan):
        t = kernel.tick
        # 奇数轮让买卖双方按卖方现货挂单，偶数轮用上轮成交价安排生产。
        if t % 2 == 1:
            stock = subjects[3]["ledger"]
            q = stock[2]["hold"] if 2 in stock else 0
            if 0 < q < 65536:
                plan.goods_orders[t].add(seller_id=3, good_id=2, qty=q, price_min=1,
                                         price_max=65535, deleted_at=t + 1)
                plan.goods_orders[t].add(buyer_id=4, good_id=2, qty=q, price_min=1,
                                         price_max=65535, deleted_at=t + 1)
        else:
            quote = kernel.mi.goods[2]
            p = quote.price_avg
            if quote.trades == 1 and p is not None and 0 < p < 65536:
                change = numerator * (p - EQUILIBRIUM)
                if denominator > 0 and change % denominator == 0:
                    batches = EQUILIBRIUM + change // denominator
                    if 0 < batches < 65536:
                        plan.production[t].add(entity_id=3, recipe=0, batches=batches)
        return plan, 1

    def market():
        orders = kernel.orders.goods
        if kernel.tick % 2 == 0 or len(orders) != 2:
            return [], [], []
        ask, bid = orders
        q = ask["quantity"]
        # 需求函数给出全部卖完的价格。干预组只给第一笔交易加价。
        price = 65536 - q + (premium if kernel.tick == 1 else 0)
        if (ask["seller_id"] != 3 or bid["buyer_id"] != 4 or bid["quantity"] != q
                or q <= 0 or price < 1 or price > 65535):
            return [], [], []
        fill = Fill(3, 4, 2, q, price, ask_order=ask["order_id"], bid_order=bid["order_id"])
        return [fill], [], []

    def admit(fill):
        return True

    def kind(template):
        return template

    # 这两个包装函数只记录 Python 回调读到的行情和提交的订单。
    @wraps(decide_trade)
    def observed_decision(subjects, plan):
        result = decide_trade(subjects, plan)
        if kernel.tick % 2 == 0:
            quote = kernel.mi.goods[2]
            jobs = plan.production[kernel.tick].find(entity_id=3, recipe=0)
            trace.update(price_avg=quote.price_avg, trades=quote.trades,
                         batches=jobs[0]["batches"] if len(jobs) == 1 else None)
        return result

    def observed_market():
        if kernel.tick % 2 == 1:
            trace["orders"] = [dict(order) for order in kernel.orders.goods]
        result = market()
        if result[0]:
            trace["fill"] = dict(result[0][0])
        return result

    hot = dict(decide=observed_decision, priority=priority, market=observed_market,
               admit=admit, kind=kind)
    header = (
        "from driver.tick_runner import Fill, decide, kernel\n"
        f"priority = {priority!r}\nEQUILIBRIUM = {EQUILIBRIUM}\n"
        f"numerator = {numerator}\ndenominator = {denominator}\npremium = {premium}\n"
    )
    source = header + "\n".join(dedent(getsource(fn)) for fn in (decide_trade, market, admit, kind))
    return hot, source


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _native_step(exe, initial, folder, tick):
    # 每次续跑一轮，逐轮保留未被下一轮完工清除的在制任务。
    start = (["--load", folder / f"state-{tick-1:02}.json"] if tick else
             ["--world", initial, "--mode", "market", "--seed", str(SEED),
              "--mi-period", "1", "--mi-noise", "0", "--gi-noise", "0"])
    count = 1 if tick else 0
    result = subprocess.run([exe, *start, "--ticks", str(count), "--reports", "on", "--hashes", "off",
                             "--moves", folder / "moves.jsonl",
                             "--save", folder / f"state-{tick:02}.json"], capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    summary = json.loads(result.stdout)
    require(summary["status"] == "completed" and summary["ticks"] == count
            and summary["tick"] == tick + 1 and summary["replay_match"] is True,
            "原生运行未完成或资产流水重放失败")
    if tick:
        report, = summary["reports"]
        # 热替换将这两部分单独导出。流水仍以两端的原始 moves.jsonl 为准。
        require(not report.pop("defaults"), "出现借款违约")
        report.pop("moves")
        return report


def simulate(case: Case, initial: Path, folder: Path, *, build: Path | None = None):
    """单次独立运行。指定临时工程目录 build 时构建原生程序。"""
    folder.mkdir(parents=True, exist_ok=False)
    log = folder / "moves.jsonl"
    trace = {}
    tick = 0
    try:
        hot, source = policies(case, trace)
        (folder / "strategy.py").write_text(source, encoding="utf-8")
        if build is None:
            runner = TickRunner({"path": initial}, hot, mode="market", runtime="hot",
                                seed=SEED, mi_period=1, mi_noise=0, gi_noise=0, log=log,
                                reports=True, hashes=False)
            (folder / "state-00.json").write_bytes(runner.engine.snapshot().encode())
        else:
            exe = build_native(source, build, filename="strategy.py")
            _native_step(exe, initial, folder, 0)
        with (folder / "ticks.jsonl").open("x", encoding="utf-8") as ticks:
            for tick in range(1, case.ticks + 1):
                trace.clear()
                end = folder / f"state-{tick:02}.json"
                if build is None:
                    report = runner.step()
                    runner.save(tick, end)
                    require(not runner.defaults, "出现借款违约")
                else:
                    report = _native_step(exe, initial, folder, tick)
                observation = trace if build is None else None
                print(json.dumps(dict(report=report, trace=observation), ensure_ascii=False), file=ticks)
                if tick % 2:
                    require(len(report["accepted"]) == 1, "上市轮应恰好成交一笔")
                else:
                    tasks = json.loads(end.read_bytes())["business"]["tasks"]
                    require(len(tasks) == 1, "未按期开工，请检查上轮成交价和供给整除条件")
    except Exception as error:
        # 失败实例已停用，可从上次成功的轮末档和回调记录定位本轮输入。
        failure = dict(case=case.key, tick=tick, reason=str(error), trace=trace if build is None else None)
        (folder / "failure.json").write_text(json.dumps(failure, ensure_ascii=False, indent=2), encoding="utf-8")
        raise


def run_suite(out: Path, runtime: str):
    inputs = dict(runtime=runtime, seed=SEED, equilibrium=EQUILIBRIUM, initial_quantity=INITIAL_Q,
                  buyer_cash=BUYER_CASH, cases=[asdict(case) for case in CASES])
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2), encoding="utf-8")
    initial = initial_world(out / "initial.bin")
    modes = ("hot", "compiled") if runtime == "both" else (runtime,)
    with TemporaryDirectory(prefix="ese-cobweb-") as project:
        for mode in modes:
            build = Path(project) if mode == "compiled" else None
            for case in CASES:
                print(f"{mode:8} {case.key:26} {case.ticks:2} 轮", flush=True)
                simulate(case, initial, out / mode / case.key, build=build)

    # 先成交，再由独立程序从货款和交货流水重建量价，避免把理论值交给策略。
    rows = check(out)
    with (out / "trades.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    render(out / "figures", rows)
    for row in rows:
        if row["next_start_tick"] is None and not row["premium"]:
            print(f"{row['case']:10} 第十期成交 {row['quantity']:,} 件，单价 {row['price']:,}")
    print(f"共 {len(rows)} 笔成交，量价与理论解和随附对照表一致。")
    if runtime == "both":
        print("两种运行方式的逐轮报告、资产流水和存档一致。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", choices=("hot", "compiled", "both"), default="both")
    parser.add_argument("--out", type=Path, help="指定新目录。默认在 reports/cobweb 下创建独立目录。")
    args = parser.parse_args()
    out = args.out
    if out is None:
        parent = ROOT / "reports" / "cobweb"
        parent.mkdir(parents=True, exist_ok=True)
        out = Path(mkdtemp(prefix="run-", dir=parent))
    else:
        try:
            out.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            parser.error(f"保留已有目录，请指定新路径 {out}")
    print(f"运行记录保存在 {out.resolve()}", flush=True)
    run_suite(out, args.runtime)
    print(f"逐笔对照表与五张图已保存到 {out.resolve()}")


if __name__ == "__main__":
    main()
