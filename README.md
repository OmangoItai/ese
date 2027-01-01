# ese · Economic Simulation Engine · 经济模拟引擎

<p align="center">
  <img src="headup.png" width="640" alt="Marx and Hayek shaking hands · 马克思和哈耶克握手">
</p>

<h3 align="center">《<code>Decide</code> Is All You Need》</h3>

<p align="center">
  <strong>太伟大了！哈耶克和马克思胜利会师！</strong><br>
  将革命进行到底，剩下的由市场自动调节——你只需要编写策略函数！
</p>

<p align="center">
  <em>What a triumph! Hayek and Marx join forces!<br>
  Carry the revolution through to the end and let the market sort out the rest. All you need to write are the decision rules!</em>
</p>

<details name="ese-language">
<summary><kbd>简体中文</kbd></summary>

<a id="zh-cn"></a>

**ese 是用 Rust 构建的可编程经济引擎。** 和 NetLogo、Mesa 一样，ese 支持多主体建模（Agent-Based Modeling，ABM）。你用策略函数定义经济行为、政策与制度，ese 的专用内核负责调度、执行、结算和记账。

意大利央行和英格兰银行的研究人员参与开发了 [BeforeIT.jl](https://github.com/bancaditalia/BeforeIT.jl)，用多主体模型做经济预测。

**现在，你也能玩上各国央行的小玩意了！**

从家庭消费、企业生产，到政府税收与政策、银行信贷和社会资源分配，都由你决定。

用[标签（`label`）](#esey-zh)按产业、家庭或企业类型分组，组内可独立或集体决策，`entity` 指定的专属策略优先。

**同一个经济世界，可以拥有不同的未来。**

从[同一份存档](esey/docs/syntax.md#运行档分支)出发，一边继续市场竞价，另一边[切换到计划分配](ese/docs/design/kernel/kernel-tick.md#32-allocate-调度)。两边都要还旧债，在途的面粉也照常送达。

ese 支持[确定性执行](ese/docs/design/kernel/determinism.md)。策略、配置和外部输入不变，从同一存档重跑即可逐轮复现结果。

**esey 是基于 ese 的 Python 经济实验框架。** 它封装了买卖、生产等经济指令，大幅简化策略编写和实验搭建。ese 可以直接运行并热替换 Python 策略，也能把符合条件的策略编译成 Rust。

[50 万主体满载实测](PERFORMANCE.md)中，每轮挂 250 万单。手写 Rust 连跑 100 轮，平均 **8.29 秒/轮**，峰值物理内存 **2.04 GB**。另一次测试中，旧版内核连续运行了 **3,469 轮**。

## 一、策略函数

> 资本只有一种生活本能，这就是增殖自身，获取剩余价值……<br>
> ——卡尔·马克思，[《资本论》第一卷，第八章《工作日》](https://www.marxists.org/chinese/marx/capital/08.htm)

### 1.1 资本主义：最大利润

一家面包店每烤一个面包要用 3 元的面粉。只算面粉成本，卖 5 元、7 元还是 9 元最赚钱？

没订单或卖了不赚钱，就不开工。面粉不够就补货，够了就按订单生产。

```python
def make_bread(shop, orders, price, cost):
    if not orders or price <= cost:
        return
    missing = orders - shop.stock["面粉"]
    if missing > 0:
        shop.buy("面粉", missing, price=cost)
    else:
        shop.produce("烤面包", orders)
```

10 位顾客各想买一个面包。4 人预算 5 元，4 人预算 7 元，2 人预算 9 元。只要买得起就下单。

| 单价 | 售出 | 收入 | 面粉成本 | 利润 |
|---:|---:|---:|---:|---:|
| 5 元 | 10 个 | 50 元 | 30 元 | 20 元 |
| **7 元** | **6 个** | **42 元** | **18 元** | **24 元** |
| 9 元 | 2 个 | 18 元 | 6 元 | 12 元 |

**从 5 元涨到 7 元，少卖 4 个，反而多赚 4 元。** [第三章](#esey-zh)把面粉成本降到 1 元，再算一次。

### 1.2 共产主义：按需分配

编写按需分配的计划经济模型，比写上面的市场定价策略更考验经济学和数学功底。

下面的伪代码借鉴[保罗·科克肖特的经济计划方法](https://www.dcs.gla.ac.uk/~wpc/reports/plan_with_AIT.pdf)，先算需要多少面包，再看面粉够烤多少。

```py
def allocate(orders, plan, ctx):
    gi = ctx.gi  # 全局统计，含人口和库存
    need = gi.total("population")  # 每人需要 1 个面包
    flour = gi.total("inventory", good_id=FLOUR)
    loaves = min(need, flour)  # 一份面粉烤一个面包
    plan.bake(loaves)
    plan.distribute(loaves, per_person=1)
```

10 人需要 10 个面包。即使有 12 份面粉，也只烤 10 个，每人分 1 个，剩下 2 份面粉。

| 本例 | 市场经济 | 计划经济 |
|---|---|---|
| 目标 | 利润最大化 | 每人一个 |
| 生产 | 按订单烤 6 个 | 按计划烤 10 个 |
| 单价 | 店主定价 7 元 | 计划定价 5 元 |
| 得到面包的人 | 6 人 | **10 人** |
| 面包店利润 | **24 元** | 20 元 |

在 ese 里，你也可以[统一安排生产、分配、用工和信贷](esey/docs/syntax.md#自定义分配)。

**哈耶克和马克思终于可以在同一个世界里做实验了。**

<a id="三个经典模型的检验结果"></a>
<a id="四个经典模型的检验结果"></a>
<a id="research-zh"></a>

## 二、ese 经济学可信度

**ese 只是玩具吗——经典经济学实验的复现**

| 实验 | 模拟结果 | 验证的 ese 能力 |
|---|---|---|
| [蛛网定理](research/cobweb/SUMMARY.md)<br>Ezekiel（1938） | 复现价格波动缩小、持平和放大三种情形。**30 笔交易**的成交价和成交量与理论值的最大误差均为 **0**。 | 模拟价格波动 |
| [投入产出与污染排放](research/leontief/SUMMARY.md)<br>Leontief（1970） | 按原表数据和独立解核对小麦、布和排放量等 **15 项**，差额均为 **0**。 | 核算投入产出与排放 |
| [零智能双向拍卖](research/zi/SUMMARY.md)<br>Gode 与 Sunder（1993、1994） | 用 1994 年参数对照 1993 年表 2。允许亏本报价时，**4 个市场**的平均配置效率与原表一致（保留一位小数）。禁止时，最大偏差为 **1.36 个百分点**。 | 衡量市场配置效率 |
| [Scarf 交换经济](research/scarf/SUMMARY.md)<br>Scarf（1960）<br>Anderson 等（2004） | **9 条**试探价格路径均符合预测。改用自设规则竞价，预期收敛的 10 场中，只有 **1 场**的末五期比首五期更接近均衡。 | 追踪价格偏离均衡的幅度 |

以上误差只适用于表中的模型和参数。[研究目录](research/README.md) · [复现条件与差异](research/README.md#四项经典实验复现到了哪一步) · [用 Python 核对数据](research/README.md#用标准库独立复算)

<a id="esey-zh"></a>

## 三、esey——快捷框架

**esey**——*easy for ese*。用几行 Python 就能给一类企业写策略。你也可以跳过 esey，直接编写 ese 的经济指令。

<a id="run-bakery-zh"></a>

### 3.1 一条命令跑面包店实验

备好 [uv](https://docs.astral.sh/uv/getting-started/installation/)、[Python 3.12+、Rust 和链接器](ese/docs/quickstart.md#准备环境)，在仓库根目录运行[完整示例](esey/examples/bakery.py)。首次运行会安装依赖并编译内核。

```bash
uv run --locked --extra esey python esey/examples/bakery.py
```

**最佳售价 7 元，卖出 6 个，利润 24 元。** 把 `bakery.py` 里的 `FLOUR_COST` 从 3 改为 1，再跑同一条命令。最佳售价降到 **5 元**，利润升到 **40 元**。

### 3.2 自己写实验

示例中的 `world` 有幸福面包店、面粉厂和 10 位顾客。每个售价各建一场实验 `exp`。下面这段策略用 `label` 选一类店，用 `entity` 选一家店。

```python esey
from esey import Experiment

exp = Experiment(world)

@exp.decide(label="食品零售")
def retail(shop, ctx):
    bread = shop.stock["面包"]
    if bread:
        shop.sell("面包", bread, price=price)

@exp.decide(entity="幸福面包店")
def bakery(shop, ctx):
    if shop.stock["面包"]:
        retail(shop, ctx)
    else:
        make_bread(shop, orders, price, cost)
```

**专属策略优先。** 食品零售店默认各自卖现货。幸福面包店有货时沿用这条规则，缺货时还会按订单烤面包。

想让多家店一起决策，可以用 [`together=True`](esey/docs/syntax.md#指定主体与共同决策)。（这是你设想中的行业集体决策/合作社模式吗？）

下表假设所有面包店都贴有 `食品` 标签，每行是一个独立示例。

| 策略声明 | 含义 |
|---|---|
| `@exp.decide(entity="幸福面包店")` | 指定一家店 |
| `@exp.decide(label="食品")` | 所有面包店各自决策 |
| `@exp.decide(label="食品", together=True)` | 所有面包店共同决策 |
| `@exp.decide(label="食品", every=3)` | 每家面包店每三轮决策一次 |

在仓库根目录新建 `example.py`，先导入两个包。若跳过了 3.1，先用 `uv sync --locked --extra esey` 安装依赖。

```python esey
import ese
import esey
```

[创建实验](esey/docs/quickstart.md#改一条规则) `exp` 后，任选一种方式运行 100 轮。

| 运行方式 | 代码 | 适用场景 |
|---|---|---|
| 直接运行（Python） | `exp.run(100, runtime="hot")` | 修改和调试策略 |
| 编译运行（Rust） | `exp.run(100, runtime="compiled")` | 自动编译策略，适合大规模实验 |

两种方式都用下面的命令启动。`--no-sync` 复用已安装的环境。

```bash
uv run --no-sync example.py
```

<a id="自己改一次农场的反应"></a>

[esey 入门](esey/docs/quickstart.md) · [策略语法](esey/docs/syntax.md) · [农场生产策略](esey/docs/quickstart.md#自己改一次农场的反应) · [AI 编写实验指南](esey/skills/esey/SKILL.md)

<a id="总体架构"></a>
<a id="ese-zh"></a>

## 四、ese 架构

ese 可以独立使用，无需安装 esey。[快速开始](ese/docs/quickstart.md) · [使用手册](ese/docs/README.md) · [API](ese/docs/api.md) · [设计规格](ese/docs/design/README.md)

| 核心机制 | ese 如何运行模拟 |
|---|---|
| 主体决策 | 每个家庭和企业根据自己的账本、库存和可见行情做决定。 |
| 经济指令 | 策略发出买卖、借贷、雇佣、裁员或生产指令，内核检查资金、库存和人手是否足够。 |
| 资源分配 | 可以让市场撮合订单，也可以按你写的规则直接分配。 |
| 逐笔记账 | 分开记录在手和在途的钱与货，可逐笔核对收支和余额。 |
| 时间调度 | 按约定时间处理生产完工、交货、发薪和还款。 |
| 存档与分支 | 保存当前经济状态，从同一份存档换用不同策略继续模拟。 |
| 策略运行 | 调试时直接运行 Python，在两轮之间更换策略。支持编译的策略也能转成 Rust 原生程序。 |

### 4.1 总体架构

Loader 建立初始世界。你通过[八个策略入口](ese/docs/design/kernel/kernel-policy.md)组合经济规则。比如，保留面包店的定价策略和市场撮合规则，只改税率或银行的信贷审批标准。

![ese 总体架构，世界声明经 Loader 装载，两种策略运行方式共用同一内核](ese/docs/images/zh-CN/architecture.svg)

### 4.2 世界生成

[Loader](ese/docs/loader.md) 可以批量生成家庭和企业。一次声明 100 户，每户 3 人、存款 500 元，就得到 300 人、合计 5 万元存款。也可以从[四套社会模板](research/loader/README.md)开始。

![Loader 按批量声明生成家庭，核对人口和存款](ese/docs/images/zh-CN/loader.svg)

### 4.3 策略运行与编译

调试时，Python 策略可以在两轮之间替换。[编译器](ese/docs/compiler.md)能把支持的策略转成 Rust。两种运行方式共用同一套调度和结算规则。

![Python 直接运行策略或将策略编译为原生程序，两条路径都调用 Rust 内核](ese/docs/images/zh-CN/compiler.svg)

### 4.4 Rust 内核

[内核](ese/docs/design/kernel/kernel.md)按到期时间查找挂单，无需逐轮扫描全部订单。撤单后，[订单池](ese/docs/design/kernel/kernel-state.md#订单池与索引)可以复用空位，整页空了就释放。 [旧版 3,469 轮内存实测](ese/docs/images/zh-CN/stress-memory.svg)

![内核的策略接口、调度、校验、挂单、五类执行队列、账本、清算表、信息和存档](ese/docs/images/zh-CN/kernel.svg)

### 4.5 单轮调度

[每一轮](ese/docs/design/kernel/kernel-tick.md)先处理到期事项，再让互不依赖的主体并行决策。内核按固定顺序合并指令，线程完成的先后不影响账本。

| 分配机制 | 市场经济 `market` | 计划经济 `allocate` |
|---|---|---|
| 主体 | 自主报价 | 申报供需 |
| 分配 | 市场撮合订单 | 按计划调配 |
| 生产 | 企业决定产量 | 计划指定产量 |
| 价格 | 根据双方报价确定 | 计划指定单价 |

切换时清空挂单和预约挂撤单，五个队列中的指令可保留或取消。

![单轮从处理到期事项、决策、市场撮合或指定分配，到执行、交付和信息发布](ese/docs/images/zh-CN/tick.svg)

### 4.6 执行队列

借贷先于采购，交货和招工先于[生产](ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工)。面包店可以用刚借到的钱买面粉。开工时扣除原料，所需人手到完工时才释放。

![借贷、裁员、商品交易、雇佣和生产开工五类指令的先后依赖](ese/docs/images/zh-CN/queues.svg)

### 4.7 交易与交付

市场成交和计划分配共用一套账本。以[花 20 元买两个面包](ese/docs/quickstart.md#读账本)为例，第一轮政府收税 2 元，18 元和面包都在途中。第二轮店主收到 18 元，顾客收到面包。

![家庭付款、政府收税、商家收款与家庭收货的逐笔记录](ese/docs/images/zh-CN/economy.svg)

## 五、性能测试

**50 万个决策主体**包括 416,667 户家庭和 83,333 家企业。[每户 4 人](ese/docs/PLAN.md#r61-压测方案与验收标准)，每户独立决策。总人口约 **167 万**，相当于[纽约曼哈顿的人口规模](https://s-media.nyc.gov/agencies/dcp/assets/files/pdf/data-tools/population/population-estimates/new-york-city-population-estimates-and-trends-july-2026.pdf#page=26)。

想象一下，整个曼哈顿每天都发了疯似的生产、采购、借贷、还款——整套决策按每天一轮算，频率约为每月一轮的 **30 倍**。

**每轮共挂 250 万单。** 用手写 Rust 策略连续跑 100 轮，平均每轮 8.29 秒，峰值内存 2.04 GB。

### 5.1 满载测试条件

Windows 11 · Core i5-12600KF · 16 GiB 内存

[压测方案](ese/docs/PLAN.md#r61-压测方案与验收标准)设 5 万、50 万、500 万主体三档，本次实测后两档。每个主体每轮挂 **5 单**，商品买卖、资金借贷各两单，再加一单求职或招聘。企业每轮还要生产。

- **编译运行**　将[手写的 Rust 策略](ese/kernel/examples/r6/strategy.rs)编译成原生程序，直接调用 ese 内核。
- **直接运行**　通过 esey 执行 [Python 策略](tools/benchmarks/r6/r6_esey_policy.py)，无需预先编译策略。

### 5.2 50 万主体 · 编译运行（手写 Rust）

实测 100 轮，平均 **8.29 秒/轮**，峰值内存 **2.04 GB**。按此速度，3,650 轮约需 **8 小时 25 分钟**。

![前 100 轮实测与 3,650 轮估算，平均每轮 8.29 秒，稳定后轮末内存约 1.74 GB](ese/docs/images/zh-CN/stress-endurance.svg)

另一次长期测试使用旧版内核，实际跑了 3,469 轮。对比最初和最后各 500 轮，平均物理内存增加 4 MB，平均私有提交量增加 91 MB。图中的虚线是估算值。

![旧版编译运行 3,469 轮，首尾各 500 轮的平均物理内存增加 4 MB，平均私有提交量增加 91 MB。虚线估算至第 3,650 轮](ese/docs/images/zh-CN/stress-memory.svg)

<a id="speed-zh"></a>

### 5.3 50 万主体 · 手写 Rust 与 esey 直接运行 Python

前 5 轮合计，手写 Rust 策略耗时 **40.5 秒**，esey 直接运行 Python 策略耗时 **28 分 53 秒**。两场使用同版内核，部分时段并行。

平均每轮耗时分别为 8.10 秒和 346.68 秒，相差约 **43 倍**。这组压测没有测量同一份 Python 策略经 ese 编译后的加速比。

![前 5 轮平均耗时，编译运行 8.10 秒，直接运行 346.68 秒。平均轮末内存分别为 1.40 GB 和 2.44 GB](ese/docs/images/zh-CN/stress-runtime.svg)

### 5.4 500 万主体 · 编译运行（手写 Rust）

进程峰值内存 **9.63 GB**。运行 **39.2 秒**后，系统可用内存低于 [500 MiB 保护线](ese/docs/PLAN.md#r61-定轮三场启动记录)，监护程序在首轮挂单时中止测试。

![进程内存从载入世界后的 1.57 GB 增至首轮前的 3.67 GB，全程峰值 9.63 GB](ese/docs/images/zh-CN/stress-capacity.svg)

### 5.5 面包店示例 · 10 位顾客

**试完三个售价约需半秒。** 在已装好依赖的 Windows 环境中启动 [bakery.py](esey/examples/bakery.py) 7 次，从 Python 启动到进程退出，耗时中位数为 0.50 秒。首次安装和构建另计。

[面包店运行命令](#run-bakery-zh) · [完整压测报告](PERFORMANCE.md) · [研究实验开销](research/EVALUATION.md) · [开发文档](AISTART.md)

项目原创代码采用 [MIT 许可证](LICENSE)。第三方材料遵循各自的许可条款。

</details>

<details name="ese-language" open>
<summary><kbd>English</kbd></summary>

**ese is a programmable economic simulation engine written in Rust.** Like NetLogo and Mesa, ese supports agent-based modeling (ABM). You write functions to define economic behavior, policies and institutions. A dedicated economic kernel schedules and executes actions, settles trades and keeps the books.

Researchers at the Bank of Italy and the Bank of England helped develop [BeforeIT.jl](https://github.com/bancaditalia/BeforeIT.jl), which uses agent-based models for economic forecasting.

**Now you get to play with the same kind of toys central bankers do!**

Your functions govern household spending, production, taxes, government policy, bank lending and resource allocation.

Use [`label`](#try-esey) to group households and firms by type or industry. Members can decide separately or together. A policy assigned with `entity` takes precedence.

**One economy can have more than one future.**

From [one snapshot](esey/docs/syntax.md#运行档分支), keep market bidding in one run and [switch to central planning](ese/docs/design/kernel/kernel-tick.md#32-allocate-调度) in another. In both, old debts still come due and flour in transit still arrives.

[Deterministic execution](ese/docs/design/kernel/determinism.md) lets you reproduce each step from the same snapshot with unchanged policies, settings and external inputs.

**esey is a Python framework for economic experiments on ese.** Simple commands for trade and production make it easier to write policies and set up experiments. Run Python policies directly with hot swapping or compile supported policies to Rust.

[500,000 participants](PERFORMANCE.md) placed 2.5 million orders per step. Handwritten Rust averaged **8.29 seconds per step** over 100 steps and peaked at **2.04 GB** of physical memory. A separate test on an earlier build ran for **3,469 consecutive steps**.

## 1. Decision functions

> Capital has one single life impulse, the tendency to create value and surplus-value…<br>
> — Karl Marx, [*Capital*, Volume I, Chapter 10, “The Working Day”](https://www.marxists.org/archive/marx/works/1867-c1/ch10.htm)

### 1.1 Capitalism: Maximizing profit

A bakery spends 3 on flour per loaf. Assume flour is the only cost. Which price earns the most profit — 5, 7 or 9?

Skip production if there are no orders or no profit. Buy any missing flour, then bake to order.

```python
def make_bread(shop, orders, price, cost):
    if not orders or price <= cost:
        return
    missing = orders - shop.stock["Flour"]
    if missing > 0:
        shop.buy("Flour", missing, price=cost)
    else:
        shop.produce("Bake bread", orders)
```

Ten customers each want one loaf. Four can spend 5, four can spend 7 and two can spend 9. Each orders if the price fits their budget.

| Price | Loaves sold | Revenue | Flour cost | Profit |
|---:|---:|---:|---:|---:|
| 5 | 10 | 50 | 30 | 20 |
| **7** | **6** | **42** | **18** | **24** |
| 9 | 2 | 18 | 6 | 12 |

**Raising the price from 5 to 7 cuts sales by four loaves but increases profit by four.** [Section 3](#try-esey) repeats the experiment with the same customers and a flour cost of 1.

### 1.2 Communism: Distribution according to need

Modeling a planned economy that distributes goods according to need takes more economics and math than writing the market pricing rule above.

This pseudocode borrows an idea from [Paul Cockshott’s work on economic planning](https://www.dcs.gla.ac.uk/~wpc/reports/plan_with_AIT.pdf). First work out how much bread people need, then check how much the available flour can make.

```py
def allocate(orders, plan, ctx):
    gi = ctx.gi  # Global statistics on population and stocks
    need = gi.total("population")  # One loaf per person
    flour = gi.total("inventory", good_id=FLOUR)
    loaves = min(need, flour)  # One unit of flour per loaf
    plan.bake(loaves)
    plan.distribute(loaves, per_person=1)
```

Ten people need ten loaves. Even with 12 units of flour, the bakery makes just ten loaves, one per person, leaving two units of flour.

| In this example | Market economy | Planned economy |
|---|---|---|
| Goal | Maximize profit | One loaf per customer |
| Production | 6 loaves to fill orders | 10 loaves to meet the plan |
| Price | Owner sets 7 | Plan sets 5 |
| Customers who get bread | 6 | **10** |
| Bakery profit | **24** | 20 |

With ese, you can [plan production, distribution, hiring and lending centrally](esey/docs/syntax.md#自定义分配).

**Hayek and Marx can finally run experiments in the same world.**

<a id="three-classic-models-tested-in-ese"></a>
<a id="four-classic-models-tested-in-ese"></a>
<a id="research-results"></a>

## 2. How credible are ese’s economic simulations?

**Is ese just a toy? Replicating classic economics experiments**

| Experiment | Simulation results | ese capability tested |
|---|---|---|
| [Cobweb theorem](research/cobweb/SUMMARY.md)<br>Ezekiel (1938) | Price swings shrank, held steady or grew. Across **30 trades**, the maximum error against theory was **zero** for both prices and quantities. | Model price cycles |
| [Input–output analysis and emissions](research/leontief/SUMMARY.md)<br>Leontief (1970) | All **15 checks** on wheat, cloth and emissions matched the published data and an independent solution with **zero** discrepancy. | Track inputs, outputs and emissions |
| [Zero-intelligence auctions](research/zi/SUMMARY.md)<br>Gode and Sunder (1993, 1994) | Using the 1994 parameters, average efficiency matched the 1993 paper’s Table 2 to one decimal place in **all four markets** allowing loss-making offers. Banning those offers gave a maximum gap of **1.36 percentage points**. | Measure market efficiency |
| [Scarf exchange economy](research/scarf/SUMMARY.md)<br>Scarf (1960)<br>Anderson et al. (2004) | All **nine** price paths without trades followed theory. Under our bidding rules, only **1 of 10** auctions expected to converge was closer to equilibrium in the last five periods than in the first five. | Track deviations from equilibrium |

These comparisons apply to the specified models and parameters. [Research reports in Chinese](research/README.md) · [Scope and differences from the papers](research/README.md#四项经典实验复现到了哪一步) · [Check the tables with Python](research/README.md#用标准库独立复算)

<a id="try-esey"></a>

## 3. esey — A quick-start framework

**esey** stands for *easy for ese*. A few lines of Python can define a policy for a whole industry. You can also skip esey and write ese’s economic instructions directly.

<a id="run-bakery-en"></a>

### 3.1 Run the bakery experiment with one command

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), [Python 3.12+, Rust and a linker](ese/docs/quickstart.md#准备环境). Run the [example](esey/examples/bakery.py) from the repository root. The first run installs dependencies and builds the kernel.

```bash
uv run --locked --extra esey python esey/examples/bakery.py --en
```

**At the best price of 7, the bakery sells six loaves for a profit of 24.** Change `FLOUR_COST` from 3 to 1 in `bakery.py` and rerun. The best price falls to **5** and profit rises to **40**.

### 3.2 Write your own experiment

The example’s `world` includes Happy Bakery, a flour mill and ten customers. Create one experiment, `exp`, per price. Use `label` for a group of shops and `entity` for one shop.

```python esey
from esey import Experiment

exp = Experiment(world)

@exp.decide(label="Food Retail")
def retail(shop, ctx):
    bread = shop.stock["Bread"]
    if bread:
        shop.sell("Bread", bread, price=price)

@exp.decide(entity="Happy Bakery")
def bakery(shop, ctx):
    if shop.stock["Bread"]:
        retail(shop, ctx)
    else:
        make_bread(shop, orders, price, cost)
```

**A shop’s own policy takes precedence.** By default, each food retailer sells what it has in stock. Happy Bakery follows that rule when it has bread and bakes to order when it runs out.

Use [`together=True`](esey/docs/syntax.md#指定主体与共同决策) to make decisions for a group of shops at once. (Is this how you’d model collective decision-making across an industry or within a cooperative?)

Here, every bakery has the `Food` label. Each row is a separate example.

| Policy declaration | What it means |
|---|---|
| `@exp.decide(entity="Happy Bakery")` | Select one shop. |
| `@exp.decide(label="Food")` | Each bakery decides independently. |
| `@exp.decide(label="Food", together=True)` | All bakeries decide as a group. |
| `@exp.decide(label="Food", every=3)` | Each bakery decides once every three steps. |

If you skipped section 3.1, run `uv sync --locked --extra esey` first. Create `example.py` in the repository root and import both packages.

```python esey
import ese
import esey
```

After [setting up your experiment](esey/docs/quickstart.md#改一条规则) `exp`, choose a mode to run 100 ticks.

| Mode | Code | When to use it |
|---|---|---|
| Direct (Python) | `exp.run(100, runtime="hot")` | Develop and debug policies |
| Compiled (Rust) | `exp.run(100, runtime="compiled")` | Automatically compile policies to native code for large experiments |

Use the same command for either mode. `--no-sync` reuses the installed environment.

```bash
uv run --no-sync example.py
```

<a id="change-the-farms-response"></a>

[esey quick start](esey/docs/quickstart.md) · [Policy syntax](esey/docs/syntax.md) · [Farm production policy](esey/docs/quickstart.md#自己改一次农场的反应) · [Guide for AI assistants](esey/skills/esey/SKILL.md)

<a id="architecture"></a>
<a id="inside-ese"></a>

## 4. ese architecture

ese also runs independently of esey. [Quick start](ese/docs/quickstart.md) · [Manual](ese/docs/README.md) · [API](ese/docs/api.md) · [Design](ese/docs/design/README.md)

| Core mechanism | What ese does |
|---|---|
| Individual decisions | Households and firms act on their own accounts, inventories and available market information. |
| Economic instructions | The kernel checks cash, inventory and staffing as it processes trades, loans, hiring, layoffs and production orders. |
| Resource allocation | Match orders in a market or assign resources with your own rules. |
| Accounting | Track cash and goods on hand and in transit separately. Reconcile each transaction with account balances. |
| Scheduling | Process production completions, deliveries, payroll and repayments when due. |
| Saved states | Save the economy and test alternative policies from the same starting point. |
| Policy execution | Swap Python policies between steps or compile supported policies into native Rust programs. |

### 4.1 System overview

The loader builds the initial economy. You can combine rules through [eight policy hooks](ese/docs/design/kernel/kernel-policy.md). Keep the bakery’s pricing and the market’s matching rules, for example, and change only the tax rate or the bank’s lending criteria.

![The loader builds the initial economy. Two policy runtimes share a single kernel.](ese/docs/images/en/architecture.svg)

### 4.2 Building the economy

The [loader](ese/docs/loader.md) creates households and firms in batches. A single declaration of 100 households with three people and 500 in savings each gives a population of 300 with 50,000 in total savings. ese also includes [four model economies](research/loader/README.md).

![The loader expands the household declaration and checks population and savings totals](ese/docs/images/en/loader.svg)

### 4.3 Running and compiling policies

Swap Python policies between steps or use the [compiler](ese/docs/compiler.md) to translate supported policies to Rust. Both paths share the same scheduling and settlement rules.

![Policies run through the Python driver or a native program built from generated Rust](ese/docs/images/en/compiler.svg)

### 4.4 Rust kernel

The [kernel](ese/docs/design/kernel/kernel.md) looks up expiring orders by step, avoiding a scan of all open orders. The [order pool](ese/docs/design/kernel/kernel-state.md#订单池与索引) reuses slots after cancellations and releases empty pages. [Memory over 3,469 steps on an earlier build](ese/docs/images/en/stress-memory.svg)

![Policy interfaces, scheduling, validation, orders, five execution queues, the ledger, settlement, published information and snapshots](ese/docs/images/en/kernel.svg)

### 4.5 A simulation step

[Each step](ese/docs/design/kernel/kernel-tick.md) starts with events that are due. Independent participants then make decisions in parallel. The kernel merges instructions in a fixed order, so thread timing cannot change the accounts.

| Mechanism | Market economy `market` | Planned economy `allocate` |
|---|---|---|
| Participants | Submit bids and offers | Report supply and demand |
| Allocation | The market matches orders | The plan assigns resources |
| Production | Firms choose output | The plan sets output |
| Prices | Set by matching bids and offers | Set by the plan |

Switching modes clears open orders and scheduled requests to place or cancel orders. You choose whether to keep pending instructions in the five queues.

![A step from due events and decisions through allocation, execution, delivery and publication](ese/docs/images/en/tick.svg)

### 4.6 Execution queues

Loans precede purchases, and deliveries and hiring precede [production](ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工). The bakery can buy flour with money it just borrowed. Baking consumes flour at the start and ties up any workers it needs until the batch is done.

![How loans, layoffs, goods trades, hiring and production depend on one another](ese/docs/images/en/queues.svg)

### 4.7 Payments and deliveries

Market trades and planned allocations follow the same accounting rules. When a household [buys two loaves for 20](ese/docs/quickstart.md#读账本), the government takes 2 in tax. The remaining 18 and the bread stay in transit until the bakery gets paid and the household gets its bread in the next step.

![The household pays, the government collects tax, and the bakery and household receive their deliveries](ese/docs/images/en/economy.svg)

## 5. Performance tests

Each of the 416,667 households and 83,333 firms counts as one decision-maker, **500,000 in all**. With [four people per household](ese/docs/PLAN.md#r61-压测方案与验收标准), that’s **about 1.67 million people**, roughly [Manhattan’s population](https://s-media.nyc.gov/agencies/dcp/assets/files/pdf/data-tools/population/population-estimates/new-york-city-population-estimates-and-trends-july-2026.pdf#page=26).

Picture all of Manhattan producing goods, buying supplies, borrowing, lending and repaying loans like mad, repeating the whole cycle every simulated day — **about 30 times as often** as on a monthly schedule.

**Participants placed 2.5 million orders per step.** A handwritten Rust policy averaged 8.29 seconds per step across 100 steps, with peak memory of 2.04 GB.

### 5.1 Test conditions

Windows 11 · Core i5-12600KF · 16 GiB RAM

The [benchmark plan](ese/docs/PLAN.md#r61-压测方案与验收标准) specifies 50,000, 500,000 and 5 million participants. The tests below cover the two larger sizes. Every participant places **five orders per step** to buy and sell goods, borrow and lend money, and offer labor or hire workers. Firms also produce goods.

- **Native Rust** uses a [handwritten Rust policy](ese/kernel/examples/r6/strategy.rs) compiled into a program that calls the ese kernel directly.
- **Python** runs a [Python policy](tools/benchmarks/r6/r6_esey_policy.py) through esey without compiling the policy first.

### 5.2 500,000 participants · Native Rust

Across 100 measured steps, the mean was **8.29 seconds per step** and peak memory was **2.04 GB**. At this rate, 3,650 steps would take about **8 hours 25 minutes**.

![100 measured steps and a projection to step 3,650. Memory at the end of a step settled near 1.74 GB.](ese/docs/images/en/stress-endurance.svg)

An earlier build ran for 3,469 steps. From the first 500 steps to the last 500, mean working set rose 4 MB and mean private committed memory rose 91 MB. Dashed lines show projections.

![Long-run process memory over 3,469 measured steps, with the last 181 steps projected](ese/docs/images/en/stress-memory.svg)

<a id="speed-en"></a>

### 5.3 500,000 participants · Handwritten Rust and Python through esey

The first five steps took **40.5 seconds** in Rust and **28 minutes 53 seconds** in Python. Both runs used the same kernel version and overlapped for part of the test.

The two policies averaged 8.10 and 346.68 seconds per step, a **43×** difference. This benchmark did not measure the speedup from compiling the same Python policy with ese.

![The average step took 8.10 seconds in Rust and 346.68 seconds in Python, with mean end-of-step memory of 1.40 GB and 2.44 GB](ese/docs/images/en/stress-runtime.svg)

### 5.4 5 million participants · Native Rust

The process peaked at **9.63 GB**. After **39.2 seconds**, available system memory dropped below the [500 MiB guard threshold](ese/docs/PLAN.md#r61-定轮三场启动记录). The guard stopped the test during order placement in the first step.

![Memory grew from 1.57 GB after loading to 3.67 GB before step one and peaked at 9.63 GB](ese/docs/images/en/stress-capacity.svg)

### 5.5 Bakery example · Ten customers

**Testing all three prices took about half a second.** Over seven launches of [bakery.py](esey/examples/bakery.py) on Windows with dependencies installed, the median time from Python startup to exit was 0.50 seconds. Initial setup and compilation are separate.

[Run the bakery](#run-bakery-en) · [Full benchmark report](PERFORMANCE.md) · [Research runtimes](research/EVALUATION.md) · [Developer guide](AISTART.md)

The project’s original code is licensed under the [MIT License](LICENSE). Third-party materials retain their own terms.

</details>
