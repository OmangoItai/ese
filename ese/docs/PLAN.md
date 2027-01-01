# ESE 施工任务单

> **常规构建、测试和验证须为全机保留至少 500 MB 可用物理内存。** 按[仓库规则](../../AISTART.md#3-构建与验证)监护，独立且写入隔离的任务可并行。触线或采样失败时停止，记录实际覆盖范围，未完成的用例保持待验收。[R6.1 三场压测](#r61-压测方案与验收标准)沿用单独的监护规则。

## 当前待办

**[R8 发布前仓库整理](#r8-发布前仓库整理)已完成改前审查，整改待授权。** 先处理[索引缺项与基线](#r81-仓库清点与基线)，与 [esey P13](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)协作。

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

## R8 发布前仓库整理

**状态**　2027-01-01 完成独立清点和计划编制。仅记录改前证据，未批准迁移或发布。ESE 负责联合验收，esey 按 [P13](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)交付本方结果。按 [联合开发](../../AISTART.md#联合开发)逐批授权，接口、锁、快照或环境变化时重验受影响项。保留经济规则、业务逻辑、公开导入和实验结果，不重开 [R6 整体压力测试](#r6-整体压力测试与最终验收)正式场。R8 沿用从 [R0 仓库整理](design/history/PLAN-R0-R3.md#r0-仓库整理与项目交付规范化)开始的任务编号。

[清点](#r81-仓库清点与基线) · [测试](#r82-驱动与测试分离) · [发行包](#r83-发布包精简) · [工具](#r84-工具目录整理) · [归档](#r85-开发文档归档) · [首页和示例](#r86-首页及资源整理) · [发布](#r87-正式发布准备)

### 独立复核与优先级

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

### 建议目录及保留范围

下图展开职责边界，花括号表示并列项。各批路径表合起来覆盖全部拟迁项，未列为移动的文件保持原位。`LICENSE` 和 `CHANGELOG.md` 为拟新增项。

```text
./
├── .gitattributes  .gitignore  pyproject.toml  uv.lock  AISTART.md
├── README.md  README.zh-CN.md  headup.png  PERFORMANCE.md  LICENSE  CHANGELOG.md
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

### 各批共用验收

1. **监护与隔离**　以下命令从仓库根或对应副本根执行。Windows 每条构建、测试、检查命令前统一加 `python -B tools/limited_run.py`，含 uv、Cargo 及独立脚本。按[进程树限额](../../tools/README.md#进程树限额)在启动前、运行中每 50 ms 和退出时采样。可用物理内存 ≤ 500,000,000 B 或采样失败即停，余项待验。独立任务按预估峰值和余量逐组调度，写目录、缓存、环境隔离，共享环境与先后依赖串行。
2. **每次迁移前后**　冻结索引及含既有未提交修改的候选副本，分别记录路径、大小、SHA-256、忽略原因、版本和锁。按本批映射逐件消账，纯移动逐字节相同，拆分、合并、改引用和新增项逐一说明。复查大小写、空文件、重名、未跟踪与误忽略。出现无去向文件、非预期改写或覆盖他人修改即停。
3. **逐项比对**　目录、构建或跨层变更均先验关键路径，再重收 R8.1 各组及忽略项。对旧 nodeid 只映射文件路径，按多重集比对函数、参数、实跑和跳过原因，新增项另列。核对基础与选装导入来源、R8.3 包内清单及本地链接。按[独立验收](../../AISTART.md#3-构建与验证)在对应交付快照完成 R8.7 的适用全套，副本已覆盖的项目不重复跑。纯文档修改只查链接、双语同步及受影响示例，保留既有代码结论。
4. **全仓文档与首页保护**　逐批扫描根目录、AISTART、两个产品全部手册、设计、PLAN、历史、Skill、研究和工具说明，涵盖路径、命令、代码块、图片、大小写、锚点及反向链接。运行 `python -B tools/check_docs.py --links` 和 `git diff --check`。以用户现有工作树为准，`README.md` 英文及内嵌中文、`README.zh-CN.md` 的正文、措辞、代码、数据和顺序原样保留。后续只允许必要的链接目标、图片引用、锚点及导航入口调整，对照差异逐处确认，禁止同步脚本覆盖原文。本轮两文件零改动。
5. **交接**　各批下列“实测”限改前审查。实施后在对应条目追加快照、命令、平台版本、最低可用量、进程树峰值、实跑/失败/跳过、原因与遗留，核对 [P13 交接](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)后只在此记录联合结论。所有应验项通过方可勾选。

### R8.1 仓库清点与基线

- [x] **独立审查。** 分开核对实际索引、工作树、忽略范围和现有门禁，建立下表。此次路径全部原位，只有本 PLAN 与 [esey PLAN](../../esey/docs/PLAN.md)补充计划。
- [ ] **迁移前冻结。** 获准实施后重新核对差异，按下列命令保存可恢复的候选副本、文件哈希、完整 nodeid、Rust 用例和跳过清单、示例与包清单，作为 R8.2–R8.7 共同输入。按[基线复用条件](../../AISTART.md#3-构建与验证)补齐受影响的改前实跑。所有交付文件有来源和去向，未决项明确列出，清单差异可解释才开始迁移。

**Git 与目录实测**　2027-01-01，`main`，HEAD `109b4b3b6e4c`，无暂存差异，`git ls-files --stage -z` 的 SHA-256 前 16 位为 `8984d21281b9908f`。用 `git status --short --branch --untracked-files=all`、`git diff --stat`、`git diff --cached --stat`、`git ls-tree -lr HEAD`、`git ls-files -co --exclude-standard -z` 核对。

| 改前范围 | 文件与去向 |
|---|---|
| 索引 | 482 项，Git 对象合计 15,702,729 B。根 9，`ese/` 318（配置 1、驱动 104、包 56、内核 92、文档 65），`esey/` 38，`research/` 82，`tools/` 35。索引无同内容 blob 重复 |
| 工作树 | 跟踪文件实际 15,744,082 B，加 5 项为 487 项、15,774,554 B。按文件 SHA-256 未见完全相同副本。最大的三项为 Scarf 的 `trades.csv`、`probe.csv` 和封面，均保留。含本机换行的字节数与 Git 对象分别记账 |
| 既有未暂存 9 项 | `README.md`、`README.zh-CN.md`、`ese/docs/images/{en,zh-CN}/architecture.svg`、`esey/docs/{PLAN,quickstart}.md`、`esey/skills/esey/SKILL.md`、`research/README.md`、`research/cobweb/SUMMARY.md`。保留现状，尤其是索引尚无的 P12 |
| 未跟踪 5 项 | `ese/docs/images/en/stress-{capacity,endurance,memory,runtime}.svg`、`esey/examples/bakery.py` 均被现行首页引用。列为原位必交候选，连同使用它们的版本一起核对，当前未纳入索引 |
| 忽略 | `git ls-files -ci --exclude-standard` 为空。`git ls-files -oi --exclude-standard --directory` 见 20 个目录，含 10 处 `__pycache__/`、两处 Rust `target/` 和根 `.pytest_cache/、.uv-cache/、.venv/、.workbuddy/、build/、reports/、tmp/、worlds/`。`git check-ignore -v --no-index <路径>` 核实上述规则，5 个候选、抽查的正式数据、向量与三份锁均未命中。迁移时再逐项查目标路径，防止通配规则误吞 |

**隔离实测**　Windows 11 x64，监护及工具单测用 Python 3.13.2，工作区用 CPython 3.12.11、uv 0.8.22、pytest 9.2.0、maturin 1.16.0、Rust 1.87.0。索引用 `python -I -B tools/verify_delivery.py --inventory-only` 导出。工作树按 487 个文件逐字节复制到仓外临时目录，独立离线缓存和环境。首次 `uv sync --locked` 在含 `#!sandbox` 的临时路径报本地 URL 冲突，改用无 `#` 的独立路径后通过。先基础同步，再 `uv sync --locked --extra esey`。用副本解释器 `python -I -B` 核对 Loader、编译器、`driver.tick_runner` 来自副本，扩展来自新环境，基础无 esey，选装后框架来自 `esey/src`。同步、收集与内核包构建进程树峰值 1,053,429,760 B，工具与 Rust 列表组峰值 1,839,112,192 B，两组最低可用量均为 3,062,370,304 B。

| 清单命令与口径 | 改前结果 |
|---|---|
| 选装副本 `python -B -m pytest --collect-only -q -p no:cacheprovider <目录>`，四次独立进程 | `ese/driver` 88 文件 1,688 项，`esey/tests` 11 文件 190 项，`research` 6 文件 77 项，`tools` 8 文件 40 项。合计 113 文件、1,995 个不同 ID。各组按 ID 排序以 LF 连接、无末尾换行的 UTF-8 SHA-256 前 16 位依次为 `e42ae32b61fe4c2b`、`983be61ee86c93d2`、`96f3422e3756c427`、`57857dd6313a2553` |
| 同命令依次传 `ese/driver esey/tests`，再追加 `research tools` | 分别只收 1,807、1,924 项，均报 5 错，退出码 2。两次均比各自分收少 71 项。不可将失败时的数目用作迁移基准 |
| `cargo test --lib --locked --manifest-path <清单> -- --list`，另加 `--ignored` 重列 | `ese/kernel/Cargo.toml` 共 156 项含忽略 9，`ese/ese/native/Cargo.toml` 共 151 项含忽略 10。两套 Debug 分开比对。Python 与 Rust 收集只证明发现范围，未执行全量回归 |
| `python -B tools/check_docs.py --links` | 索引副本 65 篇、2,364 个本地链接、38 幅 SVG，482 项复核未改。工作树副本 65 篇、2,388 个链接、42 幅 SVG。另仅在检查进程中将 `esey/skills` 加到 `SECTIONS` 后 66 篇、2,437 个链接、42 幅 SVG，均通过。仅旧索引通过不能证明新版齐备 |

### R8.2 驱动与测试分离

- [ ] **解除扁平导入与路径耦合。** 依赖 R8.1，联合 [P13.1](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。覆盖[全局场景](design/ACCEPTANCE.md)、[Loader 验收](design/loader/loader-acceptance.md)、[编译验收](design/compiler/compiler-acceptance.md)及[存档互操作](design/kernel/encoding.md#4-两轮互操作算例)。运行模块及原有兼容入口保留。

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

**实测与遗留**　AST 复核 ESE 52 个文件 90 条、esey 6 个文件 11 条跨测试 `from` 导入，工具 2 个文件 3 条。`test_experiment` 和 `test_market` 各有两份，`test_branches`、`test_extensions_native`、`test_native_control` 又取错 `world/blank`。`test_compiled` 另有 3 处延迟导入 `offers`。联合收集失败待修，未迁移。

### R8.3 发布包精简

- [ ] **让安装内容与运行依赖一致。** 依赖 R8.2 与 [P13.2](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。分别检查 [ESE 的 uv_build 配置](../pyproject.toml)、[内核 maturin 配置](../kernel/pyproject.toml)、[框架配置](../../esey/pyproject.toml)及根工作区。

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

**实测与遗留**　隔离 `uv build --package` 生成三组 sdist 并从各自源码包建轮，按 ZIP/TAR 常规文件统计，含元数据。ESE 两包均有 88 测试、3 辅助、6 示例，共 884,019 B 未压缩。内核源码包另含同组 6 示例，内核 wheel 只含扩展包和元数据。精简后待复验。

| 发行名 | wheel 项数 / 压缩字节 | sdist 项数 / 压缩字节 |
|---|---:|---:|
| `ese 0.0.0` | 255 / 768,154 | 254 / 616,572 |
| `esey 0.0.0` | 12 / 47,724 | 11 / 42,199 |
| `ese-kernel 0.2.0` | 6 / 1,575,551 | 93 / 209,381 |

另用 `uv build --wheel --package` 直接建三份轮子，在仓外按上方命令离线安装。首次按 `sys.prefix` 判断来源失败，`uv run --with` 把依赖装在独立的 `site-packages`。改用 `importlib.metadata.distribution(...).locate_file('')` 核实分发根，逐字节比对轮内相应文件。基础仅 ESE 和内核，选装多出同版 esey，五个模块来源核对通过。基础轮子执行 [C1](compiler.md#c1-原生模拟) 原文，Release 构建、运行、存档与续跑断言通过。构建及示例组最低可用 4,748,320,768 B、峰值 1,048,666,112 B，来源复核组最低可用 5,195,264,000 B、峰值 155,320,320 B。未对两条构建路径的产物逐一完成同等运行验证。

### R8.4 工具目录整理

- [ ] **稳定日常入口，分开离线历史依赖。** 依赖 R8.2 已解除工具对测试文件的导入。以下均相对 `tools/`，保留文件名。新增 `fixtures/` 不计入原 35 项。

| 原根目录文件 | 目标 | 项数 |
|---|---|---:|
| `README.md`、`limited_run.py`、`check_docs.py`、`run_gates.py`、`verify_delivery.py`、`verify_research.py` | 原位。保留监护前缀、文档检查、pytest 插件和研究验收自查路径 | 6 |
| `check_{c4_parallel,compiler_numeric,loader_math,output_modes}.py`、`gen_world.py` | `checks/` | 5 |
| `bench_{compiler,control,loader,units}.py` | `benchmarks/` | 4 |
| `r6_{batch,build,build_bounded,compare,esey,esey_policy,hot,policy,report,single,watch}.py`、`parallel_r6.py` | `benchmarks/r6/` | 12 |
| `test_{limited_run,verify_research}.py`、`test_r6_{compare,esey_policy,esey_target,report,single,watch}.py` | `tests/`，其中 6 个 R6 测试仍由统一发现入口收集 | 8 |

1. 先改脚本根目录推导、包导入与子进程命令，检查 `bench_units→bench_loader`、`r6_watch→limited_run`、R6 测试内嵌脚本、旧路径字符串、策略位置及 `verify_delivery` 必备清单。同步工具手册、AISTART、两份 PLAN、设计与历史说明、`kernel/src/loader/reference.rs` 路径注释和性能报告。两份首页仅必要时修链接目标。
2. 将报表、对照、监护单测与需本机归档的构建、运行分列。`r6_build_bounded.py` 依赖 `build/r6-p32/before.zip`、`reports/r6-1/rust/500000/start.json`。`r6_single.py`、批处理及并行入口还涉及 `build/r6/{venv,reference/ese}`、定轮构建、旧扩展及原 `uv.lock`。更新 `tools/r6_*.py` 的指纹枚举与硬编码键，旧记录使用原快照、原键与原锁只读验证。缺档明示前提，不修改历史证据、不放宽指纹、不恢复停用入口。
3. **验收**　按 `python -B -m unittest discover -s tools/tests -p "test_*.py" -v`、`uv run --locked python -m pytest --collect-only -q tools/tests` 比对 40 项。干净 Windows 副本应覆盖原 34 个可运行项并逐一说明条件项。用 `uv run --locked python -m tools.benchmarks.bench_units integer`、`uv run --locked python -m tools.checks.check_c4_parallel`、`uv run --locked python -m tools.benchmarks.bench_loader --case small` 验路径、并发等价与小样例。按[工具手册](../../tools/README.md)复核输出模式、数值、MPFR 只读、生成世界及其余基准的入口和输入，核对原 35 项无遗漏。历史场次只验前置检查、历史报表样本和错误路径，不重跑正式压测。

**实测与遗留**　原 `-s tools` 在无归档临时副本实跑 40 项，通过 34，跳过 6。`test_r6_single` 的 3 项、`test_r6_esey_target` 的 2 项和 `test_r6_watch` 的手动停止项依赖原环境或构建，单列为有条件待验。不能用这次结果宣称历史场可重放。

#### R8.4 三平台内存监护

- [ ] **统一开发工具入口。** [现有启动器](../../tools/limited_run.py)仅支持 Windows。保留 `python tools/limited_run.py <命令及参数>`，使 Windows、macOS、Linux 上的构建、测试和验收遵守同一[资源限额](../../AISTART.md#3-构建与验证)。双语首页只展示通用 uv 命令。ESE 和 esey 保持现有资源预警，日常运行不强制接入开发监护。

1. **范围与步骤**　`tools/limited_run.py` 原位保留。共用采样时序、停止条件和退出状态处理，按平台实现全机可用物理内存读取和本次进程树的隔离、终止与回收。保留 Windows Job，分别记录 macOS、Linux 的统计口径和权限要求。同步开发入口、[工具手册](../../tools/README.md#进程树限额)及门禁调用说明。R6 历史压测的独立规则不变。
2. **监护边界**　启动前、运行中每 50 ms 及退出时采样。可用量 ≤ 500,000,000 B、采样失败或无法建立进程树隔离时，拒绝启动或停止本次任务，非零退出，未覆盖项待验。正常结束透传子进程退出码，记录最低可用量和可取得的峰值，标明单位与缺测原因。
3. **验收**　按上表将 `tools/test_limited_run.py` 迁至 `tools/tests/test_limited_run.py`，保留原用例，新增项另计。在三个系统分别执行 `python -B tools/limited_run.py python -B -m unittest discover -s tools/tests -p "test_limited_run.py" -v`。模拟可用量高于和低于保留线各 1 B、恰好触线，以及启动前、运行中、退出时的采样失败。用真实短时子孙进程验证正常退出、异常退出、触线后无遗留且不影响并行任务。各平台再用同一入口运行 `python -B tools/check_docs.py --links`，逐平台记录版本、结果与资源数据。禁止靠耗尽系统内存制造测试条件。

**状态**　仅列入计划，三平台统一实现及验收均待办。实施前继续按现行规定监护。

### R8.5 开发文档归档

- [ ] **缩短当前入口，保留可复核的规格与证据。** 依赖 R8.2、R8.4 的路径表，与 [P13.3](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)同步。使用手册仍由[使用文档](README.md)索引，愿景留在 [PRODUCT](PRODUCT.md)，规格与验收由[设计索引](design/README.md)和 [esey 设计总纲](../../esey/docs/esey.md)承接。

| 现位置 | 拟归档位置（相对各自 `docs/`） |
|---|---|
| ESE `PLAN.md` 中只读诊断、存档模式、M0–M4、U1、CP1、D1/D2、RC1、C5、MQ1、C6 的执行与量测记录 | `design/history/PLAN-M0-C6.md` |
| ESE `PLAN.md` 中 R6 三场、优化复验及 R7 分项记录 | `design/history/PLAN-R6-R7.md`，链接既有 `PLAN-R6.2.md`，不覆盖已有 9 份历史 |
| esey `PLAN.md` 的 P1–P7、P8–P12 详细执行、试读、交接及只读诊断记录 | `history/PLAN-P1-P7.md`、`history/PLAN-P8-P12.md`，以含 P12 的工作树为源 |

1. 先导出两份 PLAN 的标题、显式锚点、入链、出链及任务到验收行的对应表，标注承载规范的段落。当前 PLAN 保留待办、进度摘要、结论、限制、协作链接、仍被依赖的验收条款及历史索引。保留 Y01–Y33、Y07、蛛网对照、P12 盲测输入及 ESE 各专项断言，未决项原样保留。
2. 按表归档日志，重算相对路径和重复标题后缀。保留外部入口原锚点和去向说明，尤其 `#当前待办`、`#历史记录`、`#验收用例`、`#r61-压测方案与验收标准`、`#r61-定轮三场启动记录`。历史命令保留当时路径、版本和结果，另链当前等价入口。保留 R6 三场未达标和结项决定。

**验收与实测**　`rg -l 'PLAN\.md#' -g '*.md' -g '!**/PLAN.md'` 在改前找到 28 份其他文档，含 8 份历史。归档后对照原链接逐项解析，并跑共用链接检查和 `git diff --check`。旧入口均可追到原批次、规格、证据和失败结论，新增档案有往返索引，无孤立验收行。本轮未拆文档，归档后结果待验。

### R8.6 首页及资源整理

- [ ] **补齐入口与检查遗漏，避免重复维护性能数据。** 依赖 R8.4–R8.5 链接去向及 [P13.4](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)样例清单。遵守[首页保护](#各批共用验收)。

| 当前路径 | 目标与调用方 |
|---|---|
| 根 `headup.png`、`ese/docs/images/{zh-CN,en}/` | 封面为共享例外原位保留，已被两份首页与交付脚本使用。每种语言保留 7 张架构系列图及 4 张压测图。新图按语言同名配对，正式研究图仍在对应 `research/*/figures/` |
| `ese/docs/images/en/cobweb-intervention.svg` | 旧索引首页有引用，当前工作树无入链。先原位保留，R8.5 历史索引附旧用途与版本，不替换 `research/cobweb/figures/intervention.svg`。若拟移除，先确认外部用途和处置授权 |
| `PERFORMANCE.md`、两份根首页 | 路径不变。首页正文冻结。报告侧改为方法、负载依据、测试条件、历史证据与局限，复用首页展示，保留报告独有外部出处。区分旧版 3,469 轮、优化后实测 100 轮、3,650 轮估算、前 5 轮部分并行和 500 万首轮中止 |
| `esey/examples/*.py`、`esey/docs/quickstart.md`、`esey/skills/esey/SKILL.md`、`research/README.md` | 原位。由框架入门索引全部 8 项。同步 `esey/verify.py`、`tools/check_docs.py`、`tools/verify_delivery.py` 和 `test_documentation.py`，清单与实际文件双向比较 |

1. 用 `git grep --cached -n cobweb-intervention.svg -- '*.md'` 与工作树引用图对照。链接扫描纳入 Skill 及新归档，区分图形结构、文档入链和代码引用。比对全部交付 Markdown 与扫描集合，增补漏页、坏锚点、缺图、缺例、错误大小写及中文不同步的失败测试。链接只验证本地目标。
2. 保持基础 `--examples` 无须 esey。新增选装示例入口（拟 `--examples-esey`），覆盖 Skill 的 3 个 Python 块、书店实验和双语首页策略片段。入门 3 段继续由框架同一上下文执行。首页 `make_bread` 和 `python esey` 片段须置于对应语言的面包店完整上下文核对，不把函数定义成功当作结果验证。中文折叠正文只计一次，伪代码不执行。
3. **验收**　运行 `python -B tools/check_docs.py --links`、`uv run --locked python tools/check_docs.py --examples`、`uv run --locked --extra esey python tools/check_docs.py --examples-esey`（实现后）及 `python -B esey/verify.py`。逐页核对清单、断言和双语引用，书店两组成交 5/4、暂停库存均 0、恢复实收 5/4。核对首页新增导航与必要路径之外零正文变化，图片有去向，新增页面、代码块和样例不静默漏检。

**实测与遗留**　按现有解析器去除内嵌中文重复后，基础识别 10 页 50 块，漏扫 Skill 3 块，另有 6 个 `python esey` 块（入门 3、书店 1、首页两语言各 1）。现有框架自动清单未含 `steel.py` 与 `bakery.py`。工作树 42 幅 SVG 与 1 张 PNG 仅上述旧英文插图无文档入链。仓外选装 wheel 补跑书店原文，输出 `5 0 5` 与 `4 0 4`。教学程序与 Skill 补验见 [P13](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)。未全跑基础文档示例，覆盖缺口仍在。

### R8.7 正式发布准备

- [ ] **锁定交付内容并从最终索引独立验收。** 等待 R8.2–R8.6、[P13.5](../../esey/docs/PLAN.md#p13-发布前仓库整理协作)与用户发布决定。当前无发布授权。

| 需确认 | 路径映射与处理 |
|---|---|
| 许可证类型、权利人、年份及适用范围 | 缺失 → 根 `LICENSE` 和对应分发元数据。分别核对代码、图、数据与第三方材料的授权和署名，未确认前不填许可证 |
| 正式版本号及发布范围 | 根及两个产品 `pyproject.toml` 原位核对。`ese-workspace` 不打包，`esey` 现依赖 `ese==0.0.0`，`ese` 依赖 `ese-kernel`。确认内核是否随发及兼容范围，核对内核 Python/Cargo `0.2.0` 与内部宿主 `0.1.0`，不自动统一版本。按实际依赖更新 `uv.lock` 和必要的 Cargo 锁，保留锁文件 |
| 首发说明和交付集合 | 缺失 → 根 `CHANGELOG.md`，列经验证能力、安装方式、存档兼容、限制与历史索引。原位复核 R8.1 的 9+5 项及后续增改。确认分发包、仓库材料与本机归档各自边界 |

1. 对照 R8.1 及各表核实新旧集合、哈希和忽略规则，扩充交付清单。用 `git status --short --untracked-files=all`、`git diff --cached --stat`、`git diff --check`、`git diff --cached --check` 核对最终索引。未收录候选或其他未明差异不得计入发布验收。待有权者准备好一致索引，按[独立流程](../../tools/README.md#从-git-索引独立验收)执行。
2. **基础与框架**　依次运行 `python -B tools/verify_delivery.py --inventory-only`、`python -B tools/verify_delivery.py`、`python -B esey/verify.py`。覆盖新环境导入、Rust、驱动、原生专项、示例和 Loader 四模板与离线 HTML。框架用自己导出的产品副本验 Y15、双端、样例和资源专项。全仓链接由完整副本验。
3. **补齐未覆盖项**　在同一索引的全量干净导出中补 R8.2 联收、R8.3 两种装包、R8.4 工具及 R8.6 选装文档专项，运行 `uv run --locked --extra esey python -m pytest -q research`。已在同快照覆盖的实跑不重复。运行 `python -B tools/verify_research.py` 和 `python -B tools/verify_research.py --run --workers 1`，后者需可读历史提交 `91e8e78de4b6`，只在新输出目录写结果。按 [R7 研究验收](#r7-研究验收)逐项核对历史及随附 10 张表、14 幅图、场次和流水，禁止覆盖参考材料。
4. **通过标准**　许可、版本、分发依赖与变更日志相符，全部应交文件在索引中，导出集合与索引一致且验前验后哈希不变。全部必验项通过，历史条件项单列，失败、漏跑、资源触线及待确认项不作通过。只在本节登记联合结论与交付清单，不自动发布。

**实测与遗留**　改前索引清点与 `python -B tools/verify_research.py` 随附指标检查通过，本机可读历史提交。框架独立验收的产品一致性前提尚未满足。未运行完整独立验收、正式实验或压测，未选许可证、改版本或写入索引。

## 任务进度

### Python 只读属性诊断

配合 [esey 试读修正](../../esey/docs/PLAN.md#只读属性诊断)，在 [Python 只读视图](../ese/readonly.py)统一拒绝属性赋值和删除。覆盖驱动上下文、行情和全局统计、计划、银行记录、实际值视图及 Loader 冻结对象。只读检查不调用目标属性的读取逻辑。保留可编辑状态与原有冻结异常类型。

2027-01-01，Windows x64、CPython 3.12.11、既有内核 0.2.0。改前 [Loader](../driver/test_loader.py) 新用例 3 项失败，含计算属性和派生报告的 `super(type, obj)` 错误。另复现产业批次继承的 `key` 写入失败。按 esey 同次验收的 Python 命令分组执行 `test_loader*.py`、`test_units.py`、`test_information.py`、`test_global_information.py`、`test_plan.py`、`test_subject_plan.py`、`test_public_switch.py`、`test_control.py`、`test_run_control.py`。改前 510 项通过，改后 514 项通过，包含 3 项硬链接用例。峰值 74,854,400 B。见 `build/readonly/{before1,before-more1,after1,after-links}.log`。未重建 Rust 或运行原生程序。

### 运行存档的内核模式

[轮末存档](design/kernel/encoding.md#2-运行存档)的 `mode` 和轮前存档的 `state.mode` 只接受字符串 `"market"` 或 `"allocate"`。没有该字段的存档不能续跑。初始世界文件和经济规则不变。

已用当前内核重建 [`market` 首轮档](design/vectors/market-v9-t1.json)和 [`allocate` 首轮档](design/vectors/small-v9-t1.json)。按[互操作算例](design/kernel/encoding.md#4-两轮互操作算例)分别运行 10 轮、2 轮，热替换与原生程序的首轮档、逐轮摘要、运行指纹和末态一致。两端从 P0 恢复到相同末态。缺少模式字段或填入布尔值、对象、未知名称均拒绝加载。下方历史批次的验收结果只对应当时的存档格式。

### ESE 与 esey 平级目录迁移

**范围**　两个产品共用一个 Git 仓库、一个 uv 工作区和一份 `uv.lock`，各自维护设计、任务单和验收。只调整目录、打包配置和路径引用，保持经济规则、公开 API、编译行为与实验结果不变。首页和正式研究只修路径，内容改版另排。

| 迁移前（相对仓库根） | 迁移后（相对仓库根） | 用途 |
|---|---|---|
| `docs/AISTART.md` | `AISTART.md` | 仓库根目录唯一的 AI 开发入口。保留通用开发规范、资源限额和验收约定，按产品分流并指导联合开发 |
| `docs/` 其余内容 | `ese/docs/` | ESE 的设计、手册、产品方向和本任务单 |
| `kernel/`、`driver/` | `ese/kernel/`、`ese/driver/` | Rust 内核、Python 驱动及现有测试 |
| 原 `ese/` | `ese/ese/` | 内层为 Python 包，保留 `loader/`、`compiler/`、`native/` 的相对布局 |
| `packages/esey/` | `esey/` | 独立框架，设计入口为 `esey/docs/esey.md` |
| 根 `pyproject.toml`、`uv.lock` | 留在根目录，新增 `ese/pyproject.toml` | 根管理工作区与共享依赖，ESE 声明自身包和内核依赖，预留 esey 选装 |

双语 README、`headup.png`、`research/`、`tools/` 留在仓库根目录。保留 `build/`、`reports/`、`worlds/` 等本地产物，按新路径另建所需缓存及原生工程。

以下“迁移 M0–M4”与既有 Loader 批次分开编号。

- [x] 迁移 M0　**保留可回退的基线。** 核对已跟踪改动和未跟踪文件，保存可恢复的工作树与迁移清单。记录构建、测试用例清单及结果、文档和示例覆盖范围，列明已有失败或未测项。
- [x] 迁移 M1　**重排目录与适配 uv。** 先将原 `ese/` 暂移到不冲突的位置，再建立产品目录并按表归位。更新工作区成员、锁文件、包发现和 pytest 路径。在新环境从仓库根运行 uv，核对 `ese.loader`、`ese.compiler`、`driver.tick_runner` 和 `ese_kernel` 的实际导入来源。基础 ESE 无需安装 esey。
- [x] 迁移 M2　**恢复构建和测试。** 区分仓库根与产品根，核对 Cargo 清单、原生宿主对内核源码的引用、生成工程路径、测试夹具和 `tools/run_gates.py` 等脚本。重建扩展和原生程序，运行引擎测试，验证 Python 热替换与原生运行。
- [x] 迁移 M3　**核对文档与交付。** 更新根 `AISTART.md` 的分流和联合开发指引，修正现行命令、跨目录链接、研究入口与交付清单。让 `tools/check_docs.py` 覆盖根文档、两个产品的文档及共享目录，核对双语同步，执行整批门禁、文档示例与研究回归。
- [x] 迁移 M4　**干净副本验收。** 按[独立验收流程](../../tools/README.md#从-git-索引独立验收)重建并复测。按新旧路径映射逐项对比 M0 的文件、测试用例、忽略项、文档和示例清单，查明差异，确认没有漏交或漏测。四项研究的结果核对见 [R7 研究验收](#r7-研究验收)。

#### 迁移验收记录

Windows x64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0、Clang 与 llvm-ar 20.1.1。按[进程树限额](../../tools/README.md#进程树限额)用 `python -B tools/limited_run.py` 串行执行。首次同步因沙箱拒绝写入 uv 解释器缓存而中断，改用本机缓存离线重跑。下表中的 Python 工具与 pytest 均通过 `uv run --locked` 执行。

| 批次 | 实测范围与结果 |
|---|---|
| M0 | 基线 `275473ed`，无暂存、未暂存或未跟踪的非忽略文件。359 个文件按字节备份并核对，路径映射、用例和本地产物清单保存在本机 `tmp/migrate-275473e/`。从备份新建环境，运行 `uv sync --locked`、`pytest --collect-only -q`、两份清单的 `cargo test --locked` 及 `-- --list`、`-- --list --ignored`、`tools/run_gates.py`、`tools/check_docs.py`、`research/loader/reproduce.py`。内核 135 项、宿主 115 项、Python 1,490 项通过，内核 8 项与宿主 9 项默认忽略。57 份 Markdown、1,375 个链接、33 张 SVG、8 页 37 个示例块和四个官方模板通过。旧工具未扫描 esey 总纲。进程树峰值 2,685,800,448 B。 |
| M1 | 原包暂移后归位，旧环境和两套构建缓存另存。根项目 `ese-workspace` 依赖 `ese`，后者依赖 `ese-kernel`。`uv lock` 未改变第三方版本。空环境 `uv sync --locked` 后用 `python -I` 确认 Loader、编译器、驱动来自产品目录，扩展来自新 `.venv`，未安装 esey。`uv build --package ese` 生成源码包和轮子，核对 218 个源文件，未夹带构建缓存。原有 Python 用例按路径映射逐项相同。 |
| M2 | 对 `ese/kernel/Cargo.toml` 和 `ese/ese/native/Cargo.toml` 分别执行 `cargo test --locked --manifest-path` 并重收用例和忽略清单，常规测试各通过 135 项、115 项。生成策略工程指向新宿主，宿主与内核间的相对路径保持有效。`pytest -q` 运行 `ese/driver/` 下的 `test_tick_compatibility.py`、`test_interchange.py`、`test_native.py`、`test_public_switch.py` 和 `test_experiment.py`，49 项通过。峰值 2,682,925,056 B。 |
| M3 | `tools/run_gates.py` 通过，内核 135 项、Python 1,492 项，另测原生宿主 115 项。`tools/check_docs.py` 覆盖双语首页、根入口、两个产品和共享目录，58 份 Markdown、1,384 个链接、33 张 SVG、8 页 37 个示例块通过。`research/loader/reproduce.py` 四个模板图表一致。对 `ese/driver/` 下的 `test_leontief.py`、`test_cobweb.py`、`test_cobweb_summary.py`、`test_zi.py`、`test_scarf.py` 和 `test_scarf_report.py` 单独运行 `pytest -q`，64 项通过。该批峰值 1,645,854,720 B。 |

按[辅助程序](../../tools/README.md#辅助程序)另测新路径。调试世界、`bench_loader.py --case small`、`bench_zi.py` 的参考流水读取、MPFR 7,168 次运算、`check_compiler_numeric.py --linux off` 的 Windows 两种构建及原生并行回调均通过。仅在临时副本生成数值检查工程。未重测跨平台数值或 ZI 耗时。

**M4 独立验收（2026-12-29，本机时间）。** 临时 Git 索引 `8e8642cd9f6443e9` 收录本批交付文件。先运行 `python tools/verify_delivery.py --inventory-only`，再运行 `python tools/verify_delivery.py`。完整验收耗时 2,831 秒，进程树峰值 2,794,209,280 B。原暂存区未变。

- 空目录重建并以 `python -I` 复核四个导入来源。内核 Debug 135 项、原生宿主 Debug 115 项、Python 1,492 项通过。内核 Release 142 项全过，含 8 项默认忽略的专项。与 Debug 清单相差的 1 项是只在 Debug 编译的账本回滚测试，已通过。宿主独有的 10 万次审批专项也通过。
- 5 万对默认报价、Python 10 万次审批、两端 Debug 和 Release 四组输出检查通过。37 个示例块复跑成功，四个官方模板的只读核对与 `--write --html` 复算一致，四份离线报告均含 SVG。复验前后 360 个导出文件的 SHA-256 逐一相同。
- 对照 M0，359 个文件均按表归位，仅新增 `ese/pyproject.toml`。两套 Rust 用例与默认忽略清单、原有 1,490 个 Python 用例、58 份 Markdown、33 张 SVG 和示例内容均无遗漏。新增两个 Python 用例检查文档扫描范围和临时索引隔离。文档检查新增 esey 总纲。两份首页和正式研究文档仅调整链接。20 项本地忽略路径按映射一致，`build/`、`reports/`、`worlds/` 的文件名、大小和修改时间未变。
- 回退材料位于本机 `tmp/migrate-275473e/`。`worktree.zip` 保存迁移前的交付文件，`paths.json` 记录原路径、新路径和校验值，`prior/` 保存旧环境和缓存。旧生成工程可能引用迁移前的绝对路径，新实验请在独立目录重新生成。

### U1 实际值与存储整数

- [x] U1.1　**确定公开接口并实现共用换算。** 按[单位与精度来源](design/units.md#1-单位与精度来源)和[读写契约](design/units.md#2-读写契约)确认类型、浮点输入、两种运行方式的支持范围及错误定位。覆盖三类报价、无损读取、舍入和越界。[验收 U1a–c](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.2　**接入世界和 Loader。** 按[入口约定](design/units.md#3-各入口的处理顺序)提供世界字段和产业数据的实际值访问，保留声明、求解器和分析报告各自的单位及精度。[验收 U1b、U1d](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.3　**接入运行与策略。** 按[策略与宏的处理顺序](design/units.md#3-各入口的处理顺序)接入授权视图与指令提交，核对两种内核模式下的权限、原单身份、调度和续跑。[验收 U1a、U1e、U1h](design/ACCEPTANCE.md#u1-实际值访问)
- [x] U1.4　**接入结果并独立验收。** 按[结果与持久化约定](design/units.md#3-各入口的处理顺序)支持直接读取报告、流水和存档。核对[按需转换开销](design/units.md#4-按需转换与验收)，补齐接口手册和可执行示例，在未安装 esey 的环境中完成[验收 U1a–h](design/ACCEPTANCE.md#u1-实际值访问)。

#### U1 验收记录

**口径。** 在 ESE 的 Python 策略直接写 `price=2.5`，同一源码可编译成原生程序。浮点值按实际收到的二进制数舍入，不从打印文本复原。精确中点按 U1b 取偶。见[实际值调用](api.md#按实际单位读写)。

**改前基线。** Windows x86-64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0、Clang 20.1.1。`275473ed` 加工作区未提交内容，独立索引 `02710181204cccb8`。逐文件核对与同期 CP1 改前副本的 362 项 SHA-256 全相同，包含两份 Cargo 锁和 `uv.lock`。同机同工具链、输入和命令，复用 `uv run --locked python tools/run_gates.py` 的内核 135 通过、8 忽略和 Python 1492 通过，`cargo test --locked --manifest-path ese/ese/native/Cargo.toml` 115 通过、9 忽略，`uv run --locked python tools/check_docs.py` 60 页、1509 个链接、33 张 SVG、8 页 37 个代码块。该组进程树峰值 2,786,066,432 字节。

**构建记录。** Windows 命令加 `python -B tools/limited_run.py`。改前独立导出清单通过。沙箱临时路径含 `#` 导致 uv 构建失败，项目离线缓存又缺 Windows 轮子，换用系统临时目录与已有用户缓存。重试通过隔离导入及内核 135 项后发现与同期基线重叠，停止本次重复运行，后续检查活动进程树并串行启动。改后结果单独核验。

**专项定位。** `cargo test --locked --manifest-path ese/kernel/Cargo.toml units::` 两项通过。`uv sync --locked --reinstall-package ese-kernel` 后，用 `uv run --locked pytest` 跑 `ese/driver/` 下的 `test_units.py`、`test_loader_solver.py`、`test_units_runtime.py` 和 `test_units_callbacks.py`。首轮先排除需原生构建的七项，78 项通过，1 项把省略报价的原错误 `TypeError` 写成了 `ValueError`。改正后单跑后两篇，15 项通过，包括该拒绝用例。另两项分别把交付中的 `Filled` 单误算为 `Open` 申报、用编译子集不支持的混合类型列表组织边界输入。改为分状态核对、按类型提交相同的七个价格，保留原有权限和数值断言。

**专项复验。** 重新安装本地扩展后执行下表命令。`pytest` 文件均在 `ese/driver/` 下，Python 命令前加 `uv run --locked`。本组进程树峰值 1,632,616,448 B。

| 验收 | 命令与实测 |
|---|---|
| U1a–d、U1f、U1g | `pytest -q --tb=short` 运行 `test_units.py`、`test_loader_{solver,analysis,analysis_records,preview,configuration,industry_checks,industry}.py`，152 项通过。覆盖三类市场、0–38 位精度、超出浮点连续整数区间的无损往返、循环投入、分数库存、独立流水与按需读取 |
| U1a–c、U1e、U1h | `cargo test --locked --manifest-path ese/ese/native/Cargo.toml actual::tests` 两项通过。`pytest -v --tb=short test_units_runtime.py test_units_callbacks.py` 17 项通过。两种运行方式、两套单位逐轮对照 v9 `allocate` 2 轮、`market` 10 轮的报告、原始存档、流水回放、摘要与交叉续跑。另测 P0 编辑、内核模式切换、偿债、清算、越界定位、原单与失败轮 |
| U1e、U1h 与 CP1 | 同组验证申报 100、直接分配 60，报价 0 或 250，清空与保留分测并各从首轮档续跑。拒绝省略报价、主体越权、失效句柄清空及申报试算 |
| 手册 | `python tools/check_docs.py --examples ese/docs/api.md ese/docs/loader.md ese/docs/compiler.md`，三页 14 个代码块通过 |

**首次独立验收与修复。** 临时索引 `73686bf389e649ba`。`python tools/verify_delivery.py --inventory-only` 通过，完整运行到 Python 门禁时 1614 项通过、1 项失败。主体决策错误复用了全局计划视图的构造入口，触发 `test_order_pool_lazy_views_keep_stage_identity_after_partial_fill` 的按需访问检查。恢复用主体域内句柄直接构造 `Plan`，传入同一单位上下文。保留原用例，另在两套单位下禁止默认试算提前创建全局计划。`uv run --locked pytest -q --tb=short` 对 `test_{market,plan,subject_plan,channels,intervals,macros_view,allocation,public_switch,nested_orders,units_runtime}.py` 加 `-k "not interchange_every"`，277 项通过。两项跨端续跑随完整副本重跑。

**U1g 修复后复测。** 按[复测命令](../../tools/README.md#辅助程序)用 `uv run --locked python tools/bench_units.py <case>` 逐项新开进程。前三项对已解码的市场首轮档各查 10,000 次，沿完整字段路径取值。`test_units.py` 另跟踪标量转换，检查键名、枚举字段和直接读整数均不触发换算。后四项从同一市场初态按种子 42 热替换运行 10 轮，关闭摘要，计时含报告写出，不含建世界和末态核验。峰值为各 Python 进程工作集，含导入及核验。单次短运行的计时只作记录。

| case | 每次查询换算的字段或报告行数 | 总耗时（ms） | 峰值（B） |
|---|---|---:|---:|
| `integer` | 无 | 0.9575 | 38,866,944 |
| `debt` | 债务 0 的 `outstanding` | 131.2969 | 38,653,952 |
| `both` | 上述余额、卖单 0 的 `qty` | 278.7085 | 38,785,024 |
| `storage-quiet` | 关闭，无文件 | 2.1807 | 39,841,792 |
| `storage-stream` | 10 | 8.2136 | 39,964,672 |
| `actual-quiet` | 关闭，无文件 | 4.3416 | 40,353,792 |
| `actual-stream` | 10 | 12.2068 | 40,116,224 |

四次运行均未积累逐轮报告、违约明细或状态摘要。按当时的存档编码，四次末态的 SHA-256 一致。采用 `mode` 字段后的参考摘要见[`market` 十轮算例](design/kernel/encoding.md#5-市场排程与欠薪算例)。

**完整独立验收（2026-12-30，本机时间）。** 临时 Git 索引 `ce0f075a98c8876e` 包含 371 个交付文件。依次执行 `uv run --locked python -B tools/verify_delivery.py --inventory-only`、`uv run --locked python -B tools/verify_delivery.py`。完整验收耗时 3,201.93 秒，进程树峰值 2,851,770,368 B。原暂存区未变。

- 从空目录重建，`python -I` 确认 `ese.units`、Loader、编译器、驱动和扩展均来自副本及其新环境，未安装 esey。内核 Debug 142 项、原生宿主 Debug 124 项、Python 1615 项通过，包含上次失败的用例与两项跨端续跑。
- 内核 Release 150 项通过，含全部 9 项默认忽略的专项。宿主另测原生 10 万次审批。5 万对默认报价、Python 10 万次审批、两端 Debug 与 Release 四组输出检查均通过。
- 60 份 Markdown、1629 个本地链接、33 张 SVG 和 9 页 39 个代码块通过。`research/loader/reproduce.py` 只读核对与 `--write --html` 复算均与四个官方模板一致。验收前后 371 个文件的 SHA-256 逐一相同。
- 勾选任务并回填本节后，相对完整验收索引仅 `ese/docs/PLAN.md` 变化，其余 370 个文件逐字节相同。`git diff --cached --check` 与 `--inventory-only` 复查通过，新增本节入口后共 1630 个本地链接。

### CP1 `allocate` 模式下的主体申报

**目标与分工。** ESE 负责两种内核模式的调度、权限、申报生命周期、热替换和原生执行。`allocate` 可以只读 `gi`，也可让主体通过原有三类挂单申报。`allocate()` 自行决定何时读取、分配和清空。申报 100、分配 60，不产生待补的 40。esey 在[策略语法](../../esey/docs/syntax.md)中封装这些入口。ESE 用存储整数独立验收，不依赖 esey 或 U1 完工。与 U1.3 交叉核对申报字段、权限和实际值换算，后接入的一方补跑交叉用例。

**本批确认。** 三类申报完全沿用原挂单规则，是否申报和如何分配由策略决定。`allocate()` 清空申报时移除全部已登记申报和全部预约撤单，保留未来预约新单。文件按现有目录及[历史审计记录](design/history/PLAN-AUDIT.md)定位，代码路径相对 `ese/`。保留原批次的历史结论。各步在本节记录改动文件、验收编号、两端实测结果和未覆盖项。

#### CP1.1 规格与验收表

- [x] **统一流程图和调度表。** 修改[内核总纲](design/kernel/kernel.md)、[§3.1–3.2](design/kernel/kernel-tick.md#32-allocate-调度)和[中文](images/zh-CN/tick.svg)、[英文](images/en/tick.svg)流程图的分支、说明及图注。两种内核模式共用 P1.1 过期撤单、P2.1 到期主体决策和 P3.1 先撤后挂。P3.2 按模式每轮调用 `market()` 或按期调用 `allocate()`。政府、银行、执行依赖和收尾沿用原规则。验 CP1a–c、CP1g。
- [x] **逐项写明权限与数据生命周期。** 修订[§2.1、§2.2、§2.5](design/kernel/kernel-state.md)、[§4.1](design/kernel/kernel-market.md)、[§5.1–5.5](design/kernel/kernel-policy.md)和[驱动契约 §1–2](design/interfaces.md)。按 CP1.2–4 列清主体四类请求、全局五队列、三组有效挂单的读取时点、写权限、提交和失败处理。核对政府以主体身份申报与 `regulate` 的权限区别。验 CP1b–g。
- [x] **沿用原挂单报价。** 商品、借贷和家庭劳动力卖单必填两个报价端点，单价用相等端点表示，显式零仍为零，缺价报错。直接安排仍须定价。核对企业工资、期限、[两端字段类型](design/interfaces.md#21-两端类型与校验)和[U1 读写契约](design/units.md#2-读写契约)。验 CP1b、CP1g–h。
- [x] **把[本节用例](#cp1-验收用例)落到[正式验收表](design/ACCEPTANCE.md)。** 更新 §2 权限、§3 挂撤单、§4 `allocate` 与切换、§6 恢复、§7 行情、R4.1 调度与视图、§8 四组合。将“无主体决策”“`allocate` 模式下的空视图”改为分场景核对，保留无申报基线。同步[编译验收 §1、3、4](design/compiler/compiler-acceptance.md)，核对 U1e、U1h。验 CP1a–h。

#### CP1.2 主体决策与权限

- [x] **复用[到期调度](design/kernel/kernel-policy.md#到期调度)。** 在 `kernel/src/runtime/{tick,decision,schedule}.rs` 核对两种内核模式的启动、到期批次和合并顺序。`decide` 按已挂载作用域独立调度，`allocate` 单独维护下一调用轮次。首次启动第 1 轮调用，此后按当前轮加正整数间隔重排。无到期主体时不扫描全部主体或作用域，照常处理本轮预定请求。保留逐主体、共同决策、退出成员过滤和确定性合并。验 CP1a、CP1c。
- [x] **在内核校验增量。** 核对 `runtime/decision.rs`、`runtime/policy.rs` 和 `runtime/schedule/plan.rs`（均在 `kernel/src/` 下）。`allocate` 模式下，主体只可管理本域 `goods_orders`、`loan_orders`、`labor_orders`、`cancels`。拒绝新增、修改或删除五队列中的直接指令，包括经切换继承的指令。主体仍不能读全局计划、全市场挂单或 `gi`。`allocate` 保留全社会五队列权限和银行清算拍卖只读限制。`market` 模式下的权限不变。验 CP1b、CP1f。

#### CP1.3 申报登记与清空

- [x] **复用挂单池。** 核对 `kernel/src/runtime/{allocation,decision,schedule}.rs`、`kernel/src/orders.rs` 和 `kernel/src/orders/storage.rs`。逐轮处理过期撤单、破产移除及本轮挂撤单请求，不依赖 `allocate` 是否到期。P3.1 后，`allocate()` 可按订单号读取商品、借贷、雇佣三组有效申报。保留未失效的历次申报，不自动去重、汇总或推定周期。`allocate` 不调用市场撮合或定价定息试算。直接安排不引用来源挂单号、不按分配量扣申报，执行仍受准入和资源检查。验 CP1b–e。
- [x] **实现 `kernel.orders.clear()`。** 仅本次 `allocate()` 回调获授权。对 P3.2 快照中的三组已登记申报整体发出清空请求，空组可调用。当前回调仍读原快照，随全局计划和间隔一起校验、提交。未调用则不清空。移除申报、全部预约撤单及对应索引，保留未来新申报、五队列、已成交待交付单、债务、雇佣、在制任务和订单号水位。按[明细与派生索引](design/kernel/kernel-invariants.md#明细与派生索引)核对主体、到期批次、活单链和统计。不得清掉整个共用订单池或扫描历史 ID。验 CP1d–f。
- [x] **区分拒绝交易与整轮失败。** 核对 `kernel/src/runtime/{execution,tick}.rs` 和[失败处理](design/kernel/kernel-tick.md#31-market-调度)。正常拒绝某笔交易不撤回清空。回调异常、间隔非法、计划非法或后续阶段整轮失败时，不发布部分计划或清空结果。即使三组申报均空也一并清掉预约撤单。验 CP1e–f。

#### CP1.4 切换、信息与续跑

- [x] **双向隔离。** 核对 `kernel/src/runtime/{snapshot,schedule,decision}.rs`、`driver/control.py`、`driver/tick_runner.py`。内核模式实际改变时，两方向均移除原内核模式下的有效挂单和预定挂撤单，`pending="keep"` 或 `"cancel"` 只决定五队列去留。保留既有履约。区分切换、重复请求当前内核模式、热替换和读档。按[§3.2](design/kernel/kernel-tick.md#32-allocate-调度)补全两套调用轮次的重排表，列明切入首轮的主体调用时点与 `allocate` 首次执行的先后关系，禁止同轮重复调用。验 CP1c、CP1g。
- [x] **隔离申报与公开行情。** 更新[信息分篇](design/kernel/kernel-information.md)并核对[随机流](design/kernel/determinism.md)的挂单采样阶段及 `kernel/src/runtime/{information,noise}.rs`。`allocate` 模式下的申报不进入 `mi` 的四项挂单供需读数，仍发布 `None`。实际成交照常统计。切换当轮仍读上次发布值，不能提前换版。保持 `gi` 的数据来源、七个宏观入口读取权限和噪声规则，不为清空操作额外抽样。验 CP1d、CP1g–h。
- [x] **恢复完整状态。** 修订[§7.1–7.3](design/kernel/kernel-snapshot.md)、[编码与参考档](design/kernel/encoding.md)，核对 `kernel/src/runtime/snapshot.rs`、`driver/snapshot_reader.py` 及原生读档。覆盖申报字段、挂撤单排程、`decide` 与 `allocate` 各自的绝对调用轮次、订单号水位和待生效切换。恢复须重建索引，不重报、不重分配。核对 [v9 参考向量](design/README.md)及旧档兼容。验 CP1e、CP1g–h。

#### CP1.5 Python、原生编译与手册

- [x] **热替换路径。** 核对 `kernel/src/bindings/{channels,orders,policy,plan}.rs`、`driver/{scopes,plan,policies,tick_runner}.py`。暴露本轮申报及授权的清空操作，校验内核模式、入口、世界和回调有效期。保持 ESE 无参 `allocate()` 返回正整数间隔，`decide` 返回原计划与间隔。不能借只读订单、旧句柄或其他入口清空。验 CP1b–h。
- [x] **原生路径。** 更新[策略编译规格](design/compiler/compiler.md)，核对 `ese/compiler/{translate.py,runtime.rs}`、`ese/native/bridge.rs`、`ese/native/src/{policy,views,plan,control}.rs`。统一申报字段、按内核模式选择的分支、清空请求及错误定位。只扩展获准的订单操作，保留普通集合及[市场试算](design/python-policy.md)的既有边界。验 CP1b、CP1f–h。
- [x] **补可执行示例与迁移说明。** 同步 [SPEC](SPEC.md)、[API](api.md)、[示例](examples.md)、[编译手册](compiler.md)。保留只挂 `allocate` 的例子，新增`decide` 与 `allocate` 调用间隔不同的申报、分配、清空及续跑示例。提示两种内核模式都会按期调用 `decide`，共用策略可按 `kernel.mode` 分支。禁止静默丢弃越权操作。核对[快速入门](quickstart.md)、文档索引和双语说明。验 CP1a、CP1c、CP1g–h。

#### CP1.6 专项与独立验收

- [x] **补测试。** 内核覆盖 `kernel/src/runtime/` 的调度、计划、清空、快照与 `kernel/src/tests/orders.rs` 的索引一致性。驱动在 `driver/` 扩充 `test_allocation.py`、`test_intervals.py`、`test_subject_plan.py`、`test_orders.py`、`test_channels.py`、`test_macros_view.py`、`test_public_switch.py`、`test_switching.py`、`test_snapshot.py`、`test_information.py`。原生交叉覆盖 `test_compiler.py` 和 `test_c4_{plans,switch,information,rejections,market}.py`。逐行回填 CP1a–h 的测试位置与证据。
- [x] **逐批验证再交接。** 按[仓库入口](../../AISTART.md#3-构建与验证)先记改前基线，跑专项、[整批门禁和文档示例](../../tools/README.md#平时检查)，再按[干净副本流程](../../tools/README.md#从-git-索引独立验收)复验。记录版本、命令、规模、时间、峰值内存和差异。核对无申报开销与大量申报清空，不替代 R6 整体压测。ESE 独立通过后给 esey 引用本节记录，无需重写研究实验。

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

#### CP1 验收记录

代码位置相对 `ese/`。CP1.1 修订上述设计分篇、两份验收表和中英文单轮图。CP1.2–4 共用 `kernel/src/runtime/` 的到期批次、增量提交、排程与读档校验。`orders.rs` 按主体索引释放挂单槽位。挂单请求与撤单请求各有时间线和主体索引，清空时整体丢弃撤单时间线。两组只在 v9 读写边界按轮次拆合。CP1.5 改动 `kernel/src/bindings/{channels,plan,policy}.rs`、`driver/{control,plan,tick_runner}.py`、`ese/compiler/{translate.py,runtime.rs}`、`ese/native/{bridge.rs,src/plan.rs,src/policy.rs}` 和四篇手册。初始世界、存档、报价字段、准入、市场试算和信息随机流保持原规则。

| 验收 | 复核位置（Python 文件在 `driver/`，Rust 文件在 `kernel/src/`） |
|---|---|
| CP1a、CP1c | `runtime/regression.rs`、`runtime/schedule.rs`、`test_intervals.py`、`test_c4_plans.py`，核对第 2 轮预约及 3、5 两种间隔 |
| CP1b | `runtime/schedule/plan.rs`、`test_subject_plan.py`、`test_macros_view.py`、`test_c4_market.py`，核对三类报价、继承指令及政府两种身份 |
| CP1d | `test_allocation.py`、`test_information.py`、`test_c4_information.py`，核对部分分配、拒绝和供需隔离 |
| CP1e | `tests/orders.rs`、`runtime/{schedule,regression}.rs`、`test_orders.py`、`test_c4_plans.py`，核对索引、旧视图、在途交付和未来挂撤单 |
| CP1f | `test_channels.py`、`test_nested_orders.py`、`test_allocation.py`、`test_compiler.py`、`test_c4_rejections.py`，核对跨世界、失效句柄和失败重放 |
| CP1g | `test_public_switch.py`、`test_switching.py`、`test_snapshot.py`、`test_c4_switch.py`，核对双向切换、热替换和读档 |
| CP1h | `test_c4.py`、`test_c4_plans.py`、`test_c4_market.py`、`test_interchange.py`，核对同一内核模式下的双端报告、存档及交叉续跑 |

**环境与范围（2026-12-30，本机时间）。** Windows x86-64，CPython 3.12.11、uv 0.8.22、pytest 9.2.0、Rust 1.87.0、Clang 20.1.1。以 `275473ed` 加改前未提交内容的 362 份文件为基线。各组由 `python -B tools/limited_run.py` 串行启动，进程树限额 34 亿字节，33 亿字节停止。使用本机离线缓存和锁文件，Cargo 两个构建任务，Rust 测试单线程。日志在本机 `tmp/cp1/`。

| 阶段 | 命令与结果 | 耗时与进程树峰值 |
|---|---|---|
| 改前副本 | `uv run --locked python tools/run_gates.py` 内核 135、Python 1,492 项通过。宿主 `cargo test --locked --manifest-path ese/ese/native/Cargo.toml` 115 项通过。内核、宿主各忽略 8、9 项。`uv run --locked python tools/check_docs.py` 60 份 Markdown、1,509 个链接、33 张 SVG、8 页 37 个示例块通过 | 1,783、81、170 秒，2,786,066,432 B |
| 工作区专项 | 对内核、宿主分别执行 `cargo test --locked --manifest-path`，通过 142、122 项，含同期 U1 的两项共用单测。`uv sync --locked --reinstall-package ese-kernel` 后 `uv run --locked pytest -q --tb=short`，热替换等 19 个文件 432 项、编译及交叉 8 个文件 177 项通过。`tools/check_docs.py --links` 和 `--examples ese/docs/examples.md` 六个代码块通过 | 两组 40、999 秒，峰值 1,689,956,352、2,410,496,000 B |
| CP1 独立副本 | 从改前副本仅纳入 CP1 的 74 份变更文件（含新增测试），临时 Git 索引 `06f0e5cc15c28904` 导出 363 份文件。按[干净副本流程](../../tools/README.md#从-git-索引独立验收)运行该版 `uv run --locked --no-sync python tools/verify_delivery.py --inventory-only` 和去掉 `--inventory-only` 的完整命令。副本内由 `uv sync --locked` 新装，不含 esey。内核 Debug 140 项、Python 1,561 项、宿主 Debug 120 项通过。内核 Release 148 项通过，含全部 9 项默认忽略的专项 | 清单 7.9 秒、全验 2,791 秒，峰值 2,845,077,504 B |

**完整验收。** 宿主和 Python 各 10 万次审批、5 万对默认报价、双端 Debug 和 Release 输出均通过。60 份 Markdown、1,539 个链接、33 张 SVG、8 页 38 个示例块通过。四个官方模板只读与 `--write --html` 复算一致，导出文件 SHA-256 全部不变。当时的 `allocate` 参考档保留原发布值，新运行按 Philox 核对，`market` 参考档、跨端续跑和同版本逐字节核对通过。

**Release 分项。** 种子 42，关闭报告、摘要和日志。CP1a 只构造 100 万个第 31 轮到期的域，第 2 轮单测空批次决策、`allocate` 到期检查和三组视图，共 1 µs，零主体调用、零堆分配。同轮预约申报和直接交易另随完整轮次核对。CP1e 预先登记三类申报，保留旧快照，只计 P3.2 分配与清空。空组 500 ns、零堆分配，10 万张 12.7489 ms、2,357 次分配、205,536 B。旧视图、ID 水位不变，无残留挂单页和过期项。单次计时只供观察，R6 另行验收。

**执行差异。** 首次离线基线缓存缺 `pygments==2.21.0`，换用本机已有缓存后重跑。同期 U1 增加文件和验收清单，初次选取格式化文件和核对脚本时中止。随后按 CP1 文件及共享文件中的对应改动分离，使用副本同版验收工具，遇到其他限额任务则等候退出。未更改真实 Git 暂存区。

**交接。** esey 可直接引用本节和[申报示例](examples.md#5-申报分配与续跑)。申报按原挂单字段校验，清空包含所有已登记挂单和全部预约撤单，保留未来新挂单。CP1 以存储整数验收，实际值入口的交叉结果由 U1 单列。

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

- [x] **D1.1 统一规格与调用示例。** 同步[§4.6](design/kernel/kernel-business.md#46-统一偿债与借款违约--p12)、[§5.1、5.4](design/kernel/kernel-policy.md)、[驱动契约 §2、2.1](design/interfaces.md#2-回调输入与缺省行为)、[API](api.md)、[手册](SPEC.md)和[编译规格](design/compiler/compiler.md)。给出旧签名迁移示例，在[全局验收表](design/ACCEPTANCE.md)和[编译验收表](design/compiler/compiler-acceptance.md)落实 D1a–d。
- [x] **D1.2 内核和双端接入。** 路径相对 `ese/`。核对 `kernel/src/runtime/business/finance.rs`、`runtime/policy.rs`、`bindings/policy.rs`（后两项同在 `kernel/src/` 下）及 `driver/policies.py`。更新 `ese/compiler/` 转译和 `ese/native/` 策略绑定，迁移仓库内旧调用。按 [U1](design/units.md#21-策略与数值类型)转换两个金额字段和返回的实付额，保留 ID、轮次和布尔类型。两端均明确拒绝旧签名。验 D1a–d。
- [x] **D1.3 专项与回归。** 覆盖内核偿债测试及 `driver/test_business.py`、`test_units_callbacks.py`、`test_c4_business.py`、`test_c4_rejections.py`。按[跨层验收](../../AISTART.md#3-构建与验证)完成 D1a–d、文档示例与独立复验，记录版本、命令、结果及未覆盖项。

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

- [x] **D2.1 规格与迁移。** 同步[§4.5](design/kernel/kernel-business.md#45-一般商品订单的成交与交付)、[§5.1、5.2、5.4](design/kernel/kernel-policy.md)、[驱动契约 §2、2.1](design/interfaces.md#2-回调输入与缺省行为)、[API](api.md)、[手册](SPEC.md)和[编译规格](design/compiler/compiler.md)。说明新旧入口均为单参数，迁移时要改为从记录取 ID，不能只改形参名。更新[全局验收表 §3、§4](design/ACCEPTANCE.md)和[编译验收表](design/compiler/compiler-acceptance.md)的 D2a–d。
- [x] **D2.2 内核和双端接入。** 路径相对 `ese/`。核对 `kernel/src/clearing.rs`、`kernel/src/runtime/{delivery,policy}.rs`、`kernel/src/bindings/{policy,orders,views}.rs`、`driver/policies.py` 和 `ese/compiler/`、`ese/native/` 的策略适配。按当前批次借用成交单，禁止扫描全部挂单或复制整个在途表。保留先校验整批再交付的顺序，更新仓库内旧调用。验 D2a–d。
- [x] **D2.3 专项与回归。** 覆盖内核交付测试及 `driver/` 的 `test_delivery.py`、`test_c4_delivery.py`、`test_c4_rejections.py`、`test_units_callbacks.py`。按[跨层验收](../../AISTART.md#3-构建与验证)完成 D2a–d、文档示例与独立复验。记录版本、命令、结果及未覆盖项。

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

#### RC1.1 规格与验收表

- [x] **明确轮界时序和失败边界。** 同步[§3 P0、§3.1、§3.2](design/kernel/kernel-tick.md)、[§5 控制权限](design/kernel/kernel-policy.md#51-主体策略宏观策略与实验控制)、[驱动契约 §1–3](design/interfaces.md)。区分暂停请求已收到、已停稳、继续运行和本次运行已结束。定义两端接口签名、参数、返回值、状态通知、允许命令和重复或越序命令的处理。命令格式错误和未通过恢复预检时允许修正。P0 已执行的内核模式切换冲突及恢复后宏、策略或业务执行失败仍按 §3.1 停用实例。对应 RC1a、c、d、f、i。
- [x] **明确暂停编辑与持久化。** 同步[§2 恢复与编辑](design/kernel/kernel-state.md#恢复与编辑)、[§6 检查时点](design/kernel/kernel-invariants.md)、[§7.2–7.3](design/kernel/kernel-snapshot.md)、[运行存档与结果](design/kernel/encoding.md#2-运行存档)和[U1 实际值](design/units.md#3-各入口的处理顺序)。列明工作状态与发布读数的区别、权限有效期、控制位置、显式保存和加载的处理。保持 v9 与有效 P0 档兼容，不把进程、连接或 Python 调用栈写进存档。[单项与批量读写](design/interfaces.md#暂停读写)共用工作状态。对应 RC1b–e、h、j。
- [x] **补齐原生协议和验收条款。** 在[编译层 §2、§4–5](design/compiler/compiler.md#5-原生命令行与结果)写明驻留启用方式、命令与应答、暂停通知、最终结果、错误通道及断连清理。逐项更新[全局验收 §4、§6、§8](design/ACCEPTANCE.md#p0-中断与终止)和[编译验收 §3–4](design/compiler/compiler-acceptance.md#3-宏切换与续跑)，衔接 14c–e、C1、C4 和 U1。补充[交互控制](design/compiler/compiler.md#51-交互控制协议)、[控制错误](design/compiler/compiler.md#52-控制错误与断连)与[控制开销](design/compiler/compiler.md#53-控制开销)。对应 RC1a–k。

| 时点与操作 | 约定 |
|---|---|
| 运行中收到暂停请求 | 本轮业务已开始则先完成本轮。进入第 `t` 轮 P0 时，先处理待生效的内核模式切换，再合并手动暂停请求，恢复后才依次检查条件宏。首轮也可暂停 |
| 第 `t` 轮的宏触发暂停 | 当前宏返回后停在下一条宏前。已完成 `t−1` 轮，记录下一条宏的零基序号。同一 P0 后续宏仍可再次暂停 |
| 已暂停 | 进程保留，等待控制命令。单项和批量查询、编辑不调用策略或宏，不交付、不推进随机流、不生成轮末结果。显式存档保持暂停。切换按 §3.2 在当前 P0 生效，既有 `pending` 及冲突规则不变 |
| 继续或单步 | 按规则 2 校验。通过后从尚未处理的第一条宏继续，宏耗尽才进入 P1.1。只扣除成功完成的轮数，暂停和重试不重置本次剩余轮数。单步至多完成一轮 |
| 结束本次运行 | 运行中请求停止则先结束已开始的业务轮，停稳后可以直接停止。收尾已提交的输出并释放运行资源，原生独立进程退出，外层 Python 进程保留。已结束实例不能原地继续。可从已有有效存档另启实例 |

#### RC1.2 内核与 Python 热替换

以下代码路径相对 `ese/`。

- [x] **复用 P0 与暂停位置。** 核对 `driver/{control,tick_runner,ese_driver}.py`、`kernel/src/runtime/{tick,snapshot,checks}.rs` 和 `kernel/src/bindings/{engine,channels}.rs`。保留 `interrupt()`、`step()`、`run(n)` 和宏内 `kernel.run()` 的既有调用。按[驱动契约](design/interfaces.md#12-暂停与唤醒)接入 `RunControl`、停稳通知、原地继续和外部停止。`TickRunner.resume(path,T,…)` 仍表示从档恢复到目标完成轮次。暂停中热替换宏时本轮沿用旧列表，下一轮才使用新列表。验 RC1a、d–f、h、i。
- [x] **分开单项、批量编辑和整体校验。** 核对 `kernel/src/runtime/business/validation.rs`、`kernel/src/bindings/{views,units}.rs`、`ese/units.py`、`driver/{control,snapshot_reader}.py`。两端读写同一世界的当前编辑结果。按 U1 对请求涉及的值转换，ID、轮次、人数保持原义。命令无法解码或单位无法表示时定位该次请求，保留先前成功编辑。实现 `get_many`、`set_many`，批内错误不得部分写入。恢复前校验失败不得部分应用派生索引。恢复后旧编辑句柄失效，禁止跨世界访问或由经济策略取得控制权限。验 RC1b–d、f、h、j。

#### RC1.3 原生编译与进程驻留

- [x] **驻留与通信。** 核对 `ese/native/bridge.rs`、`ese/native/src/{lib,input,control,report}.rs`、`driver/ese_driver.py`。按[交互协议与错误处理](design/compiler/compiler.md#51-交互控制协议)支持独立原生程序和由 Python 持有的同一子进程。运行中能收暂停请求，停稳后及时通知并阻塞等待，按序处理查询、编辑、存档、切换、继续和结束。等待时不忙轮询，无须临时档、重建程序或重启进程。由外层驱动或宿主在异常断连和退出时清理所持管道、监听任务及自己启动的子进程。验 RC1a、d–g、i–k。
- [x] **双端共用控制语义。** 核对 `ese/native/src/{control,views,actual,policy}.rs`、`ese/compiler/{adapter.py,translate.py,runtime.rs}`。原生宏和手动暂停共用同一工作状态和恢复位置。单项与批量查看、编辑、校验失败后重试均不能触发整轮重跑。原生执行保持独立于 Python 解释器。验 RC1b–d、h、j。
- [x] **兼容与资源。** 未启用驻留时，保留一次性 `run`、批量 `experiment`、`--interrupt`、`--control-stdin` 的 `interrupt`、`--save` 和标准输出单个结果 JSON。驻留时区分控制消息与报告、流水及错误。设世界共含 `N` 条状态记录、本次请求涉及 `k` 个定点值，检查暂停信号只读控制状态，耗时相对于 `N` 为 `O(1)`，按需转换 `O(k)` 个值。禁止为等待、轮询或单字段操作反复复制、编码整个世界。整体验证、完整导出和显式存档单独计量。按[开销约束](design/compiler/compiler.md#53-控制开销)核对批量请求往返数。验 RC1e–h、j、k。

#### RC1.4 使用文档

- [x] **两端各给可运行示例。** 同步 [SPEC](SPEC.md)、[API](api.md)、[编译手册](compiler.md)和[示例](examples.md)，核对[使用索引](README.md)、[快速入门](quickstart.md)与双语说明。分别演示手动和条件暂停、等待确认、单项与批量读写、批内错误定位、恢复被拒后修正、继续、主动保存与结束。区分同实例继续与加载存档，标明旧命令行用法和驻留用法。验 RC1a–j。

#### RC1.5 测试与独立验收

- [x] **补专项。** 在 `kernel/src/runtime/` 和 `ese/native/src/control.rs` 核对轮界、状态校验与恢复。扩充 `driver/` 中的 `test_control.py`、`test_control_save.py`、`test_public_switch.py`、`test_channels.py`、`test_macros_view.py`、`test_snapshot.py`、`test_units_{runtime,callbacks}.py`。原生及交叉回归覆盖 `test_{compiler,native,native_logs,runtime_outputs,interchange,experiment}.py`、`test_c4.py`、`test_c4_{switch,information,rejections}.py`，用真实子进程验证命令、通知、批量往返和断连退出。RC1a–k 每个验收编号回填用例位置。
- [x] **记录与交接。** 按[跨层验收](../../AISTART.md#3-构建与验证)核对改前基线，执行专项、[完整门禁与文档示例](../../tools/README.md#平时检查)，再按[干净副本流程](../../tools/README.md#从-git-索引独立验收)独立复验。记录版本、命令、运行组合、轮次、资源峰值、差异与未覆盖项。对照未开启控制、已开启但未暂停、反复暂停三种路径，记录等待时 CPU 占用、查询数据量和内存变化。按 RC1k 对照逐项与批量读写。通过后供 esey 引用。

#### RC1.6 控制函数内主动终止

- [x] 对照[轮前控制](design/kernel/kernel-tick.md#p0-运行控制)和[中断与分支](design/kernel/kernel-snapshot.md#73-中断与分支实验)，核对同一控制函数按运行状态选择继续、暂停或终止的公开能力。补齐两端缺口，向 [esey 存档与控制](../../esey/docs/PLAN.md#存档与控制)交接。分别验宏内终止、运行中与暂停中外部停止和既有 `@terminate`。验 RC1i。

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

#### RC1.1 设计复核记录

**2026-12-30，规格与验收表。** 原生采用 `--interactive` 和 UTF-8 JSON Lines。通信失败由宿主向标准错误报告并以 3 退出，Python 抛 `ConnectionError`。控制方不自动重连、重发或另存。内核仍按[轮前控制](design/kernel/kernel-tick.md#p0-运行控制)等待唤醒或显式停止，不监控外部进程。

按[暂停读写](design/interfaces.md#暂停读写)、[存档](design/kernel/kernel-snapshot.md#73-中断与分支实验)和[编译验收](design/compiler/compiler-acceptance.md#3-宏切换与续跑)核对正常、边界和失败路径。RC1.1 仅交付设计，RC1.2–RC1.6 和对应的代码验收仍待执行。

Windows、Python 3.13.2，在进程树限额内串行检查。`python tools/limited_run.py python tools/check_docs.py --links` 通过，覆盖 62 份 Markdown、1,947 个本地链接、33 张 SVG 和双语同步。另在 `python tools/limited_run.py` 下用 Python 静态核对 RC1a–k 编号、9 行 JSONL、错误对象、两个 v9 参考档的字段路径、余额、发布读数与 U1 舍入，均符合预期。未运行内核、原生子进程或性能测试。

#### RC1.2 热替换验收记录

**2026-12-30，Windows x64。** Python 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 与 Cargo 1.87.0。基线为 `275473ed` 加未提交工作树，临时索引树 `ac3822a0a3fcb763`，共 373 份文件。保留原暂存区，独立副本沿用基线的工作区配置及锁文件，排除并行开发的 esey 变更。构建、测试和检查均以 `python -B tools/limited_run.py` 串行启动，进程树限额 34 亿字节，33 亿停止，Cargo 构建并发 2，Rust 单测单线程。uv 离线使用锁定依赖。本机日志在 `tmp/rc12/`。

- 改前分别以 `cargo test --locked --manifest-path` 运行 `ese/kernel/Cargo.toml` 和 `ese/ese/native/Cargo.toml`，通过 145、127 项，默认忽略 9、10 项。`uv run --locked -m pytest -q --tb=short` 运行 `ese/driver/test_{control,control_save,public_switch,channels,macros_view,snapshot,units_runtime,units_callbacks,tick,switching,tick_compatibility,public_api,runtime_outputs}.py`，210 项通过。基线峰值 1,603,588,096 B。
- 实现恢复预检后复跑内核 Debug，145 项通过。以 `uv sync --locked --reinstall-package ese-kernel` 在独立环境重建。交叉回归 `test_{units_callbacks,units_runtime,global_information,c4_recipe,control,control_save,runtime_outputs}.py` 通过 63 项。最终以该环境的 `python -B -m pytest -q --tb=short` 运行`ese/driver/test_{run_control,control,control_save,public_switch,channels,macros_view,snapshot,tick,switching,tick_compatibility,public_api}.py` 与 `test_interchange.py::test_world_and_hot_checkpoint`，200 项通过，含 24 项新专项和 4 组手动切换。
- 首次 uv 访问本机解释器缓存被拒，获准后重试。位置错误测试首次 198 项通过、1 项失败。编辑 `tick` 引发全局统计版本错误，未指明轮次字段。先核对 `state.tick`、`state.mode` 后复测通过。计时脚本首次读取内存时误传 32 位进程句柄，改用指针宽度后按原输入重测。

| 用例 | 热替换证据 |
|---|---|
| RC1a、d、e | [控制专项](../driver/test_run_control.py) 和 [14d 四组切换](../driver/test_public_switch.py)。第 10 轮业务内用事件同步两次暂停请求。先切换后手动停稳，再停于 `(10,11,2)`。本轮沿用旧宏，下一轮用新列表。两路均在第 15、20 轮续写周期档。双向切换核对五队列、重复命令与冲突，旧句柄、其他世界和经济回调均无法借权 |
| RC1b、c、j | [工作状态和批处理](../driver/edits.py)、[局部读取](../kernel/src/bindings/selection.rs) 和 [恢复检查](../kernel/src/runtime/snapshot.rs)。存储整数与实际值下分步改现金，已发布的 246、5563 不变，交付一次后企业现金 6350。核对负数、越界、溢出、重复路径、空批、嵌套替换和整批回滚。水位 0 可另存，加载拒绝。继续和单步均返回第 2 轮 `book.next_id` 错误，修正后保留合法修改，新单编号 1。还原原值的分支第 10 轮摘要与参考一致 |
| RC1f、i | [RunControl](../driver/run_control.py)、[终止另存](../driver/test_control_save.py)。业务中、末轮及停稳后停止均不额外开轮。宏在第 101 轮暂停、第 501 轮另存并终止，读档从下一宏继续。控制动作冲突和唤醒后策略异常停用实例。可修正的预检错误保留原视图 |
| RC1h、k | 两种内核模式各跑 100 轮，对照同步、交互不停、交互在 1、11、51 轮前暂停。开输出时逐轮摘要、报告和流水一致。关闭输出时核对末态，单字段测试拦截整世界读取 |

**热替换计时。** 本机用独立环境的 `python -B tmp/rc12/bench.py` 单次测量。小型社会 v1，生成与运行种子 42，无噪声，窗口 1，存储整数，关闭报告、哈希和日志。上述三条路径依次为 `market` 3.61、5.33、4.88 ms，`allocate` 4.34、4.34、5.48 ms。计时含交互线程启动和唤醒，未计建世界与核对末态。

首轮停稳，从空 `gov` 顺序写 `k0` 到 `k9999`，逆序读取 9999 到 0。批量写、读为 45.78、16.37 ms，逐项为 49.55、29.07 ms。批写前后单查 `book.next_id` 分别为 85.9、24.3 µs。上述查询无定点转换，控制通信 0 B。两次空闲各 1 秒，进程 CPU 增量均测得 0，工作集不变。批量组操作前后工作集 42,913,792 → 45,137,920 B。完整读取、另存、唤醒分别为 8.83、7.75、8.49 ms。计时进程树峰值 75,022,336 B。以上为本机观察值，不设速度门槛。

**完整独立验收。** 在临时索引中仅叠加本批 15 个源码与测试文件，`git diff --cached --check` 相对基线通过。[独立验收](../../tools/README.md#从-git-索引独立验收)导出清单指纹 `d6c95e4a6fab94e5`。依次执行 `uv run --locked --no-sync python -B tools/verify_delivery.py --inventory-only` 和同命令去掉 `--inventory-only`。`--no-sync` 仅用于外层启动，副本内执行 `uv sync --locked` 并核对导入来源。完整验收 2,107.46 秒，进程树峰值 2,850,340,864 B。

- 内核 Debug 145 项、Python 1,674 项、原生宿主 Debug 127 项通过。内核 Release 含默认忽略专项共 153 项通过。两端各 10 万次审批、5 万对默认报价及两端 Debug、Release 输出检查通过。
- 文档检查通过 62 份 Markdown、1,947 个链接、33 张 SVG 和 10 页 47 个示例块。四个官方模板只读与 `--write --html` 复算均一致。377 个导出文件逐一比对未变。验收后仅回填本任务单。
- 本次通过范围为 RC1.2。原生驻留、断连及控制消息往返留给 RC1.3，使用手册、双端交叉验收和主动终止交接仍按 RC1.4–RC1.6 执行。RC1g 未验收，既有原生回归不计作新协议通过。

#### RC1 双端验收记录

**2026-12-30 至 31，RC1.3–RC1.6。** Windows x64，Python 3.12.11、uv 0.8.22、pytest 9.2.0、maturin 1.16.0、Rust 与 Cargo 1.87.0。改前为 `275473ed` 加工作树，临时索引树 `5ca6dfbaf2fb693b`，406 个文件。保留原暂存区及 esey 内容。下列构建、测试、计时与检查均以 `python -B tools/limited_run.py` 串行启动，进程树限额 34 亿字节，33 亿停止，Cargo 并发 2，Rust 单测单线程。uv 离线按锁文件安装。本机日志在 `tmp/rc16/`。

- **改前。** 从基线导出副本，对 `ese/ese/native/Cargo.toml` 和 `ese/kernel/Cargo.toml` 分别执行 `cargo test --locked --manifest-path`，通过 127、145 项，默认忽略 10、9 项。`uv sync --locked` 后用 `uv run --locked python -m pytest -q --tb=short` 运行 `ese/driver/test_{run_control,control,control_save,public_switch,native,native_logs,runtime_outputs,interchange,experiment,c4_switch}.py`，117 项通过。pytest 缓存目录重命名遇到 WinError 5，只有缓存警告。基线进程树最高 2,761,232,384 B。
- **改后专项。** 原生协议测试首次编译对 `serde_json::Value` 误调 `as_i128`，改为先取 `Number` 后复测。两份清单同命令分别通过 134、145 项。用 `uv sync --locked --reinstall-package ese-kernel` 在隔离环境重建。`python -B -m pytest -q --tb=short` 运行 `test_{control_protocol,run_control,control,control_save,public_switch,channels,macros_view,snapshot,tick,switching,tick_compatibility,public_api}.py` 通过 219 项。加 `uv run --locked` 分别运行 `test_{native,units_callbacks,c4_switch}.py` 和 [test_interactive.py](../driver/test_interactive.py)，通过 23、25 项。`python -B tools/check_docs.py --examples ese/docs/examples.md` 的 9 段示例通过。

下表的测试名按 [test_interactive.py](../driver/test_interactive.py) 中的 `test_rc1` 前缀定位。热替换对应 [test_run_control.py](../driver/test_run_control.py) 同编号和 [RC1.2 记录](#rc12-热替换验收记录)。

| 用例 | 复验路径和结果 |
|---|---|
| RC1a、g | [轮界同步测试](../ese/native/src/control/boundary_tests.rs) 在第 10 轮调控中两次请求暂停，第 11 轮先切换再停，继续后停在 `(10,11,2)`，三个宏各一次。`ag_fragmented`、`af_pause_ack` 和 `eg_final_save` 以独立程序验证分段、合行、首轮手动及宏内暂停、同一 PID、单步、零轮、无隐式档和旧 CLI 单个 JSON |
| RC1b、c、j | `bej_atomic`、`bc_repair`、`b_policy`、`cf_recoverable`、`j_raw` 和 [局部编辑单测](../ese/native/src/edits/tests.rs)。两套单位及双向读档一致，按顺序批读、重复写、空批与失败回滚通过。实际值三组读回 2.67、2.68、2.68。宏只改一侧后预检拒绝，原地补齐，下一宏见 6100，交付一次后 6350。另存水位 0 的档可写不可加载，继续和单步均定位到第 2 轮 `book.next_id`，修正后保留先前合法修改，新单为 1，复原分支到第 10 轮与参考一致 |
| RC1d、e | `d_switch`、`dk_driver`、`df_switch` 覆盖双向切换与 `keep/cancel` 四组、冲突、已成交履约、越权和过期句柄。`ae_periodic` 验证等待时报告、流水、第 10 轮周期档与随机位置不变，P0 另存后原地继续及加载两路从第 3 个宏续接，第 15、20 轮周期档字节一致 |
| RC1f、i | `f_`、`af_pause_ack`、`df_switch`、`i_pause` 和 [异常应答](../driver/test_control_protocol.py)。断管、截断、坏 ID 和执行失败分开报告，收回管道、线程及子进程。运行中和停稳后均可外部停止。同一宏第 101 轮暂停、第 501 轮另存并终止，完成 500 轮，读档接下一宏。`@terminate`、动作冲突和外层 Python 存活均通过 |
| RC1h、k | `gh_one_hundred`、`k_two_round`、`dk_driver` 及下列计时。两种模式各跑 100 轮，对照连续与第 1、11、51 轮前停稳再继续。开输出时逐轮摘要、报告和日志一致，第 51 轮 P0 档跨端续跑 50 轮一致，缺 `mode` 拒绝。关输出时单独另存核对末态字节 |

**控制开销。** `uv run --locked python -B tools/bench_control.py`，见[计时脚本](../../tools/bench_control.py)。小型社会 v1，生成与运行种子 42，精度 2、利率精度 6，窗口 1，无噪声，存储整数，关闭报告、哈希和日志。单次测量发现刚编译的程序首次启动耗时偏高，改为每条百轮路径各测 5 次取中位数，保留全部样本。热替换不计建世界，原生 Release 含进程启动、装载和退出。数值是本机观察值，不设性能门槛。

| 100 轮耗时（ms） | 未开启 | 开启但不停 | 暂停三次 |
|---|---:|---:|---:|
| 热替换 market | 3.82 | 3.75 | 5.99 |
| 热替换 allocate | 3.01 | 3.51 | 5.81 |
| 原生 market | 21.56 | 21.97 | 23.77 |
| 原生 allocate | 20.22 | 22.21 | 23.39 |

前两条路径在最终结果前均无控制消息。第三条原生路径每次运行共 3 次唤醒，请求 72 B，停稳通知和应答 271 B。首轮停稳后从空 `gov` 顺写 `k0` 至 `k9999` 再逆序读回 10,000 个整数。以下为第二轮脚本的单次测量。四组各空闲 1 秒，持有世界的进程 CPU 时间测得增量均为 0，工作集不变，控制流量为 0。

| 端及调用 | 写 / 读（ms） | 控制往返 | 写前 / 读后 / 期间峰值工作集（B） | 完整读取 / 另存 / 恢复预检及唤醒（ms） |
|---|---:|---:|---:|---:|
| 热替换批量 | 40.65 / 16.52 | 0 | 33,144,832 / 35,627,008 / 35,627,008 | 8.77 / 7.15 / 9.33 |
| 热替换逐项 | 55.32 / 28.75 | 0 | 37,871,616 / 38,424,576 / 39,395,328 | 8.69 / 7.12 / 8.08 |
| 原生批量 | 26.86 / 8.01 | 2 | 6,066,176 / 10,084,352 / 20,418,560 | 7.18 / 23.22 / 8.65 |
| 原生逐项 | 626.12 / 479.54 | 20,000 | 6,074,368 / 9,768,960 / 9,768,960 | 6.52 / 14.55 / 8.98 |

原生批写发送 / 接收 377,816 / 19 B，批读 158,926 / 48,919 B，逐项写 596,682 / 218,902 B，逐项读 478,890 / 358,890 B。热替换无 JSON 通信。批写前后单查 `book.next_id` 各取一个标量，热替换 87.4 / 27.9 µs，原生 157.1 / 2,621.0 µs，原生每次 47 / 29 B。局部测试计数确认单查、万项读写均无完整导出或定点换算。首轮原生万项批写加批读 44.01 ms、逐项 866.08 ms，复测分别 34.87 ms、1,105.66 ms。第二轮计时进程树峰值 842,797,056 B。

**完整独立验收。** 相对基线仅将本批 36 个实现、测试、工具和使用文档文件加入临时索引，通过 `git diff --cached --check`。树 `a5f94cf7889c00e4`，导出清单指纹 `5af354152edd033a`。先执行 `uv run --locked --no-sync python -B tools/verify_delivery.py --inventory-only`，再去掉 `--inventory-only` 完整执行。外层复用隔离环境，副本内按锁文件同步、核对导入来源并重装扩展。完整验收 3,674.48 秒，进程树峰值 2,853,720,064 B。

- 内核 Debug 145 项、Python 1,719 项、原生宿主 Debug 134 项通过。内核 Release 含默认忽略专项共 153 项通过。两端各 10 万次审批、5 万对默认报价及两端 Debug、Release 输出检查通过。
- 63 份 Markdown、2,040 个本地链接、33 张 SVG、双语同步和 10 页 50 段示例通过。四个官方模板只读与 `--write --html` 复算均一致。421 个导出文件逐一比对未变。验收后只回填本任务单并重查清单和链接。
- **交接。** ESE 的 [Python 控制](../driver/native_control.py)、[原生协议](design/compiler/compiler.md#51-交互控制协议)与[使用示例](examples.md)可供 [esey P5.9](../../esey/docs/PLAN.md#存档与控制) 复验 Y11、Y14、Y20 的暂停和终止部分。此次覆盖 Windows 管道及清理路径，未在 Unix 实机验证。esey 自身集成和 R6.1 仍按各自条件验收。

### C5 编译范围与诊断

**主责。** ESE 编译层根据[自动转译范围](design/compiler/compiler.md#首版自动转译范围)、类型和已注册映射决定能否构建。先核对已有能力，只修复契约缺口。esey 的[编译接入](../../esey/docs/PLAN.md#编译接入)负责提供适配后的输入、保留原始位置并传递诊断。ESE 可独立验收，无须安装 esey。

- [x] **C5.1 核对规格与示例。** 对照[构建接口](design/compiler/compiler.md#构建接口)、[编译手册](compiler.md)和[编译验收 C0](design/compiler/compiler-acceptance.md#1-运行方式与策略构建)，区分已支持的调用、未映射的调用及无法静态确定的表达式。分清函数和实参的语法。示例出现的排序、推导式或生成器不自动扩大转译范围。验 C5a–c。
- [x] **C5.2 定位编译错误。** 核对解析、类型推断及调用映射的失败路径。构建时提供源文件、函数、行列、原因，保留适配方回溯所需的位置。区分构建失败与运行期权限、数值和业务校验失败。禁止转交 Python 解释执行或静默替换算法。验 C5b–d。
- [x] **C5.3 回归与交接。** 在直接使用 ESE 的最小策略上复验 C0 和 C5a–d，记录版本、输入、命令、原始诊断和运行结果。按[仓库验证范围](../../AISTART.md#3-构建与验证)补齐受影响的编译和两端回归。由 esey 独立验适配后的原文件定位。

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

- [x] **MQ1.1 统一用词。** 全仓按语义检索匹配阶段旧称和挂单实际扣量的相关描述。覆盖[市场规则](design/kernel/kernel-market.md)、[全局验收](design/ACCEPTANCE.md#r41-分项验收)、[审计](design/history/PLAN-AUDIT.md)、[R4.1](design/history/PLAN-R4.1.md)、注释、错误信息与示例。逐项区分匹配、实际成交和现金余额。保留历史数据、验收结论、字段名和存档格式。验 MQ1a–c。
- [x] **MQ1.2 核对跨目录引用。** ESE 主责汇总，协调 [esey 分配与匹配](../../esey/docs/PLAN.md#分配与匹配)及 [Scarf 匹配说明](../../research/scarf/SPEC.md)的术语。研究范围只涉及文字，不动实验程序、结果与参数。核对剩余命中、链接和算例。若发现业务差异，另记实现缺口，不随改名更改经济规则。验 MQ1a–c。

| 编号 | 独立场景与断言 |
|---|---|
| MQ1a | 卖单 100，两张相容买单分别为 60 和 40。首笔拟成交后匹配剩余量 40、订单剩余量 100。第二笔拟成交后分别为 0、100。首笔拒绝、第二笔成功，订单剩余量 60，本轮不再分配 |
| MQ1b | 第二张买单改为 41 并拟成交 41。累计超量，整批拒绝，不执行第一笔，原挂单不扣量。另将第二张买单设为 100，首对试算拒绝后第二张仍可匹配 100 |
| MQ1c | 对照全局验收 R4.1 第 6 项，百万挂单仅一对参与时只登记两张原单。涉及 `k` 张原单的复核空间为 `O(k)`，不得扫描全部订单初始化。复查产品和研究说明中匹配阶段旧称已清除 |

### D1、D2、C5、MQ1 验收记录

**改前基线。** 本机 Windows x64，Python 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0、Clang 与 llvm-ar 20.1.1。`275473ed` 加工作树改动，临时索引 `8381daf36a758fdf` 共 373 份文件。用 `git checkout-index` 导出到本机 `tmp/bank-c5/baseline`。以下命令均通过 `python -B tools/limited_run.py` 串行执行，Cargo 构建并发 2，Rust 测试单线程。uv 使用 `--locked` 和本机离线缓存。原 Git 暂存区保留。

- 两份清单分别执行 `cargo test --locked --manifest-path`，内核 143 项、原生宿主 125 项通过。首次 uv 无权读取本机缓存，获准后重试。进程树峰值分别为 2,762,629,120 B、1,620,963,328 B。
- `uv run --locked pytest -q --tb=short` 运行 `ese/driver/test_{business,delivery,market,matching,channels,information,global_information,liquidation,macros_view,tick,parallel}.py`，304 项通过。另运行 `test_{c4_business,c4_delivery,c4_rejections,units_callbacks,compiler}.py`，133 项通过。`uv run --locked python tools/check_docs.py` 检查 62 份 Markdown、1,838 个链接、33 张 SVG、10 页 45 个代码块，均通过。

**改后专项。** 重新执行两份清单的 Rust 测试、`uv sync --locked --reinstall-package ese-kernel`。内核 145 项、原生宿主 127 项通过。改前第一组 Python 测试加 `test_information_noise.py`，323 项通过。日志与用时见本机 `tmp/bank-c5/`。

| 批次 | 专项证据及交接 |
|---|---|
| D1a–d | `runtime/business/tests.rs` 核对债权转让、远期排除、旧欠薪和新工资、先收后付。`test_business.py` 验拒绝旧签名与回调失效。`test_units_callbacks.py` 以 17、42 两笔对照默认偿债与自定义实付，实际值与存储整数在两种内核模式下分别双向续跑，违约额均为 5000，违约 ID 分别为 42、17 |
| D2a–d | `test_delivery.py`、`test_c4_delivery.py`、`test_units_callbacks.py`。另有 17 张挂单及 32 张未到期单时，两批分别交付 42、17 和 52、51，p=2 的 200、1250 对应 2、12.5。净款合计 9000，两种内核模式的两端存档、交付流水一致。跨批、漏项、重复、额外 ID 与改写均失败 |
| C5a–d | `test_compiler.py` 中种子 42 的循环和 `sum([1, 2])` 均生产 3 批。生成器、字典推导、未映射排序和动态导入在构建期定位。除零在第 1 轮 P2.1 失败。esey 可按[构建诊断](design/compiler/compiler.md#首版自动转译范围)映射输入位置，适配后的 Y13 由 esey 验收 |
| MQ1a–c | `test_market.py` 分别以 40、41、100 验拒绝后不重配、整批超量拒绝、首对拒价后全量匹配。对照 [esey 提交拟成交](../../esey/docs/syntax.md#提交拟成交)与 [Scarf](../../research/scarf/SPEC.md)，未改变算法、参数或结果。Release 实测百万挂单仅一对参与，复核只登记 2 张单，1 次分配共 192 B，单次探测 6.4 µs |

**过程差异。** 首次原生构建未将成交单字段向量转换为只读共享切片，修正后通过。D1b 首次测试直接查询已清零的稀疏现金账格，改为同时核对账格移除和发布现金为零。`pytest -v --tb=short` 对 `test_{compiler,units_callbacks,c4_delivery,c4_business,c4_rejections,c4_information,c4,documentation}.py` 运行 188 项，187 项通过，C5 的一项语法错误被标为模块级，修正对缩进标记的处理后用 `test_compiler.py -k "parse_error or source_diagnostics"` 复测 8 项均通过。专项峰值 3,092,480,000 B。交接样例为 `车间.py:4:12: 不支持动态导入 __import__ [produce]`。

**完整独立验收（2026-12-30，本机时间）。** 临时索引 `cf3027e59eda3008`，相对改前快照涉及 60 个文件。首次按 HEAD 检查空白时发现 `esey/docs/prototypes.md` 原有末尾空行，对照基线确认该文件未修改。以本批改前快照为基准执行 `git diff --cached --check` 通过。依次运行 `uv run --locked python -B tools/verify_delivery.py --inventory-only` 和 `uv run --locked python -B tools/verify_delivery.py`。完整验收用时 2,305.52 秒，进程树峰值 2,867,654,656 B。

- 新环境导入位置核对通过。内核 Debug 145 项、原生宿主 Debug 127 项、Python 1,646 项全部通过，含上次失败的诊断用例。内核 Release 153 项全部通过，含 9 项默认忽略的专项。
- 热替换、原生各 10 万次审批，5 万对默认报价，双端 Debug 与 Release 输出检查均通过。文档检查覆盖 62 份 Markdown、1,874 个链接、33 张 SVG、10 页 47 个示例块。四个官方模板只读核对与 `--write --html` 复算均一致。
- 373 个导出文件在验收前后逐一比对未变。验收后仅回填本任务单。RC1 仅整理设计和预期用例，不计入本次实现验收。R6 未启动。

### C6 原生策略转译优化

ESE 主责[静态绑定与单位换算](design/compiler/compiler.md#静态绑定与单位换算)和[编译验收 §5](design/compiler/compiler-acceptance.md#5-原生策略转译优化)。esey [P8](../../esey/docs/PLAN.md#p8-编译策略适配)交付主体字段与报价求值样例。共享目录仅增加[小世界对照](../../tools/README.md#c6-原生转译对照)并核对交付清单。原版压测程序与数据沿用 R6.1 归档。

**审计依据。** 用当前转译器在内存中核对生成的 Rust。[实际值决策](../driver/test_units_runtime.py)中 9 次 `add` 生成 41 次字段名 `.to_owned()`，形参 `plan` 出现 10 次未赋值检查。[esey 买粮用例](../../esey/tests/test_compiled.py)的单价 2.5 生成两份 `Value::Float(2.5f64)`，分组决策未筛选主体字段。以上是源码计数，性能收益待测。

- [x] **C6.0 默认构建 Release。** [构建入口](../ese/compiler/__init__.py)和两端实验接口仅在显式 `debug=True` 时选 Debug。同目录切换、离线重试、默认和显式输出、两档存档一致性已通过专项验证。保留第 2 场的 ESE 源码供第 5 场核验。
- [x] **C6.1 建立 Release 对照。** 按[编译手册](compiler.md)用 `build_native` 留存优化前的 Release 转译程序。两版显式统一摘要、报告和流水开关，记录命令、程序路径、编译参数、版本及指纹，构建、载入和逐轮执行分开计量。[R6.1 第 1、2 场](#r6-执行记录)运行手写 Rust 的 Release 程序，不能用作转译前基线。
- [x] **C6.2 编译时确定类型和参数。** [转译器](../ese/compiler/translate.py)对已绑定的内部调用直接传参，省去参数个数复查。形参和所有路径均已赋值的局部变量免查未赋值。确定为整数的运算直接用带溢出检查的 Rust 整数运算。保留实参求值顺序、负数整除和取余、短路及源码定位。动态入口和无法证明类型或赋值的分支保留检查。
- [x] **C6.3 直接生成指令和成交单。** 编译时绑定已知队列、字段、单位及目标整数类型。固定字段的 [计划](../ese/native/src/plan.rs)和 [拟成交](../ese/native/src/policy.rs)直接构造 `Instruction`、`Fill`，同一 ID 只解析一次，省去字段名复制、建表和反向解析。动态映射仍按[两端契约](design/interfaces.md#21-两端类型与校验)核对缺项、重复、未知字段和类型。
- [x] **C6.4 按需取主体数据。** 编译时分析直接读取及可追踪的辅助函数，把所需字段传到[决策取数](../kernel/src/runtime/decision.rs)和[主体视图](../ese/native/src/views.rs)。仅使用 ID 和库存时，核对未构造无关订单、债务和生产资料。动态访问保留完整授权视图。
- [x] **C6.5 载入时换算常量。** 依[单位规则](design/units.md#21-策略与数值类型)，按运行模式、世界精度和字段单位预计算倍率及可确定的定点常量。换世界、读档或编辑精度时更新，未执行分支不得提前报错。运行中同单位同精度的原样传递和可精确比较的值直接用存储整数。动态标的按实际单位选择，保留精确中间结果、浮点语义和写入时一次舍入。
- [x] **C6.6 回归与联合验收。** 先用 ESE 独立验收，再与 [P8](../../esey/docs/PLAN.md#p8-编译策略适配) 联验。按下表核对生成代码、运行计数和双端结果，复验受影响的 [C0–C4](design/compiler/compiler-acceptance.md)、C5、U1、RC1。按[仓库限额](../../AISTART.md#3-构建与验证)在干净副本复验，记录证据与未覆盖项。

| 输入 | 验收条件 |
|---|---|
| 同一程序切换 `actual`、`storage`，载入不同精度的世界并暂停改精度 | 商品价 2.5 在实际值模式下按两位、三位分别写入 250、2500，重复下单不再逐笔换算该常量。存储模式直接写 250 仍为 250。另验利率独立精度、人数不缩放、已编码值不重复编码 |
| 两位精度下写入浮点 `2.675` 和字符串 `"2.675"`，读取价格后先除以 3 再乘 3 | 分别写入 267、268。分数计算后原价无损。比较时不先把阈值舍入到报价精度 |
| 合法及越权下单、越界、除零、无效原单、超剩余量、并行决策变序 | 保留运行时权限、轮次、数值范围、原单身份和业务校验。保持决策排序、整批拒绝、逐笔审批和失败位置，不发布失败轮 |
| 固定初态、种子 42 和负载，同档 Release 改前改后交替运行 | 对照热替换逐轮核对业务计数、摘要、流水和末态。另关摘要、报告和流水，记录字段构造和换算次数、首轮与后续轮耗时、峰值内存。单列构建档位差异，不计入转译优化收益 |

#### C6.0 专项记录

2027-01-01，Windows x64、CPython 3.12.11，逐条使用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8`。改前长临时路径导致链接器 LNK1104，改用 `build/strategy-profile/tmp` 后编译测试 56 项通过。两产品同名测试文件需分开收集。改后 `-m pytest -p no:cacheprovider -v --tb=short ese/driver/test_compiler.py ese/driver/test_experiment.py` 65 项通过，[esey P8.0](../../esey/docs/PLAN.md#p8-编译策略适配) 4 项通过。`tools/check_output_modes.py` 验过热替换和原生两种构建的 0、2 轮输出。第 2 场 132 份 Python 源文件按原指纹归档，单场入口和对照 12 项通过，200、5,000 主体各 3 轮一致。未启动正式场。

临时索引 `b91a884f3a079a5a` 导出 446 份文件，文档链接通过。工作区离线缓存缺 Pygments 2.21.0，改用本机锁定版本缓存。完整独立验收另计，日志在 `build/strategy-profile/delivery-cache.log`，未计入专项结论。

#### C6 验收记录

**基线。** Windows x64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0。临时 Git 索引包含工作区改动，独立导出到 `build/c6/pre`。使用 `python -B tools/limited_run.py` 串行启动各命令，日志和工程在 `build/c6/`。工作区离线缓存缺 maturin 轮子，改用本机 uv 缓存，`uv sync --locked` 通过。改前用副本解释器跑 `pytest -q --tb=short`，覆盖 `ese/driver/test_compiler.py`、`test_units_runtime.py`、`test_c4_market.py` 和 `test_native.py::test_native_subject_fields_and_dynamic_access`，92 项通过，226.95 秒，峰值 1,612,238,848 B。

**专项。** `cargo test --locked --manifest-path ese/ese/native/Cargo.toml --lib -- --nocapture` 首轮 141 项通过，10 项默认忽略。内核另跑 `selected_subject -- --nocapture`。同一夹具仅读 ID、ID 与账本、完整授权视图的取数分配依次为 0、2 次共 352 B、9 次共 784 B。主体取数未访问被排除的索引。编译器和生成代码首轮 78 项通过。追加检查发现显式 `kernel.fixed` 的备用表达式仍重复生成字面量，改为只在未命中时读取同一槽的原值。

**专项复验。** 改前索引 `2a769fde071432ac` 导出 446 份文件。改后覆盖 [C6.2](../driver/test_compiler_flow.py)、[C6.3](../driver/test_c6_direct.py)、[C6.4](../driver/test_compiler_demand.py) 和 [C6.5](../driver/test_compiler_units.py)。原测试在无成交的第 2 轮读取已不存在的行情，改用第 5 轮前不变的现金余额区分模式。实际金额作为映射键时，查询和更新改用与成员测试相同的比较。测试用独立表达式 `5 / 2` 构造等值键，避免混入常量生成计数。两种精度、存储整数、暂停编辑、读档续跑、未执行分支及失败轮不落盘均通过。`tools/check_c4_parallel.py` 观测到两次回调重叠执行，变序后报告和存档一致，指纹 `0ac616778b065d16`。`tools/check_compiler_numeric.py --linux off` 在 Windows Debug、Release 各检验 44 行、109 个浮点数及 22 个整数，逐位相同。

**C6.1、6 转译对照。** 使用[对照命令](../../tools/README.md#c6-原生转译对照)，三次参数分别为 `build build/c6/old build/c6/pre`、`build build/c6/post .`、`compare build/c6/final-pair build/c6/old build/c6/post`。两版均为 `build_native(debug=False)`、未设置 `RUSTFLAGS`。各自的 `program/target/release/ese_strategy.exe` 和 `build.json` 保存在对应构建目录。表内指纹为 SHA-256 前 16 位，策略 `4ab43641a23cc63c`、Cargo.lock `aab096820000c400`、初态 `48026676e36ef27d` 一致。

| Release 程序 | 构建秒 | 载入 μs | 首轮 μs | 后续轮 μs | 峰值工作集 B | 字段数 | 定点编码次数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 改前 `7839687a28de4e6a` | 74.130 | 965.7 | 1,193.0 | 347.0 | 6,811,648 | 240 | 96 |
| 改后 `11770a619be36fe5` | 129.775 | 1,014.9 | 793.5 | 319.6 | 6,701,056 | 48 | 4 |

种子 42，精度 2。第 0 组开摘要、报告、流水，12 轮每轮按原价 250 成交 100，逐轮结果与热替换一致。第 1–5 组按旧、新交替运行，关闭三项输出。所有存档与热替换逐字节一致，末态 `6e609d5f83040131`。载入和首轮取 5 次中位数，后续取 55 轮中位数，内存取 5 次峰值中的最大值。计数为单次 12 轮合计，改后 4 次换算均在载入时完成。见 `build/c6/final-pair/summary.json` 和逐次记录。构建和载入耗时有所增加，单次构建和小样例计时不作为速度承诺。

**验证资源。** 最初按旧限额串行验收，索引 `1f5a462fa7731382` 的驱动回归执行到 32% 时按要求停止，不计入通过数。更新[监护规则](../../tools/README.md#进程树限额)后，运行 `-m unittest tools.test_limited_run`，8 项通过。另以模拟边界读数验证真实子进程随 Job 退出。对两份导出目录独立验收，设置 `ESE_PYTEST_WORKERS=2`，各组按模块拆分并逐项核对收集和执行的用例 ID。按内存余量提前编译后续 Cargo 测试和 Debug 轮子，不修改交付文件。首次找不到 `maturin`，重试用副本中的可执行文件绝对路径。见 `build/c6/reserve2.log`、`reserve-real.log`、`warm2.log`。

**U1、RC1。** [单位专项](../../tools/bench_units.py)七组通过。整数、债务和双字段读取各 10,000 次，存储整数和实际值分别关闭报告或按行写出，均运行 10 轮，末态 `a39bbe4484723a1b`。报告分别写出 0 行和 10 行。另验暂停、精度编辑、恢复和模式切换。见 `build/c6/unit-*.log`。

**C6.6 独立验收。** 2027-01-01，临时索引 `bc1f444c1e5acfc7`。经监护入口用工作区 Python 依次执行 `-B -X utf8 tools/verify_delivery.py --inventory-only` 和 `-B -X utf8 tools/verify_delivery.py`。ESE 基础安装未引入 esey。内核 Debug 147 项、原生宿主 Debug 141 项通过，默认忽略 9、10 项。驱动 94 个模块各半并行，875 项和 873 项分别用时 1,497.83、1,953.49 秒。共 1,748 项全部通过，逐项核对无重复和遗漏。

内核 Release 含默认忽略的专项共 155 项通过，另验原生十万笔审批、Python 默认报价与审批、两端两档输出、10 页 50 个代码块及 M8 四套模板表图和离线页面。455 个文件验后逐字节一致。完整运行 3,774.30 秒，进程树提交峰值 2,769,637,376 B，系统可用物理内存最低 526,360,576 B。见 `build/c6/e-inventory.log` 和 `e-full.log`。

**联合结论。** [esey P8](../../esey/docs/PLAN.md#p8-验收记录) 与 ESE 的独立副本并行验收，两个索引只在根目录工具和说明上有差异，产品文件完全一致。框架 184 项通过。ESE 驱动全量通过后，在同一干净副本中用副本解释器、`PYTHONPATH=esey/src` 对 `esey/tests/test_compiled.py`、`test_experiment.py` 和 `test_outputs.py` 执行 `pytest -p no:cacheprovider -vv --tb=short -k "y12 or y21 or source_locations or native_actual_values or expression_preserves_production or native_runtime_error_keeps_stage"`。首轮 27 项通过，2 项在创建测试硬链接时被沙箱以 WinError 5 拒绝。允许在隔离目录创建硬链接后，单独重跑 `test_y12_protect_outputs_and_snapshot_links` 两端均通过。合计 29 项，保留原断言。见 `build/c6/c6-link.log`、`c6-links-retry.log`。确认按需取数、单价求值一次、区间求值顺序、成交交货、输出保护及报错位置符合约定。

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

#### R6.2 源码性能审计与按需优化

**原审计工时预估 4–6 小时。** 静态追踪 1–2 小时，小规模分阶段测量 2–3 小时，汇总结论约 1 小时。审计依据为[原第 1、2 场记录](#r6-执行记录)，[本轮 B、C 对照](#r61-定轮三场启动记录)已补齐。估算不含 esey 压测工具适配、正式压测、修复和改后复验。

| 工作 | 范围与验收 |
|---|---|
| R6.2a 追踪首轮峰值 | 从建世界、载入、首轮 P0 追到 P2.1 决策与合并。查[账本、主体和索引](design/kernel/kernel-state.md#23-账本与库存)、[到期作用域](design/kernel/kernel-policy.md#到期调度)、私有视图、计划增量和队列。列出分配、复制、共享、释放位置，按主体数、到期域数和指令数说明时间与空间复杂度。第 1 场在 P2.1 强停，仅凭阶段标记不能确定分配来源 |
| R6.2b 分阶段测量 | 沿用 R6.1 小世界、种子和负载，分开测首轮和后续轮。按 [market 调度](design/kernel/kernel-tick.md#31-market-调度)覆盖清算、并行决策、合并、挂撤单、撮合、成交、交付、生产和收尾。记录阶段耗时、对象数量、容量、存活字节和峰值，区分轮末保留、临时分配和跨轮增长。并行耗时不相加，共享内存不重复计数，估算与实测分列。对照关闭计量时的结果与耗时 |
| R6.2c 提交审计结论 | 对照 R6.1a–d，分别解释首轮峰值和持续运行成本。逐项列文件与函数、复现输入、证据、未解释部分、预计收益和风险，按影响排序。进程内存差值不能单独证明泄漏。未复现的大规模现象保留待验，不从小世界外推通过 |
| R6.2d 按需修复与复验 | 评审后按确认范围改动。相同版本依赖、初态、种子、入口和负载下比较改前改后耗时与内存，整体复测从 esey 启动。另用小世界逐轮核对业务计数、摘要、流水和末态，改变并行完成顺序后仍保持权限、合并顺序、ID、随机序列和失败行为。验[全局场景](design/ACCEPTANCE.md) 14a、14b、C4 和 [R4.1 分项验收](design/ACCEPTANCE.md#r41-分项验收)中受影响项。无需修复时写明依据 |

审计和专项复验遵守[仓库监护规则](../../tools/README.md#进程树限额)。诊断计量与正式压测分开，原始证据留在 `reports/`，结论和证据路径记入下节。审计不追加正式场次。

#### R6 执行记录

**2026-12-31，双端六场。** M4 与 [P7](../../esey/docs/PLAN.md#p7-最终交接) 交接已核对，产品索引 `52a6216973ed4724`。用户追加同负载的 Python 热替换三场，确认两端均持续跑到触线、异常或用户手动叫停。按[压测工具](../../tools/README.md#r6-压测和研究复验)逐场登记 R6.1a–d。

- **工具基线与排错。** Windows x64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、Rust 1.87.0。构建与验证均由 `python -B tools/limited_run.py` 串行限制进程树。改前 `cargo test --manifest-path ese/kernel/Cargo.toml --offline --locked --lib -j 1 --quiet` 通过 145 项，默认忽略 9 项。监护专项首次等待 Python 子进程遇到 WinError 5，补上同步等待权限。uv 将临时路径中的 `#` 解析为 URL 片段，改用工作区临时目录。补充分项错误记录时将 Rust 格式化约束改为 `Display`，修复 E0277。以上均发生在工具准备阶段。
- **证据口径。** 原生程序直接调用 Rust 内核的 `Policy` 和 `State.advance`。热替换端使用同一版 Release 内核，由 `TickRunner.step()` 调用 Python 策略。独立构建副本在 Python 绑定接入相同计量逻辑，计时终点均为 `State.advance` 返回。单场 `start.json` 记录构建及工作树文件指纹，`stages.jsonl` 记录实际进程 ID、世界指纹与各阶段内存。强停时仅采用已完整落盘的逐轮记录，末态核账标为未完成。

- **工具验收。** 按工具说明执行 `tools/r6_build.py`、`-m unittest tools.test_r6_report tools.test_r6_watch -v`，10 项通过。改后 `cargo test --manifest-path ese/kernel/Cargo.toml --offline --locked -j 1 --quiet` 通过 145 项，默认忽略 9 项。执行 `tools/check_docs.py --links`，63 份 Markdown、2,129 个链接、33 张 SVG 通过。双端 200 主体试运行及最终版 `--smoke 5000` 各 3 轮，初态和逐轮业务字段均一致，末态核账通过。最终小世界指纹 `fnv1a64:95d8a093694461e0`，证据 `reports/r6-smoke-final/`。正式版构建进程树峰值 1,282,809,856 B。
- **正式运行。** 2026-12-31 13:55:09（UTC+8）按工具说明执行 `.venv/Scripts/python.exe -B -X utf8 @r6 --output reports/r6-1`。Windows 11 AMD64，物理内存 17,032,929,280 B。工作树构建指纹 `44d02038e9007703638c7697e61de12409b6b11cf724c6236446e53ccb35cc6c`。最终增量构建用时 Rust 59.733 s、热替换 147.884 s。证据路径为 `reports/r6-1/<端>/<N>/`，已结束场次见 `summary.json` 及 `curves.svg`，运行中以 `ticks.jsonl` 的完整前缀为准。

| 场次 | 端 / N | 完整计时 / 连续满载 tick | 结果及证据 |
|---|---|---|---|
| 1 | rust / 5000000 | 0 / 0 | 内存失败。初态 `fnv1a64:57b77d0b5671807c`，首轮 P2.1 强停，整场 25.087 s。私有提交峰值 8,417,411,072 B，工作集峰值 7,903,244,288 B，系统可用 505,028,608 B，距停止线缺 0.019259392 GB。最长采样间隔 49.2783 ms。无完整轮成交或耗时数据，未核末账 |
| 2 | rust / 500000 | 3,469 / 3,469 | 初态 `fnv1a64:96ca6ddb6b3c5630`，首轮前私有提交量 403,865,600 B。用户手动叫停，末态核账通过。整场 32,036.092 s，累计轮计时 31,666.955 s，平均 9.129 s。商品、借贷各成交 1,734,500,000 笔，雇佣 1,445,417,823 笔，吞吐分别为 54,773.19、54,773.19、45,644.36 笔/s。私有提交峰值 2,425,942,016 B，工作集峰值 2,037,174,272 B，系统可用量最低 5,983,117,312 B，最长采样间隔 61.7964 ms |
| 3 | rust / 50000 | 已取消 | 用户停批后取消 5 万档，未运行 |
| 4 | esey hot / 5000000 | 未执行 | 原 Python 场取消后曾计划用 esey 试跑。本轮 500 万档改用 Rust，见 [A](#r61-压测方案与验收标准) |
| 5 | esey hot / 500000 | 未执行 | [原单场工具已验收](#r61-第-5-场启动前验收)。本轮由 [C](#r61-压测方案与验收标准) 重新启动，与 B 比较 |
| 6 | python / 50000 | 已取消 | 用户停批后取消 5 万档，未运行 |

2026-12-31 22:49:31（UTC+8）第 2 场在轮末核账后退出，监护程序已停止。第 2 场未触线，3,469 轮仅为已连续完成的轮数。上方六场编号保留用于追溯。用户随后只保留第 5 场并指定从 esey 启动。原工具的小世界验收未覆盖新入口，当时尚未验收 50 万主体对比。

- **R6.3 准备。** 工作区 Python 执行 `-B -X utf8 tools/verify_research.py`，从索引 `5edf0cd838dba379` 导出 428 个文件。四项随附表及公开指标核对通过，峰值 60,358,656 B。未启动正式研究复验。
- **2027-01-01 补查。** C6 交付按 `tools/verify_research.py` 默认入口核对四项随附表和公开指标，并按[研究复算命令](../../research/README.md#在本地运行)用 `python -B -S` 独立复算。投入产出与蛛网通过，零智能 48 场 1,261 笔、Scarf 39 场 38,580 笔核对一致。证据在 `build/c6/prep.log`、`theory-*.log` 和 `done-research.log`。本次排除压测，未启动第 5 场。当时尚未开展 R6.2 整体比较和 R6.3 最终复验。

##### R6.1 当前工作区 Rust 单场

2027-01-01（UTC+8），用户指定仅测当前代码 100 轮。Windows 11 x64，Rust 1.87.0，ESE 0.0.0、ese_kernel 0.2.0。单独启动 50 万主体手写 Rust 策略直调 Release 内核，沿用 B 场的 `market`、100% 活跃负载、种子 42、初态 `fnv1a64:96ca6ddb6b3c5630`、计时边界和 500 MiB 保护线。未启动其他场次。

- **版本。** 在仓库根目录执行 `.venv/Scripts/python.exe -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 build/r6-current-100/build_current.py`。从工作区 `ese/kernel/` 直接读取 92 个文件，仅测试宿主 `examples/r6/main.rs` 增加定轮停止。83 个内核源文件及 Cargo 清单和锁文件逐一核对一致，运行后再次核对工作区输入无变化。Cargo 依赖清单覆盖 P3.2 优化的 6 个文件，含按组查单与分组入队。独立编译 158.412 s，构建进程树峰值 1,131,302,912 B。见 `build/r6-current-100/build.json`，源码快照 `b1b379e9ecb7a150`，实际程序 SHA-256 前缀 `6fed162e9141a90d`。
- **结果。** 执行 `.venv/Scripts/python.exe -B -X utf8 build/r6-current-100/run_current.py --confirm-large`，05:20:38 至 05:34:41。完整计时和连续满载均为 100 轮，每轮 35 项业务计数全部通过，按 `target` 停止，末账通过，退出码 0。整场 842.946 s，轮计时合计 829.370 s，均值 8.294 s。商品、借贷各成交 50,000,000 笔，雇佣 41,666,700 笔。私有提交峰值 2,349,826,048 B，工作集峰值 2,038,026,240 B，系统最低可用 8,213,782,528 B，最长采样间隔 66.1516 ms。证据见 `reports/r6-current-100/rust/500000/` 中的 `start.json`、`ticks.jsonl`、`watch.json`、`summary.json`、`verification.json` 和 `curves.svg`。

##### R6.1 定轮三场启动记录

2027-01-01，Windows 11 x64、CPython 3.12.11、Rust 1.87.0。按[定轮构建与验收命令](../../tools/README.md#r6-压测和研究复验)执行，构建和验证均由 `.venv/Scripts/python.exe -B tools/limited_run.py` 监护。原第 2 场内核未改，Rust 在隔离副本的测试宿主检查已完成轮数，esey 直接指定运行轮数。

- **启动前验收。** 改前专项 26 项、改后 29 项通过，含定轮停止、人工停止、监护强停和首场触线后的串行调度。隔离构建指纹 `51e59a0084c44388`，耗时 210.080 s，进程树提交峰值 1,314,148,352 B。200 与 5,000 主体两档均由 Rust 和 esey 各完成 2 个连续满载轮，初态和逐轮业务一致，均以 `target` 停止并通过末账，见 `reports/r6-batch-check/<N>/result.json` 及同档 `compare.json`。
- **正式启动。** 04:24:56（UTC+8）执行 `.venv/Scripts/python.exe -B -X utf8 tools/r6_batch.py --formal --confirm-large --output reports/r6-batch`。物理内存 17,032,929,280 B，监护进程 15188，队列和日志见 `reports/r6-batch/batch.json`、`build/r6-queue.log` 和 `build/r6-queue.err`。每场独立计数，逐场收尾记录为 `scene-1.json` 至 `scene-3.json`。
- **A 端内存失败。** 500 万主体 Rust，目标 365 轮，初态 `fnv1a64:57b77d0b5671807c`。首轮 P3.1 触线，完整计时和连续满载均为 0 轮，未核末账。整场 39.214 s，私有提交峰值 10,724,274,176 B，工作集峰值 9,630,199,808 B。系统可用物理内存 495,251,456 B，距停止线缺 0.029036544 GB，最长采样间隔 40.3252 ms。见 `reports/r6-batch/rust/5000000/watch.json` 和 `summary.json`。
- **B、C 交接。** 04:25:36（UTC+8）A 退出并留证后，B 从新世界启动，初态 `fnv1a64:96ca6ddb6b3c5630`，首轮满载，计时 7.2803144 s。B、C 运行中按各自 `ticks.jsonl` 的完整前缀读取进度，两场汇总及共同满载轮见下文「两端核对」。
- **C 并行启动。** 04:32:25（UTC+8）按用户追加要求执行 `.venv/Scripts/python.exe -B -X utf8 tools/parallel_r6.py --confirm-large --output reports/r6-batch`。先在批次根目录写 `STOP`，取消 B 结束后原定的 C 调度，B 的进程 15740 继续运行。独立监护 18148 每 10 ms 轮询，C 工作进程 11656 用热替换执行，初态与 B 一致，启动耗时 3.7790498 s。启动前已在临时目录验证调度交接、触线记录和拒绝重复启动，`tools.test_r6_esey_target` 3 项通过。证据见 `reports/r6-batch/parallel.json`、`esey/500000/ready.json` 和 `build/r6-parallel.log`。
- **并行期间观测。** B 第 31–45 轮和第 51–65 轮各 15 个满载轮，避开 C 启动前后几轮，`rust/500000/ticks.jsonl` 中 `elapsed_ns` 的均值分别为 8.4130、8.4245 s。仅为相邻时段观察。04:36:49（UTC+8）前约 19 s 内，按进程 CPU 时间增量除以墙钟时长计算，B、C 平均各占用约 1.39、0.98 个逻辑处理器。B 的 628 次线程数与阶段标记采样中，14 次观测到 16 或 17 个线程，均在 P2.1。短时采样不能代替分阶段计时，C 此时仍在首轮 P3.2。

- **C 第 5 轮后停止。** 2027-01-01 05:00:51（UTC+8）按用户要求在第 5 轮执行期间创建 `reports/r6-batch/esey/500000/STOP`，05:01:25 核账退出，退出码 0。完整计时、连续满载均为 5 轮，未执行第 6 轮。整场 1,740.118 s，轮计时合计 1,733.406 s，平均 346.681 s。私有提交峰值 6,983,000,064 B，工作集峰值 6,632,136,704 B，全机最低可用 1,976,938,496 B。原始记录保留启动参数 `target_ticks=3650`、`reason=manual`、`verified=true`，`scene-3.json` 的 `completed=false` 表示未执行至原定轮数。
- **B 第 302 轮后停止。** 05:07:30（UTC+8）按用户要求创建 `reports/r6-batch/rust/500000/STOP`，05:07:38 核账退出，退出码 0。连续满载 302 轮，整场 2,521.076 s，平均每轮 8.238 s，工作集峰值 2,046,427,136 B。见 `reports/r6-batch/scene-2.json`。本轮三场全部结束。
- **两端核对。** `reports/r6-batch/esey/500000/compare.json` 核对 B、C 的第 1–5 轮，逐轮 35 项业务计数一致，无缺测。双方均为人工停止，未跑至原定轮数。两场部分时段并行，不推断独占运行速度比。三场汇总见 `reports/r6-batch/parallel-result.json`。

##### R6.1 第 5 场启动前验收

2027-01-01，Windows 11 x64，CPython 3.12.11，ESE 和 esey 0.0.0。沿用第 2 场构建 `44d02038e9007703` 的 Release 内核和计量扩展，保留该版用于两端对照。已按[单场工具说明](../../tools/README.md#r6-压测和研究复验)串行执行专项和两档小世界，输出根目录改为 `reports/r6-esey-accept/<N>/`。仅核对正式分支的调度、版本与已有数据，未启动正式场。

- **入口与监护。** 改前监护、汇总 10 项通过。改后合成日志初次缺退出码，补齐后 26 项通过。200 主体实测载入和内核启动都要求确认。独立监护在第一轮写盘后创建 `STOP`，第 2 轮完成后退出，末账通过。另场模拟触及 500 MiB 时立即终止，保留 1 个完整轮，未核末账。采样失败、超时、启动前触线、截断、两端条件不一致及旧队列禁用均已验。证据见 `reports/r6-esey-accept/tests.log`。只读复核第 2 场 3,469 轮见 `reference.log`。
- **业务与计量。** 种子 42，200、5,000 主体各经 Rust 与 esey 运行 3 轮。初态指纹分别为 `fnv1a64:1885f20787067869`、`fnv1a64:95d8a093694461e0`。逐轮 35 项业务计数、轮号及满载标记一致，计时、吞吐、内存增量和末账核对通过。esey 平均每轮 0.162 s、4.682 s，最长采样间隔 34.588 ms，最终验收进程树峰值 118,894,592 B。见各档的 `esey/<N>/compare.json`、`watch.json` 和两端 `curves.svg`。第 2 场没有单独的启动耗时，留空。小世界结果不推算 50 万档。

##### R6.2 第 1、2 场源码审计

2026-12-31，Windows 11 x64，Rust 1.87.0，沿用上述两场的构建指纹、种子 42 和手写 Rust 策略。[审计报告](design/history/PLAN-R6.2.md)列出函数、分配与释放位置、复杂度、分段实测、估算、风险及复算方法。保留原版，未追加正式场次。

| 工作 | 证据与结论 |
|---|---|
| R6.2a 首轮 | 5,000 主体汇齐后保留 25,833 条编辑，容量 40,000，每槽 88 B。相同布局下 500 万域全部返回时，编辑缓冲估计 3.520 GB，空槽约 1.247 GB。原场只知 P2.1 触线，无法定位最后一次分配。小世界完成决策后，成交与交付阶段出现更高峰值 |
| R6.2b 分段 | 原版 200、5,000 主体各 3 轮。限额内另用独立副本跑 200、2,000、5,000、20,000 主体，共 17 组各 100 轮。同档初态和逐轮 37 项非性能字段一致，均满载并通过末态核账。构建和诊断进程树最高 1,319,858,176 B。5,000、20,000 主体第 2–100 轮 P3.1–P3.4 合计占 75.3%、76.7% |
| R6.2c 结论 | 复核 50 万主体 3,469 轮，均值 9.129 s。小世界确认订单号索引和内部流水扩容，未证实泄漏。大规模分段耗时、内存归因和 500 万主体能否跑完首轮仍待验。原始证据在 `reports/r6-1/rust/`，复算在 `reports/r6-audit/evidence/summary.json`，分阶段证据在 `reports/r6-audit/summary.json`、各组 `trace.tsv` 及 `*-live.csv` |
| R6.2d 局部复验 | 按评审结论只改 [P3.2 市场校验与入队](#r62d-市场校验与入队)。各主体指令量差异大，不按固定笔数调整决策缓冲容量。保留原订单索引及决策排序 |

##### R6.2d 市场校验与入队

2027-01-01，ESE 内核按商品、借贷、雇佣各自的组查原单。整批校验通过后，各组按用户返回顺序追加到已有队列，省去合并后再分类。未改 esey、公开接口、队列优先级和失败规则。

- **受影响项。** 改前、改后内核分别通过 145、146 项，原生宿主分别通过 134、135 项，默认分别忽略 9、10 项。两版均通过 ESE 驱动 271 项、esey 市场 21 项、C4 市场及原生试算 20 项。覆盖 14a、14b 的权限、决策合并，100 轮并行变序、恢复和整批拒绝。R4.1 的 5 万对默认试算、10 万笔送审及两项 Release 订单池专项通过。百万同类挂单仅配一对时，两版只记录两张原单，分配 192 B。
- **Rust 分段。** 种子 42，5,000 主体。时钟组按原、新、新、原顺序各跑 100 轮。每轮均值由原版到新版，原单校验 7.246 → 5.933 ms，校验结束至取出队列 0.907 → 0.186 ms，P3.2 合计 9.529 → 7.509 ms（−21.2%），整轮 58.136 → 56.196 ms（−3.3%）。另各测 100 轮堆分配。6 组初态与审计对照相同，逐轮 37 项业务字段一致且满载，末态核账通过。
- **Rust 堆峰值。** 每轮 14,167 笔拟成交，省去容量 20,000、每槽 64 B 的中间表。校验结束至取出队列的累计申请量从 5,384,960 降至 906,688 B。P3.2 相对进入阶段时的堆峰值增量从 2,852,864 降至 1,480,504 B。整轮峰值出现在执行与交付，100 轮最高值从 15,878,607 降至 15,674,315 B（−1.3%）。均按 Rust 堆请求计量。
- **esey 整体。** 200 主体，种子 42。经 `Experiment.run` 启动热替换，3 轮逐轮核对计数、摘要、报告、流水、存档与末账，前后逐字节一致，流水重放通过。另关报告和日志，每进程 3 次各 10 轮取中位数。首次 1.098 → 1.245 s（+13.5%）。核验 uv 缓存中两个 Release 扩展的指纹，交替先后顺序，另用独立进程跑 8 对。新版 3 次快、5 次慢，成对耗时变化中位数 +1.4%（−2.9% 至 +5.9%），未见稳定提速。进程工作集峰值中位数 44,783,616 → 44,511,232 B，含正确性检查。未启动第 5 场。
- **复算。** 沿用上文 Windows x64 工具链、锁文件与进程树限额。原版见 `build/r6-p32/before.zip`，对齐原场 230 份文件。按 `reports/r6-p32/runs.jsonl` 的顺序和参数在原版执行 `check.py before` 各子项（首项 `archive`），改后执行 `check.py after` 各子项，再执行同目录的 `compare.py` 和 `paired.py`，均用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8` 前缀。原始结果、`comparison.json`、`paired.json` 留在该目录。进程树峰值 1,509,220,352 B。初次 rustfmt 检查提示两份文件需折行，整理后 6 份通过。原生程序提示 Windows 目录同步不可用，断电持久性未验。

### R7 正式研究迁移、摘要与双语首页

**范围与交接。** ESE 侧负责 `research/`、配套工具、使用指引、双语首页和联合验收。四项正式实验统一经 [esey](../../esey/docs/syntax.md) 运行，不设直接调用 ESE 的实验入口。蛛网、零智能拍卖及 Scarf 的试探和拍卖均指定 `runtime="compiled"`，使用 Release 构建和 [esey P10](../../esey/docs/PLAN.md#p10-原生扩展与构建复用)。构建或运行失败即报错，不运行热替换对照，不回退。列昂惕夫由 [esey P9](../../esey/docs/PLAN.md#p9-静态产业求解) 提供静态求解入口，保持年度投入产出模型，不引入交易或逐轮策略。

- [x] R7.1　**用 esey 重写并验收四项实验。** 沿用原实验的模型、输入、精度、种子、取样顺序和停止条件。实验代码展示世界、适用的策略及运行入口。命令行、批量调度、导出、绘图与审计由配套工具负责。同步更新实验规格、测试、核验工具和交付清单。按[研究验收](#r7-研究验收)逐项比对历史结果，核对通过后原位替换。
- [x] R7.2　**量测 esey 完整实验成本。** 在 R7.1 运行时同步记录每项的版本、环境、场次数、运行方式、测量范围、总耗时和峰值内存，构建耗时单列。只报告验收通过的新版实测值，不另跑 ESE 对照组。单场计时和整体压测不能代替完整实验成本。更新[工程评估](../../research/EVALUATION.md)和下一阶段路线图。
- [x] R7.3　**评审一篇短摘要与首页首屏。** 从有策略的实验中选一篇。摘要先给问题、关键条件、结果图和一句解释，再列运行成本、适用边界、策略、运行和复算入口。首屏用一张结果图、一段能运行的实际策略和有出处的实测数据说明适用场景。请初次接触 ESE 的读者找出关键结果、运行条件和可改的规则，改一条规则后能对照结果并查到原因。
- [x] R7.4　**完成四篇摘要与研究目录。** R7.3 直接评审新版 `SUMMARY.md`，通过后按同一结构更新其余三篇。每篇列出历史对照结论、R7.2 成本、实验局限及完整假设、文献、推导和核验材料的入口。[研究目录](../../research/README.md)按问题引导读者进入对应实验、策略与复算方法。
- [x] R7.5　**完成双语首页与使用引导。** 将首屏和研究入口同步到[中文稿](../../README.zh-CN.md)与[双语首页](../../README.md)。基础安装验证 ESE 和 Loader 可用。四项正式实验的运行说明统一使用[选装 esey](../../esey/docs/quickstart.md#选装与运行) 的环境和 R7.1 验收过的命令。链接[使用文档](README.md)、[公开示例](../../esey/docs/quickstart.md)和[使用者 Skill](../../esey/skills/esey/SKILL.md)。用一个新问题试写策略、宏与对照实验，核对信息权限、执行时点及读者能否审阅假设和结果。按[文档检查](../../tools/README.md#平时检查)核对两种语言的示例、图文、链接和中文同步。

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

#### R7.1 与 R7.2 验收记录

2027-01-01，在 Windows 11 x64 从临时 Git 索引导出干净副本，执行 `uv sync --locked --extra esey`，核对包的导入位置。运行副本与工作区的 315 份相关源码、配置和锁文件一致。工具链、并行条件、分项耗时及进程树峰值见[完整实验的运行成本](../../research/EVALUATION.md#完整实验的运行成本)。

- **实验。** 在副本中以 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8` 为前缀，按[四项入口](../../research/README.md#在本地运行)执行 `-u -m research.<实验>.<实验> --out <新目录>`，零智能拍卖加 `--workers 2`。正式验收只运行 esey 新版。早期 ZI 的 43 轮热替换接口检查不计入结果和计时。原始记录和监护日志在 `reports/r7-verified/`。
- **对照。** 沿用前缀执行 `tools/verify_research.py --check-output reports/r7-verified`。上表全部通过，10 张结果表的业务字段与固定提交逐列相同，14 张重绘图逐字节一致。蛛网流水路径改为 `compiled/`。Scarf 清单记录 Release、esey 版本和单标签默认优先级，六张业务表不变。另以 `-S -m research.scarf.audit` 从初始条件重算随附六表。排除构建耗时文件，两次新版实验的 2,007 份输出逐字节相同。
- **专项。** 沿用前缀执行 `-m pytest -p no:cacheprovider -v --tb=short`。第一组为 [P9](../../esey/docs/PLAN.md#p9-静态产业求解)、[P10](../../esey/docs/PLAN.md#p10-原生扩展与构建复用) 的 Y22、Y23 及九项编译回归、`research/leontief research/cobweb`，41 项通过。第二组 `research/zi research/scarf`，49 项通过。研究共 77 项，与 `--collect-only research` 的用例清单逐条相符，未遗漏或重复。日志在 `build/r7-independent/independent-{first,second}.log`。`-m unittest tools.test_verify_research` 三项通过。
- **修正。** 蛛网策略原先使用编译层未支持的整数转换，按定点格改用整除并核对量价。首次比表发现流水目录变化，只转换旧表的路径前缀。零智能拍卖补验拟成交记录写入失败及暂停进程清理。Scarf 补验失败轮次和交收方，错账不得传入下一期。
- **计时抽样。** 另在临时副本的 Scarf `begin_tick`、零智能拍卖 `record_failed` 入口用 Rust `Instant` 逐轮采样，按期或首块结束时写出。蛛网在宿主侧计时 `resume()`。样本与正式运行的场内文件逐字节一致。样本和日志见 `build/r7-independent/tick-samples/`、`timing.log` 与 `cobweb-timing.log`。

#### R7.3 至 R7.5 试读与验收记录

2027-01-01，Windows 11 x64，现有工作区 CPython 3.12.11，ESE 与 esey 0.0.0，内核 0.2.0。以下脚本均从根目录用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8` 启动。按用户要求仅做文档与轻量试用，正式研究的结果和成本引自 R7.1、R7.2，不重复运行。

- **R7.3 首次试读。** 未参与编写的独立 Agent 从[中文首屏](../../README.zh-CN.md)进入[蛛网摘要](../../research/cobweb/SUMMARY.md)，找出环境要求、生产规则和逐笔表。先跑 `esey/examples/cobweb.py`，再跑只把提价组系数列表换成 `[(2, 1)]` 的 `build/r73-reader/farm.py`。两次首次运行即通过，默认 hot，种子 42。首价提高 2，原三组次期分别多交 1、2、3 件，改后 31,744 → 31,748 件。读者按第 1 轮成交、第 2 轮开工、第 3 轮交货解释差值。按反馈标明第十期两价来自固定组，原始流水要从本地复算目录读取，原读者复核通过。记录与输出在 `build/r73-reader/`。
- **R7.4 研究材料。** 试读通过后统一其余三篇。由[研究目录](../../research/README.md#选一个问题)分别进入结果图、规则或输入、历史对照、局限及复算。对照[工程评估](../../research/EVALUATION.md#完整实验的运行成本)逐篇核对总耗时、构建与进程树峰值，ZI 使用两个工作进程。
- **R7.5 基础与选装。** 最初在 `build/r75-install/ws` 以 `uv sync --locked` 尝试新装，按用户要求中止额外的 Rust 扩展构建，不计为新装通过。改用现有环境，加 `-I` 执行 `build/r75-install/runtime.py base` 和 `extra`。前者排除 esey 路径并拦截其导入，ESE 和 Loader 完成两轮面包交易，未尝试导入 esey。后者跑通快速入门三段与两部门示例。分别见 `runtime-base.log`、`runtime-extra.log`，本次只验证运行隔离和可用性。
- **R7.5 新问题。** 另一名独立 Agent 仅凭公开资料与 Skill 编写 `build/r75-trial/books.py`，首试通过。种子 42，hot，单价 3，库存 6，需求 5，预留 0 或 2。第 1 轮成交 5 或 4，第 2 轮业务前暂停时读者均持有 0，恢复后交货 5 或 4，货款 15 或 12。`permissions.py` 核对主体不能读全局统计或直接写库存，宏按第 1、2 轮各执行一次，恢复后旧句柄失效。写只读 `ctx.tick` 被拒，但 TypeError 未点明只读。当时未改接口或诊断，后续已[修正只读属性提示](#python-只读属性诊断)。[可运行示例](../../research/README.md#书店预留两本读者会少收到几本)保留可审阅的挂单、暂停与交货对照。
- **双语检查。** `tools/check_docs.py --sync-readme` 后执行 `--links` 和 `--examples README.zh-CN.md README.md`。两篇钢材示例均输出 `6 0 750`、`7 750 750`。`build/r75-docs/examples.py` 核对两版首屏策略与原样例、四项命令、加价图与参考表，复跑原版和修改版教学样例及书店代码。首次临时检查脚本把五列表格的分隔符数写成 5，改成 6 后整组通过。见 `build/r75-docs/` 下的 `base.log`、`policy-fixed.log` 与 `links-final.log`。

## 历史记录

<a id="第四项经典实验-scarf"></a>
<a id="s6-至-s8-验收记录"></a>

- S1–S10 已完成。[Scarf 任务](design/history/PLAN-R4.2-S10.md#第四项经典实验-scarf) · [S6–S8 验收](design/history/PLAN-R4.2-S10.md#s6-至-s8-验收记录) · [S9–S10 验收](design/history/PLAN-R4.2-S10.md#s9-和-s10-验收记录) · [四项研究汇总](../../research/README.md#四项经典实验复现到了哪一步)
- [R4.2–R5.3 研究评估与交付](design/history/PLAN-R4.2-S10.md#r42-至-r53-验收记录) · [R4.1 内核优化](design/history/PLAN-R4.1.md)

<a id="r0-验收记录"></a>
<a id="暂不排期"></a>

- [R0–R3 与 T1 归档](design/history/PLAN-R0-R3.md) · [R0 验收记录](design/history/PLAN-R0-R3.md#r0-验收记录) · [暂缓事项](design/history/PLAN-R0-R3.md#暂不排期) · [更早记录](design/README.md#历史依据)
