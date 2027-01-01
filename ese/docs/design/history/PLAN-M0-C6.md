# ESE 工程迁移、接口与编译验收

[当前任务](../../PLAN.md#当前待办) · [历史索引](../../PLAN.md#历史记录) · [R6 与 R7](PLAN-R6-R7.md)

历史命令、版本和测量结果按当时快照保留。复验先核对[现行测试路径](../../PLAN.md#r82-驱动与测试分离)和[工具入口](../../../../tools/README.md)。

## 只读诊断、存档与平级迁移

### Python 只读属性诊断

配合 [esey 试读修正](../../../../esey/docs/PLAN.md#只读属性诊断)，在 [Python 只读视图](../../../ese/readonly.py)统一拒绝属性赋值和删除。覆盖驱动上下文、行情和全局统计、计划、银行记录、实际值视图及 Loader 冻结对象。只读检查不调用目标属性的读取逻辑。保留可编辑状态与原有冻结异常类型。

2027-01-01，Windows x64、CPython 3.12.11、既有内核 0.2.0。改前 [Loader](../../../tests/loader/test_loader.py) 新用例 3 项失败，含计算属性和派生报告的 `super(type, obj)` 错误。另复现产业批次继承的 `key` 写入失败。按 esey 同次验收的 Python 命令分组执行 `test_loader*.py`、`test_units.py`、`test_information.py`、`test_global_information.py`、`test_plan.py`、`test_subject_plan.py`、`test_public_switch.py`、`test_control.py`、`test_run_control.py`。改前 510 项通过，改后 514 项通过，包含 3 项硬链接用例。峰值 74,854,400 B。见 `build/readonly/{before1,before-more1,after1,after-links}.log`。未重建 Rust 或运行原生程序。

### 运行存档的内核模式

[轮末存档](../../design/kernel/encoding.md#2-运行存档)的 `mode` 和轮前存档的 `state.mode` 只接受字符串 `"market"` 或 `"allocate"`。没有该字段的存档不能续跑。初始世界文件和经济规则不变。

已用当前内核重建 [`market` 首轮档](../../design/vectors/market-v9-t1.json)和 [`allocate` 首轮档](../../design/vectors/small-v9-t1.json)。按[互操作算例](../../design/kernel/encoding.md#4-两轮互操作算例)分别运行 10 轮、2 轮，热替换与原生程序的首轮档、逐轮摘要、运行指纹和末态一致。两端从 P0 恢复到相同末态。缺少模式字段或填入布尔值、对象、未知名称均拒绝加载。下方历史批次的验收结果只对应当时的存档格式。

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
- [x] 迁移 M4　**干净副本验收。** 按[独立验收流程](../../../../tools/README.md#从-git-索引独立验收)重建并复测。按新旧路径映射逐项对比 M0 的文件、测试用例、忽略项、文档和示例清单，查明差异，确认没有漏交或漏测。四项研究的结果核对见 [R7 研究验收](../../PLAN.md#r7-研究验收)。

#### 迁移验收记录

Windows x64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0、Clang 与 llvm-ar 20.1.1。按[进程树限额](../../../../tools/README.md#进程树限额)用 `python -B tools/limited_run.py` 串行执行。首次同步因沙箱拒绝写入 uv 解释器缓存而中断，改用本机缓存离线重跑。下表中的 Python 工具与 pytest 均通过 `uv run --locked` 执行。

| 批次 | 实测范围与结果 |
|---|---|
| M0 | 基线 `275473ed`，无暂存、未暂存或未跟踪的非忽略文件。359 个文件按字节备份并核对，路径映射、用例和本地产物清单保存在本机 `tmp/migrate-275473e/`。从备份新建环境，运行 `uv sync --locked`、`pytest --collect-only -q`、两份清单的 `cargo test --locked` 及 `-- --list`、`-- --list --ignored`、`tools/run_gates.py`、`tools/check_docs.py`、`research/loader/reproduce.py`。内核 135 项、宿主 115 项、Python 1,490 项通过，内核 8 项与宿主 9 项默认忽略。57 份 Markdown、1,375 个链接、33 张 SVG、8 页 37 个示例块和四个官方模板通过。旧工具未扫描 esey 总纲。进程树峰值 2,685,800,448 B。 |
| M1 | 原包暂移后归位，旧环境和两套构建缓存另存。根项目 `ese-workspace` 依赖 `ese`，后者依赖 `ese-kernel`。`uv lock` 未改变第三方版本。空环境 `uv sync --locked` 后用 `python -I` 确认 Loader、编译器、驱动来自产品目录，扩展来自新 `.venv`，未安装 esey。`uv build --package ese` 生成源码包和轮子，核对 218 个源文件，未夹带构建缓存。原有 Python 用例按路径映射逐项相同。 |
| M2 | 对 `ese/kernel/Cargo.toml` 和 `ese/ese/native/Cargo.toml` 分别执行 `cargo test --locked --manifest-path` 并重收用例和忽略清单，常规测试各通过 135 项、115 项。生成策略工程指向新宿主，宿主与内核间的相对路径保持有效。`pytest -q` 运行 `ese/driver/` 下的 `test_tick_compatibility.py`、`test_interchange.py`、`test_native.py`、`test_public_switch.py` 和 `test_experiment.py`，49 项通过。峰值 2,682,925,056 B。 |
| M3 | `tools/run_gates.py` 通过，内核 135 项、Python 1,492 项，另测原生宿主 115 项。`tools/check_docs.py` 覆盖双语首页、根入口、两个产品和共享目录，58 份 Markdown、1,384 个链接、33 张 SVG、8 页 37 个示例块通过。`research/loader/reproduce.py` 四个模板图表一致。对 `ese/driver/` 下的 `test_leontief.py`、`test_cobweb.py`、`test_cobweb_summary.py`、`test_zi.py`、`test_scarf.py` 和 `test_scarf_report.py` 单独运行 `pytest -q`，64 项通过。该批峰值 1,645,854,720 B。 |

按[辅助程序](../../../../tools/README.md#辅助程序)另测新路径。调试世界、`bench_loader.py --case small`、`bench_zi.py` 的参考流水读取、MPFR 7,168 次运算、`check_compiler_numeric.py --linux off` 的 Windows 两种构建及原生并行回调均通过。仅在临时副本生成数值检查工程。未重测跨平台数值或 ZI 耗时。

**M4 独立验收（2026-12-29，本机时间）。** 临时 Git 索引 `8e8642cd9f6443e9` 收录本批交付文件。先运行 `python tools/verify_delivery.py --inventory-only`，再运行 `python tools/verify_delivery.py`。完整验收耗时 2,831 秒，进程树峰值 2,794,209,280 B。原暂存区未变。

- 空目录重建并以 `python -I` 复核四个导入来源。内核 Debug 135 项、原生宿主 Debug 115 项、Python 1,492 项通过。内核 Release 142 项全过，含 8 项默认忽略的专项。与 Debug 清单相差的 1 项是只在 Debug 编译的账本回滚测试，已通过。宿主独有的 10 万次审批专项也通过。
- 5 万对默认报价、Python 10 万次审批、两端 Debug 和 Release 四组输出检查通过。37 个示例块复跑成功，四个官方模板的只读核对与 `--write --html` 复算一致，四份离线报告均含 SVG。复验前后 360 个导出文件的 SHA-256 逐一相同。
- 对照 M0，359 个文件均按表归位，仅新增 `ese/pyproject.toml`。两套 Rust 用例与默认忽略清单、原有 1,490 个 Python 用例、58 份 Markdown、33 张 SVG 和示例内容均无遗漏。新增两个 Python 用例检查文档扫描范围和临时索引隔离。文档检查新增 esey 总纲。两份首页和正式研究文档仅调整链接。20 项本地忽略路径按映射一致，`build/`、`reports/`、`worlds/` 的文件名、大小和修改时间未变。
- 回退材料位于本机 `tmp/migrate-275473e/`。`worktree.zip` 保存迁移前的交付文件，`paths.json` 记录原路径、新路径和校验值，`prior/` 保存旧环境和缓存。旧生成工程可能引用迁移前的绝对路径，新实验请在独立目录重新生成。

## U1 实际值与存储整数

### U1 验收记录

**口径。** 在 ESE 的 Python 策略直接写 `price=2.5`，同一源码可编译成原生程序。浮点值按实际收到的二进制数舍入，不从打印文本复原。精确中点按 U1b 取偶。见[实际值调用](../../api.md#按实际单位读写)。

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

**U1g 修复后复测。** 按[复测命令](../../../../tools/README.md#辅助程序)用 `uv run --locked python tools/bench_units.py <case>` 逐项新开进程。前三项对已解码的市场首轮档各查 10,000 次，沿完整字段路径取值。`test_units.py` 另跟踪标量转换，检查键名、枚举字段和直接读整数均不触发换算。后四项从同一市场初态按种子 42 热替换运行 10 轮，关闭摘要，计时含报告写出，不含建世界和末态核验。峰值为各 Python 进程工作集，含导入及核验。单次短运行的计时只作记录。

| case | 每次查询换算的字段或报告行数 | 总耗时（ms） | 峰值（B） |
|---|---|---:|---:|
| `integer` | 无 | 0.9575 | 38,866,944 |
| `debt` | 债务 0 的 `outstanding` | 131.2969 | 38,653,952 |
| `both` | 上述余额、卖单 0 的 `qty` | 278.7085 | 38,785,024 |
| `storage-quiet` | 关闭，无文件 | 2.1807 | 39,841,792 |
| `storage-stream` | 10 | 8.2136 | 39,964,672 |
| `actual-quiet` | 关闭，无文件 | 4.3416 | 40,353,792 |
| `actual-stream` | 10 | 12.2068 | 40,116,224 |

四次运行均未积累逐轮报告、违约明细或状态摘要。按当时的存档编码，四次末态的 SHA-256 一致。采用 `mode` 字段后的参考摘要见[`market` 十轮算例](../../design/kernel/encoding.md#5-市场排程与欠薪算例)。

**完整独立验收（2026-12-30，本机时间）。** 临时 Git 索引 `ce0f075a98c8876e` 包含 371 个交付文件。依次执行 `uv run --locked python -B tools/verify_delivery.py --inventory-only`、`uv run --locked python -B tools/verify_delivery.py`。完整验收耗时 3,201.93 秒，进程树峰值 2,851,770,368 B。原暂存区未变。

- 从空目录重建，`python -I` 确认 `ese.units`、Loader、编译器、驱动和扩展均来自副本及其新环境，未安装 esey。内核 Debug 142 项、原生宿主 Debug 124 项、Python 1615 项通过，包含上次失败的用例与两项跨端续跑。
- 内核 Release 150 项通过，含全部 9 项默认忽略的专项。宿主另测原生 10 万次审批。5 万对默认报价、Python 10 万次审批、两端 Debug 与 Release 四组输出检查均通过。
- 60 份 Markdown、1629 个本地链接、33 张 SVG 和 9 页 39 个代码块通过。`research/loader/reproduce.py` 只读核对与 `--write --html` 复算均与四个官方模板一致。验收前后 371 个文件的 SHA-256 逐一相同。
- 勾选任务并回填本节后，相对完整验收索引仅 `ese/docs/PLAN.md` 变化，其余 370 个文件逐字节相同。`git diff --cached --check` 与 `--inventory-only` 复查通过，新增本节入口后共 1630 个本地链接。

## CP1 主体申报

### CP1.1 规格与验收表

- [x] **统一流程图和调度表。** 修改[内核总纲](../../design/kernel/kernel.md)、[§3.1–3.2](../../design/kernel/kernel-tick.md#32-allocate-调度)和[中文](../../images/zh-CN/tick.svg)、[英文](../../images/en/tick.svg)流程图的分支、说明及图注。两种内核模式共用 P1.1 过期撤单、P2.1 到期主体决策和 P3.1 先撤后挂。P3.2 按模式每轮调用 `market()` 或按期调用 `allocate()`。政府、银行、执行依赖和收尾沿用原规则。验 CP1a–c、CP1g。
- [x] **逐项写明权限与数据生命周期。** 修订[§2.1、§2.2、§2.5](../../design/kernel/kernel-state.md)、[§4.1](../../design/kernel/kernel-market.md)、[§5.1–5.5](../../design/kernel/kernel-policy.md)和[驱动契约 §1–2](../../design/interfaces.md)。按 CP1.2–4 列清主体四类请求、全局五队列、三组有效挂单的读取时点、写权限、提交和失败处理。核对政府以主体身份申报与 `regulate` 的权限区别。验 CP1b–g。
- [x] **沿用原挂单报价。** 商品、借贷和家庭劳动力卖单必填两个报价端点，单价用相等端点表示，显式零仍为零，缺价报错。直接安排仍须定价。核对企业工资、期限、[两端字段类型](../../design/interfaces.md#21-两端类型与校验)和[U1 读写契约](../../design/units.md#2-读写契约)。验 CP1b、CP1g–h。
- [x] **把[本节用例](../../PLAN.md#cp1-验收用例)落到[正式验收表](../../design/ACCEPTANCE.md)。** 更新 §2 权限、§3 挂撤单、§4 `allocate` 与切换、§6 恢复、§7 行情、R4.1 调度与视图、§8 四组合。将“无主体决策”“`allocate` 模式下的空视图”改为分场景核对，保留无申报基线。同步[编译验收 §1、3、4](../../design/compiler/compiler-acceptance.md)，核对 U1e、U1h。验 CP1a–h。

### CP1.2 主体决策与权限

- [x] **复用[到期调度](../../design/kernel/kernel-policy.md#到期调度)。** 在 `kernel/src/runtime/{tick,decision,schedule}.rs` 核对两种内核模式的启动、到期批次和合并顺序。`decide` 按已挂载作用域独立调度，`allocate` 单独维护下一调用轮次。首次启动第 1 轮调用，此后按当前轮加正整数间隔重排。无到期主体时不扫描全部主体或作用域，照常处理本轮预定请求。保留逐主体、共同决策、退出成员过滤和确定性合并。验 CP1a、CP1c。
- [x] **在内核校验增量。** 核对 `runtime/decision.rs`、`runtime/policy.rs` 和 `runtime/schedule/plan.rs`（均在 `kernel/src/` 下）。`allocate` 模式下，主体只可管理本域 `goods_orders`、`loan_orders`、`labor_orders`、`cancels`。拒绝新增、修改或删除五队列中的直接指令，包括经切换继承的指令。主体仍不能读全局计划、全市场挂单或 `gi`。`allocate` 保留全社会五队列权限和银行清算拍卖只读限制。`market` 模式下的权限不变。验 CP1b、CP1f。

### CP1.3 申报登记与清空

- [x] **复用挂单池。** 核对 `kernel/src/runtime/{allocation,decision,schedule}.rs`、`kernel/src/orders.rs` 和 `kernel/src/orders/storage.rs`。逐轮处理过期撤单、破产移除及本轮挂撤单请求，不依赖 `allocate` 是否到期。P3.1 后，`allocate()` 可按订单号读取商品、借贷、雇佣三组有效申报。保留未失效的历次申报，不自动去重、汇总或推定周期。`allocate` 不调用市场撮合或定价定息试算。直接安排不引用来源挂单号、不按分配量扣申报，执行仍受准入和资源检查。验 CP1b–e。
- [x] **实现 `kernel.orders.clear()`。** 仅本次 `allocate()` 回调获授权。对 P3.2 快照中的三组已登记申报整体发出清空请求，空组可调用。当前回调仍读原快照，随全局计划和间隔一起校验、提交。未调用则不清空。移除申报、全部预约撤单及对应索引，保留未来新申报、五队列、已成交待交付单、债务、雇佣、在制任务和订单号水位。按[明细与派生索引](../../design/kernel/kernel-invariants.md#明细与派生索引)核对主体、到期批次、活单链和统计。不得清掉整个共用订单池或扫描历史 ID。验 CP1d–f。
- [x] **区分拒绝交易与整轮失败。** 核对 `kernel/src/runtime/{execution,tick}.rs` 和[失败处理](../../design/kernel/kernel-tick.md#31-market-调度)。正常拒绝某笔交易不撤回清空。回调异常、间隔非法、计划非法或后续阶段整轮失败时，不发布部分计划或清空结果。即使三组申报均空也一并清掉预约撤单。验 CP1e–f。

### CP1.4 切换、信息与续跑

- [x] **双向隔离。** 核对 `kernel/src/runtime/{snapshot,schedule,decision}.rs`、`driver/control.py`、`driver/tick_runner.py`。内核模式实际改变时，两方向均移除原内核模式下的有效挂单和预定挂撤单，`pending="keep"` 或 `"cancel"` 只决定五队列去留。保留既有履约。区分切换、重复请求当前内核模式、热替换和读档。按[§3.2](../../design/kernel/kernel-tick.md#32-allocate-调度)补全两套调用轮次的重排表，列明切入首轮的主体调用时点与 `allocate` 首次执行的先后关系，禁止同轮重复调用。验 CP1c、CP1g。
- [x] **隔离申报与公开行情。** 更新[信息分篇](../../design/kernel/kernel-information.md)并核对[随机流](../../design/kernel/determinism.md)的挂单采样阶段及 `kernel/src/runtime/{information,noise}.rs`。`allocate` 模式下的申报不进入 `mi` 的四项挂单供需读数，仍发布 `None`。实际成交照常统计。切换当轮仍读上次发布值，不能提前换版。保持 `gi` 的数据来源、七个宏观入口读取权限和噪声规则，不为清空操作额外抽样。验 CP1d、CP1g–h。
- [x] **恢复完整状态。** 修订[§7.1–7.3](../../design/kernel/kernel-snapshot.md)、[编码与参考档](../../design/kernel/encoding.md)，核对 `kernel/src/runtime/snapshot.rs`、`driver/snapshot_reader.py` 及原生读档。覆盖申报字段、挂撤单排程、`decide` 与 `allocate` 各自的绝对调用轮次、订单号水位和待生效切换。恢复须重建索引，不重报、不重分配。核对 [v9 参考向量](../../design/README.md)及旧档兼容。验 CP1e、CP1g–h。

### CP1.5 Python、原生编译与手册

- [x] **热替换路径。** 核对 `kernel/src/bindings/{channels,orders,policy,plan}.rs`、`driver/{scopes,plan,policies,tick_runner}.py`。暴露本轮申报及授权的清空操作，校验内核模式、入口、世界和回调有效期。保持 ESE 无参 `allocate()` 返回正整数间隔，`decide` 返回原计划与间隔。不能借只读订单、旧句柄或其他入口清空。验 CP1b–h。
- [x] **原生路径。** 更新[策略编译规格](../../design/compiler/compiler.md)，核对 `ese/compiler/{translate.py,runtime.rs}`、`ese/native/bridge.rs`、`ese/native/src/{policy,views,plan,control}.rs`。统一申报字段、按内核模式选择的分支、清空请求及错误定位。只扩展获准的订单操作，保留普通集合及[市场试算](../../design/python-policy.md)的既有边界。验 CP1b、CP1f–h。
- [x] **补可执行示例与迁移说明。** 同步 [SPEC](../../SPEC.md)、[API](../../api.md)、[示例](../../examples.md)、[编译手册](../../compiler.md)。保留只挂 `allocate` 的例子，新增`decide` 与 `allocate` 调用间隔不同的申报、分配、清空及续跑示例。提示两种内核模式都会按期调用 `decide`，共用策略可按 `kernel.mode` 分支。禁止静默丢弃越权操作。核对[快速入门](../../quickstart.md)、文档索引和双语说明。验 CP1a、CP1c、CP1g–h。

### CP1.6 专项与独立验收

- [x] **补测试。** 内核覆盖 `kernel/src/runtime/` 的调度、计划、清空、快照与 `kernel/src/tests/orders.rs` 的索引一致性。驱动在 `driver/` 扩充 `test_allocation.py`、`test_intervals.py`、`test_subject_plan.py`、`test_orders.py`、`test_channels.py`、`test_macros_view.py`、`test_public_switch.py`、`test_switching.py`、`test_snapshot.py`、`test_information.py`。原生交叉覆盖 `test_compiler.py` 和 `test_c4_{plans,switch,information,rejections,market}.py`。逐行回填 CP1a–h 的测试位置与证据。
- [x] **逐批验证再交接。** 按[仓库入口](../../../../AISTART.md#3-构建与验证)先记改前基线，跑专项、[整批门禁和文档示例](../../../../tools/README.md#平时检查)，再按[干净副本流程](../../../../tools/README.md#从-git-索引独立验收)复验。记录版本、命令、规模、时间、峰值内存和差异。核对无申报开销与大量申报清空，不替代 R6 整体压测。ESE 独立通过后给 esey 引用本节记录，无需重写研究实验。

### CP1 验收记录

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
| CP1 独立副本 | 从改前副本仅纳入 CP1 的 74 份变更文件（含新增测试），临时 Git 索引 `06f0e5cc15c28904` 导出 363 份文件。按[干净副本流程](../../../../tools/README.md#从-git-索引独立验收)运行该版 `uv run --locked --no-sync python tools/verify_delivery.py --inventory-only` 和去掉 `--inventory-only` 的完整命令。副本内由 `uv sync --locked` 新装，不含 esey。内核 Debug 140 项、Python 1,561 项、宿主 Debug 120 项通过。内核 Release 148 项通过，含全部 9 项默认忽略的专项 | 清单 7.9 秒、全验 2,791 秒，峰值 2,845,077,504 B |

**完整验收。** 宿主和 Python 各 10 万次审批、5 万对默认报价、双端 Debug 和 Release 输出均通过。60 份 Markdown、1,539 个链接、33 张 SVG、8 页 38 个示例块通过。四个官方模板只读与 `--write --html` 复算一致，导出文件 SHA-256 全部不变。当时的 `allocate` 参考档保留原发布值，新运行按 Philox 核对，`market` 参考档、跨端续跑和同版本逐字节核对通过。

**Release 分项。** 种子 42，关闭报告、摘要和日志。CP1a 只构造 100 万个第 31 轮到期的域，第 2 轮单测空批次决策、`allocate` 到期检查和三组视图，共 1 µs，零主体调用、零堆分配。同轮预约申报和直接交易另随完整轮次核对。CP1e 预先登记三类申报，保留旧快照，只计 P3.2 分配与清空。空组 500 ns、零堆分配，10 万张 12.7489 ms、2,357 次分配、205,536 B。旧视图、ID 水位不变，无残留挂单页和过期项。单次计时只供观察，R6 另行验收。

**执行差异。** 首次离线基线缓存缺 `pygments==2.21.0`，换用本机已有缓存后重跑。同期 U1 增加文件和验收清单，初次选取格式化文件和核对脚本时中止。随后按 CP1 文件及共享文件中的对应改动分离，使用副本同版验收工具，遇到其他限额任务则等候退出。未更改真实 Git 暂存区。

**交接。** esey 可直接引用本节和[申报示例](../../examples.md#5-申报分配与续跑)。申报按原挂单字段校验，清空包含所有已登记挂单和全部预约撤单，保留未来新挂单。CP1 以存储整数验收，实际值入口的交叉结果由 U1 单列。

## D1 银行偿债


- [x] **D1.1 统一规格与调用示例。** 同步[§4.6](../../design/kernel/kernel-business.md#46-统一偿债与借款违约--p12)、[§5.1、5.4](../../design/kernel/kernel-policy.md)、[驱动契约 §2、2.1](../../design/interfaces.md#2-回调输入与缺省行为)、[API](../../api.md)、[手册](../../SPEC.md)和[编译规格](../../design/compiler/compiler.md)。给出旧签名迁移示例，在[全局验收表](../../design/ACCEPTANCE.md)和[编译验收表](../../design/compiler/compiler-acceptance.md)落实 D1a–d。
- [x] **D1.2 内核和双端接入。** 路径相对 `ese/`。核对 `kernel/src/runtime/business/finance.rs`、`runtime/policy.rs`、`bindings/policy.rs`（后两项同在 `kernel/src/` 下）及 `driver/policies.py`。更新 `ese/compiler/` 转译和 `ese/native/` 策略绑定，迁移仓库内旧调用。按 [U1](../../design/units.md#21-策略与数值类型)转换两个金额字段和返回的实付额，保留 ID、轮次和布尔类型。两端均明确拒绝旧签名。验 D1a–d。
- [x] **D1.3 专项与回归。** 覆盖内核偿债测试及 `driver/test_business.py`、`test_units_callbacks.py`、`test_c4_business.py`、`test_c4_rejections.py`。按[跨层验收](../../../../AISTART.md#3-构建与验证)完成 D1a–d、文档示例与独立复验，记录版本、命令、结果及未覆盖项。

## D2 银行交付排序

- [x] **D2.1 规格与迁移。** 同步[§4.5](../../design/kernel/kernel-business.md#45-一般商品订单的成交与交付)、[§5.1、5.2、5.4](../../design/kernel/kernel-policy.md)、[驱动契约 §2、2.1](../../design/interfaces.md#2-回调输入与缺省行为)、[API](../../api.md)、[手册](../../SPEC.md)和[编译规格](../../design/compiler/compiler.md)。说明新旧入口均为单参数，迁移时要改为从记录取 ID，不能只改形参名。更新[全局验收表 §3、§4](../../design/ACCEPTANCE.md)和[编译验收表](../../design/compiler/compiler-acceptance.md)的 D2a–d。
- [x] **D2.2 内核和双端接入。** 路径相对 `ese/`。核对 `kernel/src/clearing.rs`、`kernel/src/runtime/{delivery,policy}.rs`、`kernel/src/bindings/{policy,orders,views}.rs`、`driver/policies.py` 和 `ese/compiler/`、`ese/native/` 的策略适配。按当前批次借用成交单，禁止扫描全部挂单或复制整个在途表。保留先校验整批再交付的顺序，更新仓库内旧调用。验 D2a–d。
- [x] **D2.3 专项与回归。** 覆盖内核交付测试及 `driver/` 的 `test_delivery.py`、`test_c4_delivery.py`、`test_c4_rejections.py`、`test_units_callbacks.py`。按[跨层验收](../../../../AISTART.md#3-构建与验证)完成 D2a–d、文档示例与独立复验。记录版本、命令、结果及未覆盖项。

## RC1 运行控制

### RC1.1 规格与验收表

- [x] **明确轮界时序和失败边界。** 同步[§3 P0、§3.1、§3.2](../../design/kernel/kernel-tick.md)、[§5 控制权限](../../design/kernel/kernel-policy.md#51-主体策略宏观策略与实验控制)、[驱动契约 §1–3](../../design/interfaces.md)。区分暂停请求已收到、已停稳、继续运行和本次运行已结束。定义两端接口签名、参数、返回值、状态通知、允许命令和重复或越序命令的处理。命令格式错误和未通过恢复预检时允许修正。P0 已执行的内核模式切换冲突及恢复后宏、策略或业务执行失败仍按 §3.1 停用实例。对应 RC1a、c、d、f、i。
- [x] **明确暂停编辑与持久化。** 同步[§2 恢复与编辑](../../design/kernel/kernel-state.md#恢复与编辑)、[§6 检查时点](../../design/kernel/kernel-invariants.md)、[§7.2–7.3](../../design/kernel/kernel-snapshot.md)、[运行存档与结果](../../design/kernel/encoding.md#2-运行存档)和[U1 实际值](../../design/units.md#3-各入口的处理顺序)。列明工作状态与发布读数的区别、权限有效期、控制位置、显式保存和加载的处理。保持 v9 与有效 P0 档兼容，不把进程、连接或 Python 调用栈写进存档。[单项与批量读写](../../design/interfaces.md#暂停读写)共用工作状态。对应 RC1b–e、h、j。
- [x] **补齐原生协议和验收条款。** 在[编译层 §2、§4–5](../../design/compiler/compiler.md#5-原生命令行与结果)写明驻留启用方式、命令与应答、暂停通知、最终结果、错误通道及断连清理。逐项更新[全局验收 §4、§6、§8](../../design/ACCEPTANCE.md#p0-中断与终止)和[编译验收 §3–4](../../design/compiler/compiler-acceptance.md#3-宏切换与续跑)，衔接 14c–e、C1、C4 和 U1。补充[交互控制](../../design/compiler/compiler.md#51-交互控制协议)、[控制错误](../../design/compiler/compiler.md#52-控制错误与断连)与[控制开销](../../design/compiler/compiler.md#53-控制开销)。对应 RC1a–k。

| 时点与操作 | 约定 |
|---|---|
| 运行中收到暂停请求 | 本轮业务已开始则先完成本轮。进入第 `t` 轮 P0 时，先处理待生效的内核模式切换，再合并手动暂停请求，恢复后才依次检查条件宏。首轮也可暂停 |
| 第 `t` 轮的宏触发暂停 | 当前宏返回后停在下一条宏前。已完成 `t−1` 轮，记录下一条宏的零基序号。同一 P0 后续宏仍可再次暂停 |
| 已暂停 | 进程保留，等待控制命令。单项和批量查询、编辑不调用策略或宏，不交付、不推进随机流、不生成轮末结果。显式存档保持暂停。切换按 §3.2 在当前 P0 生效，既有 `pending` 及冲突规则不变 |
| 继续或单步 | 按规则 2 校验。通过后从尚未处理的第一条宏继续，宏耗尽才进入 P1.1。只扣除成功完成的轮数，暂停和重试不重置本次剩余轮数。单步至多完成一轮 |
| 结束本次运行 | 运行中请求停止则先结束已开始的业务轮，停稳后可以直接停止。收尾已提交的输出并释放运行资源，原生独立进程退出，外层 Python 进程保留。已结束实例不能原地继续。可从已有有效存档另启实例 |

### RC1.2 内核与 Python 热替换

以下代码路径相对 `ese/`。

- [x] **复用 P0 与暂停位置。** 核对 `driver/{control,tick_runner,ese_driver}.py`、`kernel/src/runtime/{tick,snapshot,checks}.rs` 和 `kernel/src/bindings/{engine,channels}.rs`。保留 `interrupt()`、`step()`、`run(n)` 和宏内 `kernel.run()` 的既有调用。按[驱动契约](../../design/interfaces.md#12-暂停与唤醒)接入 `RunControl`、停稳通知、原地继续和外部停止。`TickRunner.resume(path,T,…)` 仍表示从档恢复到目标完成轮次。暂停中热替换宏时本轮沿用旧列表，下一轮才使用新列表。验 RC1a、d–f、h、i。
- [x] **分开单项、批量编辑和整体校验。** 核对 `kernel/src/runtime/business/validation.rs`、`kernel/src/bindings/{views,units}.rs`、`ese/units.py`、`driver/{control,snapshot_reader}.py`。两端读写同一世界的当前编辑结果。按 U1 对请求涉及的值转换，ID、轮次、人数保持原义。命令无法解码或单位无法表示时定位该次请求，保留先前成功编辑。实现 `get_many`、`set_many`，批内错误不得部分写入。恢复前校验失败不得部分应用派生索引。恢复后旧编辑句柄失效，禁止跨世界访问或由经济策略取得控制权限。验 RC1b–d、f、h、j。

### RC1.3 原生编译与进程驻留

- [x] **驻留与通信。** 核对 `ese/native/bridge.rs`、`ese/native/src/{lib,input,control,report}.rs`、`driver/ese_driver.py`。按[交互协议与错误处理](../../design/compiler/compiler.md#51-交互控制协议)支持独立原生程序和由 Python 持有的同一子进程。运行中能收暂停请求，停稳后及时通知并阻塞等待，按序处理查询、编辑、存档、切换、继续和结束。等待时不忙轮询，无须临时档、重建程序或重启进程。由外层驱动或宿主在异常断连和退出时清理所持管道、监听任务及自己启动的子进程。验 RC1a、d–g、i–k。
- [x] **双端共用控制语义。** 核对 `ese/native/src/{control,views,actual,policy}.rs`、`ese/compiler/{adapter.py,translate.py,runtime.rs}`。原生宏和手动暂停共用同一工作状态和恢复位置。单项与批量查看、编辑、校验失败后重试均不能触发整轮重跑。原生执行保持独立于 Python 解释器。验 RC1b–d、h、j。
- [x] **兼容与资源。** 未启用驻留时，保留一次性 `run`、批量 `experiment`、`--interrupt`、`--control-stdin` 的 `interrupt`、`--save` 和标准输出单个结果 JSON。驻留时区分控制消息与报告、流水及错误。设世界共含 `N` 条状态记录、本次请求涉及 `k` 个定点值，检查暂停信号只读控制状态，耗时相对于 `N` 为 `O(1)`，按需转换 `O(k)` 个值。禁止为等待、轮询或单字段操作反复复制、编码整个世界。整体验证、完整导出和显式存档单独计量。按[开销约束](../../design/compiler/compiler.md#53-控制开销)核对批量请求往返数。验 RC1e–h、j、k。

### RC1.4 使用文档

- [x] **两端各给可运行示例。** 同步 [SPEC](../../SPEC.md)、[API](../../api.md)、[编译手册](../../compiler.md)和[示例](../../examples.md)，核对[使用索引](../../README.md)、[快速入门](../../quickstart.md)与双语说明。分别演示手动和条件暂停、等待确认、单项与批量读写、批内错误定位、恢复被拒后修正、继续、主动保存与结束。区分同实例继续与加载存档，标明旧命令行用法和驻留用法。验 RC1a–j。

### RC1.5 测试与独立验收

- [x] **补专项。** 在 `kernel/src/runtime/` 和 `ese/native/src/control.rs` 核对轮界、状态校验与恢复。扩充 `driver/` 中的 `test_control.py`、`test_control_save.py`、`test_public_switch.py`、`test_channels.py`、`test_macros_view.py`、`test_snapshot.py`、`test_units_{runtime,callbacks}.py`。原生及交叉回归覆盖 `test_{compiler,native,native_logs,runtime_outputs,interchange,experiment}.py`、`test_c4.py`、`test_c4_{switch,information,rejections}.py`，用真实子进程验证命令、通知、批量往返和断连退出。RC1a–k 每个验收编号回填用例位置。
- [x] **记录与交接。** 按[跨层验收](../../../../AISTART.md#3-构建与验证)核对改前基线，执行专项、[完整门禁与文档示例](../../../../tools/README.md#平时检查)，再按[干净副本流程](../../../../tools/README.md#从-git-索引独立验收)独立复验。记录版本、命令、运行组合、轮次、资源峰值、差异与未覆盖项。对照未开启控制、已开启但未暂停、反复暂停三种路径，记录等待时 CPU 占用、查询数据量和内存变化。按 RC1k 对照逐项与批量读写。通过后供 esey 引用。

### RC1.6 控制函数内主动终止

- [x] 对照[轮前控制](../../design/kernel/kernel-tick.md#p0-运行控制)和[中断与分支](../../design/kernel/kernel-snapshot.md#73-中断与分支实验)，核对同一控制函数按运行状态选择继续、暂停或终止的公开能力。补齐两端缺口，向 [esey 存档与控制](../../../../esey/docs/PLAN.md#存档与控制)交接。分别验宏内终止、运行中与暂停中外部停止和既有 `@terminate`。验 RC1i。

### RC1.1 设计复核记录

**2026-12-30，规格与验收表。** 原生采用 `--interactive` 和 UTF-8 JSON Lines。通信失败由宿主向标准错误报告并以 3 退出，Python 抛 `ConnectionError`。控制方不自动重连、重发或另存。内核仍按[轮前控制](../../design/kernel/kernel-tick.md#p0-运行控制)等待唤醒或显式停止，不监控外部进程。

按[暂停读写](../../design/interfaces.md#暂停读写)、[存档](../../design/kernel/kernel-snapshot.md#73-中断与分支实验)和[编译验收](../../design/compiler/compiler-acceptance.md#3-宏切换与续跑)核对正常、边界和失败路径。RC1.1 仅交付设计，RC1.2–RC1.6 和对应的代码验收仍待执行。

Windows、Python 3.13.2，在进程树限额内串行检查。`python tools/limited_run.py python tools/check_docs.py --links` 通过，覆盖 62 份 Markdown、1,947 个本地链接、33 张 SVG 和双语同步。另在 `python tools/limited_run.py` 下用 Python 静态核对 RC1a–k 编号、9 行 JSONL、错误对象、两个 v9 参考档的字段路径、余额、发布读数与 U1 舍入，均符合预期。未运行内核、原生子进程或性能测试。

### RC1.2 热替换验收记录

**2026-12-30，Windows x64。** Python 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 与 Cargo 1.87.0。基线为 `275473ed` 加未提交工作树，临时索引树 `ac3822a0a3fcb763`，共 373 份文件。保留原暂存区，独立副本沿用基线的工作区配置及锁文件，排除并行开发的 esey 变更。构建、测试和检查均以 `python -B tools/limited_run.py` 串行启动，进程树限额 34 亿字节，33 亿停止，Cargo 构建并发 2，Rust 单测单线程。uv 离线使用锁定依赖。本机日志在 `tmp/rc12/`。

- 改前分别以 `cargo test --locked --manifest-path` 运行 `ese/kernel/Cargo.toml` 和 `ese/ese/native/Cargo.toml`，通过 145、127 项，默认忽略 9、10 项。`uv run --locked -m pytest -q --tb=short` 运行 `ese/driver/test_{control,control_save,public_switch,channels,macros_view,snapshot,units_runtime,units_callbacks,tick,switching,tick_compatibility,public_api,runtime_outputs}.py`，210 项通过。基线峰值 1,603,588,096 B。
- 实现恢复预检后复跑内核 Debug，145 项通过。以 `uv sync --locked --reinstall-package ese-kernel` 在独立环境重建。交叉回归 `test_{units_callbacks,units_runtime,global_information,c4_recipe,control,control_save,runtime_outputs}.py` 通过 63 项。最终以该环境的 `python -B -m pytest -q --tb=short` 运行`ese/driver/test_{run_control,control,control_save,public_switch,channels,macros_view,snapshot,tick,switching,tick_compatibility,public_api}.py` 与 `test_interchange.py::test_world_and_hot_checkpoint`，200 项通过，含 24 项新专项和 4 组手动切换。
- 首次 uv 访问本机解释器缓存被拒，获准后重试。位置错误测试首次 198 项通过、1 项失败。编辑 `tick` 引发全局统计版本错误，未指明轮次字段。先核对 `state.tick`、`state.mode` 后复测通过。计时脚本首次读取内存时误传 32 位进程句柄，改用指针宽度后按原输入重测。

| 用例 | 热替换证据 |
|---|---|
| RC1a、d、e | [控制专项](../../../tests/driver/test_run_control.py) 和 [14d 四组切换](../../../tests/driver/test_public_switch.py)。第 10 轮业务内用事件同步两次暂停请求。先切换后手动停稳，再停于 `(10,11,2)`。本轮沿用旧宏，下一轮用新列表。两路均在第 15、20 轮续写周期档。双向切换核对五队列、重复命令与冲突，旧句柄、其他世界和经济回调均无法借权 |
| RC1b、c、j | [工作状态和批处理](../../../driver/edits.py)、[局部读取](../../../kernel/src/bindings/selection.rs) 和 [恢复检查](../../../kernel/src/runtime/snapshot.rs)。存储整数与实际值下分步改现金，已发布的 246、5563 不变，交付一次后企业现金 6350。核对负数、越界、溢出、重复路径、空批、嵌套替换和整批回滚。水位 0 可另存，加载拒绝。继续和单步均返回第 2 轮 `book.next_id` 错误，修正后保留合法修改，新单编号 1。还原原值的分支第 10 轮摘要与参考一致 |
| RC1f、i | [RunControl](../../../driver/run_control.py)、[终止另存](../../../tests/driver/test_control_save.py)。业务中、末轮及停稳后停止均不额外开轮。宏在第 101 轮暂停、第 501 轮另存并终止，读档从下一宏继续。控制动作冲突和唤醒后策略异常停用实例。可修正的预检错误保留原视图 |
| RC1h、k | 两种内核模式各跑 100 轮，对照同步、交互不停、交互在 1、11、51 轮前暂停。开输出时逐轮摘要、报告和流水一致。关闭输出时核对末态，单字段测试拦截整世界读取 |

**热替换计时。** 本机用独立环境的 `python -B tmp/rc12/bench.py` 单次测量。小型社会 v1，生成与运行种子 42，无噪声，窗口 1，存储整数，关闭报告、哈希和日志。上述三条路径依次为 `market` 3.61、5.33、4.88 ms，`allocate` 4.34、4.34、5.48 ms。计时含交互线程启动和唤醒，未计建世界与核对末态。

首轮停稳，从空 `gov` 顺序写 `k0` 到 `k9999`，逆序读取 9999 到 0。批量写、读为 45.78、16.37 ms，逐项为 49.55、29.07 ms。批写前后单查 `book.next_id` 分别为 85.9、24.3 µs。上述查询无定点转换，控制通信 0 B。两次空闲各 1 秒，进程 CPU 增量均测得 0，工作集不变。批量组操作前后工作集 42,913,792 → 45,137,920 B。完整读取、另存、唤醒分别为 8.83、7.75、8.49 ms。计时进程树峰值 75,022,336 B。以上为本机观察值，不设速度门槛。

**完整独立验收。** 在临时索引中仅叠加本批 15 个源码与测试文件，`git diff --cached --check` 相对基线通过。[独立验收](../../../../tools/README.md#从-git-索引独立验收)导出清单指纹 `d6c95e4a6fab94e5`。依次执行 `uv run --locked --no-sync python -B tools/verify_delivery.py --inventory-only` 和同命令去掉 `--inventory-only`。`--no-sync` 仅用于外层启动，副本内执行 `uv sync --locked` 并核对导入来源。完整验收 2,107.46 秒，进程树峰值 2,850,340,864 B。

- 内核 Debug 145 项、Python 1,674 项、原生宿主 Debug 127 项通过。内核 Release 含默认忽略专项共 153 项通过。两端各 10 万次审批、5 万对默认报价及两端 Debug、Release 输出检查通过。
- 文档检查通过 62 份 Markdown、1,947 个链接、33 张 SVG 和 10 页 47 个示例块。四个官方模板只读与 `--write --html` 复算均一致。377 个导出文件逐一比对未变。验收后仅回填本任务单。
- 本次通过范围为 RC1.2。原生驻留、断连及控制消息往返留给 RC1.3，使用手册、双端交叉验收和主动终止交接仍按 RC1.4–RC1.6 执行。RC1g 未验收，既有原生回归不计作新协议通过。

### RC1 双端验收记录

**2026-12-30 至 31，RC1.3–RC1.6。** Windows x64，Python 3.12.11、uv 0.8.22、pytest 9.2.0、maturin 1.16.0、Rust 与 Cargo 1.87.0。改前为 `275473ed` 加工作树，临时索引树 `5ca6dfbaf2fb693b`，406 个文件。保留原暂存区及 esey 内容。下列构建、测试、计时与检查均以 `python -B tools/limited_run.py` 串行启动，进程树限额 34 亿字节，33 亿停止，Cargo 并发 2，Rust 单测单线程。uv 离线按锁文件安装。本机日志在 `tmp/rc16/`。

- **改前。** 从基线导出副本，对 `ese/ese/native/Cargo.toml` 和 `ese/kernel/Cargo.toml` 分别执行 `cargo test --locked --manifest-path`，通过 127、145 项，默认忽略 10、9 项。`uv sync --locked` 后用 `uv run --locked python -m pytest -q --tb=short` 运行 `ese/driver/test_{run_control,control,control_save,public_switch,native,native_logs,runtime_outputs,interchange,experiment,c4_switch}.py`，117 项通过。pytest 缓存目录重命名遇到 WinError 5，只有缓存警告。基线进程树最高 2,761,232,384 B。
- **改后专项。** 原生协议测试首次编译对 `serde_json::Value` 误调 `as_i128`，改为先取 `Number` 后复测。两份清单同命令分别通过 134、145 项。用 `uv sync --locked --reinstall-package ese-kernel` 在隔离环境重建。`python -B -m pytest -q --tb=short` 运行 `test_{control_protocol,run_control,control,control_save,public_switch,channels,macros_view,snapshot,tick,switching,tick_compatibility,public_api}.py` 通过 219 项。加 `uv run --locked` 分别运行 `test_{native,units_callbacks,c4_switch}.py` 和 [test_interactive.py](../../../tests/native/test_interactive.py)，通过 23、25 项。`python -B tools/check_docs.py --examples ese/docs/examples.md` 的 9 段示例通过。

下表的测试名按 [test_interactive.py](../../../tests/native/test_interactive.py) 中的 `test_rc1` 前缀定位。热替换对应 [test_run_control.py](../../../tests/driver/test_run_control.py) 同编号和 [RC1.2 记录](#rc12-热替换验收记录)。

| 用例 | 复验路径和结果 |
|---|---|
| RC1a、g | [轮界同步测试](../../../ese/native/src/control/boundary_tests.rs) 在第 10 轮调控中两次请求暂停，第 11 轮先切换再停，继续后停在 `(10,11,2)`，三个宏各一次。`ag_fragmented`、`af_pause_ack` 和 `eg_final_save` 以独立程序验证分段、合行、首轮手动及宏内暂停、同一 PID、单步、零轮、无隐式档和旧 CLI 单个 JSON |
| RC1b、c、j | `bej_atomic`、`bc_repair`、`b_policy`、`cf_recoverable`、`j_raw` 和 [局部编辑单测](../../../ese/native/src/edits/tests.rs)。两套单位及双向读档一致，按顺序批读、重复写、空批与失败回滚通过。实际值三组读回 2.67、2.68、2.68。宏只改一侧后预检拒绝，原地补齐，下一宏见 6100，交付一次后 6350。另存水位 0 的档可写不可加载，继续和单步均定位到第 2 轮 `book.next_id`，修正后保留先前合法修改，新单为 1，复原分支到第 10 轮与参考一致 |
| RC1d、e | `d_switch`、`dk_driver`、`df_switch` 覆盖双向切换与 `keep/cancel` 四组、冲突、已成交履约、越权和过期句柄。`ae_periodic` 验证等待时报告、流水、第 10 轮周期档与随机位置不变，P0 另存后原地继续及加载两路从第 3 个宏续接，第 15、20 轮周期档字节一致 |
| RC1f、i | `f_`、`af_pause_ack`、`df_switch`、`i_pause` 和 [异常应答](../../../tests/driver/test_control_protocol.py)。断管、截断、坏 ID 和执行失败分开报告，收回管道、线程及子进程。运行中和停稳后均可外部停止。同一宏第 101 轮暂停、第 501 轮另存并终止，完成 500 轮，读档接下一宏。`@terminate`、动作冲突和外层 Python 存活均通过 |
| RC1h、k | `gh_one_hundred`、`k_two_round`、`dk_driver` 及下列计时。两种模式各跑 100 轮，对照连续与第 1、11、51 轮前停稳再继续。开输出时逐轮摘要、报告和日志一致，第 51 轮 P0 档跨端续跑 50 轮一致，缺 `mode` 拒绝。关输出时单独另存核对末态字节 |

**控制开销。** `uv run --locked python -B tools/bench_control.py`，见[计时脚本](../../../../tools/benchmarks/bench_control.py)。小型社会 v1，生成与运行种子 42，精度 2、利率精度 6，窗口 1，无噪声，存储整数，关闭报告、哈希和日志。单次测量发现刚编译的程序首次启动耗时偏高，改为每条百轮路径各测 5 次取中位数，保留全部样本。热替换不计建世界，原生 Release 含进程启动、装载和退出。数值是本机观察值，不设性能门槛。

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
- **交接。** ESE 的 [Python 控制](../../../driver/native_control.py)、[原生协议](../../design/compiler/compiler.md#51-交互控制协议)与[使用示例](../../examples.md)可供 [esey P5.9](../../../../esey/docs/PLAN.md#存档与控制) 复验 Y11、Y14、Y20 的暂停和终止部分。此次覆盖 Windows 管道及清理路径，未在 Unix 实机验证。esey 自身集成和 R6.1 仍按各自条件验收。

## C5 编译诊断

- [x] **C5.1 核对规格与示例。** 对照[构建接口](../../design/compiler/compiler.md#构建接口)、[编译手册](../../compiler.md)和[编译验收 C0](../../design/compiler/compiler-acceptance.md#1-运行方式与策略构建)，区分已支持的调用、未映射的调用及无法静态确定的表达式。分清函数和实参的语法。示例出现的排序、推导式或生成器不自动扩大转译范围。验 C5a–c。
- [x] **C5.2 定位编译错误。** 核对解析、类型推断及调用映射的失败路径。构建时提供源文件、函数、行列、原因，保留适配方回溯所需的位置。区分构建失败与运行期权限、数值和业务校验失败。禁止转交 Python 解释执行或静默替换算法。验 C5b–d。
- [x] **C5.3 回归与交接。** 在直接使用 ESE 的最小策略上复验 C0 和 C5a–d，记录版本、输入、命令、原始诊断和运行结果。按[仓库验证范围](../../../../AISTART.md#3-构建与验证)补齐受影响的编译和两端回归。由 esey 独立验适配后的原文件定位。

## MQ1 匹配与订单剩余量

- [x] **MQ1.1 统一用词。** 全仓按语义检索匹配阶段旧称和挂单实际扣量的相关描述。覆盖[市场规则](../../design/kernel/kernel-market.md)、[全局验收](../../design/ACCEPTANCE.md#r41-分项验收)、[审计](../../design/history/PLAN-AUDIT.md)、[R4.1](../../design/history/PLAN-R4.1.md)、注释、错误信息与示例。逐项区分匹配、实际成交和现金余额。保留历史数据、验收结论、字段名和存档格式。验 MQ1a–c。
- [x] **MQ1.2 核对跨目录引用。** ESE 主责汇总，协调 [esey 分配与匹配](../../../../esey/docs/PLAN.md#分配与匹配)及 [Scarf 匹配说明](../../../../research/scarf/SPEC.md)的术语。研究范围只涉及文字，不动实验程序、结果与参数。核对剩余命中、链接和算例。若发现业务差异，另记实现缺口，不随改名更改经济规则。验 MQ1a–c。

### D1、D2、C5、MQ1 验收记录

**改前基线。** 本机 Windows x64，Python 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0、Clang 与 llvm-ar 20.1.1。`275473ed` 加工作树改动，临时索引 `8381daf36a758fdf` 共 373 份文件。用 `git checkout-index` 导出到本机 `tmp/bank-c5/baseline`。以下命令均通过 `python -B tools/limited_run.py` 串行执行，Cargo 构建并发 2，Rust 测试单线程。uv 使用 `--locked` 和本机离线缓存。原 Git 暂存区保留。

- 两份清单分别执行 `cargo test --locked --manifest-path`，内核 143 项、原生宿主 125 项通过。首次 uv 无权读取本机缓存，获准后重试。进程树峰值分别为 2,762,629,120 B、1,620,963,328 B。
- `uv run --locked pytest -q --tb=short` 运行 `ese/driver/test_{business,delivery,market,matching,channels,information,global_information,liquidation,macros_view,tick,parallel}.py`，304 项通过。另运行 `test_{c4_business,c4_delivery,c4_rejections,units_callbacks,compiler}.py`，133 项通过。`uv run --locked python tools/check_docs.py` 检查 62 份 Markdown、1,838 个链接、33 张 SVG、10 页 45 个代码块，均通过。

**改后专项。** 重新执行两份清单的 Rust 测试、`uv sync --locked --reinstall-package ese-kernel`。内核 145 项、原生宿主 127 项通过。改前第一组 Python 测试加 `test_information_noise.py`，323 项通过。日志与用时见本机 `tmp/bank-c5/`。

| 批次 | 专项证据及交接 |
|---|---|
| D1a–d | `runtime/business/tests.rs` 核对债权转让、远期排除、旧欠薪和新工资、先收后付。`test_business.py` 验拒绝旧签名与回调失效。`test_units_callbacks.py` 以 17、42 两笔对照默认偿债与自定义实付，实际值与存储整数在两种内核模式下分别双向续跑，违约额均为 5000，违约 ID 分别为 42、17 |
| D2a–d | `test_delivery.py`、`test_c4_delivery.py`、`test_units_callbacks.py`。另有 17 张挂单及 32 张未到期单时，两批分别交付 42、17 和 52、51，p=2 的 200、1250 对应 2、12.5。净款合计 9000，两种内核模式的两端存档、交付流水一致。跨批、漏项、重复、额外 ID 与改写均失败 |
| C5a–d | `test_compiler.py` 中种子 42 的循环和 `sum([1, 2])` 均生产 3 批。生成器、字典推导、未映射排序和动态导入在构建期定位。除零在第 1 轮 P2.1 失败。esey 可按[构建诊断](../../design/compiler/compiler.md#首版自动转译范围)映射输入位置，适配后的 Y13 由 esey 验收 |
| MQ1a–c | `test_market.py` 分别以 40、41、100 验拒绝后不重配、整批超量拒绝、首对拒价后全量匹配。对照 [esey 提交拟成交](../../../../esey/docs/syntax.md#提交拟成交)与 [Scarf](../../../../research/scarf/SPEC.md)，未改变算法、参数或结果。Release 实测百万挂单仅一对参与，复核只登记 2 张单，1 次分配共 192 B，单次探测 6.4 µs |

**过程差异。** 首次原生构建未将成交单字段向量转换为只读共享切片，修正后通过。D1b 首次测试直接查询已清零的稀疏现金账格，改为同时核对账格移除和发布现金为零。`pytest -v --tb=short` 对 `test_{compiler,units_callbacks,c4_delivery,c4_business,c4_rejections,c4_information,c4,documentation}.py` 运行 188 项，187 项通过，C5 的一项语法错误被标为模块级，修正对缩进标记的处理后用 `test_compiler.py -k "parse_error or source_diagnostics"` 复测 8 项均通过。专项峰值 3,092,480,000 B。交接样例为 `车间.py:4:12: 不支持动态导入 __import__ [produce]`。

**完整独立验收（2026-12-30，本机时间）。** 临时索引 `cf3027e59eda3008`，相对改前快照涉及 60 个文件。首次按 HEAD 检查空白时发现 `esey/docs/prototypes.md` 原有末尾空行，对照基线确认该文件未修改。以本批改前快照为基准执行 `git diff --cached --check` 通过。依次运行 `uv run --locked python -B tools/verify_delivery.py --inventory-only` 和 `uv run --locked python -B tools/verify_delivery.py`。完整验收用时 2,305.52 秒，进程树峰值 2,867,654,656 B。

- 新环境导入位置核对通过。内核 Debug 145 项、原生宿主 Debug 127 项、Python 1,646 项全部通过，含上次失败的诊断用例。内核 Release 153 项全部通过，含 9 项默认忽略的专项。
- 热替换、原生各 10 万次审批，5 万对默认报价，双端 Debug 与 Release 输出检查均通过。文档检查覆盖 62 份 Markdown、1,874 个链接、33 张 SVG、10 页 47 个示例块。四个官方模板只读核对与 `--write --html` 复算均一致。
- 373 个导出文件在验收前后逐一比对未变。验收后仅回填本任务单。RC1 仅整理设计和预期用例，不计入本次实现验收。R6 未启动。

## C6 原生策略转译

- [x] **C6.0 默认构建 Release。** [构建入口](../../../ese/compiler/__init__.py)和两端实验接口仅在显式 `debug=True` 时选 Debug。同目录切换、离线重试、默认和显式输出、两档存档一致性已通过专项验证。保留第 2 场的 ESE 源码供第 5 场核验。
- [x] **C6.1 建立 Release 对照。** 按[编译手册](../../compiler.md)用 `build_native` 留存优化前的 Release 转译程序。两版显式统一摘要、报告和流水开关，记录命令、程序路径、编译参数、版本及指纹，构建、载入和逐轮执行分开计量。[R6.1 第 1、2 场](PLAN-R6-R7.md#r6-执行记录)运行手写 Rust 的 Release 程序，不能用作转译前基线。
- [x] **C6.2 编译时确定类型和参数。** [转译器](../../../ese/compiler/translate.py)对已绑定的内部调用直接传参，省去参数个数复查。形参和所有路径均已赋值的局部变量免查未赋值。确定为整数的运算直接用带溢出检查的 Rust 整数运算。保留实参求值顺序、负数整除和取余、短路及源码定位。动态入口和无法证明类型或赋值的分支保留检查。
- [x] **C6.3 直接生成指令和成交单。** 编译时绑定已知队列、字段、单位及目标整数类型。固定字段的 [计划](../../../ese/native/src/plan.rs)和 [拟成交](../../../ese/native/src/policy.rs)直接构造 `Instruction`、`Fill`，同一 ID 只解析一次，省去字段名复制、建表和反向解析。动态映射仍按[两端契约](../../design/interfaces.md#21-两端类型与校验)核对缺项、重复、未知字段和类型。
- [x] **C6.4 按需取主体数据。** 编译时分析直接读取及可追踪的辅助函数，把所需字段传到[决策取数](../../../kernel/src/runtime/decision.rs)和[主体视图](../../../ese/native/src/views.rs)。仅使用 ID 和库存时，核对未构造无关订单、债务和生产资料。动态访问保留完整授权视图。
- [x] **C6.5 载入时换算常量。** 依[单位规则](../../design/units.md#21-策略与数值类型)，按运行模式、世界精度和字段单位预计算倍率及可确定的定点常量。换世界、读档或编辑精度时更新，未执行分支不得提前报错。运行中同单位同精度的原样传递和可精确比较的值直接用存储整数。动态标的按实际单位选择，保留精确中间结果、浮点语义和写入时一次舍入。
- [x] **C6.6 回归与联合验收。** 先用 ESE 独立验收，再与 [P8](../../../../esey/docs/PLAN.md#p8-编译策略适配) 联验。按下表核对生成代码、运行计数和双端结果，复验受影响的 [C0–C4](../../design/compiler/compiler-acceptance.md)、C5、U1、RC1。按[仓库限额](../../../../AISTART.md#3-构建与验证)在干净副本复验，记录证据与未覆盖项。

### C6.0 专项记录

2027-01-01，Windows x64、CPython 3.12.11，逐条使用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8`。改前长临时路径导致链接器 LNK1104，改用 `build/strategy-profile/tmp` 后编译测试 56 项通过。两产品同名测试文件需分开收集。改后 `-m pytest -p no:cacheprovider -v --tb=short ese/driver/test_compiler.py ese/driver/test_experiment.py` 65 项通过，[esey P8.0](../../../../esey/docs/PLAN.md#p8-编译策略适配) 4 项通过。`tools/check_output_modes.py` 验过热替换和原生两种构建的 0、2 轮输出。第 2 场 132 份 Python 源文件按原指纹归档，单场入口和对照 12 项通过，200、5,000 主体各 3 轮一致。未启动正式场。

临时索引 `b91a884f3a079a5a` 导出 446 份文件，文档链接通过。工作区离线缓存缺 Pygments 2.21.0，改用本机锁定版本缓存。完整独立验收另计，日志在 `build/strategy-profile/delivery-cache.log`，未计入专项结论。

### C6 验收记录

**基线。** Windows x64，CPython 3.12.11、uv 0.8.22、maturin 1.16.0、pytest 9.2.0、Rust 1.87.0。临时 Git 索引包含工作区改动，独立导出到 `build/c6/pre`。使用 `python -B tools/limited_run.py` 串行启动各命令，日志和工程在 `build/c6/`。工作区离线缓存缺 maturin 轮子，改用本机 uv 缓存，`uv sync --locked` 通过。改前用副本解释器跑 `pytest -q --tb=short`，覆盖 `ese/driver/test_compiler.py`、`test_units_runtime.py`、`test_c4_market.py` 和 `test_native.py::test_native_subject_fields_and_dynamic_access`，92 项通过，226.95 秒，峰值 1,612,238,848 B。

**专项。** `cargo test --locked --manifest-path ese/ese/native/Cargo.toml --lib -- --nocapture` 首轮 141 项通过，10 项默认忽略。内核另跑 `selected_subject -- --nocapture`。同一夹具仅读 ID、ID 与账本、完整授权视图的取数分配依次为 0、2 次共 352 B、9 次共 784 B。主体取数未访问被排除的索引。编译器和生成代码首轮 78 项通过。追加检查发现显式 `kernel.fixed` 的备用表达式仍重复生成字面量，改为只在未命中时读取同一槽的原值。

**专项复验。** 改前索引 `2a769fde071432ac` 导出 446 份文件。改后覆盖 [C6.2](../../../tests/compiler/test_compiler_flow.py)、[C6.3](../../../tests/compiler/test_c6_direct.py)、[C6.4](../../../tests/compiler/test_compiler_demand.py) 和 [C6.5](../../../tests/compiler/test_compiler_units.py)。原测试在无成交的第 2 轮读取已不存在的行情，改用第 5 轮前不变的现金余额区分模式。实际金额作为映射键时，查询和更新改用与成员测试相同的比较。测试用独立表达式 `5 / 2` 构造等值键，避免混入常量生成计数。两种精度、存储整数、暂停编辑、读档续跑、未执行分支及失败轮不落盘均通过。`tools/check_c4_parallel.py` 观测到两次回调重叠执行，变序后报告和存档一致，指纹 `0ac616778b065d16`。`tools/check_compiler_numeric.py --linux off` 在 Windows Debug、Release 各检验 44 行、109 个浮点数及 22 个整数，逐位相同。

**C6.1、6 转译对照。** 使用[对照命令](../../../../tools/README.md#c6-原生转译对照)，三次参数分别为 `build build/c6/old build/c6/pre`、`build build/c6/post .`、`compare build/c6/final-pair build/c6/old build/c6/post`。两版均为 `build_native(debug=False)`、未设置 `RUSTFLAGS`。各自的 `program/target/release/ese_strategy.exe` 和 `build.json` 保存在对应构建目录。表内指纹为 SHA-256 前 16 位，策略 `4ab43641a23cc63c`、Cargo.lock `aab096820000c400`、初态 `48026676e36ef27d` 一致。

| Release 程序 | 构建秒 | 载入 μs | 首轮 μs | 后续轮 μs | 峰值工作集 B | 字段数 | 定点编码次数 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 改前 `7839687a28de4e6a` | 74.130 | 965.7 | 1,193.0 | 347.0 | 6,811,648 | 240 | 96 |
| 改后 `11770a619be36fe5` | 129.775 | 1,014.9 | 793.5 | 319.6 | 6,701,056 | 48 | 4 |

种子 42，精度 2。第 0 组开摘要、报告、流水，12 轮每轮按原价 250 成交 100，逐轮结果与热替换一致。第 1–5 组按旧、新交替运行，关闭三项输出。所有存档与热替换逐字节一致，末态 `6e609d5f83040131`。载入和首轮取 5 次中位数，后续取 55 轮中位数，内存取 5 次峰值中的最大值。计数为单次 12 轮合计，改后 4 次换算均在载入时完成。见 `build/c6/final-pair/summary.json` 和逐次记录。构建和载入耗时有所增加，单次构建和小样例计时不作为速度承诺。

**验证资源。** 最初按旧限额串行验收，索引 `1f5a462fa7731382` 的驱动回归执行到 32% 时按要求停止，不计入通过数。更新[监护规则](../../../../tools/README.md#进程树限额)后，运行 `-m unittest tools.test_limited_run`，8 项通过。另以模拟边界读数验证真实子进程随 Job 退出。对两份导出目录独立验收，设置 `ESE_PYTEST_WORKERS=2`，各组按模块拆分并逐项核对收集和执行的用例 ID。按内存余量提前编译后续 Cargo 测试和 Debug 轮子，不修改交付文件。首次找不到 `maturin`，重试用副本中的可执行文件绝对路径。见 `build/c6/reserve2.log`、`reserve-real.log`、`warm2.log`。

**U1、RC1。** [单位专项](../../../../tools/benchmarks/bench_units.py)七组通过。整数、债务和双字段读取各 10,000 次，存储整数和实际值分别关闭报告或按行写出，均运行 10 轮，末态 `a39bbe4484723a1b`。报告分别写出 0 行和 10 行。另验暂停、精度编辑、恢复和模式切换。见 `build/c6/unit-*.log`。

**C6.6 独立验收。** 2027-01-01，临时索引 `bc1f444c1e5acfc7`。经监护入口用工作区 Python 依次执行 `-B -X utf8 tools/verify_delivery.py --inventory-only` 和 `-B -X utf8 tools/verify_delivery.py`。ESE 基础安装未引入 esey。内核 Debug 147 项、原生宿主 Debug 141 项通过，默认忽略 9、10 项。驱动 94 个模块各半并行，875 项和 873 项分别用时 1,497.83、1,953.49 秒。共 1,748 项全部通过，逐项核对无重复和遗漏。

内核 Release 含默认忽略的专项共 155 项通过，另验原生十万笔审批、Python 默认报价与审批、两端两档输出、10 页 50 个代码块及 M8 四套模板表图和离线页面。455 个文件验后逐字节一致。完整运行 3,774.30 秒，进程树提交峰值 2,769,637,376 B，系统可用物理内存最低 526,360,576 B。见 `build/c6/e-inventory.log` 和 `e-full.log`。

**联合结论。** [esey P8](../../../../esey/docs/PLAN.md#p8-验收记录) 与 ESE 的独立副本并行验收，两个索引只在根目录工具和说明上有差异，产品文件完全一致。框架 184 项通过。ESE 驱动全量通过后，在同一干净副本中用副本解释器、`PYTHONPATH=esey/src` 对 `esey/tests/test_compiled.py`、`test_experiment.py` 和 `test_outputs.py` 执行 `pytest -p no:cacheprovider -vv --tb=short -k "y12 or y21 or source_locations or native_actual_values or expression_preserves_production or native_runtime_error_keeps_stage"`。首轮 27 项通过，2 项在创建测试硬链接时被沙箱以 WinError 5 拒绝。允许在隔离目录创建硬链接后，单独重跑 `test_y12_protect_outputs_and_snapshot_links` 两端均通过。合计 29 项，保留原断言。见 `build/c6/c6-link.log`、`c6-links-retry.log`。确认按需取数、单价求值一次、区间求值顺序、成交交货、输出保护及报错位置符合约定。
