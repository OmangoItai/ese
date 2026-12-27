# ESE · Economic Simulation Engine · 经济模拟引擎

大家好才是真的好

![两位穿西装的男士在街头微笑握手](headup.png)

<details name="ese-language">
<summary><kbd>简体中文</kbd></summary>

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

## 引擎能做什么

- [构建世界](docs/loader.md)，声明家庭、企业、银行与政府，设置生产配方、工资、库存和运输时间。
- [编写策略](docs/examples.md)，让主体分别或共同决策，选择市场撮合或中央计划。[跟踪一笔买卖](docs/quickstart.md)，看税款、货款和商品何时到账。
- [对照实验](docs/SPEC.md#4-对照实验)，用多组种子比较策略，从存档另开分支，用流水核对账本。可以在轮间热替换 Python 策略，也能把支持的策略[编译为原生程序](docs/compiler.md)。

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

[Loader](docs/design/loader/loader.md) 把声明转换为初始世界。Python 驱动和[编译后的原生程序](docs/design/compiler/compiler.md)共用同一套 [Rust 内核](docs/design/kernel/kernel.md)。内核校验指令、调度任务、执行记账并发布下一轮可读的信息。

![世界声明与策略经装载、热替换或编译后进入 Rust 内核](docs/images/zh-CN/architecture.svg)

[世界生成](docs/images/zh-CN/loader.svg) · [商品买卖](docs/images/zh-CN/economy.svg) · [编译过程](docs/images/zh-CN/compiler.svg) · [内核模块](docs/images/zh-CN/kernel.svg) · [单轮调度](docs/images/zh-CN/tick.svg) · [队列依赖](docs/images/zh-CN/queues.svg)

## 项目入口

| 目的 | 入口 |
|---|---|
| 复算研究 | [经济学实验与运行方法](research/README.md) · [社会模板复算程序](research/loader/reproduce.py) |
| 使用引擎 | [快速开始](docs/quickstart.md) · [手册](docs/README.md) · [API 速查](docs/api.md) |
| 理解规则 | [设计规格](docs/design/README.md) · [验收算例](docs/design/ACCEPTANCE.md) |
| 参与开发 | [开发入口](docs/AISTART.md) · [任务单](docs/PLAN.md) · [验收工具](tools/README.md) |

</details>

<details name="ese-language" open>
<summary><kbd>English</kbd></summary>

## Can a factory run out of steel when the accounts balance?

Two production plans start with the same inventories and end with 750 units of steel. Both cover six production cycles. The only change is the arrival time of the first shipment. Can the factories start their second batch on time?

## What the experiment shows

**A one-tick delay leaves a shortfall of 750 units.** In the industrial model, deliveries scheduled for tick 6 arrive before the factories draw their inputs. Moving that shipment to tick 7 leaves the machinery and household goods factories short on tick 6. The later delivery restores the planned balance, so the closing inventory alone hides the shortage.

| First arrival | Steel shortfall on tick 6 | Closing stock | Deviation from target |
|---|---:|---:|---:|
| Tick 6 | 0 | 750 | 0 |
| Tick 7 | 750 | 750 | 0 |

A second comparison holds final use at 30 per household per five-tick cycle. Gross output includes intermediate goods at each production stage. That explains the difference between the four totals below.

| Model and production network | Households | Firms | Intermediate inputs | Final use | Gross output |
|---|---:|---:|---:|---:|---:|
| [Small](research/loader/figures/small.svg) | 2 | 2 | 15 | 30 | 45 |
| [Agrarian](research/loader/figures/agrarian.svg) | 100 | 20 | 24.60 | 30 | 54.60 |
| [Industrial](research/loader/figures/industrial.svg) | 1,000 | 100 | 25.55 | 30 | 55.55 |
| [Modern industrial](research/loader/figures/modern-industrial.svg) | 10,000 | 1,000 | 53.50 | 30 | 83.50 |

The three monetary columns use each model’s initial prices per household per cycle. These synthetic economies have different consumption baskets. The [study](research/loader/README.md) checks resources against a fixed schedule over ticks 1–30. It makes no predictions about actual trades, welfare or how firms would respond to shortages.

## What you can model

- [Build a world](docs/loader.md) with households, firms, a bank and a government. Set production recipes, wages, initial stocks and delivery times.
- [Write policies](docs/examples.md) for individual agents, groups, a market or a central planner. Follow a [payment through tax and delivery](docs/quickstart.md).
- [Compare strategies](docs/SPEC.md#4-对照实验) across seeds, branch from a saved state and reconcile transactions with the ledger. Change Python policies between ticks or [compile supported strategies](docs/compiler.md) into a native executable.

## Run the steel experiment

From the repository root, use Python 3.12+, uv, Rust with Cargo and a platform linker. The first command builds the Rust extension. The second runs the example below in a temporary directory.

```bash
uv sync --locked
uv run --locked python tools/check_docs.py --examples README.md
```

To change the experiment, save this block as `steel.py` in the repository root and run `uv run --locked python steel.py`. The template uses `钢材` for steel. Inventory events use scaled integers, while the closing balance is already in physical units.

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

Each row gives the arrival tick, the shortage on tick 6 and the closing stock.

```text
6 0 750
7 750 750
```

Run `uv run --locked python research/loader/reproduce.py` to verify [all ten tables and five figures](research/loader/README.md#6-数据来源与复算) from the four templates.

## Architecture

The [Loader](docs/design/loader/loader.md) creates the initial world. The Python driver and the [native runtime](docs/design/compiler/compiler.md) feed policies into the same [Rust kernel](docs/design/kernel/kernel.md). The kernel checks instructions, schedules work, updates accounts and publishes the information available for the next tick.

![A simulation connects world declarations and policies to the Rust kernel through the loader and runtime](docs/images/en/architecture.svg)

[World generation](docs/images/en/loader.svg) · [Transaction](docs/images/en/economy.svg) · [Compiler](docs/images/en/compiler.svg) · [Kernel](docs/images/en/kernel.svg) · [Tick sequence](docs/images/en/tick.svg) · [Queue dependencies](docs/images/en/queues.svg)

## Explore the project

| Goal | Entry points |
|---|---|
| Reproduce the studies | [Economics experiments](research/README.md) · [Social template checks](research/loader/reproduce.py) |
| Run a simulation | [Quick start](docs/quickstart.md) · [Manual](docs/README.md) · [API](docs/api.md) |
| Understand the rules | [Design specifications](docs/design/README.md) · [Acceptance scenarios](docs/design/ACCEPTANCE.md) |
| Develop and test | [Developer guide](docs/AISTART.md) · [Roadmap](docs/PLAN.md) · [Verification tools](tools/README.md) |

The detailed guides and research reports are in Chinese.

</details>
