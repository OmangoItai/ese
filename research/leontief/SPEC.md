# 列昂惕夫两部门投入产出与排放实验规格

[实验报告](SUMMARY.md) · [实验程序](leontief.py) · [独立解](theory.py) · [15 项对照表](data/summary.csv) · [研究目录](../README.md)

**为满足家庭一年的需求，农业和制造业要生产多少小麦和布？** 用 esey 的静态求解入口从生产配方和最终需求反推总产量，再按生产部门核算未经治理的排放。用历史结果、论文原表和独立理论解检验这两步计算。

## 1 原文与复现边界

Wassily Leontief（1970），[Environmental Repercussions and the Economic Structure: An Input-Output Approach](https://doi.org/10.2307/1926294)，*The Review of Economics and Statistics* 52(3)，262–271。下表的页码、表号和公式编号沿用 *Input-Output Economics*（第 2 版，1986）第 11 章的重印本。

| 依据 | 用途 |
|---|---|
| [第 243 页，表 11-1、11-2 和式 (11-1)](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=256) | 从表 11-1 取家庭需求，从表 11-2 取单位投入系数。表 11-1 的部门间流量与总产量只用于事后核对。 |
| [第 245 页，式 (11-5)](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=258) | 取两部门每生产一单位产品排放的同一种固体污染物的克数。 |
| [第 246–247 页，表 11-3](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=259) | 按排放发生的部门核对农业、制造业和两者合计的排放量。 |

只核算一个年度的实物平衡。家庭需求固定，年初库存和年末库存目标均为零。不计家庭直接排放或污染治理，不模拟交易、资金流动或开工排程。年度平衡无法判断某天能否备齐原料。

## 2 输入和单位

两套程序共用 [`PAPER`](theory.py) 中的原始输入和表格格式。投入系数矩阵 `A` 的行是投入品，列是使用它的部门。每列对应一条配方，每批产出一个实物单位。小数用十进制字符串写入。

| 项目 | 农业生产 1 蒲式耳小麦 | 制造业生产 1 码布 | 家庭全年最终需求 |
|---|---:|---:|---:|
| 小麦（蒲式耳） | 0.25 | 0.40 | 55 |
| 布（码） | 0.14 | 0.12 | 30 |
| 排放量（克） | 0.50 | 0.20 | 不计 |

数量精度取 2，求解器用存储量 100 表示 1 个实物单位。按小麦（商品 2）、布（商品 3）的顺序核对配方，以下编号和精度由实验指定。

| 配方 | 每批投入的存储量 | 每批产出的存储量 |
|---|---|---|
| 0 农业 | (25, 14) | (100, 0) |
| 1 制造业 | (40, 12) | (0, 100) |

## 3 用 esey 求解

1. [`declare`](leontief.py) 创建一份世界声明，种子为 42，求解不抽样。数量精度为 2，利率精度为 6，发薪周期为 1，税率为零。银行和政府的初始资产均为零。两种商品的初始参考价均为 1，运输耗时为零。按上表登记配方，每批用工 1 人、耗时 1 轮。本实验只读取配方，不创建生产企业。排放量只在求解后计算。
2. 对同一份声明调用两次 `solve`。每次调用 [`esey.solve_industry`](../../esey/docs/syntax.md#静态产业求解)，以 `[1, 2)` 代表一个年度。`opening` 和 `closing_on_hand` 均为 `{2: 0, 3: 0}`。按实际量传入 `final_demand={2: 55, 3: 30}`。每种商品只有一条[生产路径](../../ese/docs/design/loader/model.md#1-固定生产路径)，不附加产能或排程约束。
3. 两次记录须完全相同，`status` 为 `solved`，`missing` 和 `conflicts` 均为空。按商品编号检查生产路径 `paths={2: 0, 3: 1}`、总产量 `output={2: 10000, 3: 5000}` 和中间消耗 `consumption={2: 4500, 3: 2000}`。按配方编号检查批数 `multiples={0: 100, 1: 50}`。写入 JSON 时，编号键转为字符串。
4. `accounts` 从 `result.actual` 读取配方、总产量、中间消耗和家庭需求的实物量。批数无需缩放。用每批投入乘以批数，得到各部门用量。例如制造业消耗小麦 `0.40 × 50 = 20` 蒲式耳。逐行检查两个部门的用量之和等于中间消耗，总产量减去中间消耗和家庭需求的差额为零。

## 4 独立推导与预期值

[`theory.solve`](theory.py) 只用标准库，将第 2 节各系数转为精确分数，直接解方程，不读取 Loader 的配方或求解结果。设家庭需求为 `d = (55, 30)`，总产量 `x₁`、`x₂` 的单位分别为蒲式耳和码。

```text
小麦    x₁ = 0.25 x₁ + 0.40 x₂ + 55
布      x₂ = 0.14 x₁ + 0.12 x₂ + 30
```

写成矩阵形式为 `(I − A)x = d`。`I − A` 的行列式为 `0.75 × 0.88 − 0.40 × 0.14 = 151/250`。按克拉默法则求唯一解，若行列式为零，独立程序报错。

```text
x₁ = (440 d₁ + 200 d₂) / 302 = 100 蒲式耳
x₂ = ( 70 d₁ + 375 d₂) / 302 =  50 码
```

若直接使用[第 244 页式 (11-2)、(11-3)](https://liremarx.noblogs.org/files/2020/02/Wassily-Leontief-Input-Output-Economics-Oxford-University-Press-USA-1986.pdf#page=257)中只保留三位小数的逆矩阵，会得到 99.995 和 50.02。验收使用原始投入系数的精确解。

用各部门产量乘以该列投入系数，得到以下 12 项。每行的两项部门用量、家庭需求和总产量直接取表 11-1 作对照，中间消耗合计和供需差额由原表计算。

| 产品 | 用于农业 | 用于制造业 | 中间消耗合计 | 家庭需求 | 总产量 | 供需差额 |
|---|---:|---:|---:|---:|---:|---:|
| 小麦（蒲式耳） | 25 | 20 | 45 | 55 | 100 | 0 |
| 布（码） | 14 | 6 | 20 | 30 | 50 | 0 |

另核对表 11-3 的 3 项排放量。农业排放 `100 × 0.50 = 50` 克，制造业排放 `50 × 0.20 = 10` 克，合计 60 克。仅对家庭采购量计排放会漏掉 `45 × 0.50 + 20 × 0.20 = 26.5` 克，这一差值由表内数据推得，不额外计入 15 项。

## 5 复算与判定

在仓库根目录[选装 esey](../../esey/docs/quickstart.md#选装与运行)。Windows 下按[进程树限额](../../tools/README.md#进程树限额)加监护前缀。第一条命令只用标准库，输出两行物量和三项排放。第二条命令运行完整对照，由[配套工具](report.py)在 `reports/leontief/` 下新建目录并打印路径。

```bash
python -S -m research.leontief.theory
uv run --locked --extra esey python -m research.leontief.leontief
```

| 本次输出 | 核对方法 |
|---|---|
| `records.json` | `inputs` 对应第 2 节原始输入，`first` 和 `second` 按第 3 节核对。整数直接保存，非整数分数保存为约分后的字符串。 |
| `summary.csv` | 逐项比较 `paper`、`theory`、`ese`。为兼容历史表，`ese` 列记录 esey 的实测值。`ese_minus_theory` 与 `ese_minus_paper` 均须为零，`tolerance=0`，15 行均须 `passed=yes`。程序再逐行核对[随附表](data/summary.csv)，包括表头和顺序。 |
| `figures/emissions.svg` | [绘图程序](figures.py)用实测排放量生成分段条。[专项测试](test_leontief.py)核对[随附图](figures/emissions.svg)及两段相邻、宽度比为 5∶1。 |

原设计要求保存两次求解与对照依据。现行程序把原始记录留在每次运行的新目录，仓库随附对照表和图。指定 `--out` 时拒绝已有目录。若两次求解不同或无可行解，程序保留 `records.json` 并停止。若三方数值不符，程序写完含有符号差额的对照表再报错，不生成图。改变需求、配方或排放系数后，应另算预期值，随附表只适用于第 2 节的输入。
