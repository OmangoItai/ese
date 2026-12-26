# ESE 施工任务单

## 当前待办

**15a–15d 已验收。本轮剩余顺序为 M3 小型社会模板基准 → C4 全量联调 → AUDIT 全设计覆盖审计。** [Loader 后续任务 M4–M8](#loader-后续任务)单独排期。按顺序选首个依赖已满足的未完成项，每次一项。仅追溯时查[第 13 批记录](archive/PLAN-13.md)和[更早归档](archive/PLAN-history.md)。

- 以[设计](kernel/kernel.md)为准，按影响同步 Rust、绑定、Python、测试和手册。遇到未定规则只暂停受影响的部分。
- 动代码前实测基线，改后跑 `uv run python tools/run_gates.py`。本轮在[全局场景](ACCEPTANCE.md)、[Loader 验收](loader/loader-acceptance.md)或[编译验收](compiler/compiler-acceptance.md)按首列筛本批编号。M0–M3 加跑共用行，C4 覆盖本轮全部验收项。
- 失败即停，记录失败用例和原因。中断时记文件、已验范围及续接点。通过后才勾选，在本批记录版本、命令、用例和实测结果。旧测试数不能替代本次验证。

### Loader 独立施工线

按[分阶段阅读路径](loader/loader.md#4-实施与阅读路径)选读。各批均核对 [Loader §7.1–7.3](loader/loader-acceptance.md#71-实施阶段)。现有 `WorldBuilder` 和 `tools/gen_world.py` 可作对照。

| 任务 | 交付 | 必验范围 |
|---|---|---|
| [x] M0 核心闭环 | 手工声明、三种 IR、ID 规划、[四类主体与初始单价](loader/loader-schema.md#23-worlddefinitionexpander--kernel)、校验、加载、原子导出、资源预检及 release 基线 | Loader M0、全局 §1 |
| [x] M1 批量生成 | [分布、表达式与随机流](loader/loader-numerics.md)、分块展开、批量资源预估 | Loader M1 |
| [x] M2 模板与编辑 | 模板、[名称与名册](loader/loader-schema.md#33-名称与名册)、离线追加与另存，主体标签映射沿用 13c.3 | Loader M2 |
| [ ] M3 产业与预览 | [产业生成与检查](loader/loader-schema.md#41-按产业生成)、独立预览。随附[小型社会模板](loader/loader-templates.md#3-小型社会)，保存参数依据并复现完整基准 | Loader M3 与共用行，核对工程正确性和经济可行性 |

#### Loader 验收记录

- **M0**（基于 1b0c350 的工作区，ese_kernel 0.2.0，世界 v9，FFI 与生成器 v1）。`uv run python tools/run_gates.py` 改前 Rust 86、Python 631 通过。改后在固定源码副本 `kernel/target/verify-M0` 运行同一命令，Rust 100、Python 760 通过，均另有 1 项 Rust 手动基准忽略。中途修正路径返回类型、现金查询、重复记录与别名保护，消除并行变更导致的两处导入顺序错误及 6 项控制用例与旧扩展不匹配。
  - `python -m pytest driver/test_loader.py driver/test_loader_plan.py driver/test_world.py driver/test_goods.py driver/test_business.py -q` 在 Windows 通过 193 项，Linux 前三文件 93 项通过。覆盖声明和失败原子性、数值边界、ID 与价格、百户三百人、构造与加载等价、恢复、预检阈值两侧及等值、文件损坏和源文件别名。Rust 专项另测写入故障与坏 DTO。
  - `uv run python tools/bench_loader.py`，x86_64、Rust 1.87.0 release、Python 3.12.11，seed 42，1 万户、千家企业、K=13,000。构建、导出、加载、启动并执行一轮依次为 Windows 11 的 6.281 / 5.603 / 23.743 / 22.509 ms 和 Linux Debian 12 的 6.435 / 14.306 / 11.531 / 15.128 ms。加载结束与运行后的累计峰值增量分别为 Windows 6,721,536 / 10,969,088 B、Linux 7,217,152 / 11,517,952 B，均低于 32,654,272 / 76,943,200 B。文件 774,285 B，预估上界 2,359,784 B，两平台 `cmp` 逐字节相同，SHA-256 为 `95e0a62ebb0182226b039277f99553cb8c56b2c2cc506f7187aa54320fcb8117`。

- **M1**（1b0c350 工作区，版本和 release 环境同 M0）。`uv run python tools/run_gates.py` 在独立副本 `kernel/target/verify-M1` 通过 Rust 118 项、Python 862 项，在合并并行修改的工作区通过 Rust 118 项、Python 905 项，均另有 1 项 Rust 手动基准忽略。[手册两段示例](SPEC.md#用-loader-声明世界)运行通过。
  - 中途存档代码编译未完成、7 项预览测试调用旧扩展，源码同步后重建通过。Windows 的 `test_thresholds_per_operation` 复现覆盖导出被拒绝。为原子提交加有限重试，每次复核源路径，验证持续占用时旧文件和临时文件清理、短暂占用后只写一次，连续 200 次覆盖成功。
  - `cargo test --manifest-path kernel/Cargo.toml --lib loader::` 在 Windows / Linux 通过 22 / 21 项，差额为 Windows 文件占用测试。`python -m pytest -q driver/test_loader.py driver/test_loader_plan.py driver/test_loader_rules.py driver/test_loader_generation.py driver/test_world.py` 两平台各 143 项通过。覆盖全部黄金向量、Lemire 重试、随机流隔离、批次和切片、变量依赖、连续表达式、截取、失败定位、DTO、区间预估及块长不变性。`uv run --no-project --with gmpy2==2.3.2 python tools/check_loader_math.py` 对照 MPFR 4.2.2 的 7,168 项运算全部通过。
  - `uv run python tools/bench_loader.py --case fixed`，同 M0 世界，两个版本交替各 9 个独立进程。构建、导出、加载、启动并执行一轮的中位数（ms）依次为 Windows M0 5.815 / 6.920 / 17.450 / 12.118，M1 5.961 / 7.545 / 18.418 / 12.583，Linux M0 6.012 / 12.605 / 10.978 / 13.280，M1 6.656 / 13.937 / 12.037 / 14.658。M1 加载结束、运行后累计峰值增量最大为 Windows 7,819,264 / 12,972,032 B，Linux 7,610,368 / 12,992,512 B，均低于 32,663,264 / 76,942,176 B。文件与 M0 相同。
  - Windows 导出较 M0 最初单次基线慢逾 15%，两个版本均有文件同步耗时波动，本轮 M0、M1 范围分别为 6.088–15.173、5.932–16.450 ms。并行构建期间 Linux 单次加载和首轮 5 次中位数也曾超过 15%。固定已加载世界，按 M0、M1、M1、M0 顺序各测 25 次启动、执行、核账和释放，总耗时中位数依次为 11.815、12.153、12.234、11.526 ms。未改变场景和参数，交替复测四阶段中位数增幅均低于 11%。
  - `--case generated`，seed 42，500 户、1,000 家企业、32 种商品。Windows 块长 10,000，四阶段 25.663 / 3.960 / 14.232 / 12.047 ms，Linux 块长 1，19.363 / 9.813 / 4.462 / 11.412 ms。累计峰值增量分别为 2,015,232 / 5,861,376 B 和 2,355,200 / 6,115,328 B，低于 24,613,600 / 57,144,096 B。文件 197,260 B，低于 799,792 B，跨平台 `cmp` 一致，块长 7 复测 SHA-256 也为 `f8ac66119128ad9d555c505394e99a3fa6477cc59c87530a9f44a1d2e8df8ecb`。
  - `--case sparse`，100 万家企业各从 4,096 种商品抽 3 种，K=3,000,000。Windows / Linux 构建 2.032 / 2.101 s，峰值增量 548,298,752 / 417,927,168 B，低于 4,012,665,343 B。编码 138,216,226 B，低于 652,920,160 B。两平台指纹均为 `fnv1a64:d6ac16b8dbe57c03`，抽查首尾和分块边界的产品与非零库存一致。

- **M2、M3 共用实测**（1b0c350 工作区，ese_kernel 0.2.0、世界 v9，M1 接入前的固定副本）。为避开并行构建，使用独立的源码、Cargo 目录和 uv 环境。首次基线 Rust 91 项通过，Python 收集时缺少项目根目录，补齐导入路径后 648 项通过。按当前配置运行 `uv run python tools/run_gates.py`，M2 阶段 Rust 95、Python 748 项通过，M3 阶段 Rust 100、Python 779 项通过，均另有 1 项 Rust 手动基准忽略。Windows 11 与 Debian 12 各跑 `driver/test_loader*.py` 的 101 项均通过。两平台用 `cmp` 确认测试模板的初始世界、改库存并追加家庭后的世界和 CSV 名册分别逐字节一致。
  - 固定 M0 世界及环境执行 `tools/bench_loader.py`。Windows 8 个独立进程的构建、导出、加载、启动并运行一轮中位数为 6.419 / 8.082 / 22.948 / 15.367 ms，Linux 单次为 6.918 / 15.349 / 11.729 / 12.830 ms。加载结束、运行后累计峰值增量分别为 Windows 最大 7,667,712 / 12,926,976 B，Linux 6,819,840 / 12,533,760 B。文件大小和 SHA-256 同 M0，上界未突破。
  - Windows 导出比 M0 单次基线慢逾 15%。并行构建期间各阶段耗时波动，导出仍经同一个内核编码和原子写入入口。另在同一进程交替运行原入口和新入口各 20 次，保持世界与参数不变，导出中位数分别为 8.309 / 8.278 ms，其余三阶段差距均小于 7%。未复现由新入口引入的稳定耗时增长，保留无并行负载时的复核项。
  - 接入 M1 随机规则后，同版本隔离副本执行 `uv run python tools/run_gates.py`，Rust 117 项、Python 904 项通过，另有 1 项 Rust 手动基准忽略。Windows 和 Linux 分别运行 `uv run pytest -q driver/test_loader*.py`，各 155 项通过。两平台初始世界、离线编辑后世界、CSV 名册、随机规则世界、工资与资产预览都经 `cmp` 确认逐字节一致。[手册示例](SPEC.md#模板名册和离线追加)运行通过。
  - 中途 `test_thresholds_per_operation[0]` 在 Windows 替换文件时报拒绝访问，原阈值组独立重跑三次均通过。分块失败诊断用例一度缺少批次和序号，核对发现测试和 M1 实现取自不同时间，更新为同一份源码后通过。纳入并行窗口的 Windows 文件占用重试修正后，再跑完整门禁，Rust 118 项、Python 904 项通过，另有 1 项 Rust 手动基准忽略。重跑 Loader 155 项通过，五份输出与上述 Linux 结果仍逐字节一致。
  - 同 M0 的 release 环境执行 `uv run python tools/bench_loader.py --case fixed`，四阶段分别为 Windows 6.537 / 5.740 / 19.419 / 12.859 ms、Linux 6.189 / 11.823 / 12.353 / 15.261 ms，均未超过 M0 基线的 115%。加载结束、运行后累计峰值增量分别为 Windows 7,135,232 / 12,951,552 B、Linux 7,618,560 / 13,000,704 B，固定世界字节同 M0。加跑 `--case generated --chunk 1`，Windows 22.909 / 3.427 / 10.955 / 9.417 ms、Linux 20.230 / 10.414 / 5.357 / 15.861 ms，文件均为 197,260 B，SHA-256 为 `f8ac66119128ad9d555c505394e99a3fa6477cc59c87530a9f44a1d2e8df8ecb`。两组的内存和文件均在预估上界内。
- **M2 通过**。`templates.py`、`roster.py`、`offline.py` 与内核 `loader/edit.rs` 已接入 World。验过版本缺失、继承环、别名与随机流、无名对象、标签和改名不改世界字节，稀疏 ID、混合追加、禁止增设机构、原档及别名保护、旧结果及已启动引擎隔离。100 户和 100 家企业后追加的 10 户为 203–212，加载后的种子只影响新增随机规则。
- **M3 部分完成**。`industry.py`、`industry_checks.py`、`preview.py` 与内核 `loader/statistics.rs`、`loader/plan/preview.rs` 已验等权 4、3、3 分配、候选范围、整批替换、缺失输入、移除上游、延迟到货和实际生成记录。跳过、一次和重复预览不改变 revision、ID、正式随机流或世界字节。40 亿家企业的声明仅抽取 16 个样本。见[产业检查与预览](SPEC.md#产业检查与预览)。
  - `test_loader_industry.py` 的两户三企钢厂测试模板在 seed 42 下通过投入产出平衡、生产来源、分时及首批到货前库存、产能和并发用工核对。该测试模板与官方参照世界分开验收。下一步按[施工规格 §1–3](loader/loader-templates.md#1-通用设计原则)实现小型社会，随附参数依据、基准排程和独立预期，再从 `World.preset` 正式构建，复核六项基准及小麦延迟对照。

### 策略接口与运行控制

| 任务 | 承接与交付 | 必验范围 |
|---|---|---|
| [x] 14a 主体作用域与计划（D1） | 接 13c.3–5。[主体作用域](kernel/kernel-policy.md#主体决策作用域)的 `kernel.subjects` 与[同域计划查改](kernel/kernel-policy.md#55-主体计划接口与调用间隔) `add/find/update/delete/ticks`，保留绝对轮次、增量、FIFO 与回滚 | 全局 §2、6 |
| [x] 14b 宏观挂单与全局指令（D1） | 接 13c.6–8、14a。统一[七个宏观入口权限](kernel/kernel-policy.md#52-决策通道)。无参 [`market()`](kernel/kernel-market.md) 读 `kernel.orders`，`allocate()` 经 `kernel.plan` 提交并返回间隔。保留来源校验，`gi` 读数随 15c 验 | 全局 §2–4、6 |
| [x] 14c 运行控制 | 接 13b。[P0](kernel/kernel-tick.md#p0-运行控制) 两类宏、手动中断、全状态编辑、`kernel.run()`、终止收尾与热替换。原生构建见 C1 | 全局 §4、编译 §3 |
| [x] 14d 公开模式切换（D2） | 接 13c.10、14c。[初始模式](kernel/kernel-tick.md#32-中央计划调度)、`kernel.mode`、`kernel.switch`、两种生效时点、冲突回滚、待生效信号入档及分域热替换 | 全局 §3、4、6 |
| [x] 14e 中断另存与对照（D8） | 接 13f、14c。[中断与分支实验](kernel/kernel-snapshot.md#73-中断与分支实验)复用中断和恢复，原档不变，保留恢复校验，不另建编辑器 | 全局 §6 |

### 信息与业务

| 任务 | 承接与交付 | 必验范围 |
|---|---|---|
| [x] 15a 公开行情（D3） | 接 M0、13c.8、13h，切换测试接 14d。由初始单价建立首轮读数，[三个市场 33 项](kernel/kernel-information.md#公开行情-mi)分阶段采集、逐轮发布，核对滚动窗口与恢复 | 全局 §1、3、4、6、7 |
| [x] 15b 加噪与恢复（D3、D4） | 接 15a。[两通道相对误差](kernel/kernel-information.md#两种通道的随机误差)、独立配置、业务随机流隔离、查询一致性与存档往返 | 全局 §1、6、7 |
| [x] 15c 全局信息（D4） | 接 14b、15b，中断另存接 14e。首次启动测算 [`gi`](kernel/kernel-information.md#全局信息-gi)，各阶段增量更新、轮末发布。核对七个宏观入口、聚合、加噪、切换与恢复 | 全局 §1–4、6、7 |
| [x] 15d 持续清算（D5） | 接 13c.9、13h，拍卖权限和行情接 14b、15a。扩展 [`declare_bankruptcy`](kernel/kernel-business.md#持续清算与终止)，覆盖五类处置、清算终止、守恒和回滚 | 全局 §2、5、6 |

### 编译层与两种运行方式（D7）

| 任务 | 承接与交付 | 必验范围 |
|---|---|---|
| [x] C0 运行方式与构建 | [方式选择与构建](compiler/compiler.md#2-从-python-策略构建原生程序)、Python 子集解析与类型校验、错误定位、Rust 生成和 Cargo 构建，保留热替换路径 | 编译 §1 |
| [x] C1 策略与宏 | 接 C0、14a–14e。预编译静态绑定、动态名单按轮核对、原生执行策略和宏、无解释器续跑与[修改后重建](compiler/compiler.md#4-装载与跨版本续跑) | 编译 §1、3，全局 §6 |
| [x] C2 原生扩展 | 接 C0。[映射和依赖注册](compiler/compiler.md#原生扩展)、Rust 和 C/C++ 接入、类型与调用校验，明确第三方责任 | 编译 §2 |
| [x] C3 数值库 | 接 C2。[首批 NumPy 子集](compiler/compiler.md#数值函数契约)、标准导入、按需转译、投入产出算例与构建诊断。SciPy 沿用扩展机制 | 编译 §2 |
| [ ] C4 全量联调 | 前 17 项全部验收后，在同一版本上按[场景 8](ACCEPTANCE.md#8-策略运行方式与构建)跑热替换、编译各自搭配默认市场、中央计划的四种组合 | 全局 §1–8、Loader §7.1–7.3 和编译专项全表 |

### 策略、控制与编译验收记录

- **14a**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。场景 2、6 验清算后有效名单、各队列查改与撤单、分域到期、并发顺序、恢复及失败重试。独立执行 `python -m pytest -q driver/test_subject_plan.py driver/test_scopes.py driver/test_plan.py driver/test_intervals.py driver/test_parallel.py`，132 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 95 项、Python 727 项，另有 1 项手动基准未运行。首次基线遇到并行 Loader 模块缺失，复跑 Rust 91 通过，旧扩展对新增 subjects 用例 6 失败、其余 667 通过。重建后消除，百户装载用例也已通过。

- **14b**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。场景 2–4、6 覆盖七入口的阶段视图、无参撮合与全局排程、试算、来源、准入和恢复。独立执行 `python -m pytest -q driver/test_macros_view.py driver/test_channels.py driver/test_market.py driver/test_quotes.py driver/test_allocation.py driver/test_execution.py driver/test_intervals.py driver/test_sorting.py driver/test_snapshot.py driver/test_switching.py driver/test_admission.py driver/test_pricing.py driver/test_delivery.py`，308 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 97 项、Python 754 项，另有 1 项手动基准未运行。首次收集测试时两处导入顺序错误已修复。gi 数值留到 15c。

- **14c**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。全局场景 4、编译 §3 验手动与条件中断、条件终止、跨宏状态编辑、失败回滚和热替换。独立执行 `python -m pytest -q driver/test_control.py driver/test_switching.py driver/test_intervals.py driver/test_channels.py driver/test_move_log.py`，101 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 100 项、Python 778 项，另有 1 项手动基准未运行。中断存档的续接位置归 14e。

- **14d**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。场景 3、4、6 验启动模式、轮前与下一轮切换、重复与冲突、回滚、信号存档、继承与分域替换。独立执行 `python -m pytest -q driver/test_public_switch.py driver/test_switching.py driver/test_control.py driver/test_market.py driver/test_snapshot.py`，160 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 102 项、Python 807 项，另有 1 项手动基准未运行。共享扩展被占用后已用 uv sync 恢复安装，14d 至 C2 完整门禁使用 `UV_PROJECT_ENVIRONMENT=build/strategy-venv`。

- **14e**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。场景 6 验首轮与第 11 轮中断另存、终止续接、原档保护、旧版重绑、旧模式入口移除、业务失败回滚及多种子对照。独立执行 `python -m pytest -q driver/test_control_save.py driver/test_control.py driver/test_public_switch.py driver/test_snapshot.py driver/test_experiment.py driver/test_intervals.py`，127 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 117 项、Python 862 项，另有 1 项手动基准未运行。手册 7 段示例通过。曾遇 M1 模块未就绪及 Loader 导出临时拒绝访问，阈值用例单独复验和全量重跑均已通过。

- **C0**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。编译 §1 验四种配置、错误定位、Rust 转译、Cargo 构建、大整数优先级与分域热替换。独立执行 `python -m pytest -q driver/test_compiler.py driver/test_public_switch.py driver/test_switching.py`，103 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 118 项、Python 905 项，另有 1 项手动基准未运行。

- **C1**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。编译 §1、3 和全局场景 6 验离线原生运行、动态名单、P0 宏、双向切换、旧档重建续跑与热替换存档互读。独立执行 `python -m pytest -q driver/test_native.py`，7 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 118 项、Python 912 项，另有 1 项手动基准未运行。首次构建时权限检查误用了桥接层字段，改由原生策略上下文检查后通过。另跑 `cargo test --locked --offline --manifest-path ese/native/Cargo.toml --target-dir build/native-test`，95 项通过、1 项手动基准未运行。手册的构建与续跑示例实测通过。

- **C2**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。编译 §2 验 Rust、C/C++ 标量与数组接口、静态库头文件、平台、符号、签名、越界定位及非零返回时回滚。独立执行 `python -m pytest -q driver/test_extensions.py`，19 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 118 项、Python 931 项，另有 1 项手动基准未运行。手册的 C 扩展示例实测通过。

- **C3**（ese_kernel 0.2.0，基于 1b0c350 的工作区）。编译 §2 验按需映射、NumPy 和 SciPy 求解与求逆、广播、切片、归约、诊断与整轮回滚。投入产出解为 `[5, 4]`，均值按 p=2 写入 `200, 300`，1,570 组定点转换与精确分数一致。独立执行 `python -m pytest -q driver/test_numeric.py`，38 项通过。完整门禁 `uv run python tools/run_gates.py` 通过 Rust 118 项、Python 969 项，另有 1 项手动基准未运行。本批恢复默认 `.venv`。另跑原生内核 Rust 测试，95 项通过、1 项手动基准未运行。手册的策略与编译示例均运行通过。执行 `python -B tools/check_compiler_numeric.py --linux docker`，首次未连接到已停止的 Docker 引擎，启动后用本地断网容器复测并恢复停止状态。Windows 与 Debian 12.11 均为 x86_64、rustc 1.87.0，各用优化级别 0 和 3，每组 44 行、109 个 f64 和 22 个 i64，四组输出逐位相同，SHA-256 为 `9e2f078377aeab01c9d6be17b76f0379fcd75bafa608fe16ec8555cf7570342c`。

### 信息与业务验收记录

- **15a 通过**（1b0c350 工作区，ese_kernel 0.2.0，世界 v9）。`uv run python tools/run_gates.py` 改前 Rust 118、Python 969，改后 Rust 118、Python 994 项通过，各有 1 项 Rust 手动基准忽略。Windows 沙箱内 uv 缓存写入受限，完整门禁在沙箱外执行。
  - `python -m pytest -q driver/test_information.py driver/test_business.py driver/test_snapshot.py driver/test_channels.py driver/test_parallel.py driver/test_public_switch.py driver/test_control_save.py driver/test_allocation.py driver/test_market.py` 通过 276 项，含新行情 23 项。旧回归把两笔数量 2、4 和单价 19、13 的成交均价定为 16，按数量加权修正为 15。原有行情消耗业务随机序号的断言同步改为只计实际裁员。违约存档保留窗口合计，逐笔事件仍不入档。
  - `python -m pytest -q driver/test_native_information.py` 两种模式各 1 项通过。验证三类市场 33 项、两次挂单采样、初始物价、窗口滑出、切换、4/7/9 轮续跑、整轮回滚与 i128 边界。手册行情示例实测通过。

- **15b 通过**（同一工作区，基线为 15a 门禁）。`uv run python tools/run_gates.py` 通过 Rust 120 项、Python 1009 项，另有 1 项 Rust 手动基准忽略。两通道各用百万分比精确配置，随机序号由通道、轮次、阶段、记录及字段顺序确定，恢复由已保存的取样贡献和下一轮坐标续接。
  - `python -m pytest -q driver/test_information_noise.py driver/test_information.py driver/test_snapshot.py driver/test_channels.py driver/test_public_switch.py` 通过 109 项，含噪声专项 14 项。`driver/test_native_information.py` 3 项通过。验过零幅度、5% 保留贡献、足额违约独立加噪、最小成交权重、查询顺序、业务随机流与溢出重试。`gi` 的取样和聚合随 15c 验收。

- **15c 通过**（同一工作区，基线为 15b 门禁）。`uv run python tools/run_gates.py` 通过 Rust 120 项、Python 1017 项，另有 1 项 Rust 手动基准忽略。首次编译发现可用人数表在共享时直接写入，改为变化时写时复制。按最终净变动发布账格，两侧复用雇佣读数，库存与开工上限按需查询。
  - `python -m pytest -q driver/test_global_information.py driver/test_information_noise.py driver/test_information.py driver/test_channels.py driver/test_macros_view.py driver/test_control_save.py driver/test_snapshot.py driver/test_business.py driver/test_public_switch.py` 通过 217 项，含全局信息专项 7 项。`driver/test_native_information.py` 4 项通过。覆盖七个宏观入口、主体越权、同版本聚合、加噪与跨阶段回滚、切换、发薪、4/7/9 轮续跑、中断编辑另存和初始世界不变。手册行情与全局查询示例实测通过。

- **15d 通过**（同一工作区，基线为 15c 门禁）。`uv run python tools/run_gates.py` 通过 Rust 121 项、Python 1079 项，Rust 另有 1 项手动基准。首次单编译时清算错误类型未转换为策略错误，修正后重验通过。银行对偿债后的新旧案件按序处置，拍卖仅银行能安排，保留原 ID 序列返回形式。已破产且清算未结束的企业仍列入案件，旧策略须按 `bankrupt` 区分。
  - `python -m pytest -q driver/test_liquidation.py driver/test_business.py driver/test_delivery.py driver/test_admission.py driver/test_execution.py driver/test_global_information.py driver/test_information_noise.py driver/test_information.py driver/test_scopes.py driver/test_subject_plan.py driver/test_public_switch.py driver/test_snapshot.py` 通过 315 项。其中 15a–15d 四个热替换专项共 102 项，清算占 58 项。覆盖五类处置、顺序与权属、银行拍卖不可改删、税后净款、违约和行情只记一次、分批完工计薪、清算终止、非法存档和回滚。
  - `python -m pytest -q driver/test_native_liquidation.py` 通过 4 项。两种经济模式下，第 2 轮热替换存档转原生续跑至第 4 轮，末态与热替换连续运行逐字节一致。`cargo test --locked --offline --manifest-path ese/native/Cargo.toml --target-dir build/native-test` 通过 98 项，另有 1 项手动基准。
  - `cargo test --locked --offline --release --manifest-path kernel/Cargo.toml --target-dir build/verify-release-15d --lib` 通过 120 项，追加 `runtime::schedule::tests::benchmark_schedule -- --ignored --exact --nocapture` 后手动基准也通过。debug 验 A1 搬运缺额，两个构建均验证 A3 先于 A2、自动断言开关、非负、累计、溢出和非法恢复。手册行情、全局信息与清算示例通过。补充对照 5 种窗口共 500 个商品行情读数、35 次存档往返及 50 轮全局明细与实际账本，均一致。

### 最终验收

- [ ] AUDIT 全设计覆盖审计。含 C4 在内的前 18 项全部通过后执行。以本版[内核 §0–7](kernel/kernel.md)、[Python 策略](python-policy.md)、[Loader](loader/loader.md) 和[编译层](compiler/compiler.md)为清单，逐条核对，包含沿用的既有功能。本轮排除[暂不排期](#暂不排期)的事项和 [Loader 后续任务 M4–M8](#loader-后续任务)。
  1. 按“设计条款 → 交付批次 → 实现位置 → 测试用例 → 本版实测结果”逐条留证。反查三份验收表、[目标接口](target-api.md)、[示例](examples.md)和[驱动手册](SPEC.md)，找出未排期、未接入、漏测或文档与实现不符的条款。
  2. 复核完整门禁、四种组合、存档与重建续跑、跨平台确定性、release 性能及资源基准。逐项记录证据，不能用历史通过数或任务勾选代替。
  3. 缺项记回对应批次，修复后重验受影响批次及 C4，再复审。仅在本版每条要求均有通过证据、无未解决差异时勾选。此处只记审计版本、覆盖情况、结论和证据链接，明细随批次记录归档。

### 暂不排期

- [信息通道](kernel/kernel-information.md)的系统性偏差保留 `[TODO]`。
- [银行借款](kernel/kernel-policy.md)（D6）保留 `[TODO]`，当前禁止银行作为借款人。
- 饥荒等官方干预工具、真实经济数据校准与 Loader 独立发包暂不实施。

## Loader 后续任务

M4–M8 单独排期，不计入本轮 C4 和 AUDIT 的前置项。按技术依赖，M4、M6、M7 均可从 M3 接续，模板和通用分析无需等待求解器。

构建入口见[三种构建方式](loader/loader.md#01-三种构建方式)。验收按 [Loader §7.4](loader/loader-acceptance.md#74-后续验收范围) 的交付名称选行，结果记在本节对应批次。求解算法、替代配方、联产及无解处置等未定规则见 [Schema §4.5](loader/loader-schema.md#45-后续扩展主动求解产业结构)。

| 任务 | 前置验收 | 交付 | 验收要点 |
|---|---|---|---|
| [ ] M4 产业结构求解 | M3 | 从人口与人均需求或直接给定的最终需求出发，按生产路径、投入系数和库存变化求各商品总产出 | 用可手算案例核对非负产出和逐项平衡，区分缺失输入、无可行解和资源缺口 |
| [ ] M5 企业、劳动力、库存和资金配置 | M4 | 结合产能、开工、到货和收付款排程，把目标产出转为可编辑的世界声明 | 核对企业数取整后的产能、用工峰值、首批到货前库存和分时资金缺口，验证声明可修改、检查和构建 |
| [ ] M6 其余三个官方模板 | M3 | 按[官方模板契约](loader/loader-schema.md#46-官方社会模板体系)分别交付[农业社会](loader/loader-templates.md#4-农业社会)、[工业社会](loader/loader-templates.md#5-工业社会)和[现代工业社会](loader/loader-templates.md#6-现代工业社会)，随附参数依据、基准场景和独立核算的预期值 | 各自复现基准，按 Loader §7.1 验工程正确性与经济可行性，三者均通过后勾选 |
| [ ] M7 通用经济分析 | M3 | 从声明、基准排程和正式生成记录计算指标，生成[投入产出表、产业关系图与统计图表](loader/loader-schema.md#47-经济分析与报告) | 用小型社会和用户自建世界核对数据来源，区分计划量、实际生成量、预览估计值与缺项 |
| [ ] M8 经济学总报告 | M4–M7 全部通过 | 汇总四个模板和 M7 图表，编写一份《Loader 经济学原理与社会模板分析》（`docs/loader/loader-economics.md`），解释理论、推导方法和参数选择 | 按 Loader §7.1 第三层评审经济学合理性，追溯参数与图表，核对敏感性分析、适用条件与模型局限 |
