# ese 经济模拟引擎

<p align="center">
  <img src="headup.png" width="640" alt="马克思与哈耶克在街头握手">
</p>

<h3 align="center">《<code>Decide</code> Is All You Need》</h3>

<p align="center">
  <strong>太伟大了！哈耶克和马克思胜利会师！</strong><br>
  将革命进行到底，剩下的由市场自动调节——你只需要编写策略函数！
</p>

[English](README.md) · **简体中文**

**ese 是专为经济模拟打造的 Rust 引擎，支持市场经济和计划经济。** 你为家庭、企业、银行和政府编写策略函数，ese 执行交易和生产，逐笔记账。

ese 原生支持 Python 直接运行（可热替换）和 Rust 编译运行。[50 万主体压测](#speed-zh)中，手写 Rust 的速度约为 Python 直接运行的 **43 倍**。

**esey 是一款基于 ese 的 Python 经济实验框架。** 用普通的 Python 函数写出顾客怎么买、企业怎么定价，就能模拟交易，比较不同定价下的销量和利润。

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

ese 只是玩具吗？来看以下实验：

| 实验 | 模拟结果 | 验证的 ese 能力 |
|---|---|---|
| [蛛网定理](research/cobweb/SUMMARY.md)<br>Ezekiel（1938） | 复现价格波动缩小、持平和放大三种情形。**30 笔交易**的成交价和成交量与理论值的最大误差均为 **0**。 | 模拟价格波动 |
| [投入产出与污染排放](research/leontief/SUMMARY.md)<br>Leontief（1970） | 按原表数据和独立解核对小麦、布和排放量等 **15 项**，差额均为 **0**。 | 核算投入产出与排放 |
| [零智能双向拍卖](research/zi/SUMMARY.md)<br>Gode 与 Sunder（1993、1994） | 用 1994 年参数对照 1993 年表 2。允许亏本报价时，**4 个市场**的平均配置效率与原表一致（保留一位小数）。禁止时，最大偏差为 **1.36 个百分点**。 | 衡量市场配置效率 |
| [Scarf 交换经济](research/scarf/SUMMARY.md)<br>Scarf（1960）<br>Anderson 等（2004） | **9 条**试探价格路径均符合预测。改用自设规则竞价，预期收敛的 10 场中，只有 **1 场**的末五期比首五期更接近均衡。 | 追踪价格偏离均衡的幅度 |

以上误差只适用于表中的模型和参数。[研究目录](research/README.md) · [复现条件与差异](research/README.md#四项经典实验复现到了哪一步) · [用 Python 核对数据](research/README.md#用标准库独立复算)

<a id="esey-zh"></a>

## 三、esey——快捷的ese框架

不想用一条条经济指令编写 ese 程序？试试 **esey**——*easy for ese*。当然，你也可以跳过 esey，直接手写 ese 的经济指令。

### 3.1 把策略交给面包店

每个售价各跑一场实验。`world` 里已经有面包店、面粉厂和 10 位顾客。用 `Experiment(world)` 创建一场实验，命名为 `exp`，再用 `@exp.decide` 指定面包店的决策函数。

```python esey
from esey import Experiment

exp = Experiment(world)

@exp.decide(entity="面包店")
def bakery(shop, ctx):
    bread = shop.stock["面包"]
    if bread:
        shop.sell("面包", bread, price=price)
    else:
        make_bread(shop, orders, price, cost)
```

[完整示例](esey/examples/bakery.py)里，面粉厂供货，顾客按预算下单。esey 读取实际交货量，用面包收入减去面粉支出，算出每个售价下的利润。

<a id="run-bakery-zh"></a>

### 3.2 安装与运行

先[安装 uv](https://docs.astral.sh/uv/getting-started/installation/)，已装可跳过。[备好 Python 3.12+ 和 Rust 工具链](ese/docs/quickstart.md#准备环境)后，在仓库根目录安装一次，内核会自动编译。

```bash
uv sync --locked --extra esey
```

在根目录新建 `example.py`，导入两个包。

```python esey
import ese
import esey
```

[创建实验](esey/docs/quickstart.md#改一条规则) `exp` 后，任选一种方式运行 100 轮。

| 运行方式 | 代码 | 适用场景 |
|---|---|---|
| 直接运行（Python） | `exp.run(100, runtime="hot")` | 修改和调试策略 |
| 编译运行（Rust） | `exp.run(100, runtime="compiled")` | 自动编译策略，适合大规模实验 |

两种方式的启动命令相同。`--no-sync` 复用已安装的环境。

```bash
uv run --no-sync example.py
```

把[面包店示例](esey/examples/bakery.py)另存为 `example.py`，将 `FLOUR_COST` 从 3 改为 1 再跑，**最佳售价从 7 元降到 5 元，利润从 24 元升到 40 元**。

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

建模时，你定义经济中有哪些人、他们拥有什么、怎样行动。Loader 建立初始世界，策略决定各方的行动，Rust 内核执行并记账。每次实验可以从相同的初始世界出发。

![ese 总体架构，世界声明经 Loader 装载，两种策略运行方式共用同一内核](ese/docs/images/zh-CN/architecture.svg)

### 4.2 世界生成

[Loader](ese/docs/loader.md) 可以批量生成家庭和企业。一次声明 100 户，每户 3 人、存款 500 元，就得到 300 人、合计 5 万元存款。也可以从[四套社会模板](research/loader/README.md)开始。

![Loader 按批量声明生成家庭，核对人口和存款](ese/docs/images/zh-CN/loader.svg)

### 4.3 策略运行与编译

调试时，Python 驱动可以在两轮之间更换策略。需要原生程序时，[编译器](ese/docs/compiler.md)把支持的 Python 策略翻译为 Rust。两条路径使用同一套交易、生产和记账规则。

![Python 直接运行策略或将策略编译为原生程序，两条路径都调用 Rust 内核](ese/docs/images/zh-CN/compiler.svg)

### 4.4 Rust 内核

[内核](ese/docs/design/kernel/kernel.md)把挂单和执行分开。比如顾客想买 10 个面包，实际能买到多少，还取决于双方报价、库存和余额。内核校验交易，把成交、待交付的货物和款项分别登记。

![内核的策略接口、调度、校验、挂单、五类执行队列、账本、清算表、信息和存档](ese/docs/images/zh-CN/kernel.svg)

### 4.5 单轮调度

[每一轮](ese/docs/design/kernel/kernel-tick.md)，ese 先处理到期事项，再让各方决策。资源怎么分，由你选择。

| 分配机制 | 市场经济 `market` | 计划经济 `allocate` |
|---|---|---|
| 主体 | 自主报价 | 申报供需 |
| 分配 | 市场撮合订单 | 按计划调配 |
| 生产 | 企业决定产量 | 计划指定产量 |
| 价格 | 根据双方报价确定 | 计划指定单价 |

你可以在模拟途中[切换两种机制](ese/docs/design/kernel/kernel-tick.md#32-allocate-调度)，研究经济体制转型。

![单轮从处理到期事项、决策、市场撮合或指定分配，到执行、交付和信息发布](ese/docs/images/zh-CN/tick.svg)

### 4.6 执行队列

借贷先于商品交易，交货和招工都先于开工。因此，面包店可以用当天借到的钱买面粉，用当天送到的面粉开工。[实际生产量](ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工)受计划、原料和人手共同限制。

![借贷、裁员、商品交易、雇佣和生产开工五类指令的先后依赖](ese/docs/images/zh-CN/queues.svg)

### 4.7 交易与交付

在[两轮记账示例](ese/docs/quickstart.md#读账本)里，家庭花 20 元买两份面包，税率 10%，运输耗时一轮。第一轮政府收税 2 元，剩余 18 元和面包都在途中。第二轮面包店收到 18 元，家庭收到面包。

![家庭付款、政府收税、商家收款与家庭收货的逐笔记录](ese/docs/images/zh-CN/economy.svg)

## 五、性能测试

这场 50 万主体的压测，就像[美国亚特兰大市近 50 万居民](https://www.census.gov/quickfacts/fact/table/atlantacitygeorgia/PST045218)和全市企业每天都发了疯似的生产、采购、借贷、还款——整套决策按每天一轮算，频率约为每月一轮的 **30 倍**。（理论上，你有多少内存条，就能模拟多大的经济世界）

**416,667 户家庭和 83,333 家企业，每轮共挂 250 万单。** 用手写 Rust 策略连续跑 100 轮，平均每轮 8.29 秒，峰值内存 2.04 GB。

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
