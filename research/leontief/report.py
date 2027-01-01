"""两部门实验的命令行、原始记录、历史结果核对与图表导出。"""
import argparse
import csv
from dataclasses import asdict, astuple
import json
from pathlib import Path
from tempfile import mkdtemp

from . import figures, theory
from .theory import Inputs, Row, Table

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[1] / "reports" / "leontief"
REFERENCE = HERE / "data" / "summary.csv"


def output_argument(description: str) -> Path | None:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--out", type=Path, help="指定新目录，默认在 reports/leontief 下新建")
    return parser.parse_args().out


def destination(out: Path | None) -> Path:
    if out is None:
        REPORTS.mkdir(parents=True, exist_ok=True)
        out = Path(mkdtemp(prefix="run-", dir=REPORTS))
    else:
        out.mkdir(parents=True, exist_ok=False)
    print(f"输出目录 {out.resolve()}", flush=True)
    return out


def record(result) -> dict:
    """按存储精度导出本次求解的只读快照。无非负解时保留带符号诊断。"""
    raw = dict(
        precision=result.precision, final_demand=dict(result.final_demand),
        status=result.status, missing=result.missing, conflicts=result.conflicts,
        paths=dict(result.paths), output=dict(result.output), consumption=dict(result.consumption),
        multiples=dict(result.multiples),
    )
    model = result.model
    if model is None:
        raw.update(signed_status=result.signed_status, signed_output=dict(result.signed_output))
    else:
        raw.update(period=model.period, goods=model.goods, opening=dict(model.opening),
                   closing_on_hand=dict(model.closing_on_hand),
                   recipes={r: dict(inputs=dict(recipe.inputs), outputs=dict(recipe.outputs),
                                    workers=recipe.workers, duration=recipe.duration)
                            for r, recipe in model.recipes.items()})
    return raw


def save_records(out: Path, data: Inputs, first, second):
    raw = dict(inputs=asdict(data), first=record(first), second=record(second))
    (out / "records.json").write_text(
        json.dumps(raw, default=theory.exact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def metrics(table: Table):
    names = ("用于农业", "用于制造业", "中间消耗合计", "家庭需求", "总产量", "供需差额")
    for (product, unit), row in zip((("小麦", "蒲式耳"), ("布", "码")), table.rows, strict=True):
        for name, value in zip(names, astuple(row), strict=True):
            source = "由表11-1计算" if name in ("中间消耗合计", "供需差额") else "表11-1"
            yield (product, name, unit, source), value
    for sector, grams in zip(("农业", "制造业", "合计"), table.emissions, strict=True):
        yield ("未治理排放", sector, "克", "表11-3"), grams


def compare(path: Path, measured: Table, independent: Table):
    """保留每项有符号差额，即使核对失败也能查到本次结果。"""
    # 论文的实际流量和排放量只用于事后比较。
    flows = ((25, 20, 55, 100), (14, 6, 30, 50))
    rows = tuple(Row(a, m, a + m, d, x, x - a - m - d) for a, m, d, x in flows)
    paper = dict(metrics(Table(rows, (50, 10, 60))))
    expected = dict(metrics(independent))
    failures = []
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("item", "measure", "unit", "source", "paper", "theory", "ese",
                         "ese_minus_theory", "ese_minus_paper", "tolerance", "passed"))
        for labels, value in metrics(measured):
            original, calculated = paper[labels], expected[labels]
            match = original == calculated == value
            writer.writerow((*labels, original, calculated, value, value - calculated,
                             value - original, 0, "yes" if match else "no"))
            if not match:
                failures.append(" ".join(labels[:2]))
    if failures:
        raise ValueError("与原表或独立解不一致的项目有 " + "、".join(failures))
    if path.read_bytes().splitlines() != REFERENCE.read_bytes().splitlines():
        raise ValueError(f"本次结果与随附的 {REFERENCE} 不一致")


def publish(out: Path, measured: Table, data: Inputs):
    compare(out / "summary.csv", measured, theory.solve(data))
    figures.render(out / "figures", measured.emissions)
    wheat, cloth = measured.rows
    print(f"全年生产小麦 {wheat.output} 蒲式耳，布 {cloth.output} 码，排放 {measured.emissions[2]} 克。")
    print("15 项结果与论文原表、独立解及随附的 summary.csv 完全一致。")
