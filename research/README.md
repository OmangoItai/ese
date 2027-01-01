# 用 esey 做经济学实验

[项目首页](../README.zh-CN.md) · [选装 esey](../esey/docs/quickstart.md#选装与运行) · [编写策略](../esey/docs/syntax.md) · [ESE 接口速查](../ese/docs/api.md) · [运行耗时与建模经验](EVALUATION.md)

先看随附结果就能核对结论。要试改一条规则，可以[改农场的生产计划](../esey/docs/quickstart.md#自己改一次农场的反应)，也可以[让书店留两本书](#书店预留两本读者会少收到几本)。要复现四项正式实验，先看[运行成本](EVALUATION.md#完整实验的运行成本)，再选[运行命令](#在本地运行)。

## 选一个问题

| 问题与结果图 | 关键发现 | 从哪里改规则或输入 | 如何核对 |
|---|---|---|---|
| [粮价涨了，农场下期多交多少粮？](cobweb/SUMMARY.md) | 首价提高 2，三个反应系数下分别多交 1、2、3 件。 | [生产决策与定价](cobweb/cobweb.py) | [开工与交付](cobweb/SUMMARY.md#生产者真的看了成交价吗) · [复算](cobweb/SUMMARY.md#复算方法) |
| [家庭只买 55 蒲式耳小麦，为什么要生产 100 蒲式耳？](leontief/SUMMARY.md) | 农业和制造业合计还要用掉 45 蒲式耳。计入中间生产后，全年两部门排放合计 60 克。 | [生产配方与最终需求](leontief/leontief.py) | [15 项对照](leontief/data/summary.csv) · [复算](leontief/SUMMARY.md#复算方法) |
| [禁止亏本报价能提高效率吗？](zi/SUMMARY.md) | 成交量从 720 件降至 541 件，四个市场的平均配置效率从 76.39% 升至 99.46%。 | [报价限制与成交规则](zi/auction.py) | [48 场效率](zi/data/efficiency.csv) · [复算](zi/SUMMARY.md#复算方法) |
| [均衡价相同，价格为什么会绕圈？](scarf/SUMMARY.md) | 循环组 20 场拍卖的旋转方向都符合预测。理论收敛组仅 1/10 场末段更接近均衡。 | [两品预算与报价](scarf/scarf.py) | [逐笔查账](scarf/SUMMARY.md#怎样核对一条记录) · [复算](scarf/SUMMARY.md#复算方法) |

只想核对排产计划，可以直接用基础 ESE 看[四套社会模板](loader/README.md)。工业社会首批钢材晚到一轮，第 6 轮缺 750 份，期末库存却没变。[按到货与领料时点复算](loader/README.md#6-数据来源与复算)

<a id="三篇论文复现到了哪一步"></a>

## 四项经典实验复现到了哪一步

[历史结果对照](../ese/docs/PLAN.md#r71-与-r72-验收记录)涵盖 10 张表的业务字段和 14 张图。与历史程序一致，能说明改用 esey 后结果保持稳定。与论文的比较还取决于每个实验保留了哪些条件。

| 实验 | 对照依据 | 适用边界 |
|---|---|---|
| [蛛网](cobweb/SPEC.md) | Ezekiel 的三种价格路径。自设线性供需和一期时滞，主实验 30 笔量价与理论值一致。 | 无产能上限，只跟踪十期。首价干预另计。 |
| [列昂惕夫](leontief/SPEC.md) | 用论文的原始投入系数解年度平衡，15 项与原表和独立解一致。 | 年度平衡无法判断开工当天能否备齐原料。 |
| [零智能拍卖](zi/SPEC.md) | 采用 Gode 与 Sunder 1994 年的四套参数，与 1993 年表 2 比较。禁止亏本组的最大差为 1.36 个百分点。 | 原论文每期 30 秒，本例逐轮重报到无可行交易为止。 |
| [Scarf](scarf/SPEC.md) | 三户只报意向，9 条试探路径符合预测。十五户实际交易后，循环组 19/20 场绕满一圈。 | 家庭按自设规则报价，收敛组没有重现真人实验中普遍靠近均衡的现象。 |

## 在本地运行

从仓库根目录[选装 esey](../esey/docs/quickstart.md#选装与运行)，按需选一条。Windows 下逐条加 [`python tools/limited_run.py` 前缀](../tools/README.md#进程树限额)。列昂惕夫静态求解，另三项编译并运行 Rust Release 策略，构建失败即停止。每次运行在 `reports/` 新建目录并打印路径。要自行指定位置，可追加 `--out` 和一个不存在的目录。

```bash
uv run --locked --extra esey python -m research.cobweb.cobweb
uv run --locked --extra esey python -m research.leontief.leontief
uv run --locked --extra esey python -m research.zi.zi --workers 2
uv run --locked --extra esey python -m research.scarf.scarf
```

四套社会模板单独用 `uv run --locked python research/loader/reproduce.py` 复算，无需 esey。只想检查随附数据可直接[用标准库独立复算](#用标准库独立复算)。

## 图表、参数和复算材料

| 实验与参数出处 | 输入与种子 | 随附指标 | 图表 |
|---|---|---|---|
| [列昂惕夫](leontief/SUMMARY.md#数据来源) · 1986 年重印本表 11-1 至 11-3、式 (11-5) | [投入系数、最终需求和排放率](leontief/theory.py) · 数量精度 2，世界种子 42，求解无抽样 | [15 项对照](leontief/data/summary.csv) · 按产品和指标比较 `paper`、`theory`、`ese` | [分部门排放](leontief/figures/emissions.svg) |
| [蛛网](cobweb/SUMMARY.md#为什么一次丰收会影响以后的价格) · 1938 年图 2、图 3 和第 272 页 | [情景参数](cobweb/theory.py) · 均衡量和均衡价均为 32,768，首期 33,280 件，种子 42，行情窗口一轮、无噪声 | [36 笔成交](cobweb/data/trades.csv) · 按 `case`、`premium`、`period` 查，`premium` 为 0 或 2，分别表示主实验和首价干预 | [蛛网](cobweb/figures/cobweb.svg) · [价格](cobweb/figures/prices.svg) · [交付](cobweb/figures/quantities.svg) · [振幅](cobweb/figures/amplitude.svg) · [干预](cobweb/figures/intervention.svg) |
| [零智能拍卖](zi/SUMMARY.md#为什么成交少了效率却提高了) · 1993 年表 2 对照结果，1994 年表 11.1 提供参数 | [逐件估值与成本](zi/SUMMARY.md#怎样组织拍卖) · A–D 四市场，每场买卖各 6 人，候选价为 1–200 的整数，ZI-U 和 ZI-C 共用种子 0–5 | [1,261 笔成交](zi/data/trades.csv) · 按 `market`、`group`、`seed` 关联 [48 场效率](zi/data/efficiency.csv)，`trade_no` 为场内序号 | [供需](zi/figures/supply-demand.svg) · [价格](zi/figures/prices.svg) · [效率](zi/figures/efficiency.svg) · [亏损](zi/figures/profits.svg) |
| [Scarf](scarf/SUMMARY.md#与文献的关系和限制) · [分组及正式参数](scarf/SPEC.md) | [场次清单](scarf/data/manifest.json) · 试探三套初价，步长 0.08，种子 42。拍卖每场 15 期，每期 100 轮，种子 0–9 | [试探与独立解](scarf/data/probe.csv) · [逐笔成交](scarf/data/trades.csv) · [期末账](scarf/data/holdings.csv) · [各期](scarf/data/periods.csv) · [分场](scarf/data/summary.csv) · [配对差](scarf/data/paired.csv) | [试探](scarf/figures/probe.svg) · [拍卖](scarf/figures/auction.svg) · [偏差](scarf/figures/deviation.svg) · [量与效用](scarf/figures/activity.svg) |

三张成交表都能追溯到交收流水。[运行实验](#在本地运行)后，从输出目录打开 `log_file` 所指文件，行号从 1 开始且包含两端。蛛网和零智能拍卖读 `first_line` 到 `last_line`。例如第一笔零智能拍卖对应 `A-ZI-U-0/moves.jsonl` 第 1–4 行。Scarf 同轮可成交多笔，按[两段行号](scarf/SUMMARY.md#怎样核对一条记录)分别查扣款和交货。仓库保留对照表和图，逐轮记录由本地运行生成。静态投入产出实验的两次求解保存在输出目录的 `records.json`。

### 用标准库独立复算

在仓库根目录用 Python 3.12 运行。四条命令都无需启动 ESE。Windows 下同样加监护前缀。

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

### 书店预留两本，读者会少收到几本？

把这个问题交给 AI 时，可以附上 [esey 使用者 Skill](../esey/skills/esey/SKILL.md) 和[示例](../esey/docs/quickstart.md)，明确要求两场实验只改变一项条件。

> 书店有 6 本书，读者要买 5 本，单价 3，运输一轮。比较全卖和预留 2 本。第 1 轮双方各挂一单，第 2 轮业务前暂停。分别报告成交量、暂停时读者已有的书、恢复后实收数量，指出每个数字来自哪里。

| 第 1 轮卖单 | 成交报告 | 第 2 轮开始前读者持有 | 第 2 轮交货流水 |
|---|---:|---:|---:|
| 挂出 6 本 | 5 本 | 0 本 | 5 本 |
| 挂出 4 本 | 4 本 | 0 本 | 4 本 |

卖单减少两本，读者只少收到一本，因为书店原本就多出一本。审阅代码时先看卖方能读到什么，再看统计时点。书店用自己的库存决定卖多少。宏只在第 2 轮业务前叫停，此时第 1 轮已经成交，书还在路上。等实验停稳后，才能在策略外用 `x.world` 查看读者的库存。

<details>
<summary>展开可运行的书店对照实验</summary>

把下方代码保存为仓库根目录的 `books.py`。选装 esey 后运行 `uv run --locked --extra esey python books.py`，Windows 下加 `python tools/limited_run.py` 前缀。本例用 Python 策略，世界和运行种子均为 42，税率为零。输出每行依次为成交、暂停时持有、最终实收。

```python esey
from pathlib import Path
from tempfile import TemporaryDirectory
from esey import Experiment, World

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"书": 3})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("书", delivery=1)
w.household(people_per_household=1, money=30)
w.enterprise("书店", products=[], stock={"书": 6}, money=0, wage=0)
reader = 3  # 唯一的家庭

def trial(reserve, log):
    x = Experiment(w)

    @x.decide(entity="书店")
    def sell(self, ctx):
        if ctx.tick == 1:
            self.sell("书", self.stock["书"] - reserve, price=3)

    @x.decide(entity=reader)
    def buy(self, ctx):
        if ctx.tick == 1:
            self.buy("书", 5, price=3)

    @x.market
    def clear(orders, ctx):
        orders.goods.match()

    @x.ese
    def inspect(ese, ctx):
        if ctx.tick == 2:
            ese.pause()

    before = x.run(2, runtime="hot", seed=42, reports=True, log=log)
    assert (before.status, before.ticks, before.tick) == ("paused", 1, 2)
    held = x.world[reader].stock["书"]
    after = x.resume()
    first, second = after.reports
    fill, = first.accepted
    assert (fill.price, fill.due_at) == (3, 2) and not second.accepted
    assert not list(after.deliveries("书", tick=1))
    got = sum(m["qty"] for m in after.deliveries("书", tick=2)
              if m["dst"][0] == reader)
    assert held == 0 and got == fill.quantity == min(5, 6 - reserve)
    return fill.quantity, held, got

with TemporaryDirectory() as folder:
    for reserve in (0, 2):
        print(*trial(reserve, Path(folder) / f"moves-{reserve}.jsonl"))
```

</details>
