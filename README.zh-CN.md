# ESE 经济模拟引擎

[English](README.md) · **简体中文**

## 投入产出平衡，工厂为什么还会缺钢？

两份生产计划从相同的库存起步，都排了六批生产，期末都剩下 750 份钢材。只把首批钢材的到货时间推迟一轮，第二批生产还能按时开工吗？

## 四套社会模板的研究结果

**晚到一轮，第 6 轮就缺 750 份钢材。** 工业社会有 1,000 户家庭、100 家企业。第 6 轮到货时，机械厂和日用品厂先收货再领料，刚好够用。改到第 7 轮到货，第 6 轮领料时就会出现缺口。迟到的钢材能补平计划账，所以仅查期末库存会漏掉这次短缺。

| 首批到货 | 第 6 轮缺口 | 期末在手 | 与期末目标的差额 |
|---|---:|---:|---:|
| 第 6 轮 | 0 | 750 | 0 |
| 第 7 轮 | 750 | 750 | 0 |

四套模板还回答了另一个问题。每户每五轮的最终使用都按初始价计为 30，为什么小型社会的户均总产值是 45，现代工业社会却有 83.5？芯片进入电路板，电路板又进入家电。逐道工序汇总时，每一层中间品都会计入总产值。

![四套社会的户均总产值依次为 45、54.6、55.55、83.5，扣除中间投入后均为 30](research/loader/figures/per-household.svg)

[研究报告](research/loader/README.md)核对四套构造的期初资源和第 1–30 轮的给定计划。各模板的消费篮子不同，参数也未经现实数据校准。结果不能用于比较生活水平，实际成交和短缺后的停工、补产还要另做策略实验。

<a id="三个经典模型的检验结果"></a>

## 四个经典模型的检验结果

