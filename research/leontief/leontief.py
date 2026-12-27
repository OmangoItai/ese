"""用 ESE 从家庭需求反推年产量，再与两部门方程、论文原表和随附结果核对。"""
import argparse
import csv
from dataclasses import asdict, astuple
from fractions import Fraction
import json
from pathlib import Path
from tempfile import mkdtemp

from ese.loader import World, industry_inputs, solve_industry
from . import figures, theory
from .theory import PAPER, Inputs, Row, Table

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parents[1] / "reports" / "leontief"
REFERENCE = HERE / "data" / "summary.csv"
GOODS = {2: "小麦", 3: "布"}


def declare(data: Inputs) -> World:
    """把投入系数矩阵的每一列写成一条配方，每批产出一个实物单位。"""
    world = World(seed=42, precision=2, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"小麦": 1, "布": 1})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    for name in GOODS.values():
        world.good(name, delivery=0)
    for column, product in enumerate(GOODS.values()):
        inputs = {name: row[column] for name, row in zip(GOODS.values(), data.coefficients, strict=True)}
        world.recipe(inputs, {product: 1}, workers=1, duration=1)
    return world


def solve(world: World, demand: tuple[int, int]) -> dict:
    """期初和期末库存均为零。数量按 Loader 的存储精度换算，批数无需换算。"""
    model = industry_inputs(world, period=(1, 2), opening=dict.fromkeys(GOODS, 0),
                            closing_on_hand=dict.fromkeys(GOODS, 0))
    final = {g: q * 10 ** model.precision for g, q in zip(GOODS, demand, strict=True)}
    result = solve_industry(model, final_demand=final)
    return dict(
        precision=model.precision, period=model.period, goods=model.goods,
        opening=model.opening, closing_on_hand=model.closing_on_hand,
        recipes={r: asdict(recipe) for r, recipe in model.recipes.items()},
        final_demand=final, status=result.status, missing=result.missing, conflicts=result.conflicts,
        paths=dict(result.paths), output=dict(result.output), consumption=dict(result.consumption),
        multiples=dict(result.multiples),
    )


def accounts(record: dict, data: Inputs) -> Table:
    """用每批配方和生产批数还原部门间流量，按总产量计算各部门排放。"""
    if record["status"] != "solved" or record["missing"] or record["conflicts"]:
        raise ValueError(f"求解失败 {record['status']} {record['missing']} {record['conflicts']}")
    scale = 10 ** record["precision"]
    rows, grams = [], []
    for i, good in enumerate(GOODS):
        output = record["output"][good] / scale
        demand = Fraction(record["final_demand"][good], scale)
        consumption = record["consumption"][good] / scale
        uses = []
        for product in GOODS:
            recipe = record["paths"][product]
            per_batch = record["recipes"][recipe]["inputs"].get(good, 0)
            uses.append(per_batch * record["multiples"][recipe] / scale)
        balance = output - consumption - demand
        if sum(uses) != consumption or balance != 0:
            raise ValueError(f"{GOODS[good]}的中间消耗或年度收支不平")
        rows.append(Row(*uses, consumption, demand, output, balance))
        grams.append(output * Fraction(data.emissions[i]))
    return Table(tuple(rows), (*grams, sum(grams)))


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


def run(out: Path | None = None, data: Inputs = PAPER) -> Path:
    if out is None:
        REPORTS.mkdir(parents=True, exist_ok=True)
        out = Path(mkdtemp(prefix="run-", dir=REPORTS))
    else:
        out.mkdir(parents=True, exist_ok=False)
    print(f"输出目录 {out.resolve()}", flush=True)
    world = declare(data)
    first = solve(world, data.demand)
    second = solve(world, data.demand)
    raw = dict(inputs=asdict(data), first=first, second=second)
    (out / "records.json").write_text(
        json.dumps(raw, default=theory.exact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if first != second:
        raise ValueError("同一份世界声明的两次求解结果不一致")

    measured = accounts(first, data)
    compare(out / "summary.csv", measured, theory.solve(data))
    figures.render(out / "figures", measured.emissions)
    wheat, cloth = measured.rows
    print(f"全年生产小麦 {wheat.output} 蒲式耳，布 {cloth.output} 码，排放 {measured.emissions[2]} 克。")
    print("15 项结果与论文原表、独立解及随附的 summary.csv 完全一致。")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="指定新目录，默认在 reports/leontief 下新建")
    run(parser.parse_args().out)
