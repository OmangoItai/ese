# ESE · Economic Simulation Engine · 经济模拟引擎

<img align="right" width="98" src="headup.png" alt="大家好才是真的好">

**ESE is an engine for simulating economies.** Give households, firms, banks and governments rules to follow. ESE tracks each payment, shipment and production run.

[简体中文](README.zh-CN.md) · Detailed guides and research reports are in Chinese.

<details name="ese-language">
<summary><kbd>简体中文</kbd></summary>

**ESE 是专为经济模拟打造的引擎。** 你给家庭、企业、银行和政府写规则，ESE 追踪每笔钱、每批货和每次生产。

**钢厂今天订矿，后天能开工吗？** 用 Python 实验框架 **esey** [跑一次模拟](#esey-zh)。一轮代表一天，下面是实验 `x` 中的钢厂策略。

```python esey
@x.decide(entity="钢厂")
def plan(mill, ctx):
    if ctx.tick == 1:
        mill.borrow(2000, rate=0.01, duration=30)
        mill.buy("铁矿石", 100, price=20)
        mill.hire(5)
        mill.produce("炼钢", 10).at(3)
```

钢厂借钱买矿，招了 5 人，计划第 3 天炼 10 批钢。每人每天能炼 1 批。矿石第 3 天到，第 4 天就有 **5 份钢**。晚到一天，错过唯一一次开工，产量就是 **0**。

**[research · 看研究结果](#research-zh)**　·　**[esey · 试跑这家钢厂](#esey-zh)**　·　**[ESE · 看引擎架构](#ese-zh)**

<a id="三个经典模型的检验结果"></a>
<a id="四个经典模型的检验结果"></a>

<a id="research-zh"></a>

## research 经济学实验

[四项研究](research/README.md)都给出假设、数据和原论文出处。无需安装引擎就能看图表，或[只用 Python 复核结果](research/README.md#用标准库独立复算)。

| 问题 | 模拟结果 |
|---|---|
| [蛛网模型 · 丰收后，粮价会稳定吗？](research/cobweb/SUMMARY.md) | 农场看上期粮价决定种多少。反应从弱到强，价格波动分别缩小、持平、放大。30 笔成交的价格和数量都符合预测。 |
| [列昂惕夫 · 只算家庭消费会漏掉多少排放？](research/leontief/SUMMARY.md) | 农场和工厂生产小麦和布，也要用掉一部分小麦和布。只算家庭买走的部分，60 克排放就会漏算 **26.5 克**。 |
| [零智能拍卖 · 随机报价时，禁止亏本会怎样？](research/zi/SUMMARY.md) | 24 对拍卖中，成交量从 720 件降至 541 件。按四个市场平均，买卖双方的合计收益却从理论上限的 76.39% 升至 99.46%。 |
| [Scarf · 价格会走向供需平衡吗？](research/scarf/SUMMARY.md) | 只报意向时，9 条价格路径都符合预测。改用自设规则拍卖，理论上应趋于平衡的 10 场中，只有 1 场的末五期比首五期更接近平衡。 |

[哪些结论与原论文一致，哪些条件变了？](research/README.md#四项经典实验复现到了哪一步) · [重跑实验](research/README.md#在本地运行)

<a id="esey-zh"></a>

## esey 用 Python 做对照

[钢厂示例](esey/examples/steel.py)从同一起点跑两次，**只把矿石运输时间从 2 天改为 3 天**。看两行输出末尾，产量分别是 **5 和 0**。

[准备好 Python 3.12+、uv、Rust 和链接器](ese/docs/quickstart.md#准备环境)，在仓库根目录选一条运行。首次安装会构建引擎，之后改这个例子的 Python 策略无需重新编译。

**Windows**（带[内存保护](tools/README.md#进程树限额)）

```powershell
python tools/limited_run.py uv run --locked --extra esey python esey/examples/steel.py
```

**macOS / Linux**

```bash
uv run --locked --extra esey python esey/examples/steel.py
```

**试改一行。** 把 `steel.py` 里的 `mill.hire(5)` 改成 `mill.hire(10)` 再跑。产量变为 **10 和 0**。人手翻倍，只有按时到货的钢厂能多产。

<a id="自己改一次农场的反应"></a>

<details>
<summary>再试一次 · 粮价涨 2，农场下期多交多少粮？</summary>

把上方命令里的 `steel.py` 换成 [cobweb.py](esey/examples/cobweb.py)。第一轮卖粮，第二轮看成交价决定种多少，第三轮交货。看「第三轮交货」的三行，差值依次是 **+1、+2、+3**。

![首笔单价提高 2 后，三种生产规则让下一期交货分别增加 1、2、3 件，单价分别下降 1、2、3](research/cobweb/figures/intervention.svg)

把脚本复制到仓库根目录，命名为 `farm.py`。在 `compare` 末尾将 `[(1, 2), (1, 1), (3, 2)]` 换成 `[(2, 1)]`，表示单价每涨 1 就多生产 2 件。把命令里的脚本路径换成 `farm.py` 再跑。

第三轮交货从 **31,744 变成 31,748**。首行「第十期价格」来自另一组固定对照，保持不变。[逐笔查开工与交货](research/cobweb/SUMMARY.md#生产者真的看了成交价吗)

</details>

[写第一个实验](esey/docs/quickstart.md) · [策略语法](esey/docs/syntax.md) · [让 AI 帮你写](esey/skills/esey/SKILL.md)

<a id="总体架构"></a>

<a id="ese-zh"></a>

## ESE 引擎架构

**只用引擎可以跳过 esey。** [从两轮面包交易开始](ese/docs/quickstart.md) · [使用手册](ese/docs/README.md) · [API 速查](ese/docs/api.md) · [设计规格](ese/docs/design/README.md)

Loader 按你的设置生成家庭和企业。策略决定谁想做什么，可以用 Python 直接运行，也能把支持的写法编译成原生程序。两种方式共用一个 [Rust 内核](ese/docs/design/kernel/kernel.md)，负责调度、校验和记账。

![从世界和策略到对照实验。Loader 建立初始世界，Python 驱动和编译后的程序共用同一内核](ese/docs/images/zh-CN/architecture.svg)

<details>
<summary>内核模块 · 一笔买卖怎样记账？</summary>

家庭花 20 买两份面包。第一轮政府收税 2，余款 18 和面包都在途中。第二轮面包店收到 18，家庭收到面包。[逐轮核账](ese/docs/quickstart.md#读账本)

![付款、收税、交货与净货款到账](ese/docs/images/zh-CN/economy.svg)

[内核](ese/docs/design/kernel/kernel.md)把挂单和实际执行分开。它检查交易条件，按交付日期登记钱和货，轮末发布行情和全局信息。

![内核中的策略接口、挂单、五类执行队列、账本、清算表、信息发布和存档](ese/docs/images/zh-CN/kernel.svg)

</details>

<details>
<summary>单轮调度与队列依赖 · 当天到的矿石能当天用吗？</summary>

能。[每轮](ese/docs/design/kernel/kernel-tick.md)先处理到期事项，再让各方决策。可以让市场撮合订单（`market`），也可以自行指定谁分到什么（`allocate`）。

![单轮从到期处理、决策到市场撮合或指定分配，再到执行、交付和信息发布](ese/docs/images/zh-CN/tick.svg)

借贷先于商品交易，交付和雇佣都先于开工。钢厂能用上当天到的矿石和新招的工人。[实际开工量](ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工)取决于计划、原料和可用人手中最紧的一项。

![借贷后执行商品交易和交付，借贷与裁员后可雇佣，交付与雇佣后才能开工](ese/docs/images/zh-CN/queues.svg)

</details>

<details>
<summary>世界生成与策略编译 · 怎样给同一个社会换一套规则？</summary>

[Loader](ese/docs/loader.md) 可以一次生成 100 户家庭。每户 3 人、存款 500，合计 300 人、存款 5 万。也可以直接选用[四套社会模板](research/loader/README.md)。

![Loader 将家庭批量声明展开并核对总人口与存款](ese/docs/images/zh-CN/loader.svg)

Python 策略可以在两轮之间更换。对[支持编译的策略](ese/docs/compiler.md)，编译器生成 Rust 程序。还可以从[同一份存档](ese/docs/SPEC.md#中断另存与分支续跑)分别运行两套规则，比较后果。

![Python 直接驱动内核，或经编译器生成 Rust 并构建原生程序](ese/docs/images/zh-CN/compiler.svg)

</details>

<a id="投入产出平衡工厂为什么还会缺钢"></a>
<a id="运行钢材实验"></a>

<details>
<summary>只用 ESE · 期末库存够，为什么开工时还会缺钢？</summary>

换到[工业社会模板](research/loader/README.md#首批补货和开工数)，检查 100 家企业的生产计划。钢材第 6 轮到，刚好够用。第 7 轮到，第 6 轮就缺 750 份。两种计划的期末库存却都是 750 份。

在已安装 ESE 的环境中运行 `python tools/check_docs.py --examples README.zh-CN.md`。Windows 加[内存保护](tools/README.md#进程树限额)前缀。输出依次是到货轮次、第 6 轮缺口、期末在手量。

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

```text
6 0 750
7 750 750
```

</details>

## Performance 满载时要多久、占多少内存？

Windows 11、i5-12600KF、16 GiB 内存。每户家庭、每家企业每轮各挂 5 单，企业还要生产。**50 万个参与者，每轮共挂 250 万单。**

| 50 万参与者，同一版内核 | 前 5 轮总耗时 | 平均每轮结束时占用内存 |
|---|---:|---:|
| 手写 Rust 策略，直接调用 ESE | 40.5 秒 | 1.40 GB |
| 用 esey 直接运行 Python 策略 | 28 分 53 秒 | 2.44 GB |

[两场测试](ese/docs/PLAN.md#r61-定轮三场启动记录)有部分时间重叠。esey 运行时内存峰值为 **6.63 GB**。用 Rust 测 **500 万**参与者时，内存峰值达 **9.63 GB**，首轮因系统可用内存不足而中止。

优化内核后，[单独重测 50 万参与者](ese/docs/PLAN.md#r61-当前工作区-rust-单场)。手写 Rust 策略连续运行 **100 轮**，平均 **8.29 秒/轮**，内存峰值 **2.04 GB**。

[完整压测与内存曲线](PERFORMANCE.md) · [研究实验的实际开销](research/EVALUATION.md) · [参与开发](AISTART.md)

</details>

<details name="ese-language" open>
<summary><kbd>English</kbd></summary>

**Can a steel mill start production two days after ordering ore?** [Run the experiment](#try-esey) with **esey**, the Python framework for ESE. Each step takes one simulated day. Here’s the mill’s policy in experiment `x`.

```python esey
@x.decide(entity="钢厂")                       # Steel mill
def plan(mill, ctx):
    if ctx.tick == 1:
        mill.borrow(2000, rate=0.01, duration=30)
        mill.buy("铁矿石", 100, price=20)      # Iron ore
        mill.hire(5)
        mill.produce("炼钢", 10).at(3)         # Smelt 10 batches on day 3
```

The mill borrows money, orders ore and hires five workers to make ten batches. Each worker can produce one batch a day. If the ore arrives on day 3, the mill produces **5 units of steel** by day 4. A one-day delay means it misses its only scheduled start and produces **zero**.

**[research · Check the evidence](#research-results)**　·　**[esey · Run the steel mill](#try-esey)**　·　**[ESE · Explore the engine](#inside-ese)**

<a id="three-classic-models-tested-in-ese"></a>
<a id="four-classic-models-tested-in-ese"></a>

## Research results

[All four studies](research/README.md) include assumptions, data and references. Browse the charts or [check the results with Python's standard library](research/README.md#用标准库独立复算). Neither requires installing ESE.

| Question | What happened in the model |
|---|---|
| [Cobweb · Do prices settle after a bumper harvest?](research/cobweb/SUMMARY.md) | Farmers plant in response to the last price. As that response gets stronger, swings shrink, persist or grow. All 30 trades match the predicted prices and quantities. |
| [Leontief · How much pollution does counting only final purchases miss?](research/leontief/SUMMARY.md) | Farms and factories also supply each other. Counting only household purchases misses **26.5 g** of the 60 g emitted in making wheat and cloth. |
| [Zero-intelligence auctions · What if random traders cannot quote at a loss?](research/zi/SUMMARY.md) | Across 24 matched pairs, banning loss-making offers cut sales from 720 to 541 units. Across four markets, buyers and sellers captured 99.46% of possible gains on average, up from 76.39%. |
| [Scarf · Will prices move toward equilibrium?](research/scarf/SUMMARY.md) | All nine price paths matched theory when no trades took place. In our auctions, only one of ten runs in the group predicted to converge was closer to equilibrium in the last five periods than in the first five. |

[What changed from the original papers?](research/README.md#四项经典实验复现到了哪一步) · [Rerun the studies](research/README.md#在本地运行)

## Try esey

The [steel mill example](esey/examples/steel.py) runs twice, **changing only shipping time from two days to three**. Look for **5 and 0** at the ends of the two output lines.

Install Python 3.12+, uv, Rust and a linker. On Windows, install the MSVC C++ build tools and Windows SDK. Run one command from the repository root. The first run builds the engine. Editing this Python policy needs no rebuild. [Setup guide (Chinese)](ese/docs/quickstart.md#准备环境)

**Windows** (with a [memory limit](tools/README.md#进程树限额))

```powershell
python tools/limited_run.py uv run --locked --extra esey python esey/examples/steel.py
```

**macOS / Linux**

```bash
uv run --locked --extra esey python esey/examples/steel.py
```

**Change one line.** Replace `mill.hire(5)` with `mill.hire(10)` in `steel.py` and rerun. You’ll see **10 and 0**. Extra workers help only if the ore arrives on time.

<a id="change-the-farms-response"></a>

<details>
<summary>Another experiment · If the grain price rises by 2, how much more grain arrives next season?</summary>

Replace `steel.py` in the command with [cobweb.py](esey/examples/cobweb.py). The farm sells on step 1, uses that price to decide how much to plant on step 2 and delivers on step 3. The three delivery lines end in **+1, +2 and +3**.

![A two-unit increase in the first price raises deliveries by 1, 2 or 3 units and lowers the next price by the same amount](ese/docs/images/en/cobweb-intervention.svg)

Copy the script to `farm.py` in the repository root. Near the end of `compare`, replace `[(1, 2), (1, 1), (3, 2)]` with `[(2, 1)]`. The farm now grows two extra units for each one-unit rise in price. Change the script path in the command to `farm.py` and rerun.

Deliveries rise from **31,744 to 31,748**. The first line reports prices from a separate, unchanged comparison. [Trace the production order and delivery](research/cobweb/SUMMARY.md#生产者真的看了成交价吗)

</details>

[Write your first experiment](esey/docs/quickstart.md) · [Policy syntax](esey/docs/syntax.md) · [Guide for AI assistants](esey/skills/esey/SKILL.md)

<a id="architecture"></a>

## Inside ESE

**ESE runs without esey.** [Follow a bread sale over two steps](ese/docs/quickstart.md) · [Manual](ese/docs/README.md) · [API](ese/docs/api.md) · [Design](ese/docs/design/README.md)

The loader builds the initial economy. Policies decide what each participant wants to do. Run them directly in Python or compile supported policies into a native program. Both use one [Rust kernel](ese/docs/design/kernel/kernel.md) for scheduling, validation and accounting.

![The loader sets up the economy. The Python driver and compiled programs use the same kernel.](ese/docs/images/en/architecture.svg)

<details>
<summary>Inside the kernel · Where do the money and goods go?</summary>

A household pays 20 for two loaves. The government collects 2 in tax immediately. The remaining 18 and the bread are in transit. On the next step, the baker receives 18 and the household gets the bread. [Check both steps in the ledger](ese/docs/quickstart.md#读账本)

![The household pays 20, the government receives 2 and the baker receives 18 on delivery](ese/docs/images/en/economy.svg)

The [kernel](ese/docs/design/kernel/kernel.md) separates orders from execution. It checks trades, schedules payments and deliveries by due date, then publishes market and economy-wide information at the end of each step.

![Policy inputs, orders, five execution queues, ledger, settlement schedule, published information and snapshots](ese/docs/images/en/kernel.svg)

</details>

<details>
<summary>Timing and queues · Can the mill use ore the day it arrives?</summary>

Yes. [Each step](ese/docs/design/kernel/kernel-tick.md) processes due events before participants make decisions. You can match orders in a market (`market`) or specify who receives what (`allocate`).

![One step covers due events, decisions, matching or allocation, execution, deliveries and publication](ese/docs/images/en/tick.svg)

Lending precedes goods trades. Both deliveries and hiring precede production, so the mill can use today's ore and new hires. [Actual output](ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工) is limited by the plan, available materials and workers.

![Loans precede trades and delivery. Loans and layoffs precede hiring. Production waits for deliveries and hiring.](ese/docs/images/en/queues.svg)

</details>

<details>
<summary>Loader and compiler · How do I build an economy and change the rules?</summary>

The [loader](ese/docs/loader.md) can generate 100 households with three people and 500 in savings each. That gives 300 people and 50,000 in savings. You can also start from [four example economies](research/loader/README.md).

![The loader expands the household definition and checks totals](ese/docs/images/en/loader.svg)

Swap Python policies between steps. The [compiler](ese/docs/compiler.md) translates supported policies into Rust. To compare policies from the same starting point, [branch from a saved state](ese/docs/SPEC.md#中断另存与分支续跑).

![Python drives the kernel directly or the compiler builds a native program from generated Rust](ese/docs/images/en/compiler.svg)

</details>

<a id="can-a-factory-run-out-of-steel-when-the-accounts-balance"></a>
<a id="run-the-steel-experiment"></a>

<details>
<summary>ESE alone · Can a factory run short of steel if closing stocks look fine?</summary>

The [industrial template](research/loader/README.md#首批补货和开工数) checks a production plan for 100 firms. Steel arriving on step 6 meets demand. If it arrives on step 7, the plan falls short by 750 units on step 6. Both plans close with 750 units on hand.

With ESE installed, run `python tools/check_docs.py --examples README.md`. On Windows, prefix the command with [`python tools/limited_run.py`](tools/README.md#进程树限额). The columns show arrival step, shortage on step 6 and closing stock. The template calls steel `钢材`.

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

```text
6 0 750
7 750 750
```

</details>

## Performance under load

Windows 11, Core i5-12600KF, 16 GiB RAM. Each household and firm places five orders per step. Firms also produce goods. **500,000 participants place 2.5 million orders per step.**

| 500,000 participants, same kernel version | First 5 steps, total | Mean memory at step end |
|---|---:|---:|
| Handwritten Rust calling ESE directly | 40.5 s | 1.40 GB |
| Python policies run directly through esey | 28 min 53 s | 2.44 GB |

[These runs](ese/docs/PLAN.md#r61-定轮三场启动记录) overlapped in time. The esey run peaked at **6.63 GB**. With **5 million** participants, the Rust run peaked at **9.63 GB** and hit the system's low-memory cutoff before completing the first step.

After kernel optimizations, [a separate run with 500,000 participants](ese/docs/PLAN.md#r61-当前工作区-rust-单场) using handwritten Rust averaged **8.29 s per step** over **100 steps**, with a peak of **2.04 GB**.

[Full benchmarks and memory charts](PERFORMANCE.md) · [Cost of running the studies](research/EVALUATION.md) · [Developer guide](AISTART.md)

</details>
