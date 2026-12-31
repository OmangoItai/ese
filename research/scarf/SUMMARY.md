# 同一组均衡价格，为什么有的市场绕圈，有的市场靠近均衡？

[研究目录](../README.md) · [实验规格](SPEC.md) · [39 场结果](data/summary.csv) · [复算方法](#复算方法)

**只轮换初始禀赋，三户试探调价的九条路径就分成了三类。** 六条按预测方向绕行，另三条靠近均衡。换成十五户用真正在手的商品和现金交易，两个循环组的 20 场拍卖仍全部转向预测方向，其中 19 场绕满一圈。理论预测收敛的组有 10 场，只有 1 场的末五期比首五期更接近均衡。

## 谁先持有哪些商品

甲要 A 和 B，乙要 B 和 C，丙要 C 和 A。两种都要，缺一不可。每户起初只有一种商品。下表的字母表示给该类每户一整份。每一行的总量、各户的偏好和均衡价格都相同。

| 组别 | 甲需 AB | 乙需 BC | 丙需 CA | 试探调价的预测 |
|---|---|---|---|---|
| CCW | A | B | C | 逆时针循环 |
| CW | B | C | A | 顺时针循环 |
| CONV | C | A | B | 收敛 |

三种商品都出清时，甲乙、乙丙、丙甲各自能搭配的份数之和都等于 1。解得每户各配半份。再用每户的预算等式求价，三种整份等值。[独立求解](theory.py)用精确分数回代全部预算。

## 三户只挂单，价格怎样走

每份 A、B、C 都是 10 单位，均衡相对价为 1∶1∶1。每户按当前价格估算整户财富，计算自己想换成的组合，申报多余和短缺的数量。市场不成交，下一轮三户分别用公开的买卖量之差调整三价。每两轮用[显式中点法](SPEC.md#41-每两轮推进一步)前进一步，步长 0.08。每场 1,000 轮，取 500 个基点，最后一个时刻为 39.92。

以 P1 的初价 (2, 1, 1) 为例。CCW 组的甲有 10 A，值 20，想持有 A、B 各 20/3。三户合计，B 的买量比卖量多 1.66666667，C 正好相反。第二轮 B 的报价升至 1.00666667，C 降至 0.99333333。换成 CW，两个方向对调。CONV 组则是 A 跌，B、C 一起涨。所有家庭仍持有初始禀赋。

![三组在三套初价下的九条试探价路径，左图逆时针，中图顺时针，右图趋向均衡](figures/probe.svg)

下表的圈数按相邻点的有向角加总，正值为逆时针，负值为顺时针。偏差 ρ 是两项价格各自除以对应均衡价、再减 1 后组成的向量长度。首末段各取 50 个基点。

| 初价 (A, B, C) | CCW 圈数 | CW 圈数 | CONV 首段平均 ρ | CONV 末段平均 ρ |
|---|---:|---:|---:|---:|
| P1 (2, 1, 1) | +2.055 | −2.081 | 0.3284 | 1.20 × 10⁻⁷ |
| P2 (1, 1.5, 1) | +2.390 | −2.282 | 0.1650 | 1.18 × 10⁻⁷ |
| P3 (1, 1, 1.25) | +2.525 | −2.525 | 0.1030 | 1.69 × 10⁻⁷ |

六场循环的 499 个相邻段各自同向，末段平均 ρ 均大于首段的四分之一。三场 CONV 均低于首段的十分之一。各场[三种试探价](data/probe.csv)与独立连续参考解相比，最大绝对误差约 0.000907。价格平方和的最大相对漂移约 0.0000924，循环组价格乘积的最大相对漂移约 0.0000152。绝对价格的共同尺度由初始价格决定。

## 十五户实际交易，哪些预测仍成立

拍卖每类五户。一份 A 是 10 件，B 是 20 件，C 是 400 现金。均衡单价为 (40, 20, 1)，均衡配置下每户效用为 20。首期 A、B 的参考价为 32、24。每场 15 期，每期 100 轮。每期重置资产，只保留各户更新后的价格预期，随机序列跨期继续。三组共用种子 0–9。

家庭结合上轮成交均价和自己的未成交量更新预期，按财富计算目标，两张买单共用轮初可花的现金。两本订单簿按价优先、同价先到撮合，按先到一方的限价成交。例如[第一笔](data/trades.csv)中，4 号户以单价 32 向 17 号户卖出 5.39 A，收到 172.48 现金，下一轮才能用这笔钱。实际交收由 ESE 完成。[报价和撮合细则](SPEC.md#5-双向拍卖)

![三组拍卖各十条成交均价轨迹，下排放大末七期的均衡附近区域](figures/auction.svg)

每期按品用实际货款除以成交量。450 期均有两品成交，缺价期为 0。每场可判方向的相邻段均为 14 个。方向取全场净角度的符号，完整绕行要求一段连续轨迹净转过至少一圈。末七期的指定区间为 A 价 36.5–43.5、B 价 16.5–23.5，含边界。

| 组别 | 逆时针 / 顺时针场数 | 全场净圈数中位数（范围） | 有完整绕行 | 末五期平均 ρ 更低 | 末七期进入区间 |
|---|---:|---:|---:|---:|---:|
| CCW | 10 / 0 | +1.875（+0.585 至 +2.587） | 9/10 | 0/10 | 0/70 期 |
| CW | 0 / 10 | −2.107（−2.304 至 −2.075） | 10/10 | 0/10 | 0/70 期 |
| CONV | 8 / 2 | +0.238（−1.258 至 +1.262） | 4/10 | 1/10 | 2/70 期 |

- CCW 种子 8 净转约 0.585 圈。方向相符，未绕满一圈。绕满一圈也不要求回到同一价格。
- CONV 种子 1 曾连续顺时针转约 1.391 圈，反向运动抵消一部分后，全场净转约 −0.766 圈。若只看全场首尾累计的净角度，CONV 有 3 场达到一圈。两次落入指定区间都来自种子 1 的第 11、13 期。首末五期比较中偏差下降的却是种子 4，从 1.777 降到 1.598。

![上排为三组试探价偏差，下排为各个种子拍卖价偏差及逐期中位数](figures/deviation.svg)

先算各场首五期和末五期的平均 ρ，再对 10 场等权平均。成交量是每场十五期的总量，效用先按每户期末两种所需商品配成的份数乘 40，再对户、期和场取平均。

| 组别 | 首五期 → 末五期平均 ρ | A 场均成交量 | B 场均成交量 | 平均效用 | 成交笔数 |
|---|---:|---:|---:|---:|---:|
| CCW | 2.075 → 3.175 | 239.742 | 915.237 | 15.186 | 8,142 |
| CW | 1.796 → 3.655 | 408.935 | 494.107 | 15.395 | 9,252 |
| CONV | 1.082 → 1.839 | 607.670 | 1,203.303 | 12.964 | 21,186 |

![每个种子的两种商品成交总量和十五户期末平均效用](figures/activity.svg)

[逐种子配对](data/paired.csv)按左组减右组计算。CCW 与 CW 的有向圈数差平均为 +3.936 圈，范围为 +2.687 到 +4.700 圈。CONV 的两品场均成交量都高于另外两组，平均效用却比 CCW 低 2.222，比 CW 低 2.431。逐一配对，CONV 的平均效用分别在 9 对和 8 对中更低。商品可以转手多次，期末只有搭配成套的持有量计入效用。

## 与文献的关系和限制

[Scarf（1960）](https://www.jstor.org/stable/2556215)的第一个例子按连续超额需求同时调整三价，给出偏离均衡后持续振荡的反例。参见[耶鲁工作稿](https://cowles.yale.edu/node/141531)。这里用三户的实际挂单近似方程，检验有限时间内的路径和数值误差。

[Anderson、Plott、Shimomura 与 Granat（2004）](https://authors.library.caltech.edu/records/c2f3j-dtw13)报告真人双向拍卖的期均成交价随禀赋轮换出现不同的旋转方向或收敛。[Plott 表 1](https://www.cirje.e.u-tokyo.ac.jp/research/workshops/micro/documents/plott.pdf#page=43)给出三组分配。[Goeree 与 Lindsay（2016）](https://doi.org/10.1016/j.jet.2016.04.004)的[公开稿表 2 和第 4 节](https://www.uts.edu.au/globalassets/sites/default/files/121002.pdf#page=14)给出 CCW 的份量、人数和交易期安排。[附录 C](https://www.uts.edu.au/globalassets/sites/default/files/121002.pdf#page=33)用末七期的价格区间检查接近程度。

本例复现了试探调价的三种预测。模拟拍卖重现了两组的净旋转方向，未重现 CONV 组普遍向均衡靠近的现象。解释这一差异有三项限制。

1. 家庭使用统一的学习规则、随机扰动和现金预算。省去真人实验的练习期，每期固定轮数，采用成交量加权均价。报价行为和每轮节奏由本例设定。
2. 报价限制在 0.01 至 200。CCW、CW、CONV 各有 29,530、24,091、1,588 次预期价截界，限价截界分别为 34,773、22,424、1,633 次。每组各计算 450,000 次预期更新和限价，包含零量时的候选价。CCW 组有 11 期 A 均价等于 200，CW 组有 2 期 B 均价等于 200。价格边界会限制路径振幅，本次未单独识别其影响。
3. 三户与十五户之间还改变了是否成交、计价品和市场制度。不能将差异单独归因于人数或拍卖机制。每场有跨期价格记忆，每组只有十个配对种子。十五期内靠近均衡或绕行一次都不能证明长期稳定性。

## 复算方法

在仓库根目录执行。[实验批次](cases.py)和[参数清单](data/manifest.json)固定禀赋、种子及抽数顺序。预实验按[事先规定的标准](SPEC.md#61-s5-定参)定参。六场试探和六场拍卖预实验及重复运行均不计入正式 39 场。

**只用标准库。** 用 Python 3.12 运行下列命令。第一条从预算与出清条件求价并核对九条理论轨迹。第二条从初始账和种子重新生成意向、报价、撮合、收付款与期末效用，逐行比对六张正式表。第三条只读表，另建目录重绘四张图。

```bash
python -S -m research.scarf.theory
python -S -m research.scarf.audit
python -S -m research.scarf.figures reports/scarf/redraw
```

**重跑 ESE。** 先按[环境说明](../../ese/docs/quickstart.md#准备环境)安装扩展。下列命令在 Windows 上按[进程树限额](../../tools/README.md#进程树限额)串行执行。前两条分别从头运行 39 场，核对原始记录，再与随附表比较。第三条对照两次运行，包括所有未成交的意向、行情、轮报、流水和期末存档。运行目录必须是新路径，省略 `--out` 时自动新建。

```powershell
python tools/limited_run.py uv run --locked python -m research.scarf.scarf --out reports/scarf/first
python tools/limited_run.py uv run --locked python -m research.scarf.scarf --out reports/scarf/repeat
python tools/limited_run.py python -S -m research.scarf.audit reports/scarf/first --compare reports/scarf/repeat
```

**重做预实验。** 下列命令复核[步长误差](data/pilot-probe.csv)、[分场活跃度](data/pilot-auction.csv)和[逐期成交时点](data/pilot-periods.csv)。仅由误差和活跃度决定是否采用候选参数。

```powershell
python tools/limited_run.py uv run --locked python -m research.scarf.scarf --batch probe-08 --out reports/scarf/coarse
python tools/limited_run.py uv run --locked python -m research.scarf.scarf --batch probe-04 --out reports/scarf/fine
python tools/limited_run.py uv run --locked python -m research.scarf.scarf --batch auction-100 --out reports/scarf/pilot
python tools/limited_run.py python -S -m research.scarf.pilot reports/scarf/coarse reports/scarf/fine reports/scarf/pilot reports/scarf/verdict
```

## 怎样核对一条记录

| 对照表 | 读取方法 |
|---|---|
| [试探价与供需](data/probe.csv) | 27,000 行，按场、轮、商品查。价格和数量除以 10⁸，`theory`、`error` 已用实际单价。`base` 为基点，`mid` 为中点。末轮没有下轮读数 |
| [逐笔成交](data/trades.csv) | 38,580 行，按场、期、成交单号查。`qty`、`price`、`payment` 各除以 10⁴。按 `log_file` 定位原始流水，第一笔扣货扣款在第 1–2 行，交货收款在第 13–14 行 |
| [家庭期末账](data/holdings.csv) | 试探 27 户次、拍卖 6,750 户次。持仓按所属机制换算。`utility_num / utility_den` 为实际效用，`next_a`、`next_b` 是末轮交收后更新的拍卖预期价 |
| [各期均价](data/periods.csv) | 试探各场保留 1 个无交易期，拍卖共 450 期。每品的 `payment / volume` 等于 `price_num / price_den`，均为实际单价。缺价留空，`late_share` 为末 10 轮成交量占比 |
| [分场结果](data/summary.csv) · [同种子差](data/paired.csv) | `replay` 记录重演核对。`numerical`、`predicted` 只判试探。拍卖按[方向和距离](SPEC.md#62-观察量和方向)记录，`longest_turns` 是最长连续段净圈数，`max_arc_turns` 是绝对转角最大的连续子段所转圈数。成交量仍按存储整数，效用及比率为实际值 |

[运行器](scarf.py)还会写出 `quotes.csv`、`reads.csv` 和各期的 `ticks.jsonl`、`moves.jsonl`、`final.json`。两张原单按户、商品和 `order_id` 查，未挂的行保留零量、预算或交易单位不足的原因。[独立算法](theory.py)从订单簿余量更新价格，[逐轮复算](audit.py)对照实际交收，[统计](analysis.py)与[绘图](figures.py)都不参与报价。
