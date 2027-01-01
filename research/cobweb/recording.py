"""在原生进程中记录决策与挂单，在进程外保留存档、核账并绘图。"""
import argparse
import csv
from dataclasses import asdict
import json
import os
from pathlib import Path
from tempfile import mkdtemp
from threading import Lock

from .figures import render
from .theory import BUYER_CASH, CASES, EQUILIBRIUM, INITIAL_Q, SEED, check

ROOT = Path(__file__).resolve().parents[2]
_START = Lock()


def record(row):
    """只绑定到 Rust 文件记录函数。"""
    raise RuntimeError("仅支持原生编译运行")


EXTENSIONS = {
    f"{__name__}.record": dict(symbol="record", abi="rust", args=["i64[]"], returns="i64",
                               dependency=dict(name="cobweb_trace", path="native"))
}


def launch(trial, case, folder):
    # 子进程继承本场独立的输出位置，启动后立即还原父进程环境。
    key = "ESEY_COBWEB_TRACE"
    with _START:
        previous = os.environ.get(key)
        os.environ[key] = str((folder / "trace.jsonl").resolve())
        try:
            return trial.run(case.ticks + 1, seed=SEED, runtime="compiled", reuse_build=True,
                             reports=folder / "ticks.jsonl", log=folder / "moves.jsonl",
                             extensions=EXTENSIONS)
        finally:
            if previous is None:
                os.environ.pop(key)
            else:
                os.environ[key] = previous


def simulate(trial, case, folder):
    folder.mkdir(parents=True, exist_ok=False)
    tick = 0
    paused = False
    try:
        result = launch(trial, case, folder)
        for tick in range(case.ticks + 1):
            if tick:
                paused = False
                result = trial.resume()
            paused = result.status == "paused"
            if not paused or result.ticks != tick or result.tick != tick + 1:
                raise ValueError(f"第 {tick} 轮未在下轮前停稳")
            end = folder / f"state-{tick:02}.json"
            trial.save(end)
            state = json.loads(end.read_bytes())["state"]
            if tick % 2:
                if state["market"]["goods"]["2"]["trades"] != 1:
                    raise ValueError("上市轮应恰好成交一笔")
            elif tick and len(state["business"]["tasks"]) != 1:
                raise ValueError("未按期开工，请检查上轮成交价和供给整除条件")
        paused = False
        final = trial.stop()
        if final.status != "terminated" or final.ticks != case.ticks:
            raise ValueError("末期交收后未按时停止")
        return final.build_seconds
    except Exception as error:
        failure = dict(case=case.key, tick=tick, reason=str(error))
        (folder / "failure.json").write_text(json.dumps(failure, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
    finally:
        if paused:
            trial.stop()


def run_suite(out: Path, world, experiment):
    inputs = dict(runtime="compiled", seed=SEED, equilibrium=EQUILIBRIUM, initial_quantity=INITIAL_Q,
                  buyer_cash=BUYER_CASH, cases=[asdict(case) for case in CASES])
    (out / "inputs.json").write_text(json.dumps(inputs, indent=2), encoding="utf-8")
    world.export(out / "initial.bin")
    seconds = 0.0
    for case in CASES:
        print(f"compiled {case.key:26} {case.ticks:2} 轮", flush=True)
        seconds += simulate(experiment(world, case), case, out / "compiled" / case.key)
    (out / "build_seconds.txt").write_text(f"{seconds:.9f}\n", encoding="ascii")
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


def main(initial_world, experiment):
    parser = argparse.ArgumentParser(description=__doc__)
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
    run_suite(out, initial_world(), experiment)
    print(f"逐笔对照表与五张图已保存到 {out.resolve()}")
