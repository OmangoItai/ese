"""用 esey 求家庭需求对应的年产量，按各部门的实际产量核算排放。"""
from fractions import Fraction
from pathlib import Path

import esey

from . import report
from .theory import PAPER, Inputs, Row, Table

GOODS = {2: "小麦", 3: "布"}


def declare(data: Inputs) -> esey.World:
    """把投入系数矩阵的每一列写成一条配方，每批产出一个实物单位。"""
    world = esey.World(seed=42, precision=2, rate_precision=6, pay_period=1,
                       tax_ratio=(0, 1), initial_mi={"小麦": 1, "布": 1})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    for name in GOODS.values():
        world.good(name, delivery=0)
    for column, product in enumerate(GOODS.values()):
        inputs = {name: row[column] for name, row in zip(GOODS.values(), data.coefficients, strict=True)}
        world.recipe(inputs, {product: 1}, workers=1, duration=1)
    return world


def solve(world: esey.World, demand: tuple[int, int]):
    """以一个年度为统计期，年初和年末库存均为零。需求按实物单位填写。"""
    return esey.solve_industry(
        world, period=(1, 2),
        opening=dict.fromkeys(GOODS, 0), closing_on_hand=dict.fromkeys(GOODS, 0),
        final_demand=dict(zip(GOODS, demand, strict=True)),
    )


def accounts(result, data: Inputs) -> Table:
    """按配方批数还原部门间流量，按总产量计算各部门排放。"""
    if result.status != "solved" or result.missing or result.conflicts:
        raise ValueError(f"求解失败 {result.status} {result.missing} {result.conflicts}")
    annual = result.actual
    recipes = annual.model.recipes
    rows, grams = [], []
    for i, good in enumerate(GOODS):
        output = annual.output[good]
        demand = annual.final_demand[good]
        consumption = annual.consumption[good]
        uses = []
        for product in GOODS:
            recipe = result.paths[product]
            per_batch = recipes[recipe].inputs.get(good, 0)
            uses.append(per_batch * result.multiples[recipe])
        balance = output - consumption - demand
        if sum(uses) != consumption or balance != 0:
            raise ValueError(f"{GOODS[good]}的中间消耗或年度收支不平")
        rows.append(Row(*uses, consumption, demand, output, balance))
        grams.append(output * Fraction(data.emissions[i]))
    return Table(tuple(rows), (*grams, sum(grams)))


def run(out: Path | None = None, data: Inputs = PAPER) -> Path:
    out = report.destination(out)
    world = declare(data)
    first = solve(world, data.demand)
    second = solve(world, data.demand)
    report.save_records(out, data, first, second)
    if first != second:
        raise ValueError("同一份世界声明的两次求解结果不一致")
    report.publish(out, accounts(first, data), data)
    return out


if __name__ == "__main__":
    run(report.output_argument(__doc__))
