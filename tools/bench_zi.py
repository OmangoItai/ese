"""只对照 D / ZI-C / 种子 1。两端使用同一初始世界、同一份候选价和同一套策略。"""

import argparse
import csv
import inspect
import json
import platform
import subprocess
import sys
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "ese"), str(ROOT)]

from driver.ese_driver import run
from driver.tick_runner import Fill, decide, kernel
from ese.compiler.adapter import generate_native

from research.zi.zi import Auction, MARKETS, first_match, new_world


CASE = "D-ZI-C-1"
VALUES, COSTS = MARKETS["D"]
QUOTES = b""


def reference_moves():
    """根据随报告发布的逐笔成交重建本场应有的四步交收流水。"""
    trades = ROOT / "research/zi/data/trades.csv"
    moves = []
    with trades.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if (row["market"], row["group"], row["seed"]) != ("D", "ZI-C", "1"):
                continue
            tick, buyer, seller, price, qty = (int(row[key]) for key in ("tick", "buyer", "seller", "price", "qty"))
            transit = [0, "in_transit"]
            goods = [seller, "hold"], [buyer, "hold"]
            cash = [buyer, "hold"], [seller, "hold"]
            for seq, (kind, good, src, dst, amount) in enumerate((
                ("t2_fill", 2, goods[0], transit, qty),
                ("t2_fill", 0, cash[0], transit, price * qty),
                ("t3_settle", 2, transit, goods[1], qty),
                ("t3_settle", 0, transit, cash[1], price * qty),
            )):
                moves.append(dict(tick=tick, seq=seq, kind=kind, good_id=good, src=src, dst=dst, qty=amount))
    if not moves:
        raise ValueError(f"{trades} 中找不到 {CASE}")
    return moves


def prepare_quotes(ticks):
    """每轮按到达顺序存 12 对（编号、候选价），不预判挂单或成交。"""
    auction = Auction("D", "ZI-C", 1)
    data = bytearray()
    for _ in range(ticks):
        order, prices = auction.draw_quotes()
        for trader in order:
            data.append(trader)
            data.append(prices[trader])
    return bytes(data)


def quote(tick, position):
    offset = ((tick - 1) * 12 + position) * 2
    return QUOTES[offset] * 256 + QUOTES[offset + 1]


@decide(labels=["trader"], mode="once")
def submit(subjects, plan):
    tick = kernel.tick
    orders = plan.goods_orders[tick]
    for position in range(12):
        pair = quote(tick, position)
        trader, price = pair // 256, pair % 256
        ledger = subjects[trader]["ledger"]
        stock = ledger[2]["hold"] if 2 in ledger else 0
        if trader < 9:
            if stock < 5 and price <= VALUES[stock]:
                orders.add(buyer_id=trader, good_id=2, qty=1, deleted_at=tick + 1,
                           price_min=1, price_max=price)
        elif stock > 0 and price >= COSTS[5 - stock]:
            orders.add(seller_id=trader, good_id=2, qty=1, deleted_at=tick + 1,
                       price_min=price, price_max=200)
    return plan, 1


def market():
    match = first_match(kernel.orders.goods)
    if match is None:
        return [], [], []
    bid, ask, price = match
    trade = Fill(ask["seller_id"], bid["buyer_id"], 2, 1, price,
                 ask_order=ask["order_id"], bid_order=bid["order_id"])
    return [trade], [], []


def admit(fill):
    return True


def kind(template):
    return template


def build_rust(folder):
    # 仅用扩展读取输入。估值约束、挂单、撮合均由 ESE 转译同一份 Python 函数。
    inputs = folder / "zi_input"
    (inputs / "src").mkdir(parents=True)
    (inputs / "quotes.bin").write_bytes(QUOTES)
    (inputs / "Cargo.toml").write_text(
        '[package]\nname = "zi_input"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8")
    (inputs / "src/lib.rs").write_text("""
static DATA: &[u8] = include_bytes!("../quotes.bin");
pub fn quote(tick: u32, position: u32) -> i64 {
    let i = ((tick as usize - 1) * 12 + position as usize) * 2;
    i64::from(u16::from_be_bytes([DATA[i], DATA[i + 1]]))
}
""", encoding="utf-8")
    extensions = {
        "zi_input.quote": dict(symbol="quote", abi="rust", args=["u32", "u32"],
                               returns="i64", dependency=dict(name="zi_input", path="zi_input"))
    }
    source = (
        "from driver.tick_runner import Fill, decide, kernel\n"
        "from zi_input import quote\n"
        f"VALUES = {VALUES!r}\nCOSTS = {COSTS!r}\n\n"
        + "\n".join(inspect.getsource(fn) for fn in (submit, first_match, market, admit, kind))
    )
    strategy = folder / "strategy.py"
    strategy.write_text(source, encoding="utf-8")
    project = generate_native(source, folder / "native", filename=strategy,
                              roster=folder / "roster.csv", extensions=extensions)
    target = project / "target"
    subprocess.run(["cargo", "build", "--release", "--offline", "--target-dir", target],
                   cwd=project, check=True)
    return target / "release" / ("ese_strategy.exe" if platform.system() == "Windows" else "ese_strategy")


def measure(folder, runtime, strategies, ticks, expected):
    journal = folder / f"{runtime}.jsonl"
    start = perf_counter()
    result = run(world={"path": folder / "initial.bin"}, strategies=strategies, mode="market",
                 runtime=runtime, seed=1, ticks=ticks, log=journal, hashes=False, reports=False)
    elapsed = perf_counter() - start
    if result["ticks"] != ticks or result["replay_match"] is not True:
        raise ValueError(f"{runtime} 轮数或交收重放不符")
    moves = [json.loads(line) for line in journal.read_bytes().splitlines()]
    if moves != expected:
        raise ValueError(f"{runtime} 的交收流水与原场次不符")
    print(f"{runtime}: {elapsed:.3f} s, {ticks} ticks, {len(moves) // 4} trades", flush=True)
    return elapsed


def benchmark(folder):
    global QUOTES
    folder.mkdir(parents=True, exist_ok=False)
    expected = reference_moves()
    # 每次成交后检查能否继续交易，最后一笔成交所在轮即终止轮。
    ticks = expected[-1]["tick"]
    world = new_world(seed=1, capacity=len(VALUES))
    world.export(folder / "initial.bin")
    world.export_roster(folder / "roster.csv")

    QUOTES = prepare_quotes(ticks)
    start = perf_counter()
    exe = build_rust(folder)
    build_time = perf_counter() - start
    print(f"Rust release build: {build_time:.3f} s", flush=True)
    hot = dict(decide=[submit], roster=folder / "roster.csv", market=market, admit=admit, kind=kind)
    rust_time = measure(folder, "compiled", exe, ticks, expected)
    python_time = measure(folder, "hot", hot, ticks, expected)
    timing = dict(case=CASE, ticks=ticks, trades=len(expected) // 4, moves=len(expected),
                  python=platform.python_version(), rustc=subprocess.check_output(
                      ["rustc", "--version"], text=True).strip(),
                  build_seconds=build_time, rust_seconds=rust_time, python_seconds=python_time)
    (folder / "benchmark.json").write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="保存构建和计时记录的新目录")
    benchmark(parser.parse_args().output.resolve())
