# 均衡价格相同，换一批人持有商品，价格会怎样走？

三类家庭对商品的需求不变，只轮换谁先拿到哪种商品。三户只挂单、不成交时，九条试探价路径都符合理论预测。换成十五户实际交易，两个循环组的 **20 场拍卖都按预测方向旋转**。理论预测收敛的组却只有 **1/10 场**的末五期比首五期更接近均衡。

![十五户拍卖的三组价格轨迹，左组逆时针、中组顺时针，右组没有普遍靠近均衡。下排放大末七期的均衡附近区域](figures/auction.svg)

试探价随全市场想买和想卖的数量之差变化。拍卖中，家庭还得拿出现金才能成交，下一轮又会根据成交价和自己没能买卖的数量调整报价。

## 三户只挂单，价格怎样走？

甲要 A 和 B，乙要 B 和 C，丙要 C 和 A。每户要把两种商品配成套，起初只持有一种商品。三组中每种商品的总量相同，均衡时每户都能配成半套，三种商品每整份等值。

| 组别 | 甲先拿 | 乙先拿 | 丙先拿 | 试探价预测 |
|---|---|---|---|---|
| CCW | A | B | C | 逆时针循环 |
| CW | B | C | A | 顺时针循环 |
| CONV | C | A | B | 靠近均衡 |

每份有 10 单位。三户按各自财富申报买卖量，再按上轮公开的供需差调整三价。以初价 (2, 1, 1) 为例，CCW 组的 B 供不应求，C 供过于求，第二轮 B 涨、C 跌。换成 CW，涨跌对调。

![三套初价下，三组的试探价分别逆时针绕行、顺时针绕行和趋向均衡](figures/probe.svg)

三组各用[三套初价](SPEC.md#23-正式实验矩阵)，每场 1,000 轮。六场循环均按预测方向绕行至少两圈。三场 CONV 的末 50 个基点平均偏差均低于首 50 个基点的十分之一。[九场试探价](data/probe.csv)与[独立连续参考解](SPEC.md#42-独立核对)的最大单价误差约为 0.000907。

## 十五户实际交易，哪些预测仍成立？

每类五户，一份 A 是 10 件，B 是 20 件，C 是 400 现金。A、B 的均衡单价为 40、20。三组共用种子 0–9，每场 15 期，每期 100 轮。每期重置资产，保留各户更新后的价格预期，随机序列跨期继续。

[家庭策略](scarf.py)中的 `order` 按上轮成交均价和本户未成交量更新预期。两张买单共用轮初可花的现金，超预算时按同一比例缩减。例如想各买 1 件 A 和 B，限价为 30 和 20，只有 25 可花，就各买 0.5 件。当轮卖货所得要到下一轮才能用。[预算与报价公式](SPEC.md#52-家庭如何下单) · [原生策略](native/src/model.rs)

| 组别 | 逆时针 / 顺时针场数 | 绕满一圈 | 末五期比首五期更接近均衡 |
|---|---:|---:|---:|
| CCW | 10 / 0 | 9/10 | 0/10 |
| CW | 0 / 10 | 10/10 | 0/10 |
| CONV | 8 / 2 | 4/10 | 1/10 |

按[两品每期成交均价](data/periods.csv)计算相对均衡价的偏差，比较首末五期的平均距离。方向取全场净转角的符号。CCW 的种子 8 逆时针净转约 0.585 圈，方向符合预测，没绕满一圈。CONV 只有种子 4 的平均距离下降，从 1.777 降到 1.598。[判定方法](SPEC.md#62-观察量和方向) · [分场结果](data/summary.csv) · [偏差图](figures/deviation.svg) · [成交量与效用](figures/activity.svg)

## 与文献的关系和限制

[Scarf（1960）及后续真人拍卖](SPEC.md#1-依据与范围)分别考察连续调价和真实交易。本例用离散轮次近似连续调价。模拟拍卖采用统一的学习规则，省去练习期，限价在 0.01 到 200 之间。CCW 组有 11 期 A 的均价达到上限，价格边界可能限制波动幅度。

从三户到十五户，同时改变了人数、是否成交、计价方式和市场制度，无法把收敛组的差异单独归因于其中一项。每组十个种子，每场十五期，有限时间内靠近均衡或绕满一圈都不能证明长期稳定性。

## 复算方法

按[准备环境](../../ese/docs/quickstart.md#准备环境)安装工具链并[选装 esey](../../esey/docs/quickstart.md#选装与运行)。在仓库根目录运行，指定一个尚不存在的输出目录。Windows 下逐条加 [`python tools/limited_run.py` 前缀](../../tools/README.md#进程树限额)。

```bash
uv run --locked --extra esey python -m research.scarf.scarf --out reports/scarf/example
python -S -m research.scarf.audit reports/scarf/example
```

第一条串行跑 9 场试探和 30 场拍卖，核对原始记录与随附六表，重绘四张图。第二条用标准库从初始账和种子复算逐轮报价、撮合和交收。省略目录可直接复核随附表。六张表的业务字段和四张图均与历史提交 `91e8e78de4b6` 一致。

**[完整实验实测](../EVALUATION.md#完整实验的运行成本)**　Rust Release，39 场 54,000 轮，命令启动至核账绘图结束共 **952.763 秒**，含构建 648.804 秒，进程树提交峰值 815,374,336 字节。Windows 11 x64、Python 3.12.11、Rust 1.87.0、ESE 与 esey 0.0.0、内核 0.2.0。各实验并行测量，安装、预实验和命令外的独立复算另计。

## 怎样核对一条记录？

打开[38,580 笔成交](data/trades.csv)的第一行数据。把 `qty`、`price`、`payment` 各除以 10,000，得到 4 号户以单价 32 向 17 号户卖出 5.39 件 A，收款 172.48。在输出目录按 `log_file` 查 `auction-CCW-0/01/moves.jsonl`，第 1–2 行扣货扣款，第 13–14 行交货收款。同轮多笔交易统一扣款后再交付，两段流水要分别查。[家庭期末账](data/holdings.csv) · [同种子对照](data/paired.csv)

<details>
<summary>独立求解、重绘、重复运行与预实验</summary>

用 Python 3.12 标准库从出清和预算条件求价，或只用随附表重绘。若要对照两次正式运行的意向、行情、轮报、流水和期末档，向上面的 `audit` 命令追加 `--compare` 与另一次运行的目录。

```bash
python -S -m research.scarf.theory
python -S -m research.scarf.figures reports/scarf/redraw
```

按[预实验标准](SPEC.md#61-s5-定参)复核步长误差和拍卖活跃度。以下目录均须使用新路径。

```bash
uv run --locked --extra esey python -m research.scarf.scarf --batch probe-08 --out reports/scarf/coarse
uv run --locked --extra esey python -m research.scarf.scarf --batch probe-04 --out reports/scarf/fine
uv run --locked --extra esey python -m research.scarf.scarf --batch auction-100 --out reports/scarf/pilot
python -S -m research.scarf.pilot reports/scarf/coarse reports/scarf/fine reports/scarf/pilot reports/scarf/verdict
```

</details>

[完整假设与推导](SPEC.md) · [参数清单](data/manifest.json) · [记录与导出](recording.py) · [独立算法](theory.py) · [逐轮核对](audit.py) · [研究目录](../README.md)
