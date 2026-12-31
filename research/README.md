# 用 ESE 做经济学实验

[项目首页](../README.zh-CN.md) · [安装环境](../ese/docs/quickstart.md#准备环境) · [编写策略](../ese/docs/examples.md) · [接口速查](../ese/docs/api.md) · [运行耗时与建模经验](EVALUATION.md)

第一次使用 ESE，可以从列昂惕夫的两部门投入产出实验开始。给出两条生产配方和一份家庭需求，就能算出小麦和布的总产量。想看企业怎样根据成交价安排生产，可以接着做蛛网实验。两项拍卖研究分别考察报价约束如何改变配置效率，以及初始禀赋如何影响价格走向。

## 选一个问题

| 经济学问题 | 实验结果 | 可以学到什么 |
|---|---|---|
| [家庭只买 55 蒲式耳小麦，为什么要生产 100 蒲式耳？](leontief/SUMMARY.md) | 两个部门还需要 45 蒲式耳小麦。全年生产小麦和布共排放 60 克污染物。 | [用 Loader 求解产业平衡](leontief/leontief.py)，再用联立方程核对产量。 |
| [一次丰收之后，价格波动会消退吗？](cobweb/SUMMARY.md) | 第一期三组价格都比均衡价低 512。到第十期，三组价格分别比均衡价高 1、512 和 19,683。 | [用上期成交价安排下期生产](cobweb/cobweb.py)，核对开工、完工、交货和付款。 |
| [禁止亏本报价会提高配置效率吗？](zi/SUMMARY.md) | 在这四个市场里，允许亏本组的平均配置效率为 76.39%，禁止亏本组为 99.46%。 | [编写双向拍卖策略](zi/zi.py)，让两组交易者使用相同的随机输入，逐笔计算交易剩余。 |
| [均衡价相同，为什么价格路径不同？](scarf/SUMMARY.md) | 轮换初始禀赋，9 场试探价全部符合预测。拍卖的两个循环组有 19/20 场绕满一圈，收敛组仅 1/10 场末段更靠近均衡。 | [让家庭各自报价](scarf/scarf.py)，用上轮行情调整预期，按同一笔现金预算交易两种商品。 |
| [期末不缺钢，为什么开工时还会缺料？](loader/README.md) | 把工业社会首批钢材的到货时间从第 6 轮推迟到第 7 轮，第 6 轮就缺 750 份，期末库存却不变。 | [按到货和领料时间检查生产计划](loader/reproduce.py)，找出投入产出表里看不到的缺口。 |

<a id="三篇论文复现到了哪一步"></a>

## 四项经典实验复现到了哪一步

### 列昂惕夫的两部门算例

[Leontief（1970）](leontief/SUMMARY.md#数据来源)给出了实物投入系数、家庭需求和单位排放量。假设两部门年初、年末都没有库存，家庭购买 55 蒲式耳小麦、30 码布。Loader 从生产配方求全年总产出，另用精确分数解两条平衡方程。

**用论文表格核算，再用独立解核对，15 项物量和排放指标的差额均为零。** 全年生产 100 蒲式耳小麦、50 码布，共排放 60 克污染物。其中 45 蒲式耳小麦和 20 码布用于中间生产。只按家庭购买量估算排放会少算 26.5 克。若直接使用重印本保留三位小数的逆矩阵，两种产量会变成 99.995 和 50.02，差异来自舍入。[本例](leontief/SUMMARY.md#从家庭需求反推生产规模)只核算年度平衡和未治理排放，不检验开工时的物料供应。

### 蛛网定理的三种价格路径

[Ezekiel（1938）](cobweb/SUMMARY.md#为什么一次丰收会影响以后的价格)给出了价格波动的条件。本例自设线性供需、一期生产时滞和首期多出的 512 件商品。生产者按上期成交价安排产量，市场按逆需求函数出清。供给系数 `r` 分别取 1/2、1、3/2，第 `t` 期上市量与均衡量之差应为 `512 × (−r)^(t−1)`。

**三组十期共 30 笔成交，量价的最大绝对误差都为零。** 另做三场[首价干预](cobweb/SUMMARY.md#生产者真的看了成交价吗)，把首笔单价提高 2，次期交付分别增加 1、2、3 件，符合 `2 × r`。两种运行方式的结果只统计一次。模型没有产能上限，发散组只检验十期，未用实际农产品价格校准。

### 零智能交易者的双向拍卖

[Gode 与 Sunder（1993）](zi/SUMMARY.md#为什么成交少了效率却提高了)研究报价约束如何影响配置效率。原文报告五个市场，机器交易共六期，每期 30 秒。逐人参数与时序无法完整还原。本例采用两位作者 1994 年文章中四个市场的估值与成本，每个种子运行一期，每轮全员重新抽价，直到没有可行交易。

**按原文表 2 的精度，允许亏本组在前四个市场的均值逐一吻合，禁止亏本组的最大绝对差为 1.36 个百分点。** 每场用实际总剩余除以理论最大剩余，先对六个种子取均值，再对四个市场等权平均，得到 76.39% 和 99.46%。禁止亏本组少成交 179 件，总剩余却多出 3,823。这组对照支持报价约束提高效率的结论，范围限于上述市场和停止条件。

### Scarf 交换经济

[Scarf（1960）](scarf/SUMMARY.md#与文献的关系和限制)说明，价格可以一直绕着均衡运动。沿用后来真人实验的三组禀赋和固定比例偏好，先让三户申报意向而不成交，再让十五户用两本订单簿交易。两种机制分别以相同初价或种子比较三组。

**三套初价下，试探价都按预测逆时针、顺时针或趋向均衡。** 与连续参考解的最大单价误差约 0.000907。30 场模拟拍卖共 38,580 笔成交，450 期都有两品成交。循环组 20 场净旋转方向相符，19 场绕满一圈。CONV 组只有 1/10 场末五期的平均偏差低于首五期，末七期 70 个点只有 2 个落在指定区间。家庭按自设规则报价，价格有上下限。该组没有重现真人实验中普遍靠近均衡的现象。

## 在本地运行

在仓库根目录执行一次 `uv sync --locked`，然后任选一条命令。前四个实验每次都会在 `reports/` 下新建目录，打印目录位置和核对结果。最后一条命令只核对社会模板报告。所有命令都保留随附的参考表和插图。Windows 下按[进程树限额](../tools/README.md#进程树限额)监测可用物理内存。

```bash
uv run --locked python -m research.leontief.leontief
uv run --locked python -m research.cobweb.cobweb
uv run --locked python -m research.zi.zi
uv run --locked python -m research.scarf.scarf
uv run --locked python research/loader/reproduce.py
```

- **两部门投入产出**只求年度物量平衡。打开 [15 项对照表](leontief/data/summary.csv)，可以逐项比较论文数值、独立解和 ESE 结果。
- **蛛网实验**先后用 Python 和编译后的 Rust 策略运行。每种方式都跑三组十期实验和三组首价干预，得到相同的 [36 笔成交](cobweb/data/trades.csv)。只想先看 Python 结果，可在命令末尾加 `--runtime hot`。
- **零智能交易者实验**用 Python 运行四个市场、两种报价规则和六个种子，每场一期。每轮为 12 人抽价，仍有交易份额的人按组内规则重新报价，至多成交一件。每场持续到没有可行交易，禁止亏本组有时要等很多轮才成交。可先看 [48 场结果](zi/data/efficiency.csv)，再按市场、组别和种子查 [1,261 笔成交](zi/data/trades.csv)。
- **Scarf 交换经济**用 Python 热替换策略串行跑 [39 场](scarf/data/summary.csv)。先查三户试探价，再按种子查看[两品期均价](scarf/data/periods.csv)和[各户期末效用](scarf/data/holdings.csv)。[预实验与重复运行](scarf/SUMMARY.md#复算方法)另计。
- **四套社会模板**检查给定计划的物料、产能和资金，未运行交易策略。命令直接核对报告中的十张表和五张图，详见[数据来源与复算](loader/README.md#6-数据来源与复算)。

## 图表、参数和复算材料

| 实验与参数出处 | 输入与种子 | 随附指标 | 图表 |
|---|---|---|---|
| [列昂惕夫](leontief/SUMMARY.md#数据来源) · 1986 年重印本表 11-1 至 11-3、式 (11-5) | [投入系数、最终需求和排放率](leontief/theory.py) · 数量精度 2，世界种子 42，求解无抽样 | [15 项对照](leontief/data/summary.csv) · 按产品和指标比较 `paper`、`theory`、`ese` | [分部门排放](leontief/figures/emissions.svg) |
| [蛛网](cobweb/SUMMARY.md#为什么一次丰收会影响以后的价格) · 1938 年图 2、图 3 和第 272 页 | [情景参数](cobweb/theory.py) · 均衡量和均衡价均为 32,768，首期 33,280 件，种子 42，行情窗口一轮、无噪声 | [36 笔成交](cobweb/data/trades.csv) · 按 `case`、`premium`、`period` 查，`premium` 为 0 或 2，分别表示主实验和首价干预 | [蛛网](cobweb/figures/cobweb.svg) · [价格](cobweb/figures/prices.svg) · [交付](cobweb/figures/quantities.svg) · [振幅](cobweb/figures/amplitude.svg) · [干预](cobweb/figures/intervention.svg) |
| [零智能拍卖](zi/SUMMARY.md#为什么成交少了效率却提高了) · 1993 年表 2 对照结果，1994 年表 11.1 提供参数 | [逐件估值与成本](zi/SUMMARY.md#怎样组织拍卖) · A–D 四市场，每场买卖各 6 人，候选价为 1–200 的整数，ZI-U 和 ZI-C 共用种子 0–5 | [1,261 笔成交](zi/data/trades.csv) · 按 `market`、`group`、`seed` 关联 [48 场效率](zi/data/efficiency.csv)，`trade_no` 为场内序号 | [供需](zi/figures/supply-demand.svg) · [价格](zi/figures/prices.svg) · [效率](zi/figures/efficiency.svg) · [亏损](zi/figures/profits.svg) |
| [Scarf](scarf/SUMMARY.md#与文献的关系和限制) · [分组及正式参数](scarf/SPEC.md) | [场次清单](scarf/data/manifest.json) · 试探三套初价，步长 0.08，种子 42。拍卖每场 15 期，每期 100 轮，种子 0–9 | [试探与独立解](scarf/data/probe.csv) · [逐笔成交](scarf/data/trades.csv) · [期末账](scarf/data/holdings.csv) · [各期](scarf/data/periods.csv) · [分场](scarf/data/summary.csv) · [配对差](scarf/data/paired.csv) | [试探](scarf/figures/probe.svg) · [拍卖](scarf/figures/auction.svg) · [偏差](scarf/figures/deviation.svg) · [量与效用](scarf/figures/activity.svg) |

三张成交表都能追溯到交收流水。[运行实验](#在本地运行)后，从输出目录打开 `log_file` 所指文件，行号从 1 开始且包含两端。蛛网和零智能拍卖读 `first_line` 到 `last_line`。例如第一笔零智能拍卖对应 `A-ZI-U-0/moves.jsonl` 第 1–4 行。Scarf 同轮可成交多笔，按[两段行号](scarf/SUMMARY.md#怎样核对一条记录)分别查扣款和交货。仓库保留对照表和图，逐轮记录由本地运行生成。静态投入产出实验的两次求解保存在输出目录的 `records.json`。

### 用标准库独立复算

在仓库根目录用 Python 3.12 运行。四条命令都无需启动 ESE。

```bash
python -S -m research.leontief.theory
python -S -m research.cobweb.theory
python -S -c "from research.zi.theory import verify; verify('research/zi/data/trades.csv')"
python -S -m research.scarf.audit
```

- [两部门方程](leontief/theory.py)输出两行物量和三项排放，按表中单位与 `theory` 列比较。
- [蛛网理论解](cobweb/theory.py)输出 36 行量价。要同时核对账本、流水和存档，按[蛛网复算方法](cobweb/SUMMARY.md#复算方法)在命令末尾加上本地运行的输出目录。
- [独立拍卖](zi/theory.py)先重演 48 场，再逐笔核对成交表。要复核效率，按场加总 `surplus`，除以该场的 `maximum` 后乘以 100，得到百分数。分场表用 `efficiency_num / efficiency_den` 保留这个百分数的精确值，汇总后再舍入。
- [Scarf 独立复算](scarf/audit.py)从预算求需求，用两种步长积分，重算每轮两品报价、先到价和交收，再核对正式表。命令后加上本地运行目录可检查没有成交的报价、各期重置和在途余额。[步长](scarf/data/pilot-probe.csv)、[活跃度](scarf/data/pilot-auction.csv)与[90 期预实验](scarf/data/pilot-periods.csv)可另行复核。

## 照着写一个实验

以蛛网实验为例，先把要检验的判断写成一个能观察到的变化。如果卖方根据成交价决定产量，把第一笔单价提高 2，第二期交付量应当随之改变。

1. 在[实验程序](cobweb/cobweb.py)里固定初始库存、种子和生产时滞。让卖方读到实际成交价以后再下生产指令，记录成交和交收。
2. 在[独立计算程序](cobweb/theory.py)里从供需方程求出预期量价。三组的供给反应不同，提价后第二期应分别多交付 1、2、3 件。
3. 从实际交货和付款核对数量、单价及差额，再用[绘图程序](cobweb/figures.py)展示结果。把假设、做法、结果和适用范围写进 [实验报告](cobweb/SUMMARY.md)。

换一组参数做新实验时，把新结果另存，并相应调整理论预期。这里的参考表只适用于各篇报告写明的条件。
