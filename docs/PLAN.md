# ESE 施工任务单

## 当前待办

**下一项为 [R4.1 Kernel 复杂度与扩展性](#r4-工程能力评估)。[T1](#t1-验收记录) 的 3 项任务已全部验收。** R0–R5 共 6 个阶段、23 项任务，已完成 15 项。其中 R0、R1、[R2.1](#r21-验收记录)、[R2.2](#r22-验收记录)、[R3.1](#r31-验收记录) 和 [R3.2](#r32-验收记录) 共 13 项已验收，[R2.3](#r23-交付记录) 和 [R3.3](#r33-交付记录) 已按本次实验方案交付。T1 单独计数。

本阶段整理仓库，用经典经济模型验证 ESE，评估工程能力并公开可复算的研究成果。三篇[实验案例](../research/README.md)按以下顺序实施。每篇独立验收通过后再进入下一篇，三篇完成后统一评估和展示。

```text
R0 + R1 → T1 → R2.1 → R3.1 → R2.2 → R3.2 → R2.3 → R3.3 → R4 → R5
               列昂惕夫      蛛网定理      零智能交易者
```

### R0 仓库整理与项目交付规范化

| 任务 | 交付与验收 |
|---|---|
| [x] R0.1 仓库审计与清理 | 区分 Git 跟踪文件与本地产物。保留必要源码、依赖锁、测试、夹具、基准程序和研究材料，核实可重建性后清理冗余副本与缓存，完善忽略规则和临时产物管理。 |
| [x] R0.2 设计规格重组 | 建立 `docs/design/`，整理设计规则、接口契约、设计理由和验收算例。以新 AI 能否仅凭规格重新实现行为兼容的 ESE 为准检查缺漏。精简 AI 开发入口和 PLAN，提取历史记录中独有的规则与验收依据。 |
| [x] R0.3 使用文档重组 | 将 `docs/` 整理为快速开始、使用手册、API 和示例。核对目标接口与现行实现，消除重复，逐个实测可运行示例。 |
| [x] R0.4 研究目录建设 | 建立独立的 `research/` 成果目录，迁入 [M8 经济学总报告](../research/loader/README.md)、正式图表和[复算程序](../research/loader/reproduce.py)，同步路径与引用，复核表格和图。 |
| [x] R0.5 README 重构 | 仓库首页默认展开英文，点击「简体中文」或「English」在原页切换语言。中文正文从独立中文稿同步。依次展示经济学问题、研究成果、引擎能力、可运行实验和总体架构，分别引导读者进入研究、使用、设计与开发入口。 |
| [x] R0.6 独立交付验收 | 从仅含 Git 跟踪文件的干净副本构建，运行测试和示例，复算研究成果，检查文档链接及必要文件是否齐全。 |

### R1 经典论文选定与复现规格设计

逐篇核对原文、参数、公式和实验条件，区分原文设定与自选参数，记录 ESE 与原实验的差异。在实现前确定复现范围、独立对照、量化验收标准、数据记录和图表需求。前两篇为基础验证，第三篇为进阶验证。

| 任务 | 复现范围与对照依据 |
|---|---|
| [x] R1.1 [列昂惕夫投入产出模型](../research/leontief/SUMMARY.md) | [Leontief（1970）](https://doi.org/10.2307/1926294) 的农业与制造业两部门基础算例。核对最终需求、投入系数、总产量、中间消耗和未治理排放量。 |
| [x] R1.2 [蛛网定理](../research/cobweb/SUMMARY.md) | [Ezekiel（1938）](https://academic.oup.com/qje/article-abstract/52/2/255/1862362) 的收敛、等幅与发散三种路径。明确供需函数、生产时滞、初始扰动、观察期和逐期理论解。 |
| [x] R1.3 [零智能交易者](../research/zi/SUMMARY.md) | [Gode 与 Sunder（1993）](https://faculty.sites.iastate.edu/tesfatsi/archive/tesfatsi/ZITraders.GodeSunder.JPE1993.pdf) 的双向拍卖。核对供需、报价约束、成交规则、交易时限与配置效率口径。原始条件无法核实时标明机制复现范围，原文效率仅作参考。 |

### T1 Loader 产业平衡诊断（临时任务）

Loader 先求各商品的非负总产出。只有确认非负解不存在时，Loader 才进一步判断放开符号限制后方程有无解，并把结果单独交给调用者分析。T1 不改变列昂惕夫实验的输入或验收标准。

| 任务 | 交付与验收 |
|---|---|
| [x] T1.1 实现带符号诊断 | 按[求解规格](design/loader/model.md#无非负解时的带符号诊断)，仅在第一阶段人工变量之和的最小值大于零时，用精确分数对原方程做高斯消元。为 `solve_industry` 的结果增加 `signed_status` 和 `signed_output`，保留原状态与冲突记录，禁止用诊断值配置企业。 |
| [x] T1.2 验证求解与配置行为 | 把[验收算例](design/loader/loader-acceptance.md#75-无非负解时的带符号诊断)写成自动化测试，覆盖非负解优先、唯一解、多解、方程矛盾和调整需求后重算。复查缺项、资源不足与配置失败时的行为，运行 Loader 求解和配置回归测试。 |
| [x] T1.3 核对使用示例并验收 | 通过公开接口复算[粮食库存示例](loader.md#产业平衡方程没有非负解时怎么看)，核对 −25 吨的代数解与停产后多余的 20 吨库存。在使用手册补上实测调用，核对规格、接口与验收结果，更新待实现标记，在本页记录验证命令和结果。通过后再进入 R2.1。 |

### R2 经济模型实现

每个模型独立存放于 `research/`，通过 ESE 正式接口运行。另建独立于引擎的理论计算或参考实现。动态实验尽可能同时支持 Python 热替换与原生编译。

| 任务 | 交付 |
|---|---|
| [x] R2.1 [两部门投入产出](../research/leontief/leontief.py) | 输入生产配方和最终需求，由 Loader 求解总产量，生成投入产出表并按排放系数核算污染物。 |
| [x] R2.2 [蛛网模型](../research/cobweb/cobweb.py) | 实现三种波动场景。上期实际成交价驱动生产决策，商品到货后参与市场出清，记录逐期成交价格和数量。 |
| [x] R2.3 [零智能交易者](../research/zi/zi.py) | 实现双向拍卖与两组随机报价策略，分别允许和禁止亏本报价，记录报价、逐笔成交与交易剩余。 |

### R3 论文复现与独立验证

各篇按 R1 预定标准验收。按适用范围核对资金与商品守恒、相同条件下重复运行的一致性，以及热替换与原生编译的结果一致性。保留失败结果和差异分析，禁止事后调参迎合论文结果。

| 任务 | 核心验收指标 |
|---|---|
| [x] R3.1 [投入产出模型复现](../research/leontief/SUMMARY.md) | 逐项核对总产量、中间消耗、物量平衡和未治理排放量，列出理论值、实测值及差异。 |
| [x] R3.2 [蛛网定理复现](../research/cobweb/SUMMARY.md) | 逐期对照价格与产量的独立理论解，报告误差，分别验证收敛、等幅和发散。 |
| [x] R3.3 [零智能交易者复现](../research/zi/SUMMARY.md) | 从成交流水独立计算实际总剩余占理论最大总剩余的比例。用多个随机种子比较两组配置效率及波动，解释与原文的差异。两种运行方式按[单场抽验](#r33-交付记录)交付。 |

### R4 工程能力评估

以复现实验作为测试负载，形成工程评估报告。影响实验正确性的缺陷及时修复并复验，其余优化按实测影响提出下一轮优先级。

| 任务 | 交付与验收 |
|---|---|
| [ ] R4.1 Kernel 复杂度与扩展性 | 分析关键操作的时间复杂度，测量不同规模下的运行耗时和内存占用，定位瓶颈。 |
| [ ] R4.2 运行方式性能对照 | 在相同场景下比较 Python 热替换与原生编译，分别记录构建和运行耗时。 |
| [ ] R4.3 数值库与编译能力 | 列出实验实际遇到的 NumPy、SciPy 支持缺口、编译限制及其影响。 |
| [ ] R4.4 建模与开发体验 | 汇总 API 易用性、缺失的经济机制和开发过程中的困难，附对应实验场景。 |

### R5 研究成果与项目展示

| 任务 | 交付与验收 |
|---|---|
| [ ] R5.1 复现报告 | 逐篇说明模型假设、复现范围、方法、结果、差异和局限。 |
| [ ] R5.2 复算材料 | 整理正式图表、原始指标、参数、随机种子、文献引用和独立复算入口。 |
| [ ] R5.3 中英文 README | 展示经典模型验证结果与性能基准，列明对照依据、ESE 实测值和适用条件，直链报告与复算方法。 |
| [ ] R5.4 全阶段独立复验 | 从干净副本复验三篇研究与公开指标，核对交付完整性，依据 R4 评估整理下一阶段路线图。 |

**本阶段暂不排期的工作**包括 Kernel 大规模重构与系统性优化、NumPy 和 SciPy 全面扩展、[原有未来设计](#暂不排期)、独立发行包、ESE 学术论文发表、应用层游戏开发与社交媒体推广。

### 暂不排期

- [信息通道](design/kernel/kernel-information.md)的系统性偏差保留 `[TODO]`。
- [银行借款](design/kernel/kernel-policy.md)（D6）保留 `[TODO]`，当前禁止银行作为借款人。
- 饥荒等官方干预工具、真实经济数据校准与 Loader 独立发包暂不实施。

## 研究案例整理

三个实验的假设、参数、论文依据和运行方法已并入各自的 `SUMMARY.md`。现行命令见[研究首页](../research/README.md#在本地运行)。下方各批记录中的旧模块名、命令、压缩包及交互页描述保留当时的验收范围。整理前的研究目录已在本机归档。

## R3.1 验收记录

交付[列昂惕夫两部门复现报告](../research/leontief/SUMMARY.md)、[逐项对照表](../research/leontief/data/summary.csv)和[分部门排放图](../research/leontief/figures/emissions.svg)。以下记录来自 R3.1 实验和代码验收。整理报告时未改动实验代码或数据。

- **复算**　按[复算方法](../research/leontief/SUMMARY.md#复算方法)运行 `research.leontief.run`、`summary_check --repeat` 和 `summary_export`。表 11-1 的 8 项原值、据表计算的 4 项合计与差额、表 11-3 的 3 项排放量均与独立解及实测结果一致。两次从头复跑的输入、两份求解记录、独立解和两张明细表均与随附文件逐字节一致。由记录重建的对照表和排放图也逐字节一致。
- **专项与独立交付**　修改前模型测试 5 项通过。修改后 `uv run --locked --no-sync python -m pytest -q research/leontief` 在工作区和干净副本各通过 8 项。临时索引运行 `tools/verify_delivery.py` 通过内核 121 项、驱动 1,393 项、排程计时 1 项、原生宿主 100 项、8 页 37 个示例代码块和 M8 四套模板复算，344 个导出文件均未改写。

## R2.1 验收记录

交付[两部门模型与核算程序](../research/leontief/leontief.py)和[独立解](../research/leontief/theory.py)。本批只求年度物量平衡，论文原表、独立解与实测值的正式对照及排放图见 [R3.1](#r31-验收记录)。Windows 11、Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 与 Cargo 1.87.0、ese_kernel 0.2.0。

- **基线**　沙箱无法写入 uv 默认解释器缓存，改在本机执行 `uv sync --locked` 和 `uv run --locked python tools/run_gates.py`。动代码前内核 121 项和 Loader 求解、配置、现金流 86 项通过。工作区完整门禁与实验开发并行，驱动 1,393 项通过。
- **专项**　`uv run --locked --no-sync python -m pytest -q research/leontief driver/test_loader_solver.py driver/test_loader_configuration.py driver/test_loader_cashflow.py driver/test_documentation.py` 通过 97 项。模型 5 项覆盖两次读取同一声明、分数批数、缺项和重复字段、无解记录与拒绝覆写、独立解脱离 ESE 运行。另枚举两种需求各 0–10 的 121 组测试输入，Loader、独立解和规格公式一致。
- **实验与复算**　运行 `uv run --locked python -m research.leontief.run`，两次求解均为 `solved`，记录逐字节一致。小麦和布的总产量为 100 蒲式耳、50 码，中间消耗为 45 蒲式耳、20 码，两行差额均为零。农业和制造业分别排放 50 克、10 克。用 `python -S -m research.leontief.records` 读原始记录重建两张表，用 `python -S -m research.leontief.theory` 单独解方程。另将当时的源码包解到空目录，从锁文件重建，5 项专项通过，输入、两份求解记录、独立解及两张表共 6 个文件逐字节相同。
- **独立交付**　将工作区交付文件复制到临时仓库，从独立索引执行 `tools/verify_delivery.py`，开发和测试构建关闭调试符号。完整门禁通过内核 121 项、驱动 1,393 项，另通过排程计时 1 项、原生宿主 100 项、8 页 37 个示例代码块、M8 四套模板复算与离线报告检查。338 个导出文件均未改写。

## R2.3 交付记录

按用户确认的全员报价方案交付[实验程序](../research/zi/zi.py)、[独立拍卖程序](../research/zi/theory.py)和[实验报告](../research/zi/SUMMARY.md)。每轮全员重新报价，按到达顺序最多成交一件，直至没有可行交易。

- **实测**　Python 热替换运行 4 个市场、2 种报价规则、6 个种子，每场一期。48 场共 1,251,378 轮，从当时原始记录的 5,044 条资产流水还原出 [1,261 笔成交](../research/zi/data/trades.csv)。成交轮次、双方、价格、利润和剩余与独立计算逐笔一致。
- **范围**　保存了成交双方的报价和挂单总数，未逐轮保存全部落选或放弃的报价。整理前的源码已归档。整理后仅做静态复查。后续单场对照见 R3.3。

## R3.3 交付记录

- **独立复算**　沿用 R2.3 的 48 场记录和逐笔核对结果。按[分场结果](../research/zi/data/efficiency.csv)统计中 ZI-U 的配置效率样本标准差均为零，ZI-C 为 0.25 至 2.35 个百分点。四市场等权均值分别为 76.39% 和 99.46%。与[论文表 2](https://faculty.sites.iastate.edu/tesfatsi/archive/tesfatsi/ZITraders.GodeSunder.JPE1993.pdf#page=14)方向一致。本次每轮全员重新报价，交易到无可行交易，采用四个市场、六个种子各一期，交易时长与论文的固定 30 秒不同。
- **单场计时**　Windows，i5-12600KF，Python 3.12.11，rustc 1.87.0。按用户要求仅抽验市场 D、ZI-C、种子 1。运行 `uv --cache-dir .uv-cache run --locked --no-sync python -u -m research.zi.benchmark reports/zi/bench-01`。两端使用同一初始世界、同一份预生成候选价与挂单顺序，分别经 ESE 的 `run` 接口执行 224,429 轮。Python 热替换 355.389 秒，Rust Release 210.095 秒，构建另计 31.855 秒。两端各 18 笔成交的 72 条交收流水均与原场次一致，账本重放通过。原计时与流水已归档，现用[独立计时程序](../tools/bench_zi.py)。
- **范围**　仅核对该场成交，未按 R1.3 原规格逐轮核对未成交报价、全量复跑或执行整批门禁。单次耗时包含日志、状态摘要和报告开销，原生端另含子进程启动和逐轮报告回传。

## R3.2 验收记录

按用户要求独立完成[蛛网定理复现报告](../research/cobweb/SUMMARY.md)、五张图、当时的离线交互图和原始记录包。Windows 11、i5-12600KF、Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 与 Cargo 1.87.0、ese_kernel 0.2.0。

- **基线与隔离**　修改前蛛网实验 9 项通过。`tools/check_docs.py --links` 最初报并行编写的 ZI 报告引用了缺失的 `summary_run.py`。本批未改 ZI，最终工作区链接复查通过。完整门禁使用从 `b2d1090` 索引导出的独立副本，只叠加蛛网实验和相应文档。
- **结果**　`uv run --locked python -m research.cobweb.summary_check` 从流水还原量价并独立递推。30 笔主实验的量价最大绝对误差均为零，54 次偏差反号与倍数核对通过。第十期偏离幅度为 1、512、19,683。首价加 2 后，次期交付分别增加 1、2、3 件。两种运行方式各有 66 份业务报告、174 条流水和 72 份存档，逐项一致。
- **复跑**　按[复算方法](../research/cobweb/SUMMARY.md#复算方法)运行 `research.cobweb.run`、`summary_check --repeat` 和 `summary_export`。初始世界及逐轮记录一致。复跑中两场热替换的准备起止文件时间戳相同，首次导出中止。改为保留时间戳、无法测出的耗时留空，倒序仍报错。用同一份记录重新导出，三张经济数据表、示例流水、五张图及交互页与发布版逐字节相同。
- **独立交付**　临时索引运行 `uv run --locked python tools/verify_delivery.py`，通过内核 121 项、Python 1,389 项、排程计时 1 项、原生宿主 100 项、8 页 36 个示例和 M8 四套模板复算，304 个文件未改写。报告、交互页和独立复算程序定稿后运行 `tools/verify_delivery.py --inventory-only` 核对 308 个文件，`python -m pytest -q research/cobweb driver/test_documentation.py` 通过 18 项实验和 6 项文档测试。另从该索引导出，在空目录解压记录包，仅用标准库重建成果，并复验文档示例。浏览器离线核对五张图、十期切换和提价对照。
- **按 ZI 目录整理**　合并[实验入口](../research/cobweb/cobweb.py)，将运行说明移到[报告的复算方法](../research/cobweb/SUMMARY.md#复算方法)。旧命令对应整理前源码。整理前后均用 `uv run --locked --no-sync --no-cache python -B -m pytest -q research/cobweb driver/test_documentation.py -p no:cacheprovider` 核对，通过 18 项实验和 6 项文档测试。运行 `uv run --locked python -m research.cobweb.cobweb`、`summary_check --repeat` 与 `summary_export`，Python 热替换和 Rust 原生各复跑 6 场、66 轮。初始世界、报告、流水及存档均与发布记录一致。五张图、交互页、三张经济数据表和示例流水逐字节一致。`summary_check --theory` 输出的 36 笔量价全部相符。
- **整理后独立复验**　将工作区快照放入临时仓库，限制 Cargo 同时构建 4 个任务，关闭开发和测试构建的调试符号。运行 `tools/verify_delivery.py`，通过内核 121 项、驱动 1,393 项、排程计时 1 项、原生宿主 100 项、8 页 37 个示例和 M8 四套模板复算，338 个导出文件均未改写。

## R2.2 验收记录

本批按用户要求独立实施，不调整其他实验顺序。交付[蛛网实验](../research/cobweb/cobweb.py)和[独立理论程序](../research/cobweb/theory.py)，正式复现报告见 R3.2。Windows、Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 与 Cargo 1.87.0、ese_kernel 0.2.0。

- **隔离与基线**　从 `b2d1090` 索引导出独立副本，在副本中运行 `uv run --locked python tools/run_gates.py`，与并行的 Loader 工作分开。改动前先验证世界、作用域、订单、市场、生产、行情和流水 298 项。完整基线通过内核 121 项、Python 1,389 项。
- **专项**　`uv run --locked python -m pytest -q research/cobweb` 通过 9 项。首次原生测试在沙箱的深层临时目录遇到 Windows 链接器 LNK1104。用系统临时目录复验通过，改用独立短路径构建后在沙箱副本复验也通过。覆盖首价干预、不能整除时保留现场、缺失交收、已有输出目录保护和两种运行方式的一致性。
- **实验**　运行 `uv run --locked python -m research.cobweb.theory` 和 `uv run --locked python -m research.cobweb.run`。每种方式各完成 3 × 19 轮主实验和 3 × 3 轮干预。30 对主实验量价与规格表逐项相符，首价加 2 后次期销量分别增加 1、2、3 件。两种方式的 66 份业务报告、174 条流水、含初始状态的 72 份存档逐项相同。原生端不导出单笔挂单细节。另用保存的源码包在空目录重建，复算的逐期表、流水和存档均一致。
- **独立交付**　另建临时索引运行 `uv run --locked python tools/verify_delivery.py`。内核 121 项、Python 1,389 项、排程计时 1 项和原生宿主 100 项通过。8 页 36 个代码块和 M8 四套模板复算通过，290 个文件均未改写。补存策略工程依赖锁和更新研究入口后，另跑上述专项、文档测试 6 项和 `tools/verify_delivery.py --inventory-only`，均通过。

## T1 验收记录

Windows 11、Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 1.87.0。沙箱无法写入 uv 解释器缓存，改在本机运行 `uv sync --locked` 和 `uv run --locked python tools/run_gates.py`。修改前内核 121 项、Python 1,389 项通过。基线运行期间在独立副本开发，基线结束后再同步工作区。

- **T1.1**　用 Python 标准库枚举二、三商品的列基，按非零子式和克拉默法则独立核对 21,924 例。非负解 5,935 例，带符号唯一解 7,091 例、多解 1,042 例、方程矛盾 7,856 例，均相符。另核对分子、分母各 4,096 位及超出一位的边界。固定种子 42 对比新旧求解器，1 至 8 种商品共 2,400 例的原有 11 个结果字段逐项一致。
- **T1.2**　`uv run --locked pytest -q driver/test_loader_solver.py driver/test_loader_configuration.py driver/test_loader_cashflow.py` 修改前通过 82 项，修改后通过 86 项。覆盖非负解优先、原冲突、换行选主元、精确分数、只读映射、配置隔离和数值越界。
- **T1.3**　`uv run --locked python tools/check_docs.py` 通过 8 页共 37 个代码块。`solve_industry` 给出 −25 吨和 −5/4 吨，`check_industry` 核对停产后在手 40 吨、超出目标 20 吨。单独增加出口或提高库存目标后，总产出均为零。`uv run --locked python research/loader/reproduce.py` 复核四套模板的表格与图，均一致。
- **独立交付**　从 Git 索引导出 282 个文件，仅叠加本批实现、测试和手册及规格变更，另建临时索引运行 `tools/verify_delivery.py`。干净副本的 `uv run --locked python tools/run_gates.py` 通过内核 121 项、Python 1,393 项。另跑排程计时 1 项和原生宿主 100 项，均通过。文档示例、研究复算及 4 份离线报告通过，282 个文件的 SHA-256 均未改变。

## R1 规格验收记录

本批仅交付三份规格及共同约定。实际实验方法现收录于[各篇报告](../research/README.md)，ZI 的报价和期数调整见 [R2.3](#r23-交付记录)。用 Python 3.12.11 标准库直接读取规格表独立验算，未调用 ESE 求解或执行策略。以下均为设计核对，模型运行与实测验收留给 R2、R3。

- **R1.1**　核对作者 1986 年重印本第 11 章表 11-1 至 11-3、式 (11-1) 至 (11-5)。用有理数消元复核总产量 (100, 50)、四格中间流量、两行零差额、排放 50 加 10 共 60 克，另验印刷逆矩阵的舍入差。
- **R1.2**　按原刊目录和正文转录核对图 2、3 及第 272 页条件。用供需递推逐格对照闭式解，三组共 30 对量价、累计成交量和货款均相符。首价另加 2 时，次期供给依次增加 1、2、3。
- **R1.3**　核对 1993 年扫描件第 121–128、131–133 页与 1994 年另文表 11.1。放大原表确认 B 市场第二件价值为 105。按每侧 6 人枚举各成交量的最大剩余，四市场最优值依次为 1020、1020、258、750。核对全成交剩余、192 组随机输入编号与首三次报价。原始时序与第五套逐人参数未证实，限定为机制复现。
- **文档与交付**　沙箱无法写入 uv 缓存，改在本机运行 `uv run --locked python tools/check_docs.py --links`。修改前 44 页、766 条本地引用，修改后 47 页、790 条，两次均含 19 张 SVG，全部通过。用 markdown-it-py 4.0.0 另核五份文档表格。将原索引导出到临时目录，叠加本批五份文档后建立独立索引，运行 `uv run --locked python tools/verify_delivery.py` 通过，282 个文件均未改写。未更新既有代码验收基准。

## R0 验收记录

Windows 11、Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 与 Cargo 1.87、ese_kernel 0.2.0、世界 v9、生成器 v1。沙箱拒绝 uv 写本机缓存，改在本机运行。改代码前 `uv run python tools/run_gates.py` 通过 Rust 121 项、Python 1,380 项，Rust 默认忽略 1 项手动计时基准。

- **R0.1**　以 a56c1fc 加工作区的 M8 和本轮计划为起点。原有 254 个跟踪文件，`git ls-files -ci --exclude-standard` 为空。复核两份 Cargo 锁、uv 锁、夹具、MPFR 向量、基准和旧验收目录。清理 30 处旧副本与临时环境，其中可重建缓存 19,178,134,869 字节。其余 3,606 份材料按原路径压缩到本机 `build/r0-local-history.zip`，逐文件核对 SHA-256。现有 v8 开发世界与新建 v9 不同，保留原件。M8 迁移前只读复算通过。用 `git check-ignore` 验过缓存、流水和存档，研究数据与夹具可跟踪。
- **R0.2**　按[重实现检查顺序](design/README.md#重实现时怎样核对)核对世界编码、调度、权限、回滚、统计取样、存档恢复、编译 ABI 和产业核算。提取旧审计里的独有反例。`uv run --locked pytest -q driver/test_interchange.py` 通过 3 项。仅用规格和两个样本独立编码，分别匹配 671、710 字节初始世界。热替换与原生程序的首轮档、续跑末态逐字节相同。另跑静态诊断、配方跨档、求解、配置和现金流专项，连同早期两项互操作测试共 93 项通过。
- **R0.3**　用 `uv run --locked python tools/check_docs.py --examples` 验证手册和设计页，覆盖原生编译、C 扩展与续跑。按最少前置步骤拆成 28 组均通过，再加一组独立的五笔流水重放。千万户示例只做声明预检。额外长跑发现第 31 轮重复预排旧交易、第 32 轮重复撤单。限定一次性操作轮次后，快速开始与四个策略示例的热替换、原生版本各跑 100 轮，五对末档逐字节相同。放行、拒绝两组原生对照也各以两个种子完成 100 轮。
- **R0.4**　迁移前后五张 SVG 的 SHA-256 一致，已本地渲染复核。`uv run --locked python research/loader/reproduce.py` 复核四套基准、18 个单条件对照、10 张表和 5 张图。用 `uv run --locked pytest -q` 运行 `driver/test_loader_*.py` 中的 `small、societies、society_balances、solver、configuration、cashflow、analysis、analysis_records` 八份测试，共 121 项通过。`uv run --locked pytest -q driver/test_documentation.py` 通过 5 项，包括临时副本的缺图、过期表图、重复标记、重建保留正文、坏链接、示例隔离及索引边界检查。
- **R0.5**　[首页](../README.md)恢复中英文原页切换。用本地浏览器确认默认展开英文，点击「简体中文」和「English」可来回切换，地址不变。两种语言的正文与 `f63802e` 一致。修改[中文稿](../README.zh-CN.md)后按[工具说明](../tools/README.md#平时检查)同步。`python tools/check_docs.py --examples README.md README.zh-CN.md` 分别重建工业世界并复现 `6 0 750` 与 `7 750 750`，两组期末差额均为零。逐项核对四套模板生成记录、英文表格和中文户均图。
- **R0.6**　`uv run --locked python tools/verify_delivery.py` 从索引导出 279 个文件到空目录，新建虚拟环境并从锁文件重建。内核 121 项、Python 1,388 项通过，另跑手动计时基准 1 项、原生宿主 100 项，全部通过。示例与研究复算通过，`--write --html` 生成 4 份本地报告。导出文件逐一比对 SHA-256，无改写。
  - **复验过程**　工作区第一次改后门禁运行中增补了互操作测试。旧进程按原行号提取了错误的策略源码，编译器拒绝 `hashlib.sha256`，1 项失败。固定文件后用 `uv run --locked python tools/run_gates.py` 从头重跑，内核 121 项、Python 1,388 项通过。
  - **文档核对**　`uv run --locked python tools/check_docs.py` 覆盖 8 页 36 个 Python 与 C 代码块。44 份 Markdown、766 条本地引用、19 张 SVG 均通过。用 markdown-it-py 4.0.0 独立解析核对链接和代码块。外部文献只保留引用。
  - **附加检查**　另一份索引副本运行 `tools/` 的 `check_loader_math.py`（gmpy2 2.3.2、MPFR 4.2.2，7,168 项）、`check_compiler_numeric.py --linux off`（Windows 调试与发布逐位相同）、`bench_loader.py --case small` 和 `check_c4_parallel.py`，均通过。命令见[工具说明](../tools/README.md)。

## 历史记录

[14–15、编译、Loader M0–M8](design/history/PLAN-14-M8.md) · [设计审计](design/history/PLAN-AUDIT.md) · [C4 联调](design/history/PLAN-C4.md) · [第 13 批](design/history/PLAN-13.md) · [更早记录](design/history/PLAN-history.md)
