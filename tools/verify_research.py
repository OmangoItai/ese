"""从 Git 索引独立核验四项研究。默认只核随附表，--run 时运行新版并核对历史。"""
import argparse
import csv
from fractions import Fraction
from hashlib import sha256
import io
from itertools import zip_longest
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
from time import perf_counter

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


BASELINE = "91e8e78de4b6"
TABLES = {
    "leontief": ("summary",),
    "cobweb": ("trades",),
    "zi": ("efficiency", "trades"),
    "scarf": ("summary", "probe", "trades", "holdings", "periods", "paired"),
}


def compare_table(path, saved, *, cobweb=False, source=BASELINE):
    """按原实验的固定输出顺序比较所有字段。只允许蛛网日志目录名变化。"""
    old = csv.reader(io.StringIO(saved.decode("utf-8-sig"), newline=""))
    with path.open(encoding="utf-8-sig", newline="") as stream:
        new = csv.reader(stream)
        header = next(old)
        if next(new, None) != header:
            raise ValueError(f"{path} 表头不符")
        if cobweb:
            log = header.index("log_file")
        count = 0
        for count, (a, b) in enumerate(zip_longest(old, new), 1):
            if a is None or b is None or len(a) != len(header) or len(b) != len(header):
                raise ValueError(f"{path} 第 {count} 条记录缺少、多出或列数不符")
            if cobweb and a[log].startswith("hot/"):
                a[log] = "compiled/" + a[log][4:]
            if a != b:
                for key, before, after in zip(header, a, b, strict=True):
                    if before != after:
                        raise ValueError(f"{path} 第 {count} 条 {key} 旧值 {before!r} 新值 {after!r}")
    print(f"{path.parent.name}/{path.name} 与 {source} 一致，共 {count} 条", flush=True)


def compare_history(name, target, *, published=None):
    for table in TABLES[name]:
        relative = f"research/{name}/data/{table}.csv"
        saved = subprocess.check_output(["git", "show", f"{BASELINE}:{relative}"], cwd=delivery.ROOT)
        actual = target / f"{table}.csv"
        compare_table(actual, saved, cobweb=name == "cobweb")
        if published is not None:
            # 验收副本在 Windows 上可能检出为 CRLF。发布表须保留新版的流水路径。
            compare_table(published / relative, actual.read_bytes(), source="本次实验")


def check_artifacts(work, out):
    cobweb = json.loads((out / "cobweb/inputs.json").read_bytes())
    scarf = json.loads((out / "scarf/manifest.json").read_bytes())
    equal("蛛网和 Scarf 运行方式", (cobweb["runtime"], scarf["runtime"], scarf["profile"]),
          ("compiled", "compiled", "release"))
    for name, figures in delivery.STUDY_FIGURES.items():
        target = out / name
        compare_history(name, target, published=work)
        for figure in figures:
            svg = Path("figures") / f"{figure}.svg"
            if (target / svg).read_bytes() != (work / "research" / name / svg).read_bytes():
                raise ValueError(f"重绘不符 {name}/{svg}")
        if name != "leontief":
            seconds = float((target / "build_seconds.txt").read_text(encoding="ascii"))
            if not 0 < seconds < float("inf"):
                raise ValueError(f"{name} 缺少策略构建耗时")
    check_metrics(out, reference=False)


def independent_checks(work, out, python):
    """只用标准库从新结果、原始流水和固定输入复核。"""
    check_artifacts(work, out)
    env = delivery.environment(delivery.ROOT)
    for args in (
        ("-m", "research.leontief.theory"),
        ("-m", "research.cobweb.theory", out / "cobweb"),
        ("-c", "import sys; from research.zi.theory import verify; verify(sys.argv[1])",
         out / "zi/trades.csv"),
        ("-m", "research.scarf.audit", out / "scarf"),
    ):
        subprocess.run([python, "-B", "-S", *args], cwd=work, env=env, check=True)


def reproduce(work, out, workers):
    env = delivery.environment(delivery.ROOT)
    python = work / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def run(*args):
        print("+", *args, flush=True)
        subprocess.run(args, cwd=work, env=env, check=True)

    run("uv", "sync", "--locked", "--extra", "esey")
    run(python, "-I", "-B", "-c", """
from pathlib import Path
from importlib.metadata import version
import driver.tick_runner, ese.loader, ese_kernel.ese_kernel, esey
for module, folder in ((esey, "esey/src/esey"), (driver.tick_runner, "ese/driver"), (ese.loader, "ese/ese"),
                       (ese_kernel.ese_kernel, ".venv")):
    assert Path(module.__file__).resolve().is_relative_to(Path(folder).resolve()), module.__file__
assert version("ese") == version("esey")
print(version("ese"), version("esey"), version("ese-kernel"))
""")
    for name in TABLES:
        target = out / name
        options = ("--workers", str(workers)) if name == "zi" else ()
        # POSIX 直接沿用外层 limited_run 的进程组，避免新会话脱离整批监护。
        monitor = (python, "-B", "tools/limited_run.py") if os.name == "nt" else ()
        start = perf_counter()
        run(*monitor, python, "-B", "-u", "-m", f"research.{name}.{name}", "--out", target, *options)
        elapsed = perf_counter() - start
        build = float((target / "build_seconds.txt").read_text("ascii")) if name != "leontief" else 0
        print(f"{name} 总耗时 {elapsed:.3f} 秒，策略构建累计 {build:.3f} 秒", flush=True)
    independent_checks(work, out, python)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="用 esey 运行四项研究并核对指定历史版本")
    mode.add_argument("--check-output", type=Path, help="只读核对已生成的四项实验输出目录")
    parser.add_argument("--workers", type=int, default=2, help="零智能拍卖并行进程数")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers 必须为正整数")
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
            out = Path(mkdtemp(prefix="r7-", dir=reports))
            print("独立复验输出", out, flush=True)
            (out / "index.sha256").write_text(sha256(index).hexdigest() + "\n", encoding="ascii")
            reproduce(work, out, args.workers)
        elif args.check_output:
            independent_checks(work, args.check_output.resolve(), sys.executable)
        for name, digest in before.items():
            if delivery.fingerprint(work / name) != digest:
                raise ValueError(f"验收期间文件被修改 {name}")
        if delivery.manifest(root) != index:
            raise ValueError("验收期间索引发生变化")
    print("四项研究独立复验通过" if args.run or args.check_output else "准备检查通过，尚未运行研究")


if __name__ == "__main__":
    main()
