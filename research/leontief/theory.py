"""只用标准库，从论文给出的实物投入系数解两部门年度平衡方程。"""

from dataclasses import asdict, dataclass
from fractions import Fraction
import json


@dataclass(frozen=True)
class Inputs:
    # 行是投入的小麦和布，列是生产这些产品的农业和制造业。
    coefficients: tuple[tuple[str, str], tuple[str, str]]
    demand: tuple[int, int]       # 蒲式耳、码
    emissions: tuple[str, str]    # 克/蒲式耳、克/码


# Leontief（1970），1986 年重印本表 11-2、表 11-1 和式 (11-5)。
PAPER = Inputs(
    coefficients=(("0.25", "0.40"), ("0.14", "0.12")),
    demand=(55, 30),
    emissions=("0.50", "0.20"),
)


@dataclass(frozen=True)
class Row:
    agriculture: Fraction
    manufacturing: Fraction
    consumption: Fraction
    final_demand: Fraction
    output: Fraction
    balance: Fraction


@dataclass(frozen=True)
class Table:
    rows: tuple[Row, Row]
    emissions: tuple[Fraction, Fraction, Fraction]  # 农业、制造业、合计，单位为克


def exact(q: Fraction):
    """JSON 中整数直接保存，非整数保留约分后的分子和正分母。"""
    if not isinstance(q, Fraction):
        raise TypeError(type(q).__name__)
    return q.numerator if q.denominator == 1 else str(q)


def solve(data: Inputs = PAPER) -> Table:
    """按克拉默法则解 (I − A)x = d，所有数量均以实物单位表示。"""
    coefficients = tuple(tuple(map(Fraction, row)) for row in data.coefficients)
    (a, b), (c, d) = coefficients
    wheat, cloth = map(Fraction, data.demand)
    det = (1 - a) * (1 - d) - b * c
    if not det:
        raise ValueError("I − A 的行列式为零，两部门平衡方程没有唯一解")
    output = (
        ((1 - d) * wheat + b * cloth) / det,
        (c * wheat + (1 - a) * cloth) / det,
    )

    rows = []
    for (farm, factory), demand, total in zip(coefficients, (wheat, cloth), output, strict=True):
        agriculture = farm * output[0]
        manufacturing = factory * output[1]
        consumption = agriculture + manufacturing
        balance = total - consumption - demand
        rows.append(Row(agriculture, manufacturing, consumption, demand, total, balance))

    farm_rate, factory_rate = map(Fraction, data.emissions)
    farm_emissions = farm_rate * output[0]
    factory_emissions = factory_rate * output[1]
    emissions = farm_emissions, factory_emissions, farm_emissions + factory_emissions
    return Table(tuple(rows), emissions)


if __name__ == "__main__":
    print(json.dumps(asdict(solve()), default=exact, indent=2))
