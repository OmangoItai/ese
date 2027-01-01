# ESE 施工任务单

> **常规构建、测试和验证须为全机保留至少 500 MB 可用物理内存。** 按[仓库规则](../../AISTART.md#3-构建与验证)监护，独立且写入隔离的任务可并行。触线或采样失败时停止，记录实际覆盖范围，未完成的用例保持待验收。[R6.1 三场压测](#r61-压测方案与验收标准)沿用单独的监护规则。

## 当前待办

**[R8 发布前仓库整理](#r8-发布前仓库整理)**　R8.1–R8.6 与 [esey P13.1–4](../../esey/docs/PLAN.md#p13-发布前仓库整理协作) 已完成整理，尚欠 [macOS 监护实测](#r84-三平台内存监护)。[R8.7 正式发布](#r87-正式发布准备)已选 MIT，待核对署名和材料授权、确定版本及交付范围。

<details>
<summary>已结项的引擎能力、压测和研究</summary>


**平级目录迁移 M0–M4 已通过。** 详见[迁移验收记录](#迁移验收记录)。esey 后续工作按[框架任务单](../../esey/docs/PLAN.md#当前待办)和明确委托单独安排。

**[U1 实际值与存储整数](#u1-实际值与存储整数) U1.1–U1.4 已通过[独立验收](#u1-验收记录)。** 热替换与原生策略可选 `units="actual"`。世界精度由内核取得，原整数接口与持久化格式保持不变。

**[CP1 `allocate` 模式下的主体申报](#cp1-allocate-模式下的主体申报) CP1.1–CP1.6 已通过[独立验收](#cp1-验收记录)。** 两种内核模式共用到期决策与挂撤单处理。`allocate` 模式下，主体可申报，`allocate()` 决定如何分配及何时清空申报。

**[D1 银行偿债策略入参](#d1-银行偿债策略入参) 已通过[独立验收](#d1d2c5mq1-验收记录)。** `order_debts(debts)` 直接接收本轮待偿债务的只读序列，保留有序实付方案和缺省偿债规则。

**[D2 银行交付排序入参](#d2-银行交付排序入参) 已通过[独立验收](#d1d2c5mq1-验收记录)。** `order_due(orders)` 读取本批到期成交单的只读序列，仍返回有序的成交单 ID。

**[RC1 运行暂停与恢复](#rc1-运行暂停与恢复) RC1.1–RC1.6 已通过[双端验收](#rc1-双端验收记录)。** 热替换与原生均可用 `interactive=True` 在原实例中暂停、[批量读写](design/interfaces.md#暂停读写)、修正后继续或主动终止。独立原生程序用 `--interactive`。已具备 [esey P5.9](../../esey/docs/PLAN.md#存档与控制) 复验条件。

**[C5 编译范围与诊断](#c5-编译范围与诊断) 已通过[独立验收](#d1d2c5mq1-验收记录)。** ESE 报告转译失败的文件、函数、行列和原因。[esey](../../esey/docs/PLAN.md#编译接入) 可据此回查自己的输入。

**[MQ1 匹配剩余量与订单剩余量](#mq1-匹配剩余量与订单剩余量) 已通过[独立验收](#d1d2c5mq1-验收记录)。** 按匹配与实际成交两个时点统一全仓用词，保留现有执行和核账规则。

**[C6 原生策略转译优化](#c6-原生策略转译优化)与 [esey P8](../../esey/docs/PLAN.md#p8-编译策略适配) 已通过[联合验收](#c6-验收记录)。** ESE 和 esey 原生策略默认构建 Release，显式 `debug=True` 选择 Debug。

**[R6.1 整体压力测试](#r61-压测方案与验收标准)已结项。** 优化后[50 万主体编译运行](#r61-当前工作区-rust-单场)连续满载 100 轮，平均每轮 8.294 s，工作集峰值 2.04 GB，末态核账通过。[优化前三场](#r61-定轮三场启动记录)中，500 万主体首轮因内存不足停止，50 万主体编译运行和直接运行分别完成 302 轮和 5 轮，均未达到原定 3,650 轮。

**[R6.2 源码性能审计与按需优化](#r62-源码性能审计与按需优化)已结项。** [专项复验](#r62d-市场校验与入队)中，5,000 主体 Rust 场的 P3.2 平均耗时降低 21.2%，整轮降低 3.3%。200 主体 esey 场未见稳定提速。

**[R7.1 四项研究改用 esey 和 R7.2 运行成本](#r7-正式研究迁移摘要与双语首页)已通过联合验收。** 蛛网、零智能拍卖和 Scarf 只运行 Rust Release 编译策略，列昂惕夫经 [esey P9](../../esey/docs/PLAN.md#p9-静态产业求解) 验证 Loader。10 张表的业务字段和 14 张图均与历史结果一致。[R7.3 至 R7.5](#r73-至-r75-试读与验收记录) 已完成独立试读、四篇摘要、研究目录及双语首页验证。

</details>

## R8 发布前仓库整理

**状态**　2027-01-01 完成独立清点和计划编制。随后获准实施整理，正式发布尚未授权。表中的改前实测保留当时的版本和路径。ESE 负责联合验收，esey 按 [P13](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)交付本方结果。按 [联合开发](../../AISTART.md#联合开发)逐批授权，接口、锁、快照或环境变化时重验受影响项。保留经济规则、业务逻辑、公开导入和实验结果，不重开 [R6 整体压力测试](#r6-整体压力测试与最终验收)正式场。R8 沿用从 [R0 仓库整理](design/history/PLAN-R0-R3.md#r0-仓库整理与项目交付规范化)开始的任务编号。

[清点](#r81-仓库清点与基线) · [测试](#r82-驱动与测试分离) · [发行包](#r83-发布包精简) · [工具](#r84-工具目录整理) · [归档](#r85-开发文档归档) · [首页和示例](#r86-首页及资源整理) · [发布](#r87-正式发布准备)

### 独立复核与优先级

<details>
<summary>整理前的 13 项发现（旧快照 109b4b3）</summary>

| 编号 | 优先级 | 结论、影响和处理批次 |
|---|---|---|
| 01 | 高 | 成立。[驱动](../driver/)的 104 个文件含 13 个运行模块、88 个测试和 3 个辅助文件。测试还覆盖 Loader、编译器、宿主和交付工具。R8.2 |
| 02 | 高 | 成立。ESE 两种发行物均带入上述 91 个非运行文件及 6 个 R6 Rust 示例。源码树与发行物分开验。R8.3 |
| 03 | 高 | 复现 5 个收集错误。仅两对模块同名，另三处错导入。仅改文件名仍有跨测试依赖。R8.2 |
| 04 | 高 | 成立。35 项中 R6 占 12 个程序和 6 个测试文件。部分复验还校验旧目录名、旧锁和构建指纹。区分可移植检查与历史重放。R8.4 |
| 05 | 高 | 由中上调。两项工具共 3 处直接导入测试，若先移测试就会中断。另有两产品内部共 101 条 `from test_*` 语句。先抽公用代码。R8.2、R8.4 |
| 06 | 中 | 成立。两份 PLAN 原有 730、414 行，混合当前入口、验收规格、已结任务与日志。保留验收依据及跨产品锚点。R8.5 |
| 07 | 中 | 部分重叠。[性能报告](../../PERFORMANCE.md)与双语首页第 5 节复用数据和四张中文图，报告另有负载估算依据。保留独有材料，从报告侧去重。R8.6 |
| 08 | 中 | 插图大多已分语言。封面有引用，当前工作树仅一张旧英文插图无文档入链。教学程序已集中在 `esey/examples/`，查找入口分散。R8.6 |
| 09 | 中 | 成立。框架验收清单仅 6 项，索引有 7 个样例，工作树有 8 个。链接检查漏扫 Skill，示例执行还受代码围栏和安装模式限制。R8.6 |
| 10 | 发布前确认 | 缺 `LICENSE`、`CHANGELOG.md`，ESE、esey 和根工作区为 `0.0.0`。内核版本不同。用户确认后才能定稿。R8.7 |
| 11 | 阻断交付 | 新发现。4 张英文图和面包店程序尚未跟踪，现有索引检查能通过旧首页。直接交付索引会遗漏工作树新版，只纳入首页会断链。R8.1、R8.7 |
| 12 | 高 | 新发现。默认 pytest 只指向驱动。[交付工具](../../tools/verify_delivery.py)的 200 项必备清单未逐列压测图、Skill 和教学程序。基础门禁不含 esey、研究 pytest、工具测试及四项实验重跑。R8.2、R8.6、R8.7 |
| 13 | 高 | 新发现。工作区可编辑安装可掩盖 wheel 缺资源。`ese` 未限定 `ese-kernel` 版本，esey 却精确依赖 ESE。根选装项只属工作区。R8.3、R8.7 |

</details>

### 建议目录及保留范围

<details>
<summary>目录布局和原位保留范围</summary>

下图展开职责边界，花括号表示并列项。各批路径表合起来覆盖全部拟迁项，未列为移动的文件保持原位。`LICENSE` 和 `CHANGELOG.md` 为拟新增项。

```text
./
├── .gitattributes  .gitignore  pyproject.toml  uv.lock  AISTART.md
├── README.md  headup.png  PERFORMANCE.md  LICENSE  CHANGELOG.md
├── ese/
│   ├── pyproject.toml  driver/
│   ├── ese/{loader/,compiler/,native/{Cargo.toml,Cargo.lock,bridge.rs,src/}}
│   ├── kernel/{pyproject.toml,Cargo.toml,Cargo.lock,src/,examples/r6/}
│   ├── tests/{conftest.py,driver/,loader/,compiler/,native/,ese_fixtures/}
│   └── docs/
│       ├── PLAN.md  PRODUCT.md  README.md  quickstart.md  api.md  examples.md
│       ├── SPEC.md  compiler.md  loader.md  images/{en/,zh-CN/}
│       └── design/{README.md,ACCEPTANCE.md,interfaces.md,python-policy.md,units.md,
│                   kernel/,loader/,compiler/,vectors/,history/}
├── esey/
│   ├── pyproject.toml  verify.py  src/esey/  tests/{test_*.py,bench_*.py,esey_fixtures/}  examples/
│   ├── skills/esey/SKILL.md
│   └── docs/{PLAN.md,esey.md,syntax.md,quickstart.md,prototypes.md,history/}
├── research/
│   ├── README.md  EVALUATION.md  loader/{README.md,reproduce.py,figures/}
│   ├── leontief/{SPEC.md,SUMMARY.md,data/,figures/}
│   └── {cobweb,zi,scarf}/{SPEC.md,SUMMARY.md,data/,figures/,native/}
└── tools/
    ├── README.md  limited_run.py  check_docs.py  run_gates.py
    ├── verify_delivery.py  verify_research.py
    └── checks/  benchmarks/{bench_*.py,r6/}  tests/  fixtures/
```

- **原位保留**　`ese/driver/` 的 `control、declarations、edits、ese_driver、information、move_log、native_control、plan、policies、run_control、scopes、snapshot_reader、tick_runner` 共 13 个 `.py`。保留 `ese/ese/` 全部 56 项、`ese/kernel/` 全部 92 项在仓库中的布局，含两份 Cargo 锁、MPFR、R6 源码。保留 `docs/design/vectors/` 两份 v9 向量及既有历史。`research/` 全部 82 项含各实验原位程序、测试、15 份数据和 19 幅图，路径引用随调用方更新，数据、图表和经济断言不变。
- **候选交付**　按 R8.1 核实已有修改及未跟踪材料。原始流水、构建归档、旧环境和历史运行目录一律原位保留在本机，不清理、不打包。未经明确授权不暂存、不提交、不推送、不改写历史。

</details>

### 各批共用验收

1. **监护与隔离**　以下命令从仓库根或对应副本根执行。Windows 每条构建、测试、检查命令前统一加 `python -B tools/limited_run.py`，含 uv、Cargo 及独立脚本。按[进程树限额](../../tools/README.md#进程树限额)在启动前、运行中每 50 ms 和退出时采样。可用物理内存 ≤ 500,000,000 B 或采样失败即停，余项待验。独立任务按预估峰值和余量逐组调度，写目录、缓存、环境隔离，共享环境与先后依赖串行。
2. **每次迁移前后**　冻结索引及含既有未提交修改的候选副本，分别记录路径、大小、SHA-256、忽略原因、版本和锁。按本批映射逐件消账，纯移动逐字节相同，拆分、合并、改引用和新增项逐一说明。复查大小写、空文件、重名、未跟踪与误忽略。出现无去向文件、非预期改写或覆盖他人修改即停。
3. **逐项比对**　目录、构建或跨层变更均先验关键路径，再重收 R8.1 各组及忽略项。对旧 nodeid 只映射文件路径，按多重集比对函数、参数、实跑和跳过原因，新增项另列。核对基础与选装导入来源、R8.3 包内清单及本地链接。按[独立验收](../../AISTART.md#3-构建与验证)在对应交付快照完成 R8.7 的适用全套，副本已覆盖的项目不重复跑。纯文档修改只查链接、首页双语结构及受影响示例，保留既有代码结论。
4. **全仓文档与首页保护**　逐批扫描根目录、AISTART、两个产品全部手册、设计、PLAN、历史、Skill、研究和工具说明，涵盖路径、命令、代码块、图片、大小写、锚点及反向链接。运行 `python -B tools/check_docs.py --links` 和 `git diff --check`。根目录只维护一份双语 [README.md](../../README.md)，中文和英文在各自的折叠区直接编辑。整理仓库时保留两种语言的原文、代码、数据和顺序，仅调整必要的链接、图片引用、锚点和导航。
5. **交接**　各批下列“实测”限改前审查。实施后在对应条目追加快照、命令、平台版本、最低可用量、进程树峰值、实跑/失败/跳过、原因与遗留，核对 [P13 交接](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)后只在此记录联合结论。所有应验项通过方可勾选。

### R8.1 仓库清点与基线

**本次快照**　2027-01-01，`main` 的 `c4c2e23f2c15`，索引摘要 `8a418332d002729c`。工作树干净，487 个文件共 15,814,162 B，四幅英文压测图和 `bakery.py` 已随首页提交。保留逐文件哈希、快照和忽略清单。索引清点通过，65 篇、2,451 条链接、42 幅 SVG，验后文件一致。以下 `109b4b3` 的缺项仅属旧快照。

- [x] **独立审查。** 分开核对实际索引、工作树、忽略范围和现有门禁，建立下表。此次路径全部原位，只有本 PLAN 与 [esey PLAN](../../esey/docs/PLAN.md)补充计划。
- [x] **迁移前冻结。** 获准实施后重新核对差异，按下列命令保存可恢复的候选副本、文件哈希、完整 nodeid、Rust 用例和跳过清单、示例与包清单，作为 R8.2–R8.7 共同输入。按[基线复用条件](../../AISTART.md#3-构建与验证)补齐受影响的改前实跑。所有交付文件有来源和去向，未决项明确列出，清单差异可解释才开始迁移。

<details>
<summary>改前清点命令、目录与环境清单</summary>

**Git 与目录实测**　2027-01-01，`main`，HEAD `109b4b3b6e4c`，无暂存差异，`git ls-files --stage -z` 的 SHA-256 前 16 位为 `8984d21281b9908f`。用 `git status --short --branch --untracked-files=all`、`git diff --stat`、`git diff --cached --stat`、`git ls-tree -lr HEAD`、`git ls-files -co --exclude-standard -z` 核对。

| 改前范围 | 文件与去向 |
|---|---|
| 索引 | 482 项，Git 对象合计 15,702,729 B。根 9，`ese/` 318（配置 1、驱动 104、包 56、内核 92、文档 65），`esey/` 38，`research/` 82，`tools/` 35。索引无同内容 blob 重复 |
| 工作树 | 跟踪文件实际 15,744,082 B，加 5 项为 487 项、15,774,554 B。按文件 SHA-256 未见完全相同副本。最大的三项为 Scarf 的 `trades.csv`、`probe.csv` 和封面，均保留。含本机换行的字节数与 Git 对象分别记账 |
| 既有未暂存 9 项 | `README.md` 和当时的独立中文稿、`ese/docs/images/{en,zh-CN}/architecture.svg`、`esey/docs/{PLAN,quickstart}.md`、`esey/skills/esey/SKILL.md`、`research/README.md`、`research/cobweb/SUMMARY.md`。保留现状，尤其是索引尚无的 P12 |
| 未跟踪 5 项 | `ese/docs/images/en/stress-{capacity,endurance,memory,runtime}.svg`、`esey/examples/bakery.py` 均被现行首页引用。列为原位必交候选，连同使用它们的版本一起核对，当前未纳入索引 |
| 忽略 | `git ls-files -ci --exclude-standard` 为空。`git ls-files -oi --exclude-standard --directory` 见 20 个目录，含 10 处 `__pycache__/`、两处 Rust `target/` 和根 `.pytest_cache/、.uv-cache/、.venv/、.workbuddy/、build/、reports/、tmp/、worlds/`。`git check-ignore -v --no-index <路径>` 核实上述规则，5 个候选、抽查的正式数据、向量与三份锁均未命中。迁移时再逐项查目标路径，防止通配规则误吞 |

**隔离实测**　Windows 11 x64，监护及工具单测用 Python 3.13.2，工作区用 CPython 3.12.11、uv 0.8.22、pytest 9.2.0、maturin 1.16.0、Rust 1.87.0。索引用 `python -I -B tools/verify_delivery.py --inventory-only` 导出。工作树按 487 个文件逐字节复制到仓外临时目录，独立离线缓存和环境。首次 `uv sync --locked` 在含 `#!sandbox` 的临时路径报本地 URL 冲突，改用无 `#` 的独立路径后通过。先基础同步，再 `uv sync --locked --extra esey`。用副本解释器 `python -I -B` 核对 Loader、编译器、`driver.tick_runner` 来自副本，扩展来自新环境，基础无 esey，选装后框架来自 `esey/src`。同步、收集与内核包构建进程树峰值 1,053,429,760 B，工具与 Rust 列表组峰值 1,839,112,192 B，两组最低可用量均为 3,062,370,304 B。

| 清单命令与口径 | 改前结果 |
|---|---|
| 选装副本 `python -B -m pytest --collect-only -q -p no:cacheprovider <目录>`，四次独立进程 | `ese/driver` 88 文件 1,688 项，`esey/tests` 11 文件 190 项，`research` 6 文件 77 项，`tools` 8 文件 40 项。合计 113 文件、1,995 个不同 ID。各组按 ID 排序以 LF 连接、无末尾换行的 UTF-8 SHA-256 前 16 位依次为 `e42ae32b61fe4c2b`、`983be61ee86c93d2`、`96f3422e3756c427`、`57857dd6313a2553` |
| 同命令依次传 `ese/driver esey/tests`，再追加 `research tools` | 分别只收 1,807、1,924 项，均报 5 错，退出码 2。两次均比各自分收少 71 项。不可将失败时的数目用作迁移基准 |
| `cargo test --lib --locked --manifest-path <清单> -- --list`，另加 `--ignored` 重列 | `ese/kernel/Cargo.toml` 共 156 项含忽略 9，`ese/ese/native/Cargo.toml` 共 151 项含忽略 10。两套 Debug 分开比对。Python 与 Rust 收集只证明发现范围，未执行全量回归 |
| `python -B tools/check_docs.py --links` | 索引副本 65 篇、2,364 个本地链接、38 幅 SVG，482 项复核未改。工作树副本 65 篇、2,388 个链接、42 幅 SVG。另仅在检查进程中将 `esey/skills` 加到 `SECTIONS` 后 66 篇、2,437 个链接、42 幅 SVG，均通过。仅旧索引通过不能证明新版齐备 |

</details>

**冻结副本实跑**　Windows 11 x64，Python 3.12.11、uv 0.8.22、pytest 9.2.0、maturin 1.16.0、Rust 1.87.0。首次离线同步缺少锁定的 maturin，改用已有离线缓存及 UTF-8 日志。`uv sync --locked` 基础、选装均成功。各组按上表目录执行 `python -B -m pytest -p no:cacheprovider -q -rs`，驱动 1,688、框架 190、研究 77 全过，工具 34 过、6 条件跳过。两份 Cargo 清单分别执行 `cargo test --locked --lib`，通过 147/141 项，忽略 9/10 项。基础文档原有 10 页 52 段和三包构建通过。资源中断见 [R8.4](#r84-三平台内存监护)，恢复组最低可用量 753,242,112 B，峰值 1,590,755,328 B。快照、ID 与变更清单留在本机 `tmp/r8/`。

### R8.2 驱动与测试分离

- [x] **解除扁平导入与路径耦合。** 依赖 R8.1，联合 [P13.1](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。覆盖[全局场景](design/ACCEPTANCE.md)、[Loader 验收](design/loader/loader-acceptance.md)、[编译验收](design/compiler/compiler-acceptance.md)及[存档互操作](design/kernel/encoding.md#4-两轮互操作算例)。运行模块及原有兼容入口保留。

| 原路径（相对 `ese/driver/`） | 拟到（相对 `ese/tests/`，保留文件名） | 数量 |
|---|---|---:|
| `test_loader*.py` | `loader/` | 20 |
| `test_compiler*.py`、`test_{c6_direct,extensions,numeric}.py` | `compiler/` | 7 |
| `test_native*.py`、`test_c4*.py`、`test_{interactive,interchange}.py` | `native/` | 16 |
| 扣除以上三组的所有 `test_*.py`，含 `test_documentation.py`、`test_market.py` 和 `test_execution.py` | `driver/`，文档与交付回归仍由基础门禁执行 | 45 |
| `conftest.py` | `conftest.py`，控制夹具作用域 | 1 |
| `failure_fixture.py`、`market_fixture.py` | `ese_fixtures/`，与新增 `esey/tests/esey_fixtures/` 区分 | 2 |

1. 先从 `test_business.world`、`test_interchange` 的市场向量和策略、`test_units_runtime` 的 `actual_schedule/hot` 抽出不依赖 pytest 的最小共用部分到 `tools/fixtures/`。`check_c4_parallel.py`、`bench_units.py` 与测试共同使用。其余测试内部复用的构造器、原生执行器与断言放各产品夹具包，禁止工具或测试从 `test_*` 导入。夹具不进发行包。
2. 按表移动，用 `driver.*` 统一常规导入，保留 `test_tick_compatibility` 真正从顶层模块写档到包导入读档的独立场景。处理 `goods、matching、orders、pricing、sorting` 五个测试的 `sys.path`、互操作向量和诊断文件名。根 `pyproject.toml` 将默认 `testpaths` 改为 `ese/tests`，去掉 `ese/driver` 路径注入。采用独立夹具包和 pytest `importlib` 模式，显式配置测试搜索根，避免 `driver/` 测试目录遮蔽驱动。先验证工具、研究与独立 `-I` 入口，避免把全局导入模式强加给尚未适配的目录。
3. 同改 `run_gates.py` 串行与并行收集路径、分组权重、`verify_delivery.REQUIRED` 及两项直跑入口，保留 `-p tools.run_gates` 和用例核对。直跑专项须能在无 pytest 路径注入下使用夹具。同步 `AISTART.md`、工具手册、研究 Loader 说明、测试内命令和全部反向链接。

**验收**　按 R8.1 分收并以 `ese/tests esey/tests` 正反两序联合收集，再联收 `research tools`。原两产品 1,878、全仓 1,995 项映射后一一相等，零导入错误、重收或漏收。用 `uv run --locked --extra esey python -m pytest -q ese/tests esey/tests research tools` 验运行期导入。分别设置 `ESE_PYTEST_WORKERS=1`、`2` 执行 `uv run --locked python tools/run_gates.py`，比对原 1,688 项和新增项，先留足双进程余量。单独运行 `uv run --locked python ese/tests/driver/test_market.py` 和同目录 `test_execution.py`，核对报价、审批与原向量。检查 `rg -n 'from test_|import test_' ese/tests esey/tests tools` 无残留并复核动态导入。工具归档项按 R8.4 单列。

**本次复验**　冻结副本分别收集 1,688、190、77、40 项，ID 摘要与旧表相同。联收复现 5 错、漏 71 项。迁移后首次收集因同名包遮蔽报错，给两个测试根加包标记后，按路径表逐个映射原 ID，两产品正反序均无漏项和重复。两个直跑程序已核对 50,000 组报价和 100,000 次审批。

**改前实测与遗留**　AST 复核 ESE 52 个文件 90 条、esey 6 个文件 11 条跨测试 `from` 导入，工具 2 个文件 3 条。`test_experiment` 和 `test_market` 各有两份，`test_branches`、`test_extensions_native`、`test_native_control` 又取错 `world/blank`。`test_compiled` 另有 3 处延迟导入 `offers`。联合收集失败待修，未迁移。

**联合回归**　隔离索引 `c4aba88e9baf4c81`（509 文件，与 `c4ef6e8` 索引一致）。按本节命令执行。原 1,995 个 ID 均有唯一映射，另增文档 2、工具 4。两产品联收正反序均为 1,880 项。全仓 2,001 项中通过 1,995，跳过 6 项历史条件用例，49 个子测试通过，耗时 3,124.43 s，最低可用量 753,242,112 B、峰值 1,652,391,936 B。串行门禁 1,690 项通过（2,220.37 s）。双进程在同版代码及后续首页材料的隔离副本中分别通过 896、794 项，ID 多重集相等，无遗漏或重复，最低可用量 753,418,240 B、峰值 2,789,888,000 B。旧环境若设置 `PYTEST_ADDOPTS` 可误将少数用例当作全量，门禁与独验现会清除此项，带筛选复收仍为 1,690 项。交付清单逐一列入 113 个测试模块。

### R8.3 发布包精简

- [x] **让安装内容与运行依赖一致。** 依赖 R8.2 与 [P13.2](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。分别检查 [ESE 的 uv_build 配置](../pyproject.toml)、[内核 maturin 配置](../kernel/pyproject.toml)、[框架配置](../../esey/pyproject.toml)及根工作区。

| 仓内来源 | 当前包内位置 → 目标 |
|---|---|
| `ese/driver/` 中 88+3 项、迁出后的 `ese/tests/`、工具夹具 | 原 `driver/test_*.py`、`driver/conftest.py`、`driver/*_fixture.py` → wheel 及 sdist 均不收。`driver/` 仅保留 13 个运行模块 |
| `ese/kernel/examples/r6/*.rs` | ESE 的 `kernel/examples/r6/` 及内核 sdist 的 `examples/r6/` → 排除 6 文件，仓内 Cargo 示例不动 |
| `ese/ese/{compiler,native}/`、`ese/kernel/src/` | 保持 `ese/compiler/`、`ese/native/` 与 `kernel/src/` 相对位置。保留编译器 `runtime.rs、numeric.rs、extensions.rs`、宿主 `bridge.rs`、依赖清单、锁与实际引用的源码和资源 |
| `esey/src/esey/` | 仍映射到 wheel 的 `esey/` 和源码包的 `src/esey/`。框架测试、示例与 Skill 留仓 |

1. 按 `compiler/adapter.py` 复制桥接源码及写入 Cargo 依赖的路径，逐项追踪 `native/src/lib.rs` 的 `../../../kernel/src`、`generated.rs` 对编译器源码的引用及 `include_*`。对 `cfg(test)` 模块逐个判定，仅排除证实无构建依赖的测试专用文件，禁止按 `*test*` 粗删 Rust 文件。仓内 MPFR 夹具与 v9 向量照旧。
2. 分别在两个后端限定范围，核对直接 wheel、sdist 和由 sdist 重建的 wheel。用 `uv build --package <包名> --out-dir <新目录>` 和另目录 `uv build --wheel --package <包名> --out-dir <新目录>`，包名依次为 `ese`、`esey`、`ese-kernel`。用 `python -m zipfile -l <wheel>`、`python -m tarfile -l <sdist>` 比较常规文件、尺寸、依赖元数据和资源，排除缓存、临时工程、旧编译产物。内核 wheel 保留本次编译的扩展。
3. 按 R8.1 验基础与选装，两者再各从仓外空目录执行 `uv run --no-project --isolated --no-index --find-links <同组轮子目录> --with <ese或esey> python -I -B <检查脚本>`。脚本在临时目录核对分发版本、模块来自隔离分发目录且与 wheel 对应文件逐字节相同，基础不装 esey，选装能用同版 ESE。按 [C1](compiler.md#c1-原生模拟)运行原生工厂和读档，再验热替换与 [C0、C4、C5](design/compiler/compiler-acceptance.md)。禁止从检出树借源码或手工放入扩展。

**通过标准**　逐件说明差异，无 91 项测试辅助内容和 6 项压测示例，无缺失运行资源。两条构建路径安装、热替换及原生运行均成功，C1 续跑后实际产量 2、配额 8，存档与诊断契约不变。

**改前实测与遗留**　隔离 `uv build --package` 生成三组 sdist 并从各自源码包建轮，按 ZIP/TAR 常规文件统计，含元数据。ESE 两包均有 88 测试、3 辅助、6 示例，共 884,019 B 未压缩。内核源码包另含同组 6 示例，内核 wheel 只含扩展包和元数据。精简后待复验。

| 发行名 | wheel 项数 / 压缩字节 | sdist 项数 / 压缩字节 |
|---|---:|---:|
| `ese 0.0.0` | 255 / 768,154 | 254 / 616,572 |
| `esey 0.0.0` | 12 / 47,724 | 11 / 42,199 |
| `ese-kernel 0.2.0` | 6 / 1,575,551 | 93 / 209,381 |

另用 `uv build --wheel --package` 直接建三份轮子，在仓外按上方命令离线安装。首次按 `sys.prefix` 判断来源失败，`uv run --with` 把依赖装在独立的 `site-packages`。改用 `importlib.metadata.distribution(...).locate_file('')` 核实分发根，逐字节比对轮内相应文件。基础仅 ESE 和内核，选装多出同版 esey，五个模块来源核对通过。基础轮子执行 [C1](compiler.md#c1-原生模拟) 原文，Release 构建、运行、存档与续跑断言通过。构建及示例组最低可用 4,748,320,768 B、峰值 1,048,666,112 B，来源复核组最低可用 5,195,264,000 B、峰值 155,320,320 B。未对两条构建路径的产物逐一完成同等运行验证。

**本次复验**　用本节两种 `uv build` 命令和隔离安装命令复核全部三包。13 个驱动运行模块均与冻结快照逐字节一致。ESE 两种发行物各排除 91 个测试与辅助文件、6 个 R6 示例、16 项仅供 Rust 测试使用的文件。内核源码包排除 6 个示例和 14 个测试文件。仓内均保留。

| 包 | 直接 wheel 项数 / B | 源码包重建 wheel 项数 / B | 源码包项数 / B |
|---|---:|---:|---:|
| ese | 142 / 441,689 | 142 / 441,689 | 141 / 362,208 |
| esey | 12 / 47,724 | 12 / 47,724 | 11 / 42,199 |
| ese-kernel | 6 / 1,575,102 | 6 / 1,575,184 | 73 / 163,593 |

两条路径的 ESE、esey 轮子分别完全一致。内核差异限扩展、SBOM 和 RECORD，61 项依赖名与版本相同。四个仓外空目录分别验证导入来源、包内文件、基础/选装边界、C0 双构建、C1 续跑产量 2 与配额 8、C4 和 C5 双模式与 7 项诊断、蛛网双端结果，均通过。初次包装脚本遇到 GBK 输出错误，改用 UTF-8 核对。重建、直接构建最低可用量分别为 1,358,389,248 和 1,621,020,672 B，峰值 1,293,852,672 和 1,292,365,824 B。重建、直接安装专项最低可用量分别为 517,107,712 和 1,398,693,888 B，峰值 864,804,864 和 862,781,440 B。

### R8.4 工具目录整理

- [x] **稳定日常入口，分开离线历史依赖。** 依赖 R8.2 已解除工具对测试文件的导入。以下均相对 `tools/`，保留文件名。新增 `fixtures/` 不计入原 35 项。

| 原根目录文件 | 目标 | 项数 |
|---|---|---:|
| `README.md`、`limited_run.py`、`check_docs.py`、`run_gates.py`、`verify_delivery.py`、`verify_research.py` | 原位。保留监护前缀、文档检查、pytest 插件和研究验收自查路径 | 6 |
| `check_{c4_parallel,compiler_numeric,loader_math,output_modes}.py`、`gen_world.py` | `checks/` | 5 |
| `bench_{compiler,control,loader,units}.py` | `benchmarks/` | 4 |
| `r6_{batch,build,build_bounded,compare,esey,esey_policy,hot,policy,report,single,watch}.py`、`parallel_r6.py` | `benchmarks/r6/` | 12 |
| `test_{limited_run,verify_research}.py`、`test_r6_{compare,esey_policy,esey_target,report,single,watch}.py` | `tests/`，其中 6 个 R6 测试仍由统一发现入口收集 | 8 |

1. 先改脚本根目录推导、包导入与子进程命令，检查 `bench_units→bench_loader`、`r6_watch→limited_run`、R6 测试内嵌脚本、旧路径字符串、策略位置及 `verify_delivery` 必备清单。同步工具手册、AISTART、两份 PLAN、设计与历史说明、`kernel/src/loader/reference.rs` 路径注释和性能报告。双语首页仅必要时修链接目标。
2. 将报表、对照、监护单测与需本机归档的构建、运行分列。`r6_build_bounded.py` 依赖 `build/r6-p32/before.zip`、`reports/r6-1/rust/500000/start.json`。`r6_single.py`、批处理及并行入口还涉及 `build/r6/{venv,reference/ese}`、定轮构建、旧扩展及原 `uv.lock`。更新 `tools/r6_*.py` 的指纹枚举与硬编码键，旧记录使用原快照、原键与原锁只读验证。缺档明示前提，不修改历史证据、不放宽指纹、不恢复停用入口。
3. **验收**　按 `python -B -m unittest discover -s tools/tests -p "test_*.py" -v`、`uv run --locked python -m pytest --collect-only -q tools/tests` 比对 40 项。干净 Windows 副本应覆盖原 34 个可运行项并逐一说明条件项。用 `uv run --locked python -m tools.benchmarks.bench_units integer`、`uv run --locked python -m tools.checks.check_c4_parallel`、`uv run --locked python -m tools.benchmarks.bench_loader --case small` 验路径、并发等价与小样例。按[工具手册](../../tools/README.md)复核输出模式、数值、MPFR 只读、生成世界及其余基准的入口和输入，核对原 35 项无遗漏。历史场次只验前置检查、历史报表样本和错误路径，不重跑正式压测。

**本次复验**　35 项逐件核对，原位 6 项，移入检查 5、普通基准 4、R6 基准 12、工具测试 8。工具原有的测试导入改为共享[夹具](../../tools/fixtures/)。历史小样例使用与旧记录一致的框架快照，改锁、改框架、改配置、缺记录均拒绝。本机 unittest 44 项全过，最低可用 3,488,292,864 B，峰值 67,801,088 B。独立副本 38 项通过，另 6 项缺原场归档按条件跳过，最低可用 2,876,227,584 B，峰值 60,334,080 B。

**改前实测与遗留**　原 `-s tools` 在无归档临时副本实跑 40 项，通过 34，跳过 6。`test_r6_single` 的 3 项、`test_r6_esey_target` 的 2 项和 `test_r6_watch` 的手动停止项依赖原环境或构建，单列为有条件待验。不能用这次结果宣称历史场可重放。

**工具专项**　按本节三条 `uv run --locked` 命令复核 10,000 次整数读取、C4 两种完成顺序的报告与存档等价、小模板生成。最低可用量 2,339,053,568 B，最大进程树峰值 813,973,504 B。两套 Rust Debug 用例清单及忽略清单逐项相同，内核 156 项含 9 个忽略项，原生宿主 151 项含 10 个忽略项。正式历史压测不重跑。

#### R8.4 三平台内存监护

- [ ] **统一开发工具入口。** [现有启动器](../../tools/limited_run.py)改前仅支持 Windows。保留 `python tools/limited_run.py <命令及参数>`，使 Windows、macOS、Linux 上的构建、测试和验收遵守同一[资源限额](../../AISTART.md#3-构建与验证)。双语首页只展示通用 uv 命令。ESE 和 esey 保持现有资源预警，日常运行不强制接入开发监护。

1. **范围与步骤**　`tools/limited_run.py` 原位保留。共用采样时序、停止条件和退出状态处理，按平台实现全机可用物理内存读取和本次进程树的隔离、终止与回收。保留 Windows Job，分别记录 macOS、Linux 的统计口径和权限要求。同步开发入口、[工具手册](../../tools/README.md#进程树限额)及门禁调用说明。R6 历史压测的独立规则不变。
2. **监护边界**　启动前、运行中每 50 ms 及退出时采样。可用量 ≤ 500,000,000 B、采样失败或无法建立进程树隔离时，拒绝启动或停止本次任务，非零退出，未覆盖项待验。正常结束透传子进程退出码，记录最低可用量和可取得的峰值，标明单位与缺测原因。
3. **验收**　按上表将 `tools/test_limited_run.py` 迁至 `tools/tests/test_limited_run.py`，保留原用例，新增项另计。在三个系统分别执行 `python -B tools/limited_run.py python -B -m unittest discover -s tools/tests -p "test_limited_run.py" -v`。模拟可用量高于和低于保留线各 1 B、恰好触线，以及启动前、运行中、退出时的采样失败。用真实短时子孙进程验证正常退出、异常退出、触线后无遗留且不影响并行任务。各平台再用同一入口运行 `python -B tools/check_docs.py --links`，逐平台记录版本、结果与资源数据。禁止靠耗尽系统内存制造测试条件。

**本次复验**　Windows Job 及 Linux、macOS 入口已实现，平台口径、可用权限与进程组边界见[工具手册](../../tools/README.md#进程树限额)。Windows 监护专项 12 项通过，含 500 MB 上下 1 B、恰好触线、三处采样失败和真实子孙进程回收。最低可用 1,740,963,840 B，进程树峰值 60,452,864 B。macOS 模拟读数通过，未取得原生环境，本项保留待验。

**Linux 容器**　Docker Desktop 使用本机 `python:3.12.11-slim-bookworm`，禁止联网，挂载只读副本。先后用 `python3 -B tools/limited_run.py` 运行上方 12 项单测和 `python3 -B tools/check_docs.py --links`，均通过。单测与链接最低可用量分别为 7,392,108,544 和 7,419,723,776 B，最大子进程 RSS 分别为 29,523,968 和 21,946,368 B。宿主机最低可用量 2,762,190,848 B，峰值 792,862,720 B。容器内读数是内核报告的全机值，另在 Windows 监护宿主机，完成后恢复 Docker 停止状态。

**资源中断**　首次容器验证与其他编译重叠，宿主可用物理内存降至 499,396,608 B，监护停止了 Linux 链接、改前 ESE 回归、ESE 干净副本和全仓联合回归。各项未计通过。随后先独立验证 Linux，再从各自快照重跑中断的组，保持原保留线。

### R8.5 开发文档归档

- [x] **缩短当前入口，保留可复核的规格与证据。** 依赖 R8.2、R8.4 的路径表，与 [P13.3](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)同步。使用手册仍由[使用文档](README.md)索引，愿景留在 [PRODUCT](PRODUCT.md)，规格与验收由[设计索引](design/README.md)和 [esey 设计总纲](../../esey/docs/esey.md)承接。

| 现位置 | 拟归档位置（相对各自 `docs/`） |
|---|---|
| ESE `PLAN.md` 中只读诊断、存档模式、M0–M4、U1、CP1、D1/D2、RC1、C5、MQ1、C6 的执行与量测记录 | `design/history/PLAN-M0-C6.md` |
| ESE `PLAN.md` 中 R6 三场、优化复验及 R7 分项记录 | `design/history/PLAN-R6-R7.md`，链接既有 `PLAN-R6.2.md`，不覆盖已有 9 份历史 |
| esey `PLAN.md` 的 P1–P7、P8–P12 详细执行、试读、交接及只读诊断记录 | `history/PLAN-P1-P7.md`、`history/PLAN-P8-P12.md`，以含 P12 的工作树为源 |

1. 先导出两份 PLAN 的标题、显式锚点、入链、出链及任务到验收行的对应表，标注承载规范的段落。当前 PLAN 保留待办、进度摘要、结论、限制、协作链接、仍被依赖的验收条款及历史索引。保留 Y01–Y33、Y07、蛛网对照、P12 盲测输入及 ESE 各专项断言，未决项原样保留。
2. 按表归档日志，重算相对路径和重复标题后缀。保留外部入口原锚点和去向说明，尤其 `#当前待办`、`#历史记录`、`#验收用例`、`#r61-压测方案与验收标准`、`#r61-定轮三场启动记录`。历史命令保留当时路径、版本和结果，另链当前等价入口。保留 R6 三场未达标和结项决定。

**验收与改前实测**　`rg -l 'PLAN\.md#' -g '*.md' -g '!**/PLAN.md'` 在改前找到 28 份其他文档，含 8 份历史。归档后对照原链接逐项解析，并跑共用链接检查和 `git diff --check`。旧入口均可追到原批次、规格、证据和失败结论，新增档案有往返索引，无孤立验收行。改前清点未拆文档。

**归档复验**　对照冻结副本的标题和显式锚点，ESE 原 67 个、esey 原 35 个均保留。原路径链接改指新位置，历史命令按当时快照保留。现行验收表及交接入口仍在原 PLAN。两产品共新增四份历史，见[引擎索引](#历史记录)和[框架索引](../../esey/docs/PLAN.md#历史记录)。

### R8.6 首页及资源整理

- [x] **补齐入口与检查遗漏，避免重复维护性能数据。** 依赖 R8.4–R8.5 链接去向及 [P13.4](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)样例清单。遵守[首页保护](#各批共用验收)。

| 当前路径 | 目标与调用方 |
|---|---|
| 根 `headup.png`、`ese/docs/images/{zh-CN,en}/` | 封面为共享例外原位保留，已被双语首页与交付脚本使用。每种语言保留 7 张架构系列图及 4 张压测图。新图按语言同名配对，正式研究图仍在对应 `research/*/figures/` |
| `ese/docs/images/en/cobweb-intervention.svg` | 旧索引首页有引用，当前工作树无入链。先原位保留，R8.5 历史索引附旧用途与版本，不替换 `research/cobweb/figures/intervention.svg`。若拟移除，先确认外部用途和处置授权 |
| `PERFORMANCE.md`、根 `README.md` | 路径不变。首页正文冻结。报告侧改为方法、负载依据、测试条件、历史证据与局限，复用首页展示，保留报告独有外部出处。区分旧版 3,469 轮、优化后实测 100 轮、3,650 轮估算、前 5 轮部分并行和 500 万首轮中止 |
| `esey/examples/*.py`、`esey/docs/quickstart.md`、`esey/skills/esey/SKILL.md`、`research/README.md` | 原位。由框架入门索引全部 8 项。同步 `esey/verify.py`、`tools/check_docs.py`、`tools/verify_delivery.py` 和 `test_documentation.py`，清单与实际文件双向比较 |

1. 用 `git grep --cached -n cobweb-intervention.svg -- '*.md'` 与工作树引用图对照。链接扫描纳入 Skill 及新归档，区分图形结构、文档入链和代码引用。比对全部交付 Markdown 与扫描集合，增补漏页、坏锚点、缺图、缺例、错误大小写及首页语言区缺失的失败测试。链接只验证本地目标。
2. 保持基础 `--examples` 无须 esey。选装示例入口 `--examples-esey`，覆盖 Skill 的 3 个 Python 块、书店实验和双语首页策略片段。入门 3 段继续由框架同一上下文执行。首页 `make_bread` 和 `python esey` 片段须置于对应语言的面包店完整上下文核对，不把函数定义成功当作结果验证。从同一份 `README.md` 分别读取中英文代码块，各运行一次，伪代码不执行。
3. **验收**　运行 `python -B tools/check_docs.py --links`、`uv run --locked python tools/check_docs.py --examples`、`uv run --locked --extra esey python tools/check_docs.py --examples-esey`（实现后）及 `python -B esey/verify.py`。逐页核对清单、断言和双语引用，书店两组成交 5/4、暂停库存均 0、恢复实收 5/4。核对首页新增导航与必要路径之外零正文变化，图片有去向，新增页面、代码块和样例不静默漏检。

**合并首页前的复验**　当时的两份首页与冻结副本逐字节对照，仅三处 `tools/r6_esey_policy.py` 链接目标随迁移更新，正文、数据和图片均未改动。两段面包店函数转入选装示例，基础示例为 8 页 48 段。选装 4 页 10 段通过，售价 5、7、9 时成本 3 和 1 的利润分别为 20/24/12 和 40/36/16，书店输出为 `5 0 5`、`4 0 4`。另由框架独验入门三段与八个教学程序。文档专项 11 项通过，含缺页、缺图、缺例、大小写、锚点和双语同步错误。

**改前实测与遗留**　按现有解析器去除内嵌中文重复后，基础识别 10 页 50 块，漏扫 Skill 3 块，另有 6 个 `python esey` 块（入门 3、书店 1、首页两语言各 1）。现有框架自动清单未含 `steel.py` 与 `bakery.py`。工作树 42 幅 SVG 与 1 张 PNG 仅上述旧英文插图无文档入链。仓外选装 wheel 补跑书店原文，输出 `5 0 5` 与 `4 0 4`。教学程序与 Skill 补验见 [P13](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。未全跑基础文档示例，覆盖缺口仍在。

**工作树补验**　整理期间另有首页合并和面包店教学修改，按差异复验。单页双语版 `--examples-esey` 共 3 页 10 段，含中英文各 3 段。合并前 11 项文档专项中 2 项改为单页结构检查，另增 2 项双语隔离与缺段检查。工作树联收 2,003 项，差异均在 `test_documentation.py`，单跑该文件 13 项通过。干净导出 508 项，69 篇、2,569 条本地链接、42 幅 SVG 通过。未将前述 2,001 项整批实跑记作新版全量结果。

**整理联合结论（2027-01-01）**　索引 `c4aba88e9baf4c81` 与提交 `c4ef6e8` 的文件一致。`python -B tools/limited_run.py python -B tools/verify_delivery.py` 通过，509 个文件导出前后摘要一致，最低可用量 753,242,112 B，进程树峰值 2,830,430,208 B。两套 Debug、内核 Release 155 项、原生十万笔审批、双端 Debug 和 Release 输出、8 页 48 段基础示例、M8 四模板表图和离线 HTML 均通过。另用 `tools/verify_research.py` 核对随附指标，未重跑正式研究或 R6 压测。框架独验见 [P13 分项记录](../../esey/docs/PLAN.md#p13-分项记录)。后续单页首页仅按改动范围核验，重复的全手册执行已停止，不计入通过记录。macOS 和最终发布快照仍待验。

### R8.7 正式发布准备

- [ ] **锁定交付内容并从最终索引独立验收。** 等待 R8.2–R8.6、[P13.5](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)与用户发布决定。当前无发布授权。

**构建路径**　R8.3 中 maturin 生成的内核 SBOM 含本机绝对路径。正式分发前在无个人信息的通用目录构建，逐件核对 SBOM 的路径和依赖清单。

| 需确认 | 路径映射与处理 |
|---|---|
| 许可证、署名及适用范围 | 原创代码采用 [MIT](../../LICENSE)，双语首页及 Python、Rust 包元数据已同步。发布前核对版权署名和年份、图表与数据等材料的授权及分发包内的许可文本。 |
| 正式版本号及发布范围 | 根及两个产品 `pyproject.toml` 原位核对。`ese-workspace` 不打包，`esey` 现依赖 `ese==0.0.0`，`ese` 依赖 `ese-kernel`。确认内核是否随发及兼容范围，核对内核 Python/Cargo `0.2.0` 与内部宿主 `0.1.0`，不自动统一版本。按实际依赖更新 `uv.lock` 和必要的 Cargo 锁，保留锁文件 |
| 首发说明和交付集合 | 缺失 → 根 `CHANGELOG.md`，列经验证能力、安装方式、存档兼容、限制与历史索引。原位复核 R8.1 的 9+5 项及后续增改。确认分发包、仓库材料与本机归档各自边界 |

1. 对照 R8.1 及各表核实新旧集合、哈希和忽略规则，扩充交付清单。用 `git status --short --untracked-files=all`、`git diff --cached --stat`、`git diff --check`、`git diff --cached --check` 核对最终索引。未收录候选或其他未明差异不得计入发布验收。待有权者准备好一致索引，按[独立流程](../../tools/README.md#从-git-索引独立验收)执行。
2. **基础与框架**　依次运行 `python -B tools/verify_delivery.py --inventory-only`、`python -B tools/verify_delivery.py`、`python -B esey/verify.py`。覆盖新环境导入、Rust、驱动、原生专项、示例和 Loader 四模板与离线 HTML。框架用自己导出的产品副本验 Y15、双端、样例和资源专项。全仓链接由完整副本验。
3. **补齐未覆盖项**　在同一索引的全量干净导出中补 R8.2 联收、R8.3 两种装包、R8.4 工具及 R8.6 选装文档专项，运行 `uv run --locked --extra esey python -m pytest -q research`。已在同快照覆盖的实跑不重复。运行 `python -B tools/verify_research.py` 和 `python -B tools/verify_research.py --run --workers 1`，后者需可读历史提交 `91e8e78de4b6`，只在新输出目录写结果。按 [R7 研究验收](#r7-研究验收)逐项核对历史及随附 10 张表、14 幅图、场次和流水，禁止覆盖参考材料。
4. **通过标准**　许可、版本、分发依赖与变更日志相符，全部应交文件在索引中，导出集合与索引一致且验前验后哈希不变。全部必验项通过，历史条件项单列，失败、漏跑、资源触线及待确认项不作通过。只在本节登记联合结论与交付清单，不自动发布。

**改前实测与遗留**　索引清点与 `python -B tools/verify_research.py` 随附指标检查通过，本机可读历史提交。框架独立验收的产品一致性前提尚未满足。未运行完整独立验收、正式实验或压测，未选许可证、改版本或写入索引。

## 任务进度

<a id="python-只读属性诊断"></a>
<a id="运行存档的内核模式"></a>

[Python 只读属性诊断](design/history/PLAN-M0-C6.md#python-只读属性诊断) · [运行存档的内核模式](design/history/PLAN-M0-C6.md#运行存档的内核模式)

<a id="ese-与-esey-平级目录迁移"></a>
<a id="迁移验收记录"></a>

[ESE 与 esey 平级目录迁移](design/history/PLAN-M0-C6.md#ese-与-esey-平级目录迁移) · [迁移验收记录](design/history/PLAN-M0-C6.md#迁移验收记录)

### U1 实际值与存储整数

- [x] U1.1　**确定公开接口并实现共用换算。** 按[单位与精度来源](design/units.md#1-单位与精度来源)和[读写契约](design/units.md#2-读写契约)确认类型、浮点输入、两种运行方式的支持范围及错误定位。覆盖三类报价、无损读取、舍入和越界。[验收 U1a–c](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.2　**接入世界和 Loader。** 按[入口约定](design/units.md#3-各入口的处理顺序)提供世界字段和产业数据的实际值访问，保留声明、求解器和分析报告各自的单位及精度。[验收 U1b、U1d](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.3　**接入运行与策略。** 按[策略与宏的处理顺序](design/units.md#3-各入口的处理顺序)接入授权视图与指令提交，核对两种内核模式下的权限、原单身份、调度和续跑。[验收 U1a、U1e、U1h](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.4　**接入结果并独立验收。** 按[结果与持久化约定](design/units.md#3-各入口的处理顺序)支持直接读取报告、流水和存档。核对[按需转换开销](design/units.md#4-按需转换与验收)，补齐接口手册和可执行示例，在未安装 esey 的环境中完成[验收 U1a–h](design/ACCEPTANCE.md#u1-实际值访问)。

<a id="u1-验收记录"></a>

[U1 验收记录](design/history/PLAN-M0-C6.md#u1-验收记录)

### CP1 `allocate` 模式下的主体申报

**目标与分工。** ESE 负责两种内核模式的调度、权限、申报生命周期、热替换和原生执行。`allocate` 可以只读 `gi`，也可让主体通过原有三类挂单申报。`allocate()` 自行决定何时读取、分配和清空。申报 100、分配 60，不产生待补的 40。esey 在[策略语法](../../esey/docs/syntax.md)中封装这些入口。ESE 用存储整数独立验收，不依赖 esey 或 U1 完工。与 U1.3 交叉核对申报字段、权限和实际值换算，后接入的一方补跑交叉用例。

**本批确认。** 三类申报完全沿用原挂单规则，是否申报和如何分配由策略决定。`allocate()` 清空申报时移除全部已登记申报和全部预约撤单，保留未来预约新单。文件按现有目录及[历史审计记录](design/history/PLAN-AUDIT.md)定位，代码路径相对 `ese/`。保留原批次的历史结论。各步在本节记录改动文件、验收编号、两端实测结果和未覆盖项。

<a id="cp11-规格与验收表"></a>
<a id="cp12-主体决策与权限"></a>
<a id="cp13-申报登记与清空"></a>
<a id="cp14-切换信息与续跑"></a>
<a id="cp15-python原生编译与手册"></a>
<a id="cp16-专项与独立验收"></a>

[CP1.1–CP1.6 施工记录](design/history/PLAN-M0-C6.md#cp11-规格与验收表)

#### CP1 验收用例

正式验收见[全局验收表](design/ACCEPTANCE.md)和[编译验收](design/compiler/compiler-acceptance.md)。除特指外，使用合法主体与充足资源，申报在观察期内有效，噪声为零。

| 编号 | 输入与操作 | 预期结果 |
|---|---|---|
| CP1a | `mode="allocate"`，只挂 `allocate()`，间隔 30。另测百万决策域均在第 31 轮到期的第 2 轮 | 前者第 1、31 轮分配，三组均空也能制定计划。后者零主体调用、不扫描全部域，既有排程照常执行 |
| CP1b | 主体分别申报商品、借贷和劳动力，查询、预约和撤销申报。三类分别测试缺报价、零报价和区间报价。另试主体生产、裁员、直接交易、越域撤单 | 合法申报按 ID 顺序可读，应由主体报价时缺价拒绝，零报价原样读回。两种内核模式共用主体策略时，合法分支正常运行，越权操作逐项报错。`market` 模式下原有合法指令仍通过 |
| CP1c | `decide` 间隔 3，`allocate` 间隔 5，运行 16 轮。第 1 轮另约第 2 轮挂单 | 主体在 1、4、7、10、13、16 轮调用，`allocate` 在 1、6、11、16 轮调用。第 2 轮照常登记，第 16 轮先申报后分配 |
| CP1d | 申报 100，直接分配 60。分别不清空、显式清空、对空队列清空。另测交易未获准入 | 提交后前两组申报量分别为 100、0，空队列操作成功。是否准入不改变清空结果，申报量不进入公开供需 |
| CP1e | 同时有三类申报、预约撤单、未来新申报、在途商品和跨轮计划。清空后推进至原过期日和新申报日 | 旧申报和全部预约撤单移除，旧单不再过期，未来新单如期登记且不复用 ID。履约、五队列、旧快照不变，派生索引一致 |
| CP1f | 分别用 `market`、主体、过期句柄越权清空。合法清空后分别返回 0、追加非法末项、抛异常、触发后续整轮失败 | 拒绝越权。失败轮无部分提交，最近有效存档仍可重放 |
| CP1g | 双向切换分别测 `keep` 和 `cancel`，另测保持内核模式不变的热替换。独立按 CP1c 在第 4 轮末存档，第 6 轮清空后再存档 | 双向均无原内核模式下的余单及预约，五队列按选择处理，切入首轮不重复调用。热替换保留已登记申报，仅重排受影响的决策域，未变域调用轮次不变。第 6 轮读到存档内申报，清空后恢复不复活，第 7 轮主体如期调用 |
| CP1h | 对同一世界、种子和策略跑热替换与原生两端、两种内核模式，并交换运行档续跑 | 同一内核模式下，两端按轮核对阶段依赖、调用轮次与次数、增量合并顺序、三组挂单、五队列、发布读数、报告和末态。原市场撮合、试算和扣量回归通过 |

<a id="cp1-验收记录"></a>

[CP1 验收记录](design/history/PLAN-M0-C6.md#cp1-验收记录)

### D1 银行偿债策略入参

**目标。** 将 `order_debts(ids, info)` 改为 `order_debts(debts)`，移除旧双参数入口。ESE 直接提供只读记录，esey 沿用。改动限于银行偿债策略的数据交接，沿用[统一偿债规则](design/kernel/kernel-business.md#46-统一偿债与借款违约--p12)及[债务存储结构](design/kernel/kernel-state.md#24-主体与业务记录)。`order_due` 的交付排序另行处理。

**输入。** P1.2 在本轮发薪预留 ID 后、第一笔偿债前，按债务 ID 升序提供本批全部待偿记录，包括本轮到期债务、逾期未清债务和本轮正额工资项。每笔仅出现一次，不含未来才到期的债务。记录只在本次调用内有效，直接取本阶段数据，不能用上轮 `gi` 补齐。

| 字段 | 含义及单位 |
|---|---|
| `debt.id` | 债务 ID，`u64`。本轮工资项使用预留 ID |
| `debt.debtor_id`、`debt.creditor_id` | 债务人和当前债权人的主体 ID，均为 `u32` |
| `debt.due_tick`、`debt.is_wage` | 原到期轮次 `u32` 和工资标志 `bool`。旧欠薪仍属工资 |
| `debt.outstanding`、`debt.cash` | 本笔未偿余额、债务人偿债前的可用现金。存储额为 `i64`，按世界金额精度 `p` 读写。多笔债务可对应同一份现金，按 `debtor_id` 区分账户 |

**输出。** 返回有序的 `(debt.id, amount)` 序列，每个输入 ID 恰好一次，实付为零也要列出。先校验完整排列，再按返回顺序逐笔检查 `0 ≤ amount ≤ min(执行时债务人的可用现金, 本笔未偿余额)`。执行时计入前面各笔收支，输入快照保持不变。未挂载时保留按 ID 升序逐笔尽付的默认路径。违约判定、破产裁决与结转时点不变。
[施工记录](design/history/PLAN-M0-C6.md#d1-银行偿债)

| 编号 | 输入与断言 |
|---|---|
| D1a | 同一轮混合到期借款、部分偿还的逾期欠薪、本轮新工资及未到期借款。仅前三笔入参，核对升序、双方 ID、原到期轮、工资标志与余额。另验债权转让后读到新债权人 |
| D1b | 企业 3 有现金 100，欠企业 5 和 6 的债务编号 17、42，分别到期 80、70。两笔 `cash` 均为 100。返回 `[(42, 70), (17, 30)]` 后 42 结清，17 剩 50，企业 3 余额为 0。缺省顺序则 17 结清、42 剩 50 |
| D1c | 分别试漏项、重复、额外 ID、负额、超过余额及上述两笔同时全付。非法结果终止本轮且不发布部分偿债。另验零实付、先收款再还款及只读字段越权 |
| D1d | 对两种内核模式分别比较热替换与原生执行。`p=2` 时按实际值运行 D1b，再用存储整数 10000、8000、7000 和实付 7000、3000 重跑。核对记录、违约、末态与跨端续跑，旧签名不得静默通过 |

### D2 银行交付排序入参

**目标。** 将 `order_due(ids)` 改为 `order_due(orders)`。ESE 直接给银行本批到期的一般商品成交单，供策略按商品、交易双方等信息排序。只改输入，仍返回本批 `order_id` 的完整排列。esey 可以沿用这份数据，无须从 `gi` 或挂单簿反查。与 [D1 偿债](#d1-银行偿债策略入参)分别验收。

**读取范围。** 按[§4.5 交付时点](design/kernel/kernel-business.md#45-一般商品订单的成交与交付)分别取批。P1.2 仅含本轮到期的旧成交单，P3.4 仅含本轮新成交且运输时长为零的单。每批在交付前按 `order_id` 升序提供只读序列，限本次调用。不得混入其他批次、挂单、未执行的拟成交或债务。

**记录与返回。** 复用[§2.1 成交单字段](design/kernel/kernel-state.md#21-统一订单-order)，包括 `order_id`、`seller_id`、`buyer_id`、`good_id`、`qty`、成交价格、运输时长、成交轮次、到期轮次和状态。数量与价格遵循 [U1](design/units.md#21-策略与数值类型)，ID 和轮次不缩放。每个输入 ID 必须恰好返回一次。只能改变交付顺序，不得改写条款、重新计税或改变交付批次。未挂载时沿用按 ID 升序交付的路径，省去策略调用、记录视图构造和返回排列校验。

[施工记录](design/history/PLAN-M0-C6.md#d2-银行交付排序)

| 编号 | 输入与断言 |
|---|---|
| D2a | 本轮到期旧成交单 17 为钢材、42 为粮食，另有未到期成交单和有效挂单。只收到 17、42 两份记录，核对双方、标的、数量、单价和期限。粮食优先返回 `[42, 17]`，按该顺序各交付一次，缺省则先交付 17 |
| D2b | 同轮另有零运输时长的新成交单 51、52。P1.2 只见旧单，P3.4 只见 51、52。两批独立排序，均不重复交付。旧单沿用成交时税款和净款 |
| D2c | 分别尝试漏项、重复、未知 ID、跨批 ID、改写记录。拒绝非法操作，失败轮不发布部分交付结果 |
| D2d | 两种内核模式各跑热替换和原生程序。以 `p=2` 对照存储数量 200、单价 1250 和实际值 2、12.5，核对 ID 排列、交付流水、库存与净款。另测到期前跨端读档续跑 |

### RC1 运行暂停与恢复

**目标与分工。** 运行中的 ESE 到达[轮前控制 P0](design/kernel/kernel-tick.md#p0-运行控制)后可留在同一实例中等待用户查询、修改、存档、切换、继续或结束。暂停期间不推进 `tick`。热替换复用 `TickRunner` 的中断和工作状态，原生程序补齐同进程交互。ESE 独立交付并验收，[esey 实验控制](../../esey/docs/syntax.md#实验控制)引用本节。运行时沿用既定调度、策略权限和校验规则。暂停期间开放的编辑权限不扩展到运行中的经济策略。

**两条编辑规则。**

1. **允许修改过程中暂时不一致。** 暂停时整个模拟状态可读写，无字段白名单。用户可分步改主体、账格、订单、履约、配方、排程、政策、统计和随机流等。每次成功写入后即可读回中间值，逐次查询和修改不触发全局校验。暂停中的中间值不参与业务执行，正式账格写入仍遵守[§6.1 A4](design/kernel/kernel-invariants.md#61-检查时点)。用户负责最终一致性，ESE 不擅自配平、补流水、重算经济数据或刷新已发布的 `mi`、`gi`。
2. **恢复前才校验能否继续执行。** 恢复或单步前，对最终编辑结果做[恢复与编辑](design/kernel/kernel-state.md#恢复与编辑)所需的结构、引用、计数和[既有核账检查](design/kernel/kernel-invariants.md#明细与派生索引)，仅重建必要的派生索引。未通过时拒绝本次恢复，报告出错字段或记录、原因和所在轮次，保留全部已写修改和原暂停位置，允许修正后再次恢复。不得提前执行剩余宏、推进业务、丢弃修改或把实例标成执行失败。

<a id="rc11-规格与验收表"></a>
<a id="rc12-内核与-python-热替换"></a>
<a id="rc13-原生编译与进程驻留"></a>
<a id="rc14-使用文档"></a>
<a id="rc15-测试与独立验收"></a>
<a id="rc16-控制函数内主动终止"></a>

[RC1.1–RC1.6 施工记录](design/history/PLAN-M0-C6.md#rc11-规格与验收表)

#### RC1 验收用例

除单列的参考算例外，按[全局 P0 验收](design/ACCEPTANCE.md#p0-中断与终止)的世界、种子和策略分别执行。无外部修改时与同配置连续运行对照。下表为实现验收条件，不代表已测结果。

| 编号 | 输入与操作 | 预期结果 |
|---|---|---|
| RC1a | 第 10 轮内由宏观策略请求切换内核模式，外部连续发两次手动暂停。按序挂三个宏，仅第 2 个宏在第 11 轮暂停。另测首轮中断 | 第 11 轮先切换再手动停一次，此时完成 10 轮，未执行本轮宏。继续后停在第 2 个宏之后，`(completed_tick, control_tick, next_macro)=(10,11,2)`。再继续从第 3 个宏开始，本轮业务仅一次。首轮暂停已完成 0 轮 |
| RC1b | 按[`allocate` 算例](design/kernel/encoding.md#4-两轮互操作算例)在第 2 轮 P0 将家庭 3 的现金从 5750 改到 5650，查询后再将企业 6 从 6000 改到 6100。用实际值 57.50→56.50、60.00→61.00 复测 | 第一次写后读回 5650 和 6000，暂时相差的 100 不自动补齐。两次编辑不产生搬运或刷新已发布读数。恢复后成交单 0 仅交付一次，企业 6 现金为 6350。另测政策、排程、统计和随机流可主动修改 |
| RC1c | 按[`market` 算例](design/kernel/encoding.md#5-市场排程与欠薪算例)在第 2 轮 P0 保留活单 0，把 `book.next_id` 从 1 改为 0，主动另存，尝试继续和单步，改回 1 后再继续 | 中间值 0 可查询。另存成功但加载拒绝。两次恢复均指出订单号水位冲突，仍停在同一进程、同一 P0 和宏位置，编辑及已有档保留，无新增业务、报告或取样。修正后新买单 ID 为 1，第 10 轮与连续路径一致。另测一次合法编辑后再制造水位冲突，修正水位后首项修改仍生效 |
| RC1d | 暂停中查询、改政策。两个切换方向和 `keep`、`cancel` 分四组独立运行。另测同轮冲突、更换宏列表、重复暂停、越权和过期句柄 | 后续宏读到修改，切换及排程各处理一次，已成交履约保留。更换宏列表在下一轮生效。重复暂停不累积，非法访问不修改状态。同一生效轮的切换冲突按 §3.1 终止 |
| RC1e | 目标 20 轮，周期档间隔 5。完成 10 轮后在第 11 轮第 2 个宏暂停，重复查询，再显式保存。分别原地继续和从该档加载 | 等待时已完成数仍为 10，第 10 轮周期档字节不变，报告、流水、摘要不增加，随机流不推进。显式保存后仍暂停，P0 档位置同 RC1a。两路再完成 10 轮，均不重入第 2 个宏，后续周期档在第 15、20 轮生成 |
| RC1f | 分别测试非法命令、提前继续、断连、暂停中结束、恢复后策略抛错 | 无效命令可定位，不跳过后续暂停。通信错误由持有连接的驱动或宿主报告并清理资源，内核不探测外部进程或自行终止。结束释放资源，外层 Python 可继续。执行失败按 §3.1 终止，保留已有有效档。与 RC1c 的可修正错误分开验证 |
| RC1g | 原生程序不用 `--save` 或周期档，在同一次启动中先手动暂停、再由宏暂停，每次均查询、修改后继续。另按旧 CLI 启用中断及保存 | 驻留时各次停稳通知、应答和最终结果可区分，进程 ID 不变，无隐式存取档。旧调用仍输出单个 JSON，返回 `paused` 和有效 P0 档，可加载继续 |
| RC1h | `market` 和 `allocate` 各跑热替换、原生两端。每组连续运行 100 轮，再于第 1、11、51 轮前无修改暂停并继续，另作跨端 P0 读档及两种模式的参考档回归 | 同一内核模式下，逐轮业务、报告、发布值、随机流与末态一致，日志无遗漏或重复。跨端按相同剩余轮次对照，缺少有效 `mode` 的存档拒绝加载。输出开关、一次性运行及批量对照行为不变 |
| RC1i | 首个控制函数在第 101 轮请求暂停，继续后于第 501 轮请求另存并终止。另测同一函数同时请求暂停和终止 | 暂停时完成 100 轮。另存成功后终止，完成 500 轮，不执行第 501 轮剩余控制函数和业务，档从下一条控制函数续接。冲突请求报错，无失败轮输出。两端终止均保留外层 Python 进程 |
| RC1j | 按[批量读写用例](design/ACCEPTANCE.md#p0-中断与终止)和[跨端另存](design/ACCEPTANCE.md#6-续跑回放与实验)核对顺序、重复路径、空批、失败项、两套单位和续跑 | 批读保持输入顺序。批写按序处理，全部成功才生效。任一项失败定位下标和路径，保留此前成功的命令。双端读数及末态一致 |
| RC1k | 按[全局 §8](design/ACCEPTANCE.md#8-策略运行方式与构建)和[编译 §4](design/compiler/compiler-acceptance.md#4-r41-双端交接与开关)对照三条运行路径、单查、万项批读写与逐项读写 | 普通轮界无额外控制消息。暂停阻塞等待，局部操作不复制或编码整个世界。原生万项批读和批写各一次往返，热替换不经 JSON 通信 |

<a id="rc11-设计复核记录"></a>
<a id="rc12-热替换验收记录"></a>
<a id="rc1-双端验收记录"></a>

[RC1.1 设计复核记录](design/history/PLAN-M0-C6.md#rc11-设计复核记录) · [RC1.2 热替换验收记录](design/history/PLAN-M0-C6.md#rc12-热替换验收记录) · [RC1 双端验收记录](design/history/PLAN-M0-C6.md#rc1-双端验收记录)

### C5 编译范围与诊断

**主责。** ESE 编译层根据[自动转译范围](design/compiler/compiler.md#首版自动转译范围)、类型和已注册映射决定能否构建。先核对已有能力，只修复契约缺口。esey 的[编译接入](../../esey/docs/PLAN.md#编译接入)负责提供适配后的输入、保留原始位置并传递诊断。ESE 可独立验收，无须安装 esey。

[施工记录](design/history/PLAN-M0-C6.md#c5-编译诊断)

| 编号 | 输入 | 断言 |
|---|---|---|
| C5a | 同一合法策略分别以显式循环和 `sum([1, 2])` 求开工倍数，企业具备开工条件 | 两种写法均能构建。固定种子 42，分别用热替换和原生执行，均开工 3 倍 |
| C5b | 同一策略逐项改用生成器实参、字典推导、未映射的 `sorted(..., key=...)` 或列表 `.sort()` | 按[首版范围](design/compiler/compiler.md#首版自动转译范围)分别核对以上未支持的写法，均应在构建时指明对应表达式及原因，拒绝生成器实参不得连带禁用已支持的 `sum`。可执行的 Python 对照仍可热替换运行 |
| C5c | 构建含动态导入的策略，输入保留已知文件名、函数和行列 | ESE 诊断可定位原输入中的动态导入，不启动第 1 轮业务，不发布报告、流水或新存档，无自动回退。经 esey 适配后的定位另验 Y13 |
| C5d | 可转译的策略运行时按输入触发除零 | 构建成功，运行失败按[驱动契约](design/interfaces.md#11-运行选项)报告轮次、阶段和原因，失败轮不发布结果 |

### MQ1 匹配剩余量与订单剩余量

**定义。** 对订单 `i`，以 P3.2 只读挂单的 `qty` 为起点。数量的单位沿用[三类订单](design/kernel/kernel-state.md#三类订单的只读视图)。两侧分别计算，均以订单号索引。

| 术语 | 更新时点和含义 |
|---|---|
| 匹配剩余量 | 本轮还能安排拟成交的量。初值为匹配开始时的订单剩余量，每接受一笔合法拟成交，两张原单各减该笔数量。试算拒绝不扣量。按[市场返回值校验](design/kernel/kernel-market.md#市场返回值校验)独立复核整批，校验结束即丢弃复核数据，不入档、不跨轮 |
| 订单剩余量 | 挂单尚未实际成交的量。拟成交阶段不改原单。按[逐笔执行](design/kernel/kernel-market.md#42-逐笔执行拟成交--p33)仅在实际成功时扣量。审批拒绝或资源不足不扣量，本轮不重配 |

[施工记录](design/history/PLAN-M0-C6.md#mq1-匹配与订单剩余量)

| 编号 | 独立场景与断言 |
|---|---|
| MQ1a | 卖单 100，两张相容买单分别为 60 和 40。首笔拟成交后匹配剩余量 40、订单剩余量 100。第二笔拟成交后分别为 0、100。首笔拒绝、第二笔成功，订单剩余量 60，本轮不再分配 |
| MQ1b | 第二张买单改为 41 并拟成交 41。累计超量，整批拒绝，不执行第一笔，原挂单不扣量。另将第二张买单设为 100，首对试算拒绝后第二张仍可匹配 100 |
| MQ1c | 对照全局验收 R4.1 第 6 项，百万挂单仅一对参与时只登记两张原单。涉及 `k` 张原单的复核空间为 `O(k)`，不得扫描全部订单初始化。复查产品和研究说明中匹配阶段旧称已清除 |

<a id="d1d2c5mq1-验收记录"></a>

[D1、D2、C5、MQ1 验收记录](design/history/PLAN-M0-C6.md#d1d2c5mq1-验收记录)

### C6 原生策略转译优化

ESE 主责[静态绑定与单位换算](design/compiler/compiler.md#静态绑定与单位换算)和[编译验收 §5](design/compiler/compiler-acceptance.md#5-原生策略转译优化)。esey [P8](../../esey/docs/PLAN.md#p8-编译策略适配)交付主体字段与报价求值样例。共享目录仅增加[小世界对照](../../tools/README.md#c6-原生转译对照)并核对交付清单。原版压测程序与数据沿用 R6.1 归档。

**审计依据。** 用当前转译器在内存中核对生成的 Rust。[实际值决策](../tests/driver/test_units_runtime.py)中 9 次 `add` 生成 41 次字段名 `.to_owned()`，形参 `plan` 出现 10 次未赋值检查。[esey 买粮用例](../../esey/tests/test_compiled.py)的单价 2.5 生成两份 `Value::Float(2.5f64)`，分组决策未筛选主体字段。以上是源码计数，性能收益待测。

[施工记录](design/history/PLAN-M0-C6.md#c6-原生策略转译)

| 输入 | 验收条件 |
|---|---|
| 同一程序切换 `actual`、`storage`，载入不同精度的世界并暂停改精度 | 商品价 2.5 在实际值模式下按两位、三位分别写入 250、2500，重复下单不再逐笔换算该常量。存储模式直接写 250 仍为 250。另验利率独立精度、人数不缩放、已编码值不重复编码 |
| 两位精度下写入浮点 `2.675` 和字符串 `"2.675"`，读取价格后先除以 3 再乘 3 | 分别写入 267、268。分数计算后原价无损。比较时不先把阈值舍入到报价精度 |
| 合法及越权下单、越界、除零、无效原单、超剩余量、并行决策变序 | 保留运行时权限、轮次、数值范围、原单身份和业务校验。保持决策排序、整批拒绝、逐笔审批和失败位置，不发布失败轮 |
| 固定初态、种子 42 和负载，同档 Release 改前改后交替运行 | 对照热替换逐轮核对业务计数、摘要、流水和末态。另关摘要、报告和流水，记录字段构造和换算次数、首轮与后续轮耗时、峰值内存。单列构建档位差异，不计入转译优化收益 |

<a id="c60-专项记录"></a>
<a id="c6-验收记录"></a>

[C6.0 专项记录](design/history/PLAN-M0-C6.md#c60-专项记录) · [C6 验收记录](design/history/PLAN-M0-C6.md#c6-验收记录)

### R6 整体压力测试与最终验收

- [x] R6.1　**整体压力测试收尾。** 按用户决定以[实测记录](#r6-执行记录)结项，不再补跑。按[原验收标准](#r61-压测方案与验收标准)，优化后 50 万主体 100 轮单场通过，优化前三场均未通过定轮验收。两端前 5 轮的 35 项业务计数逐轮一致。
- [x] R6.2　**[源码性能审计与按需优化](#r62-源码性能审计与按需优化)。** 已完成[原第 1、2 场审计](design/history/PLAN-R6.2.md)及 [P3.2 查原单和分组入队优化的同负载复验](#r62d-市场校验与入队)。500 万主体首轮内存峰值未定位到具体分配，按用户决定结束审计。

**R6.3 四项研究最终复验（原 R5.4）已取消。** 不再重跑旧实验或单独复测旧版零智能拍卖。新版结果核对、独立复算和图表核验并入 [R7](#r7-研究验收)。

#### R6.1 压测方案与验收标准

**本轮三场。** 按下表顺序启动，分别生成新世界，使用同版 Release 内核、`market` 模式、100% 活跃负载。A、B、C 只表示本轮顺序，与[原六场编号](#r6-执行记录)分开。A 是尝试性压测，即使未完成首轮也保留记录，继续 B。B 运行期间独立启动 C，分别监护、计量和停止。每场只启动一次，不拼接旧场轮次。

| 本轮顺序 | 入口 | 决策主体 N | 目标 tick | 初态指纹 |
|---|---|---:|---:|---|
| A | Rust | 5,000,000 | 365 | `fnv1a64:57b77d0b5671807c` |
| B | Rust | 500,000 | 3,650 | `fnv1a64:96ca6ddb6b3c5630` |
| C | esey 热替换 | 500,000 | 5（原定 3,650，运行中叫停） | `fnv1a64:96ca6ddb6b3c5630` |

**入口。** A、B 用手写 Rust 策略直调 `State.advance`，仅在原版测试宿主增加 `--ticks` 定轮停止。C 从 [esey 实验入口](../../esey/docs/syntax.md#实验与策略挂载)启动。用 `esey.Experiment(world, mode="market")` 挂载逐主体决策和[自定义撮合](../../esey/docs/syntax.md#自定义撮合)，调用一次 [`run(3650, seed=42, runtime="hot", reports=False, log=None)`](../../esey/docs/syntax.md#启动与运行配置)，按实际值传参。禁止重置初态、分批拼接或绕过 esey 直接调用 `TickRunner`。

**启动前验收。** ESE 负责[压测工具](../../tools/README.md#r6-压测和研究复验)和独立监护。先按[仓库监护规则](../../tools/README.md#进程树限额)用下述负载，在 200 和 5,000 主体两档各验 Rust 与 esey 两轮。核对初态、首轮与次轮业务计数、提交后计量、定轮退出及末态核账。另验[大世界确认](design/loader/loader.md#32-资源模型与预警)、人工停止和模拟触线强停。入口或计量有缺口时记录阻塞，涉及 esey 的接口修改另行协调。三场各用新目录，禁止重启原六场队列。

**50 万主体对照。** 仅对比本轮 B、C。核对 Release 内核版本、初态指纹、种子、负载和计时边界。只比较从第 1 轮起双方共同完成且业务计数一致的连续满载轮，列轮耗时、各市场吞吐量和内存曲线。分列启动开销、整场峰值和停止原因。两场有部分时段共享 CPU 和物理内存，注明并行时段，不算独占运行的速度比。C 含 esey 适配和 Python 策略开销，差异不能单独归因于语言、框架或编译器。

**逐轮负载。** 下表保留原规模与负载。A 取第 1 档，B、C 取第 2 档，第 3 档本轮不跑。

| 档位 | 决策主体 N | 家庭 H | 企业 F | 每轮新挂单 | 商品成交 / 新借贷（各） | 雇佣笔数 | 生产件数 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5,000,000 | 4,166,667 | 833,333 | 25,000,000 | 5,000,000 | 4,166,667 | 833,333 |
| 2 | 500,000 | 416,667 | 83,333 | 2,500,000 | 500,000 | 416,667 | 83,333 |
| 3 | 50,000 | 41,667 | 8,333 | 250,000 | 50,000 | 41,667 | 8,333 |

**主体与初态。**

1. 按家庭和企业计数，每户 4 人。维持家庭与企业约 5∶1，`F = floor(N / 6)`，`H = N − F = 5F + 2`。按双方 ID 升序连续分组，前两家企业各对应 6 户，其余各对应 5 户。记单企户数为 q，`Σq = H`。不增减主体凑整。
2. 按[世界登记](design/kernel/kernel-world.md#11-启动前必备数据用户提供)保留银行、政府各一个。两者零资产、零干预、不交易、不计入 N，汇点也不计入。税率为零。商品、借贷、雇佣的[准入](design/kernel/kernel-market.md#42-逐笔执行拟成交--p33)恒放行，按默认顺序交付、偿债。
3. 生成和运行种子均为 42，数量与金额精度 0，利率精度 6，发薪周期和行情窗口均为 1，噪声为零。原料、成品初价和运输时长均为 0。用[完整世界定义](design/loader/loader-schema.md#23-worlddefinitionexpander--kernel)在首轮前给每户及每企登记成品库存，家庭现金按[驱动契约](design/interfaces.md)只注入一次。初始无挂单、债务、雇佣或在制任务。
4. 按[数值范围](design/kernel/kernel.md#01-技术约束)取 `M = 2^63 − 1`，`T = 2^32 − 2` 为能表示下一轮编号时的最大 t，仅用于检验余量。每个主体现金 `M − 1`，为先收后付预留 1。家庭成品 M，企业原料 M、成品 `M − T`，为每轮净产 1 件预留空间。全局累计用 `i128`。保留内核正常回收，不额外清理、重置或补资。

**逐轮动作。** 每个家庭、企业每轮各[决策](design/kernel/kernel-policy.md#55-主体计划接口与调用间隔)一次，间隔 1。每个主体提交商品买卖各一单、现金借贷各一单、劳动力一单。按主体 ID 升序首尾相接，按卖方 ID 升序[撮合](design/kernel/kernel-market.md#41-market--p32)，禁止自成交、借贷轧差或跳过零价订单。常规挂单到期轮为 `t + 1`，商品卖单另按下表撤销。

| 动作 | 每个家庭 | 每家企业 | 成功判定 |
|---|---|---|---|
| [商品买卖与交付](design/kernel/kernel-business.md#45-一般商品订单的成交与交付) | 买 1 件，挂卖 2 件 | 同家庭 | 报价和成交价均为 0。每个主体卖给下一主体 1 件，从上一主体买 1 件。先扣卖方库存再当轮交货。实际成交、交付各 N 笔，每笔 1 件 |
| [主动撤单](design/kernel/kernel-state.md#22-订单生命周期与-clearing) | 撤自己上轮剩余卖单 | 同家庭 | 商品卖单到期轮设为 `u32::MAX`。从第 2 轮起，按真实订单号在 P3.1 先撤后挂，每轮撤 N 单。轮末恰留 N 张当轮卖单，各余 1 件。禁止用过期替代撤单 |
| [借入和出借](design/kernel/kernel-business.md#43-现金订单与借贷) | 借 1，贷 1 | 同家庭 | 每个主体贷给上一主体，从下一主体借入。本金 1，利率 0，期限 1 tick。P3.3 实际划款并建债 N 笔，轮末每个主体各有一笔债权和一笔债务 |
| [还款与收回本金](design/kernel/kernel-business.md#46-统一偿债与借款违约--p12) | 还 1，收回 1 | 同家庭 | 从第 2 轮起，P1.2 先全额结清上轮 N 笔，再借新款。旧债全部删除，逾期和违约为 0 |
| [用工与裁员](design/kernel/kernel-business.md#44-劳动力订单与发薪) | 每户挂一张 4 人卖单 | 每企挂一张 4q 人买单。从第 2 轮起另提交裁员 4q 人的指令 | 工资及报价 0。P3.3 先裁后聘，每企与本组 q 户各成交一笔，每笔 4 人。每轮新雇 H 笔、4H 人。轮末每户在职 4 人，每企在职 4q 人 |
| [生产](design/kernel/kernel-business.md#47-裁员生产与完工) | 无生产权限 | 每轮 1 条指令，1 倍，产 1 件 | P3.5 按同一配方投入 1 份原料、占用 1 名员工，工期 0，当轮完工并释放占用。每轮实产 F 件 |

首轮无旧债、旧单和旧雇员，实还、撤单和裁员均为 0，其余动作全部执行。第 2 轮起每轮另须实还 N 笔、撤 N 单、实裁 4H 人。每轮须有 N 次主体决策，新挂商品、现金、劳动力订单分别为 2N、2N、N 张。逐类检查成功量和双方身份，无拒绝、非预期跳过、在途或在制。按 ID 直接定位交易对手，不做买卖两侧笛卡尔积。

**计量与留证。** 分别记录建世界、载入和首轮 P0 前的内存。区分进程私有提交量、工作集和系统可用物理内存，单位 B。同步记录挂单、成交单和在途量，不能仅由内存差值推断订单占用。每场结束后保留逐轮原始记录，流式分桶绘制耗时、吞吐量和内存随 tick 的变化曲线。

| 验收项 | 必记数据与判定 |
|---|---|
| R6.1a 场次 | 每场一个目录。记录目标轮数、入口、涉及的 esey 和 ESE 版本、构建方式、平台、物理内存、命令、种子、初态指纹、N、H、F、进程 ID 和开始时间。构建耗时单列。预估仅供对照 |
| R6.1b 每轮 | 从 1 开始连续编号。用单调时钟测 P0 进入至轮末提交的纳秒数。提交后立即追加并刷新一条记录，含 tick、轮耗时、累计耗时、实测决策数、各类挂撤单与成交量、交付、放款、建债、偿还、违约、雇佣及裁员人数、生产和完工、拒绝、跳过、余单、在途与未清债务。各市场每秒成交笔数分别取实测笔数乘 `10^9` 除以当轮纳秒数，同一笔的两方不重复计数 |
| R6.1c 内存 | 逐轮记录提交后进程私有提交量 `B[t]`、轮增量 `B[t] − B[t−1]`、累计增量 `B[t] − B[0]`、工作集和系统可用物理内存。首轮前取 `B[0]`。另记整场进程峰值和最低可用量。关掉详细报告、流水、摘要和周期存档。计时后写盘，监测程序只保留当前轮及累计值，不在内存中积攒逐轮结果 |
| R6.1d 结果 | 记录停止时间、原因、整场耗时、最后完整提交且有计时的 tick、最后连续满足满负载断言的 tick 及中断阶段。完成 t 轮后每户成品 M，每企成品 `M − T + t`、原料 `M − t`，各户各企现金均为 `M − 1`。可正常收尾时核账，强停后注明未完成的核对。没有编号或耗时的轮不得计入结果 |

**停止与报告。**

- 三场均在目标轮提交后核账并停止，不进入下一轮。仅当停止原因为 `target`、完整计时和连续满载轮数均等于目标、监护与计量完整且末态核账通过时，才可判定该场通过。常规构建、验证和其他实验仍遵守[仓库限额](../../tools/README.md#进程树限额)。
- 监护程序在建世界前首次采样，覆盖生成、载入、esey 实验初始化和逐轮运行，监护整场进程树，采样间隔不大于 0.2 秒。A、B 的保护线 L 为 524,288,000 B（500 MiB）。为优先保留 B，本轮并行启动的 C 单独取 L = 1,073,741,824 B（1 GiB）。首次读到 `available_bytes ≤ L` 立即停止本场，不等轮末，标为内存失败。监护程序独立保存停止时间、阶段、触发值和余量缺口 `(L − available_bytes) / 10^9` GB。恰好触线时缺口为 0。采样失败立即停场，单列监护异常。
- 强停后只计从第 1 轮起连续、已完整写出的记录，忽略截断末行。首轮提交前停止记 0 tick。结果按实际完成轮数报告，余量缺口不能用于推算跑完还需多少内存。单场触线后，待该场进程树退出并保存记录，再继续下一场。
- 未触线时只报告“已连续完成 t 轮”，不把当前轮数当作上限。人工停止、业务断言失败、计时缺失、进程异常和[编号溢出](design/kernel/kernel.md#01-技术约束)分开记录。轮次及下轮过期时间须能用 `u32` 表示，订单号用 `u64`，不得回绕。缺测或失败不得标为通过。每场只执行一次，不降档重试或外推补数。

<a id="r62-源码性能审计与按需优化"></a>
<a id="r6-执行记录"></a>
<a id="r61-当前工作区-rust-单场"></a>
<a id="r61-定轮三场启动记录"></a>
<a id="r61-第-5-场启动前验收"></a>
<a id="r62-第-12-场源码审计"></a>
<a id="r62d-市场校验与入队"></a>

[R6.2 源码性能审计与按需优化](design/history/PLAN-R6-R7.md#r62-源码性能审计与按需优化) · [R6 执行记录](design/history/PLAN-R6-R7.md#r6-执行记录) · [100 轮复验](design/history/PLAN-R6-R7.md#r61-当前工作区-rust-单场) · [三场启动与停止](design/history/PLAN-R6-R7.md#r61-定轮三场启动记录)

### R7 正式研究迁移、摘要与双语首页

**范围与交接。** ESE 侧负责 `research/`、配套工具、使用指引、双语首页和联合验收。四项正式实验统一经 [esey](../../esey/docs/syntax.md) 运行，不设直接调用 ESE 的实验入口。蛛网、零智能拍卖及 Scarf 的试探和拍卖均指定 `runtime="compiled"`，使用 Release 构建和 [esey P10](../../esey/docs/PLAN.md#p10-原生扩展与构建复用)。构建或运行失败即报错，不运行热替换对照，不回退。列昂惕夫由 [esey P9](../../esey/docs/PLAN.md#p9-静态产业求解) 提供静态求解入口，保持年度投入产出模型，不引入交易或逐轮策略。

[施工记录](design/history/PLAN-R6-R7.md#r7-研究迁移与首页)

#### R7 研究验收

1. **固定历史对照。** 从 Git 提交 `91e8e78de4b6` 导出[四项研究的随附结果表](../../research/README.md#图表参数和复算材料)，在验收副本外只读保存。新结果写入独立临时目录。禁止用本次输出生成预期值。
2. **核对新版。** 从[干净副本](../../tools/README.md#从-git-索引独立验收)选装 esey，只运行新版。按下表和各实验规格逐场、逐笔或逐指标比较，沿用原精度与容差。核对记录数、缺项和重复项，独立复算公开指标，并用新数据重绘、核对图表。差异未解决时列出场次、字段、旧值与新值，该项不通过，不覆盖参考表。
3. **只交付最新版。** 每项通过后，在原目录只留一套 esey 实验代码、一份 `SUMMARY.md` 和配套的最新结果表及图。移除旧入口、重复脚本、旧报告及其引用，保留独立复算工具。历史版本通过 Git 追溯，日常复算只需当前交付物。核对[四项研究的展示重点](PRODUCT.md#四个实验各展示一件事)、运行命令及交付清单。

| 实验 | 固定输入与核对项 |
|---|---|
| [列昂惕夫](../../research/leontief/SUMMARY.md) | 沿用两部门配方、最终需求和排放率，按产品和指标核对 15 项结果，与旧表和独立解的差额均为零 |
| [蛛网](../../research/cobweb/SUMMARY.md) | 按情景、首价干预和期次核对 36 笔成交。主实验三组各十期，30 笔成交量价与理论值一致。首笔单价提高 2，次期交付分别增加 1、2、3 件 |
| [零智能拍卖](../../research/zi/SUMMARY.md) | 四市场、两组、种子 0–5，共 48 场。按场次和场内序号核对 1,261 笔成交。禁止亏本后成交从 720 件降至 541 件，四市场等权平均效率从 76.39% 升至 99.46%。说明与原文停止条件的差异 |
| [Scarf](../../research/scarf/SUMMARY.md) | 9 场试探和 30 场拍卖。核对试探价、38,580 笔成交、期末账和两种商品的共同预算。两个循环组 20 场净旋转方向均符合预测，收敛组仅 1/10 场末五期比首五期更接近均衡。说明人数和交易机制的差异 |

<a id="r71-与-r72-验收记录"></a>
<a id="r73-至-r75-试读与验收记录"></a>

[R7.1 与 R7.2 验收记录](design/history/PLAN-R6-R7.md#r71-与-r72-验收记录) · [R7.3 至 R7.5 试读与验收记录](design/history/PLAN-R6-R7.md#r73-至-r75-试读与验收记录)

## 历史记录

- [M0–C6 工程迁移、接口与编译验收](design/history/PLAN-M0-C6.md) · [R6–R7 压测和研究交付](design/history/PLAN-R6-R7.md)
- [早期英文蛛网干预图](images/en/cobweb-intervention.svg)曾用于 `109b4b3` 首页。当前研究采用[实验目录中的干预图](../../research/cobweb/figures/intervention.svg)。

<a id="第四项经典实验-scarf"></a>
<a id="s6-至-s8-验收记录"></a>

- S1–S10 已完成。[Scarf 任务](design/history/PLAN-R4.2-S10.md#第四项经典实验-scarf) · [S6–S8 验收](design/history/PLAN-R4.2-S10.md#s6-至-s8-验收记录) · [S9–S10 验收](design/history/PLAN-R4.2-S10.md#s9-和-s10-验收记录) · [四项研究汇总](../../research/README.md#四项经典实验复现到了哪一步)
- [R4.2–R5.3 研究评估与交付](design/history/PLAN-R4.2-S10.md#r42-至-r53-验收记录) · [R4.1 内核优化](design/history/PLAN-R4.1.md)

<a id="r0-验收记录"></a>
<a id="暂不排期"></a>

- [R0–R3 与 T1 归档](design/history/PLAN-R0-R3.md) · [R0 验收记录](design/history/PLAN-R0-R3.md#r0-验收记录) · [暂缓事项](design/history/PLAN-R0-R3.md#暂不排期) · [更早记录](design/README.md#历史依据)