| 实验与复算 | 对照依据 | ESE 结果 |
|---|---|---|
| [列昂惕夫投入产出](research/leontief/SUMMARY.md) · [复算](research/leontief/SUMMARY.md#复算方法) | 两部门年度物量表与独立方程解 | 小麦 100 蒲式耳、布 50 码、未治理排放 60 克。[15 项指标](research/leontief/data/summary.csv)差额均为零 |
| [蛛网定理](research/cobweb/SUMMARY.md) · [复算](research/cobweb/SUMMARY.md#复算方法) | 一期生产时滞，三组自设供给系数，理论递推十期 | [30 笔主实验成交](research/cobweb/data/trades.csv)的量价误差均为零。另将首价提高 2，次期交付分别增加 1、2、3 件 |
| [零智能双向拍卖](research/zi/SUMMARY.md) · [复算](research/zi/SUMMARY.md#复算方法) | 四个市场、六个种子，逐笔重演 [48 场拍卖](research/zi/data/efficiency.csv) | 允许亏本和禁止亏本两组的平均配置效率分别为 **76.39%** 和 **99.46%** |
| [Scarf 交换经济](research/scarf/SUMMARY.md) · [复算](research/scarf/SUMMARY.md#复算方法) | 各机制内只轮换初始禀赋，[9 场试探与 30 场拍卖](research/scarf/data/summary.csv) | 9 场试探均符合预测。拍卖中，两个循环组的 20 场净旋转方向全部相符，19 场绕满一圈。理论收敛组仅 1/10 场末五期比首五期更接近均衡 |

零智能拍卖每轮重新抽价，直到没有可行交易。原论文采用固定时限，以上效率只适用于本次市场与停止条件。Scarf 拍卖使用自设的家庭报价规则，450 期共 38,580 笔成交，不能据此推断真人行为。[复现范围](research/README.md#四项经典实验复现到了哪一步) · [图表与独立复算](research/README.md#图表参数和复算材料)

### 同一场拍卖的两种运行方式

零智能拍卖市场 D、禁止亏本组、种子 1。两端共用初始世界和预先抽好的报价输入，各跑 224,429 轮，18 笔成交的 72 条交收流水逐条一致。

| 策略 | 构建 | 运行 | 合计 |
|---|---:|---:|---:|
| Python 热替换 | 无需单独构建 | 153.200 秒 | 153.200 秒 |
| Rust 原生 Release | 67.947 秒 | 55.476 秒 | 123.423 秒 |

仅计运行，Python 用时为原生的 **2.76 倍**。在 Windows 11、i5-12600KF、Python 3.12.11、rustc 1.87.0 上各测一次。保留交收日志，关闭逐轮哈希和详细报告。该场成交稀疏，耗时比只代表这次测量。[原始计时](research/zi/data/benchmark.json) · [计时范围与复测方法](research/EVALUATION.md#同一场拍卖要跑多久)

## 引擎能做什么

- [构建世界](ese/docs/loader.md)，声明家庭、企业、银行与政府，设置生产配方、工资、库存和运输时间。
- [编写策略](ese/docs/examples.md)，让主体分别或共同决策，选择 `market` 或 `allocate` 内核模式。[跟踪一笔买卖](ese/docs/quickstart.md)，看税款、货款和商品何时到账。
- [对照实验](ese/docs/SPEC.md#4-对照实验)，用多组种子比较策略，从存档另开分支，用流水核对账本。可以在轮间热替换 Python 策略，也能把支持的策略[编译为原生程序](ese/docs/compiler.md)。
- 在 Python 和原生程序中[暂停运行](ese/docs/examples.md#暂停编辑和原地继续)，批量查看或修改状态，校验通过后在同一实例继续。

## 运行钢材实验

准备 Python 3.12 及以上版本、uv、带 Cargo 的 Rust 工具链和平台链接器。在仓库根目录执行以下命令。第一条构建 Rust 扩展，第二条在临时目录直接运行下方示例。

```bash
uv sync --locked
uv run --locked python tools/check_docs.py --examples README.zh-CN.md
```

要修改参数，可把代码保存为仓库根目录的 `steel.py`，运行 `uv run --locked python steel.py`。库存事件使用定点存储整数，期末在手量已经换算为实物单位。

```python
from fractions import Fraction
from ese.loader import World

def steel(arrival):
    draft = World.preset("industrial", version=1, seed=42, precision=2,
                         rate_precision=6, first_steel_arrival=arrival)
    world = draft.build()
    a = draft.analyze()
    assert a.source == "generated" and a.fingerprint == world.fingerprint
    good = next(i for i, row in a.input_output.items() if row.name == "钢材")
    low = min(q for t, i, q in a.industry.inventory if t == 6 and i == good)
    gap = Fraction(max(0, -low), 10**a.precision)
    row = a.input_output[good]
    assert row.balance_error == 0
    return gap, row.on_hand

for arrival in (6, 7):
    gap, closing = steel(arrival)
    print(arrival, gap, closing)
    assert (gap, closing) == ((0, 750) if arrival == 6 else (750, 750))
```

每行依次为首批到货轮次、第 6 轮缺口和期末在手量。

```text
6 0 750
7 750 750
```

运行 `uv run --locked python research/loader/reproduce.py` 可从四套正式模板复算[全部十张表和五张图](research/loader/README.md#6-数据来源与复算)。

## 总体架构

[Loader](ese/docs/design/loader/loader.md) 把声明转换为初始世界。Python 驱动和[编译后的原生程序](ese/docs/design/compiler/compiler.md)共用同一套 [Rust 内核](ese/docs/design/kernel/kernel.md)。内核校验指令、调度任务、执行记账并发布下一轮可读的信息。

逐轮报告和状态哈希可分别开关，Debug 构建默认开启，Release 构建默认关闭。运行中出错时，引擎会报告轮次、阶段和原因并停止。可从[有效存档](ese/docs/SPEC.md#中断另存与分支续跑)新建实例续跑。

![世界声明与策略经装载、热替换或编译后进入 Rust 内核](ese/docs/images/zh-CN/architecture.svg)

[世界生成](ese/docs/images/zh-CN/loader.svg) · [商品买卖](ese/docs/images/zh-CN/economy.svg) · [编译过程](ese/docs/images/zh-CN/compiler.svg) · [内核模块](ese/docs/images/zh-CN/kernel.svg) · [单轮调度](ese/docs/images/zh-CN/tick.svg) · [队列依赖](ese/docs/images/zh-CN/queues.svg)

## 项目入口

| 目的 | 入口 |
|---|---|
| 复算研究 | [经济学实验与运行方法](research/README.md) · [社会模板复算程序](research/loader/reproduce.py) |
| 使用引擎 | [快速开始](ese/docs/quickstart.md) · [手册](ese/docs/README.md) · [API 速查](ese/docs/api.md) |
| 理解规则 | [设计规格](ese/docs/design/README.md) · [验收算例](ese/docs/design/ACCEPTANCE.md) |
| 参与开发 | [开发入口](AISTART.md) · [任务单](ese/docs/PLAN.md) · [验收工具](tools/README.md) |
