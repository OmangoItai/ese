# 家庭只买走 55 蒲式耳小麦，为什么要生产 100 蒲式耳？

**农业自己用掉 25 蒲式耳，制造业用掉 20 蒲式耳。** 加上家庭需要的 55 蒲式耳，全年正好要生产 100 蒲式耳小麦。布也一样，家庭要买 30 码，两个部门还要用掉 20 码，全年就得生产 50 码。

这项实验用 ESE 的 Loader 复现列昂惕夫的两部门算例。给定家庭需求和生产配方，Loader 能算出两个部门为满足这些需求各要生产多少。知道总产量后，我们还能算出生产造成的污染。

[实验规格](SPEC.md) · [实验代码](leontief.py) · [独立解](theory.py) · [15 项结果对照](data/summary.csv) · [复算方法](#复算方法) · [研究目录](../README.md)

## 从家庭需求反推生产规模

家庭买走的部分称为**最终需求**。农业和制造业在生产过程中用掉的部分称为**中间消耗**。下表按列读，生产 1 码布需要 0.40 蒲式耳小麦和 0.12 码布，还会排放 0.20 克污染物。

| 论文给定的项目 | 农业生产 1 蒲式耳小麦 | 制造业生产 1 码布 | 家庭全年最终需求 |
|---|---:|---:|---:|
| 小麦（蒲式耳） | 0.25 | 0.40 | 55 |
| 布（码） | 0.14 | 0.12 | 30 |
| 排放量（克） | 0.50 | 0.20 | 不计家庭排放 |

只生产家庭要买的 30 码布，制造业就要用掉 12 蒲式耳小麦。生产这些小麦又要用布。要把这一层层的需求都算进去，可以给每种产品列一个平衡方程。设全年小麦产量为 `x` 蒲式耳，布产量为 `y` 码，年初和年末库存都为零。

```text
小麦    x = 0.25 x + 0.40 y + 55
布      y = 0.14 x + 0.12 y + 30
```

## 在 ESE 中怎样写这个实验

[实验程序](leontief.py)把建模、求解和核算分成三步。可以对照 [Loader 产业求解手册](../../ese/docs/loader.md#从需求求产出并配置企业)阅读。

1. **写配方。** `declare` 创建世界声明，登记小麦（商品 2）和布（商品 3）。按上表的两列调用 `world.recipe`，农业每批产出 1 蒲式耳小麦，制造业每批产出 1 码布。
2. **交给 Loader 求解。** `solve` 用 `industry_inputs` 读取配方，把 `[1, 2)` 当作一个年度。数量保留两位小数，1 个实物单位存成整数 100。调用 `solve_industry` 时，家庭需求因此写成 `{2: 5500, 3: 3000}`。
3. **还原各部门用量。** `accounts` 把总产量 `output` 和中间消耗 `consumption` 除以 100 换回实物单位。批数 `multiples` 无需换算。例如制造业配方每批投入的小麦存为 40，全年生产 50 批，用掉 `40 × 50 ÷ 100 = 20` 蒲式耳。

| 产品 | 农业用量 | 制造业用量 | 中间消耗合计 | 家庭需求 | 总产量 | 供需差额 |
|---|---:|---:|---:|---:|---:|---:|
| 小麦（蒲式耳） | 25 | 20 | 45 | 55 | **100** | 0 |
| 布（码） | 14 | 6 | 20 | 30 | **50** | 0 |

每行的供需差额等于总产量减去中间消耗和家庭需求。两行都为零，说明全年实物收支平衡。这里没有模拟逐笔交易、资金流动或开工排程，全年平衡也无法保证工厂在开工当天就能拿到原料。

## 只看家庭购买量会漏算多少排放？

农业排放 `100 × 0.50 = 50` 克，制造业排放 `50 × 0.20 = 10` 克。按排放发生的部门统计，两者合计 **60 克**。

![未治理排放共 60 克，农业占 83.3%，制造业占 16.7%](figures/emissions.svg)

只计算家庭买走的产品，排放量是 `55 × 0.50 + 30 × 0.20 = 33.5` 克。漏掉的 **26.5 克**来自中间品的生产，约占总排放的 44.2%。本例不计家庭直接排放，也不考虑污染治理。

## 复算方法

按[环境说明](../../ese/docs/quickstart.md#准备环境)安装依赖，在仓库根目录运行。

```bash
uv run --locked python -m research.leontief.leontief
```

每次运行都会在 `reports/leontief/` 下创建新目录并打印路径。也可以在命令末尾加 `--out reports/leontief/example` 指定一个尚不存在的目录。

- `records.json` 保存输入和同一份世界声明的两次求解结果。两次结果应完全一致。
- `summary.csv` 将实测值与论文原表和[独立解](theory.py)逐项比较，并自动核对[随附结果](data/summary.csv)。两种产品各有 6 项物量，加上 3 项排放量，**15 项差额均为零**。
- `figures/emissions.svg` 由[绘图程序](figures.py)根据实测排放量生成，可与上图对照。

要单独验算上面的两条方程，可运行 `uv run --locked python -m research.leontief.theory`。该程序只用 Python 标准库，将原始投入系数转为精确分数求解。若直接使用[重印本第 244 页](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=257)中仅保留三位小数的逆矩阵，会得到 99.995 和 50.02。

## 数据来源

Wassily Leontief（1970），[Environmental Repercussions and the Economic Structure: An Input-Output Approach](https://doi.org/10.2307/1926294)。表号和页码沿用作者收入 *Input-Output Economics*（第 2 版，1986）第 11 章的重印本。

[第 243 页表 11-1 和 11-2](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=256)给出家庭需求、部门间流量和投入系数。[第 245 页式 (11-5)](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=258)给出单位排放量。[第 246–247 页表 11-3](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=259)列出各部门排放量和总量。
