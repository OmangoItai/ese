# 验证工具与本地产物

先按[快速开始](../ese/docs/quickstart.md#准备环境)准备 Python 3.12+、uv、Rust 与平台链接器。完整测试需要 Git 命令行，索引隔离测试会在临时目录创建本地仓库。门禁及[原生扩展示例](../ese/docs/compiler.md#c2-原生扩展)还需要 Clang 和 `llvm-ar`。以下命令均从仓库根目录运行。

## 进程树限额

常规构建、验证和测试须为全机保留[至少 500 MB 可用物理内存](../AISTART.md#3-构建与验证)。以下各节列的是工具本身的调用。Windows 下在每条命令前加 `python tools/limited_run.py`。下面的命令运行整批门禁。

```powershell
python tools/limited_run.py uv run --locked python tools/run_gates.py
```

[启动器](limited_run.py)先将自身加入 Windows Job。启动子进程前、每次等待 50 ms 超时后和子进程退出时，用 `GlobalMemoryStatusEx` 读取全机可用物理内存。可用量 ≤ 500,000,000 B 或读取失败时，拒绝启动或终止本次进程树，命令以失败退出。退出时打印观测到的最小可用量 `min_available_bytes` 和进程树提交峰值 `peak_job_bytes`。峰值仅供记录。其他平台使用等效的监护方式。

并行前估算各任务合计峰值，给采样间隔内的突发分配留出余量。监护程序只能在采样时检测触线。独立任务可并行，每个启动器监测同一个全机可用量，并分别管理自己的子进程。共享虚拟环境的安装、复用同一可写工程的编译和有前后依赖的验收仍依次运行。测试分组要隔离临时目录、生成工程和输出路径。

## 平时检查

在 PowerShell 中设置 `$env:ESE_PYTEST_WORKERS="2"` 可让整批门禁和独立验收中的 ESE 驱动回归并行。默认值 `1` 表示串行。并行时先收集全部测试，按模块分到两个进程，各自使用独立的临时目录和生成工程。两组结束时逐一比对用例 ID，任一失败、重复或遗漏都使门禁失败。不改变内核测试、扩展重建和后续专项的顺序。可用 `python tools/limited_run.py python -B -m unittest tools.test_limited_run` 检查监护边界。

| 目的 | 命令与范围 |
|---|---|
| 跑整批门禁 | `uv run --locked python tools/run_gates.py` 依次执行内核 Rust 测试、uv 重建本地扩展、驱动 pytest。Cargo 与 uv 都使用锁文件 |
| 同步首页中文 | 修改 [README.zh-CN.md](../README.zh-CN.md) 后运行 `uv run --locked python tools/check_docs.py --sync-readme`，只更新[首页](../README.md)的中文折叠区。英文直接在首页维护。两种语言的示例分别从各自的源文件运行 |
| 仅查文档引用 | `uv run --locked python tools/check_docs.py --links` 扫描根目录、`ese/docs/`、`esey/docs/`、`research/` 和 `tools/`。校验首页语言切换结构、中文正文一致性、Markdown 相对路径、页内标题、显式锚点、图片和 SVG 结构，不请求外部网站 |
| 仅跑一篇 | `uv run --locked python tools/check_docs.py --examples ese/docs/quickstart.md`。可列多篇。省略文件名时运行全部示例 |
| 查引用并跑示例 | `uv run --locked python tools/check_docs.py`。逐篇在独立临时目录顺序执行 Python 代码块，编译手册的 C 代码写为 `scale.c` 供同篇调用。命令行说明与文本输出不会当作 Python 执行 |
| 核对四项经济学实验 | 按[研究首页](../research/README.md#在本地运行)选择命令。每次运行均在 `reports/` 下新建目录并与随附结果比较 |
| 独立复算 Scarf | `python -S -m research.scarf.audit` 从初始账和种子复算 39 场。另可加上 esey 运行目录检查逐轮报价和流水。预实验、重放和重绘见[复算方法](../research/scarf/SUMMARY.md#复算方法) |
| 只读复算社会模板 | `uv run --locked python research/loader/reproduce.py`。参数与产物见[研究目录](../research/README.md) |

## 从 Git 索引独立验收

在包含本次交付的检出目录运行。先用 `git status --short` 和 `git diff --cached --stat` 确认索引内容。工具只读取索引，不会暂存、提交或推送。未纳入索引的新增文件和工作树改动不会进入副本。首次构建需要能取得锁定的依赖。

```bash
uv run --locked python tools/verify_delivery.py --inventory-only
uv run --locked python tools/verify_delivery.py
```

第一条只导出并检查文件和链接。第二条包含同样的检查，再执行以下步骤。

1. 用 `git checkout-index` 导出全部索引文件到空的系统临时目录，不带 `.git`。核对导出集合、必要文件、锁、夹具、基准、正式研究图和本地产物边界。[必要文件清单](verify_delivery.py)包含四项经典实验的规格、报告、程序、测试、参考表和插图。清单检查只核对交付材料，运行研究用上表的命令。
2. 清除指向工作树的虚拟环境、模块搜索路径、构建目录和临时 Git 索引设置。在副本内执行 `uv sync --locked`，用 `python -I` 核对 `ese.loader`、`ese.compiler` 与 `driver.tick_runner` 来自副本，内核扩展来自新环境，基础安装不含 esey。uv 和 Cargo 可复用下载缓存。
3. 跑整批门禁和原生宿主单测。串行运行内核 Release 全部单测（含默认忽略的专项）、原生审批专项、Python 默认报价与审批专项，再核对两端构建默认值。计时只作观察。
4. 运行全部示例，只读复算，再在副本中用 `--write --html` 复核输出并检查四份离线 HTML。逐文件比对交付文件的 SHA-256。任一步失败时以非零状态退出，结束时清理本次的临时副本。

测试命令、版本与实际结果见[迁移验收记录](../ese/docs/PLAN.md#迁移验收记录)及 [R4.1 验收记录](../ese/docs/design/history/PLAN-R4.1.md#r41-验收记录)。工程验收范围见[设计索引](../ese/docs/design/README.md)。

## R4.1 专项

先执行常规门禁。下列专项分别运行，计时段关闭哈希、详细报告和日志。第一条只运行默认忽略项，改为 `--include-ignored` 可同时核对 Release 的常规断言。

```powershell
python tools/limited_run.py cargo test --lib --locked --release --manifest-path ese/kernel/Cargo.toml -- --ignored --nocapture --test-threads=1
python tools/limited_run.py cargo test --lib --locked --release --manifest-path ese/ese/native/Cargo.toml native_admit_100k -- --ignored --nocapture --test-threads=1
python tools/limited_run.py uv run --locked python ese/driver/test_market.py
python tools/limited_run.py uv run --locked python ese/driver/test_execution.py
```

另用 `python tools/limited_run.py uv run --locked python tools/check_output_modes.py` [核对输出](check_output_modes.py)。从 uv 安装的 Release 扩展开始，在隔离环境加载 maturin 构建的 Debug 轮子，再编译同一原生策略的两个版本。分别核对零轮和两轮的默认结果、显式开关及流式报告。工作环境中的扩展不变。

## 辅助程序

- [gen_world.py](gen_world.py) 生成调试世界。指定新路径，例如 `uv run --locked python tools/gen_world.py --out build/probe.bin`，避免覆盖已有世界。
- [bench_loader.py](bench_loader.py) 在独立进程测量装载。小型案例可用 `uv run --locked python tools/bench_loader.py --case small`，不指定 `--out` 时使用临时文件。大规模案例另行评估资源。
- [bench_units.py](bench_units.py) 复测 [U1g](../ese/docs/design/ACCEPTANCE.md#u1-实际值访问)。运行 `uv run --locked python tools/bench_units.py integer`，再依次换为 `debt`、`both`、`storage-quiet`、`storage-stream`、`actual-quiet`、`actual-stream`。前三项各查已解码的市场首轮档 10,000 次，计时不含解码。后四项各从初态运行 10 轮，计时含报告写出，不含建世界和末态核验。每项输出总纳秒数及进程峰值驻留字节数。每次使用独立进程，遵守上方进程树限额。
- [四项研究验收](verify_research.py)按[研究计划](../ese/docs/PLAN.md#r7-研究验收)核对结果表和插图，量测完整实验成本。
- [check_c4_parallel.py](check_c4_parallel.py) 用 `uv run --locked python tools/check_c4_parallel.py` 检查原生回调并发与结果一致性。
- [check_loader_math.py](check_loader_math.py) 用 `uv run --no-project --with gmpy2==2.3.2 python tools/check_loader_math.py` 对照 MPFR 夹具与扩展向量。加 `--write` 会更新夹具，仅复算时不要加。
- [check_compiler_numeric.py](check_compiler_numeric.py) 在 Windows 用 `uv run --locked python -B tools/check_compiler_numeric.py --linux off` 逐位比较调试与发布构建，产物进入 `build/cross-check/`。可另选 Docker 或 WSL 核对 Linux 结果。

## C6 原生转译对照

准备改前和改后两份源码根目录。每条命令前加[进程树限额](#进程树限额)，输出目录须不存在。下例将旧索引导出到 `build/c6/pre`，取当前工作树作新版。构建工具只在各自的副本内插入相同的计时与计数代码。

```powershell
uv run --locked python tools/bench_compiler.py build build/c6/old build/c6/pre
uv run --locked python tools/bench_compiler.py build build/c6/new .
uv run --locked python tools/bench_compiler.py compare build/c6/pair build/c6/old build/c6/new
```

[对照程序](bench_compiler.py)以 `build_native(..., debug=False)` 构建两份 Release 程序。各自的 `build.json` 记录构建时间、程序路径、构建配置与 SHA-256。按[C6 夹具](../ese/docs/design/compiler/compiler-acceptance.md#5-原生策略转译优化)先用热替换生成参考结果。第 0 组打开摘要、报告和流水核对两版，其后五组按相同顺序交替关闭三项输出运行。每次都另存并校验末态。

`<组号>-<程序序号>.json` 记录命令、载入纳秒数、从轮前到业务推进返回的各轮纳秒数、主体视图实际构造的顶层字段总数、定点写入编码总数（含载入时的预计算）及 Windows 子进程峰值工作集。载入从输出路径检查后计到首轮循环前，含载入世界、输出初始化和常量准备。峰值包含末态写出。计时含两版相同的观测开销，短样例不用于外推大型世界。

<a id="r6-压测和研究复验"></a>

## R6 压测与 R7 研究验收

R6.1 的规模、入口、逐轮记录、停止条件和验收标准见 [ESE 压测计划](../ese/docs/PLAN.md#r61-压测方案与验收标准)。[三场程序](r6_batch.py)按 A、B、C 顺序串行执行，每场从新世界开始，由[独立监护程序](r6_watch.py)监护整场进程树。旧六场队列和原单场正式入口停用。

| 顺序 | 入口 | 目标 tick | 正式场目录 |
|---|---|---:|---|
| A | 500 万主体 Rust | 365 | `reports/r6-batch/rust/5000000/` |
| B | 50 万主体 Rust | 3,650 | `reports/r6-batch/rust/500000/` |
| C | 50 万主体 [esey 热替换](r6_esey.py) | 3,650 | `reports/r6-batch/esey/500000/` |

**对照版本。** 保留原第 2 场 `reports/r6-1/rust/500000/`、`build/r6/venv/`、`build/r6/reference/ese/` 和原版程序。[定轮构建](r6_build_bounded.py)从 `build/r6-p32/before.zip` 读取原场内核，逐文件对照原场 `start.json` 核验指纹，仅在 Rust 测试宿主增加 `--ticks`，在 `build/r6-bounded/` 独立构建 Release 程序。C 沿用原场同版 Release 扩展，启动前核验扩展、ESE Python 文件与锁文件。[逐主体决策和自定义撮合](r6_esey_policy.py)通过实际值接口挂到同一次 `Experiment.run`。保留本轮构建、脚本、解释器及 esey 指纹，指纹不符时停止。旧场轮数和性能数据仅供追溯。

**验收。** 在仓库根目录串行执行，输出目录需尚不存在。两档各跑 Rust 和 esey 各 2 轮，核对定轮停止、共同满载轮及末账。200 主体 esey 场将[资源预警](../ese/docs/design/loader/loader.md#32-资源模型与预警)门槛降至 1 B，检验载入和引擎启动两次确认。5,000 主体和正式场沿用默认门槛。构建、工具验证及研究复验均遵守[进程树限额](#进程树限额)。

```powershell
python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 tools/r6_build_bounded.py
python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 -m unittest discover -s tools -p "test_r6_*.py" -v
python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 tools/r6_batch.py --smoke 200 --confirm-large --output reports/r6-batch-check/200
python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 tools/r6_batch.py --smoke 5000 --confirm-large --output reports/r6-batch-check/5000
```

**正式三场。** 收到本轮启动通知后只执行一次 `.venv/Scripts/python.exe -B -X utf8 tools/r6_batch.py --formal --confirm-large --output reports/r6-batch`。达到目标轮数后核账退出。监护程序从建世界前开始采样，系统可用物理内存 ≤ 500 MiB 时立即终止该场进程树，保存记录后继续下一场。采样失败或间隔超过 0.2 s 也停止该场。提前停止按实际完整轮数记录，不能标为通过。

**本轮并行调整。** B 运行期间用户要求并行尝试 C，已用[并行入口](parallel_r6.py)接管 C。批次根目录的 `STOP` 用于取消原队列对 C 的重复调度，保留该文件。B 的保护线仍为 500 MiB，C 单独按 1 GiB 提前停止。并行安排见 `parallel.json`，原队列的 `result.json` 仅含 A、B，三场汇总见 `parallel-result.json`。并行数据不能反映独占运行的速度比。

**查看和停止。** `batch.json` 记录原监护进程号及三场目标。每场结束后在批次目录写 `scene-1.json`、`scene-2.json` 或 `scene-3.json`。以 B 为例，用 `python -B tools/r6_report.py reports/r6-batch/rust/500000 --progress` 只读进度。要单独叫停 B，用 `New-Item -ItemType File -Path reports/r6-batch/rust/500000/STOP`，在下一轮开始前核账并退出。查看或停止 C 时将路径中的 `rust` 换为 `esey`。两场分别控制，直接中断监护进程可能来不及核账。

**留证。** 每场目录为 `<输出根目录>/<esey 或 rust>/<N>/`。初态、启动、阶段及逐轮证据分别在 `initial.bin`、`start.json`、`stages.jsonl` 和 `ticks.jsonl`。esey 的 `ready.json` 单列启动耗时。从进入 P0 计到 `State.advance` 返回，沿用原场[提交后核验](../ese/kernel/examples/r6/record.rs)。正常收尾写 `end.json`，监护程序独立写 `watch.json`。[汇总工具](r6_report.py)生成 `summary.json` 和 `curves.svg`。[同档对照](r6_compare.py)将本轮 B、C 共同的连续满载轮写入 esey 目录的 `compare.json`，保留两场各自的峰值和停止原因。未单测启动耗时的场次该项留空。原始数据保留在本机。

[研究核验工具](verify_research.py)默认从索引副本检查随附指标。加 `--run` 后在副本中选装 esey，运行列昂惕夫静态求解和三项 Rust Release 实验，独立复算指标、比对图表，逐列核对 Git 提交 `91e8e78de4b6` 的历史表，再对照当前随附表。需要本机可读该提交。只将蛛网流水目录前缀从 `hot/` 对应到 `compiled/`。零智能拍卖默认使用两个工作进程，`--workers 1` 可串行。各实验单独计时，输出在 `reports/r7-*`。Windows 同时记录进程树提交峰值。

```powershell
python tools/limited_run.py python -B tools/verify_research.py
python tools/limited_run.py python -B tools/verify_research.py --run
```

已有四项结果时，传 `--check-output <结果根目录>` 可跳过实验运行，只核对历史表、图和原始记录。目录下应有 `leontief/`、`cobweb/`、`zi/`、`scarf/`。用 `python -B -m unittest tools.test_verify_research` 检查错行、缺行、重复、篡改值和流水路径。研究专项在选装环境执行 `uv run --locked --extra esey python -B -m pytest -q research`。

## 工作目录

| 内容 | 存放位置与处理 |
|---|---|
| 需随项目交付 | 代码、测试、夹具、`uv.lock`、两份 `Cargo.lock`、基准程序、设计向量、文档和 `research/` 正式图表与脚本 |
| 构建缓存 | `.venv/`、`target/`、`__pycache__/`、`.pytest_cache/` 可由依赖和测试重建 |
| 本地实验 | `build/` 下的生成工程、`worlds/`、`snapshots/`、`logs/`、`reports/`、`tmp/`。文件可能含唯一数据，清理前核对来源与可恢复性 |
| 实验案例 | `research/` 保留报告、实验与核对代码、参考结果和正文插图。原始流水和本次生成的图表留在 `reports/`。用 `git check-ignore -v 路径` 核对误忽略，单独检查可复算性 |

[忽略规则](../.gitignore)只决定 Git 默认收录范围。临时工程每次使用单独子目录，避免覆盖其他实验。仅对已确认可重建的产物做定向清理。
