# 验证工具与本地产物

先按[快速开始](../docs/quickstart.md#准备环境)准备 Python 3.12+、uv、Rust 与平台链接器。完整测试需要 Git 命令行，索引隔离测试会在临时目录创建本地仓库。门禁及[原生扩展示例](../docs/compiler.md#c2-原生扩展)还需要 Clang 和 `llvm-ar`。以下命令均从仓库根目录运行。

## 进程树限额

同时运行的构建、验证、测试及其子进程合计受 [4 GB 硬上限](../docs/PLAN.md)约束。以下各节列的是工具本身的调用。Windows 下在每条命令前加 `python tools/limited_run.py`，上一条退出后再运行下一条。下面的命令运行整批门禁。

```powershell
python tools/limited_run.py uv run --locked python tools/run_gates.py
```

[启动器](limited_run.py)先将自身加入 Windows Job，再启动子进程。整棵进程树使用同一份 34 亿字节提交限额，达到 33 亿时停止。退出时打印 `peak_job_bytes`。无法设置限额时不会启动目标命令。多次独立启动的 Job 不共享限额，不能据此并行运行多条命令。其他平台应使用等效的进程树硬限额。

## 平时检查

| 目的 | 命令与范围 |
|---|---|
| 跑整批门禁 | `uv run --locked python tools/run_gates.py` 依次执行内核 Rust 测试、uv 重建本地扩展、驱动 pytest。Cargo 与 uv 都使用锁文件 |
| 同步首页中文 | 修改 [README.zh-CN.md](../README.zh-CN.md) 后运行 `uv run --locked python tools/check_docs.py --sync-readme`，只更新[首页](../README.md)的中文折叠区。英文直接在首页维护。两种语言的示例分别从各自的源文件运行 |
| 仅查文档引用 | `uv run --locked python tools/check_docs.py --links` 校验首页语言切换结构、中文正文一致性、Markdown 相对路径、页内标题、显式锚点、图片和 SVG 结构，不请求外部网站 |
| 仅跑一篇 | `uv run --locked python tools/check_docs.py --examples docs/quickstart.md`。可列多篇。省略文件名时运行全部示例 |
| 查引用并跑示例 | `uv run --locked python tools/check_docs.py`。逐篇在独立临时目录顺序执行 Python 代码块，编译手册的 C 代码写为 `scale.c` 供同篇调用。命令行说明与文本输出不会当作 Python 执行 |
| 核对四项经济学实验 | 按[研究首页](../research/README.md#在本地运行)选择命令。每次运行均在 `reports/` 下新建目录并与随附结果比较 |
| 独立复算 Scarf | `python -S -m research.scarf.audit` 从初始账和种子复算 39 场。另可加上 ESE 运行目录检查逐轮报价和流水。预实验、重放和重绘见[复算方法](../research/scarf/SUMMARY.md#复算方法) |
| 只读复算社会模板 | `uv run --locked python research/loader/reproduce.py`。参数与产物见[研究目录](../research/README.md) |

## 从 Git 索引独立验收

在包含本次交付的检出目录运行。先用 `git status --short` 和 `git diff --cached --stat` 确认索引内容。工具只读取索引，不会暂存、提交或推送。未纳入索引的新增文件和工作树改动不会进入副本。首次构建需要能取得锁定的依赖。

```bash
uv run --locked python tools/verify_delivery.py --inventory-only
uv run --locked python tools/verify_delivery.py
```

第一条只导出并检查文件和链接。第二条包含同样的检查，再执行以下步骤。

1. 用 `git checkout-index` 导出全部索引文件到空的系统临时目录，不带 `.git`。核对导出集合、必要文件、锁、夹具、基准、正式研究图和本地产物边界。[必要文件清单](verify_delivery.py)包含四项经典实验的规格、报告、程序、测试、参考表和插图。清单检查只核对交付材料，运行研究用上表的命令。
2. 清除指向工作树的虚拟环境、模块搜索路径与构建目录设置。在副本内执行 `uv sync --locked`，确认 Python 和扩展都来自新建环境。uv 和 Cargo 可复用下载缓存。
3. 跑整批门禁和原生宿主单测。串行运行内核 Release 全部单测（含默认忽略的专项）、原生审批专项、Python 默认报价与审批专项，再核对两端构建默认值。计时只作观察。
4. 运行全部示例，只读复算，再在副本中用 `--write --html` 复核输出并检查四份离线 HTML。逐文件比对交付文件的 SHA-256。任一步失败时以非零状态退出，结束时清理本次的临时副本。

测试命令、版本与实际结果见[任务单](../docs/PLAN.md#历史记录)及 [R4.1 验收记录](../docs/design/history/PLAN-R4.1.md#r41-验收记录)。工程验收范围见[设计索引](../docs/design/README.md)。

## R4.1 专项

先执行常规门禁。下列专项分别运行，计时段关闭哈希、详细报告和日志。第一条只运行默认忽略项，改为 `--include-ignored` 可同时核对 Release 的常规断言。

```powershell
python tools/limited_run.py cargo test --lib --locked --release --manifest-path kernel/Cargo.toml -- --ignored --nocapture --test-threads=1
python tools/limited_run.py cargo test --lib --locked --release --manifest-path ese/native/Cargo.toml native_admit_100k -- --ignored --nocapture --test-threads=1
python tools/limited_run.py uv run --locked python driver/test_market.py
python tools/limited_run.py uv run --locked python driver/test_execution.py
```

另用 `python tools/limited_run.py uv run --locked python tools/check_output_modes.py` [核对输出](check_output_modes.py)。从 uv 安装的 Release 扩展开始，在隔离环境加载 maturin 构建的 Debug 轮子，再编译同一原生策略的两个版本。分别核对零轮和两轮的默认结果、显式开关及流式报告。工作环境中的扩展不变。

## 辅助程序

- [gen_world.py](gen_world.py) 生成调试世界。指定新路径，例如 `uv run --locked python tools/gen_world.py --out build/probe.bin`，避免覆盖已有世界。
- [bench_loader.py](bench_loader.py) 在独立进程测量装载。小型案例可用 `uv run --locked python tools/bench_loader.py --case small`，不指定 `--out` 时使用临时文件。大规模案例另行评估资源。
- [bench_zi.py](bench_zi.py) 单独对照市场 D、ZI-C、种子 1。运行 `uv run --locked python tools/bench_zi.py reports/zi/bench-new`，目标目录须不存在。需要已缓存的 Cargo 依赖。脚本从[参考成交表](../research/zi/data/trades.csv)还原预期交收流水，分别测量原生构建、原生运行和 Python 运行耗时。两种运行方式各执行 224,429 轮。
- [check_c4_parallel.py](check_c4_parallel.py) 用 `uv run --locked python tools/check_c4_parallel.py` 检查原生回调并发与结果一致性。
- [check_loader_math.py](check_loader_math.py) 用 `uv run --no-project --with gmpy2==2.3.2 python tools/check_loader_math.py` 对照 MPFR 夹具与扩展向量。加 `--write` 会更新夹具，仅复算时不要加。
- [check_compiler_numeric.py](check_compiler_numeric.py) 在 Windows 用 `uv run --locked python -B tools/check_compiler_numeric.py --linux off` 逐位比较调试与发布构建，产物进入 `build/cross-check/`。可另选 Docker 或 WSL 核对 Linux 结果。

## 工作目录

| 内容 | 存放位置与处理 |
|---|---|
| 需随项目交付 | 代码、测试、夹具、`uv.lock`、两份 `Cargo.lock`、基准程序、设计向量、文档和 `research/` 正式图表与脚本 |
| 构建缓存 | `.venv/`、`target/`、`__pycache__/`、`.pytest_cache/` 可由依赖和测试重建 |
| 本地实验 | `build/` 下的生成工程、`worlds/`、`snapshots/`、`logs/`、`reports/`、`tmp/`。文件可能含唯一数据，清理前核对来源与可恢复性 |
| 实验案例 | `research/` 保留报告、实验与核对代码、参考结果和正文插图。原始流水和本次生成的图表留在 `reports/`。用 `git check-ignore -v 路径` 核对误忽略，单独检查可复算性 |

[忽略规则](../.gitignore)只决定 Git 默认收录范围。临时工程每次使用单独子目录，避免覆盖其他实验。仅对已确认可重建的产物做定向清理。
