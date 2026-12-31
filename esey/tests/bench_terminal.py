"""P4.6 破产末态专项。默认运行热替换，传入 compiled 运行原生。

热替换直接计时 ESE 驱动取得 bankrupt 字典的调用，含 Rust 到 Python 的投影。
原生记录实际标准输出和其中 bankrupt 对象的字节数。原生宿主未单独暴露末态
生成的计时，进程时间含启动、载入、两轮业务、生成和管道传输，排除构建。
tracemalloc 仅统计 Python 分配，进程树总峰值另由仓库的限额启动器报告。
"""
from argparse import ArgumentParser
from inspect import getsource
import json
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc

from driver.tick_runner import TickRunner, kernel
from ese.compiler.adapter import build_native
from ese.loader import World


def allocate():
    for borrower in kernel.gi.enterprises:
        if borrower != 3:
            kernel.plan.loans[1].add(seller_id=3, buyer_id=borrower, good_id=0,
                                     qty=100, price=0, duration=1)
    return 30


def order_debts(debts):
    payments = []
    for debt in debts:
        payments.append((debt.id, 40))
    return payments


def declare_bankruptcy(cases):
    declared = []
    if kernel.tick == 2:
        for entity in cases:
            if entity != 3:
                declared.append(entity)
    return declared, []


STRATEGIES = {fn.__name__: fn for fn in (allocate, order_debts, declare_bankruptcy)}
SIZES = (4, 400)


def world(count):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"货物": 1})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("货物", delivery=0)
    w.enterprise("债权人", products=[], stock={}, money=count * 100, wage=0)
    w.enterprises(count, products=[], stock={"货物": 7}, money=0, wage=0)
    return w


def measure(operation):
    """耗时取 7 次中位数。另跑一次量取峰值，避免追踪器干扰计时。"""
    operation()
    times = []
    for _ in range(7):
        start = perf_counter_ns()
        value = operation()
        times.append(perf_counter_ns() - start)
        del value
    tracemalloc.start()
    try:
        value = operation()
        live, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return value, dict(median_ns=median(times), python_live_bytes=live, python_peak_bytes=peak)


def check(rows, count, key):
    # ESE 原始输出为存储整数。每家借 100，付 40，欠 60，尚持有 7 件库存。
    assert len(rows) == count
    for entity in range(4, count + 4):
        assert rows[key(entity)] == {"cash": 6000, "inventory": {key(2): 700},
                                     "outstanding": 6000}


def compact(rows):
    return json.dumps(rows, separators=(",", ":")).encode("utf8")


def hot(count):
    runner = TickRunner(world(count).build().world, STRATEGIES, mode="allocate",
                        runtime="hot", seed=42, units="actual", reports=False, hashes=False)
    reports = runner.run(2)
    assert runner.completed == 2 and not reports
    rows, timing = measure(runner.engine.bankrupt)
    check(rows, count, int)
    # 热替换没有 JSON 传输。这项仅用于与原生的对象大小对照。
    return dict(project_to_python=timing, equivalent_json_bytes=len(compact(rows)))


def native(count, binary, folder):
    path = world(count).export(folder / f"world-{count}.bin")
    command = [binary, "--world", path, "--mode", "allocate", "--units", "actual",
               "--seed", "42", "--ticks", "2", "--reports", "off", "--hashes", "off"]
    elapsed = []
    for _ in range(3):
        start = perf_counter_ns()
        process = subprocess.run(command, capture_output=True)
        elapsed.append(perf_counter_ns() - start)
        if process.returncode:
            raise RuntimeError(process.stderr.decode("utf8", errors="replace"))
        data = json.loads(process.stdout)
        assert data["status"] == "completed" and data["ticks"] == 2 and not data["reports"]
        check(data["bankrupt"], count, str)
    payload = compact(data["bankrupt"])
    assert b'"bankrupt":' + payload in process.stdout
    # 把接收端反序列化单独拆出，避免把整个进程耗时归给这一个字段。
    rows, timing = measure(lambda: json.loads(payload))
    assert rows == data["bankrupt"]
    return dict(process_median_ns=median(elapsed), stdout_bytes=len(process.stdout),
                bankrupt_json_bytes=len(payload), decode_bankrupt=timing)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("runtime", nargs="?", choices=("hot", "compiled"), default="hot")
    runtime = parser.parse_args().runtime
    with TemporaryDirectory(prefix="esey-terminal-") as directory:
        folder = Path(directory)
        if runtime == "compiled":
            source = "from ese import kernel\n" + "\n".join(getsource(f) for f in STRATEGIES.values())
            binary = build_native(source, folder, filename="terminal_policy.py")
        for count in SIZES:
            result = hot(count) if runtime == "hot" else native(count, binary, folder)
            print(json.dumps(dict(runtime=runtime, seed=42, ticks=2, bankrupt_firms=count,
                                  inventory_entries=count, debts=count, **result)), flush=True)


if __name__ == "__main__":
    main()
