"""R6.3 准备检查。R6.1、R6.2 完成后才加 --run 在干净副本正式复验。

Windows 从仓库根目录执行 python tools/limited_run.py python -B tools/verify_research.py。
沿用当前 GIT_INDEX_FILE，仅读取索引。正式复验在 reports 下新建证据目录。
"""
import argparse
import csv
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, mkdtemp

if __package__:
    from . import verify_delivery as delivery
else:
    import verify_delivery as delivery


def equal(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label} 不符，实测 {actual}，预期 {expected}")
    print(label, actual, flush=True)


def check_metrics(root, *, reference):
    """复核研究首页的汇总口径。各场的逐笔校验由原研究程序负责。"""
    def rows(study, name):
        folder = root / study
        if reference:
            folder /= "data"
        with (folder / f"{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)

    summary = list(rows("leontief", "summary"))
    values = {(r["item"], r["measure"]): int(r["ese"]) for r in summary}
    matched = sum(r["paper"] == r["theory"] == r["ese"] for r in summary)
    equal("列昂惕夫 项数、相同项、小麦、布、排放",
          (len(summary), matched, values["小麦", "总产量"], values["布", "总产量"], values["未治理排放", "合计"]),
          (15, 15, 100, 50, 60))

    trades = list(rows("cobweb", "trades"))
    main = [r for r in trades if r["premium"] == "0"]
    errors = sum(r["quantity_error"] != "0" or r["price_error"] != "0" for r in trades)
    delivered = {(r["case"], r["premium"]): int(r["delivered"]) for r in trades if r["period"] == "2"}
    series = ("convergent", "constant", "divergent")
    change = [delivered[c, "2"] - delivered[c, "0"] for c in series]
    prices = {r["case"]: int(r["price"]) - 32768 for r in main if r["period"] == "10"}
    equal("蛛网 主实验、干预、量价不符、第十期价差、次期交货差",
          (len(main), len(trades) - len(main), errors, [prices[c] for c in series], change),
          (30, 6, 0, [1, 512, 19683], [1, 2, 3]))

    cases = list(rows("zi", "efficiency"))
    rates = []
    for group in ("ZI-U", "ZI-C"):
        means = []
        for market in "ABCD":
            selected = [r for r in cases if (r["group"], r["market"]) == (group, market)]
            if sorted(int(r["seed"]) for r in selected) != list(range(6)):
                raise ValueError(f"{group} 市场 {market} 种子不齐或重复")
            means.append(sum(Fraction(100 * int(r["surplus"]), int(r["maximum"])) for r in selected) / 6)
        rates.append(f"{float(sum(means) / 4):.2f}")
    equal("零智能 场数、成交、配置效率（%）",
          (len(cases), sum(1 for _ in rows("zi", "trades")), rates), (48, 1261, ["76.39", "99.46"]))
    totals = [tuple(sum(int(r[k]) for r in cases if r["group"] == group) for k in ("volume", "surplus"))
              for group in ("ZI-U", "ZI-C")]
    equal("零智能 两组成交量与总剩余", totals, [(720, 14400), (541, 18223)])

    cases = list(rows("scarf", "summary"))
    probes = [r for r in cases if r["mode"] == "probe"]
    auctions = [r for r in cases if r["mode"] == "auction"]
    cycles = [r for r in auctions if r["group"] in ("CCW", "CW")]
    conv = [r for r in auctions if r["group"] == "CONV"]
    equal("Scarf 试探、符合预测、拍卖、两品成交期、成交",
          (len(probes), sum(r["predicted"] == "1" for r in probes), len(auctions),
           sum(int(r["valid"]) for r in auctions), sum(1 for _ in rows("scarf", "trades"))),
          (9, 9, 30, 450, 38580))
    equal("Scarf 循环组方向相符、满圈、收敛组靠近、末七期区间内点数",
          (sum(r["direction"] == r["group"] for r in cycles), sum(int(r["full_turn"]) for r in cycles),
           sum(int(r["closer"]) for r in conv), sum(int(r["inside7"]) for r in conv)), (20, 19, 1, 2))


def reproduce(work, out):
    env = delivery.environment(delivery.ROOT)
    python = work / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def run(*args):
        print("+", *args, flush=True)
        subprocess.run(args, cwd=work, env=env, check=True)

    run("uv", "sync", "--locked")
    run(python, "-I", "-B", "-c", """
from pathlib import Path
from importlib.metadata import version
import driver.tick_runner, ese.loader, ese_kernel.ese_kernel
for module, folder in ((driver.tick_runner, "ese/driver"), (ese.loader, "ese/ese"),
                       (ese_kernel.ese_kernel, ".venv")):
    assert Path(module.__file__).resolve().is_relative_to(Path(folder).resolve()), module.__file__
print(version("ese"), version("ese-kernel"))
""")
    for name, figures in delivery.STUDY_FIGURES.items():
        target = out / name
        options = ("--workers", "1") if name == "zi" else ()
        run(python, "-B", "-u", "-m", f"research.{name}.{name}", "--out", target, *options)
        for figure in figures:
            svg = Path("figures") / f"{figure}.svg"
            if (target / svg).read_bytes() != (work / "research" / name / svg).read_bytes():
                raise ValueError(f"重绘不符 {name}/{svg}")

    check_metrics(out, reference=False)
    independent = python, "-B", "-S"
    run(*independent, "-m", "research.leontief.theory")
    run(*independent, "-m", "research.cobweb.theory", out / "cobweb")
    run(*independent, "-c", "import sys; from research.zi.theory import verify; verify(sys.argv[1])",
        out / "zi/trades.csv")
    run(*independent, "-m", "research.scarf.audit", out / "scarf")

    # 单场计时另列，构建缓存留在临时副本中。历史秒数不作速度门槛。
    bench = work / "reports/benchmark"
    run(python, "-B", "-u", "tools/bench_zi.py", bench)
    record = json.loads((bench / "benchmark.json").read_bytes())
    equal("零智能单场 输入、轮数、成交、流水",
          (record["case"], record["ticks"], record["trades"], record["moves"]), ("D-ZI-C-1", 224429, 18, 72))
    for name in ("benchmark.json", "compiled.jsonl", "hot.jsonl"):
        shutil.copyfile(bench / name, out / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="R6.1、R6.2 通过后执行正式复验")
    args = parser.parse_args()
    root = delivery.ROOT
    index = delivery.manifest(root)
    with TemporaryDirectory(prefix="ese-research-") as directory:
        work = Path(directory).resolve()
        before = delivery.export_index(root, work)
        for path in (Path(__file__), Path(delivery.__file__)):
            if path.read_text("utf-8") != (work / "tools" / path.name).read_text("utf-8"):
                raise ValueError(f"验收程序与索引不一致 {path}")
        print("随附表检查", flush=True)
        check_metrics(work / "research", reference=True)
        if args.run:
            reports = root / "reports"
            reports.mkdir(exist_ok=True)
            out = Path(mkdtemp(prefix="r6-3-", dir=reports))
            print("独立复验输出", out, flush=True)
            (out / "index.sha256").write_text(sha256(index).hexdigest() + "\n", encoding="ascii")
            reproduce(work, out)
        for name, digest in before.items():
            if delivery.fingerprint(work / name) != digest:
                raise ValueError(f"验收期间文件被修改 {name}")
        if delivery.manifest(root) != index:
            raise ValueError("验收期间索引发生变化")
    print("四项研究独立复验通过" if args.run else "准备检查通过，尚未运行研究")


if __name__ == "__main__":
    main()
