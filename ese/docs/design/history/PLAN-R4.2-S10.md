# 前三项研究评估与 Scarf 交付记录

本页收录 R4.2–R5.3、S1–S10 的已完成任务与验收记录，另附 R4.1 归档入口。命令、路径、版本与数据保留各批验收时的口径。当前安排见 [ESE 任务单](../../PLAN.md#当前待办)。

## 已交付任务

### 第四项经典实验 Scarf

沿用 [R1–R3 的规格、实现和独立验证方法](PLAN-R0-R3.md#已交付任务)。[三组分配](../../../../research/scarf/SPEC.md#22-三组分配)只轮换初始禀赋，保持偏好与商品总量不变。比较逆时针循环、顺时针循环和收敛三种理论预测。各项按[实验规格 §7](../../../../research/scarf/SPEC.md#7-记录复算与交付)核对。

- [x] [S1](../../../../research/scarf/SPEC.md)　区分原模型、真人实验与 ESE 自选参数，写明家庭初始库存、机制、场次、记录和验收标准。
- [x] [S2](../../../../research/scarf/SPEC.md#42-独立核对)　在 `theory.py` 独立求解最优需求、均衡价格和配置，核对三组价格路径。理论计算不依赖 ESE。
- [x] [S3](../../../../research/scarf/SPEC.md#4-试探调价)　在 `scarf.py` 实现三户试探调价。家庭按标签共用策略，按上一轮挂单差额更新试探价，市场不成交。
- [x] [S4](../../../../research/scarf/SPEC.md#5-双向拍卖)　实现 15 户双向拍卖。家庭自主报价，市场只撮合，内核交收。每期重置禀赋，保留价格记忆。
- [x] [S5](../../../../research/scarf/SPEC.md#61-s5-定参)　预实验核对步长、离散误差、拍卖活跃度及跨轮收付款。在正式运行前确定参数与判据。
- [x] [S6](../../../../research/scarf/SPEC.md#23-正式实验矩阵)　按定稿规格运行 39 场。试探调价 3 组 × 3 套初价，双向拍卖 3 组 × 10 个共用种子。预实验另计。每次在 `reports/` 新建目录，分别保留试探报价与净需求、拍卖成交与交收记录。
- [x] [S7](../../../../research/scarf/SPEC.md#62-观察量和方向)　独立复算并补自动化测试。核对试探价变化、各期成交均价、家庭效用、资金和商品守恒及同种子重放。按预定标准报告三组轨迹和偏差，保留未成交及不符合预测的结果。
- [x] [S8](../../../../research/scarf/SPEC.md#7-记录复算与交付)　用 `figures.py` 生成轨迹与偏差图，整理 `data/`、`figures/` 和 `SUMMARY.md`。列明两类实验各自的结果、局限和复算命令，复核图表与原始记录后验收。

### 四项研究汇总与交付

- [x] S9　S8 验收后，更新[研究目录](../../../../research/README.md)、[工程评估](../../../../research/EVALUATION.md)和[工具说明](../../../../tools/README.md)。补齐 Scarf 的结果、复算入口和建模限制，将规格、程序、测试与参考数据纳入[交付清单](../../../../tools/verify_delivery.py)。原有 ZI 计时仍限于实测场景。
- [x] S10　S9 完成后，更新[中文稿](../../../../README.zh-CN.md)和[英文首页](../../../../README.md)，展示四项已核验的结果。按[工具说明](../../../../tools/README.md#平时检查)同步中文正文，核对两种语言的指标、示例、链接和旧标题锚点。

### 已完成的内核优化与前三项研究

- [x] [R4.1](PLAN-R4.1.md#r41-验收记录)　内核优化与文档验收。
- [x] [R4.2](../../../../research/EVALUATION.md#同一场拍卖要跑多久)　在相同场景下比较 Python 热替换与原生编译，分开记录构建和运行耗时。
- [x] [R4.3](../../../../research/EVALUATION.md#策略能编译到哪一步)　列出实验遇到的 NumPy、SciPy 支持缺口、编译限制及影响。
- [x] [R4.4](../../../../research/EVALUATION.md#从模型到策略)　按实验汇总 API 易用性、经济机制缺口和建模困难。
- [x] [R5.1](../../../../research/README.md#三篇论文复现到了哪一步)　汇总三篇复现报告的假设、方法、对照结果、差异与局限。
- [x] [R5.2](../../../../research/README.md#图表参数和复算材料)　整理图表、原始指标、参数、种子、文献及独立复算入口。
- [x] [R5.3](../../../../README.md#three-classic-models-tested-in-ese)　在中英文 README 展示已验证的研究成果和性能数据，注明适用条件和复算方法。

## S9 和 S10 验收记录

- S9 从四项研究的正式表复核两部门 15 项、蛛网主实验 30 笔和干预 6 笔、零智能 48 场 1,261 笔与 Scarf 39 场。按[研究目录](../../../../research/README.md#用标准库独立复算)执行四个独立计算入口。用 `git ls-files --cached --others --exclude-standard` 对照工作树，[交付清单](../../../../tools/verify_delivery.py)的 157 个必要文件存在且非空。四个研究子目录的 53 个交付文件均已列入，包括 14 张图。未暂存工作树，也未执行干净副本复验（现列为 R6.3）。
- 对照[中文](../../../../README.zh-CN.md#四个经典模型的检验结果)和[英文](../../../../README.md#four-classic-models-tested-in-ese)实验区的 16 组链接、原始指标、运行范围和旧标题锚点。两页均限定[原生计时](../../../../research/zi/data/benchmark.json)为市场 D、ZI-C、种子 1。使用 `tools/check_docs.py --sync-readme` 同步中文正文，`--examples README.md README.zh-CN.md` 两页各输出 `6 0 750` 和 `7 750 750`。
- 本批在当前工作树用 `python -B tools/limited_run.py` 串行验收，进程树硬限额 34 亿字节。沙箱内 Rust 测试通过，uv 从 PyPI 获取 maturin 时连接超时（10060）。本机用相同命令 `uv run --locked --no-sync python -u tools/run_gates.py` 重跑，内核 135 项通过、8 项默认忽略，uv 按锁文件重装扩展，Python 1,490 项全部通过，峰值 1,613,848,576 字节。
- 用相同启动方式运行 `tools/check_docs.py`，8 页 37 个代码块通过，峰值 1,534,128,128 字节。只读运行 `research/loader/reproduce.py`，四个官方模板的表格与图一致。更新任务单后复查 55 份 Markdown、1,352 个本地链接、33 张 SVG 与双语首页同步，均通过。

## S6 至 S8 验收记录

沿用 [S2–S5 环境与进程树限额](#s2-至-s5-验收记录)。统计单位为场，重复运行不另计。

- S6 在 `reports/scarf/s6-formal`、S7 在 `reports/scarf/s7-replay` 分别执行 `-u -m research.scarf.scarf --out 目录`。两批均为 9 场试探、30 场拍卖、450 个拍卖期，合计每批 54,000 轮、1,431,000 条报价位置、38,580 笔交收、154,320 条流水。峰值分别为 77,910,016 和 77,275,136 字节。
- 两批分别从初始账和共用种子独立核对每轮挂牌、到达及撮合顺序、两段资产流水、可用现金、余量、均价、到期与期末账。用 `audit.compare(..., logs=True)` 比较清单业务输入、名册、表格和每期原始记录，1,387 份文件一致。额外用标准库 `-m research.scarf.audit` 从输入重建全部六张正式表。复核[三组分配与文献](../../../../research/scarf/SUMMARY.md#与文献的关系和限制)。
- [9 场试探](../../../../research/scarf/data/probe.csv)均通过独立积分、不变量与方向或偏差检查。[拍卖](../../../../research/scarf/data/summary.csv)的 450 期均有两品成交。循环组 20 场方向相符，19 场绕满一圈。CONV 只有 1 场末五期比首五期更近，末七期共 2/70 期落入指定区间。保留全部结果和截界记录。
- S8 运行 `-m pytest -q driver/test_scarf.py driver/test_scarf_report.py`，34 项通过。另由逐笔成交核对 6,750 户次拍卖期末持仓与效用，按极角差重算圈数，核对 30 对同种子差。错价、漏期、跨期串账、流水和报告篡改均可检出。用 `-m research.scarf.figures` 重绘核对四张 SVG，Chrome 无头模式检查坐标、中文图例与均衡区间标注。
- 补列共用参数后按[公开命令](../../../../research/scarf/SUMMARY.md#复算方法)在 `reports/scarf/s8-reproduction` 再跑全套。独立重演 39 场成功，6 张业务表、4 张重绘图和原批次逐轮记录一致，峰值 81,854,464 字节。随附清单增加 `parameters`，其余字段与首批一致。追加交付清单测试后，两个 Scarf 测试文件与文档测试共 42 项通过。
- 另从 `s8-reproduction/quotes.csv` 按轮初持仓和两张买单的最高限价复核 675,000 户次，包含 16,063 次同时买两品、65,374 次同时买卖。扣除目标现金后，买单合计均未超支，卖单均未超出在手量。三组各 450,000 对到达键与扰动逐项相同。用 `pilot` 从预实验原始记录在 `reports/scarf/s5-recheck` 重算三张表，与定参时和交付的表逐行相同。
- 最后执行 `-m research.scarf.audit reports/scarf/s8-reproduction --compare reports/scarf/s7-replay`，1,387 份业务文件一致。省略两个目录和 `--compare` 后，仅用标准库从随附输入复算 39 场、38,580 笔成交，六张正式表全部通过。

## S2 至 S5 验收记录

当前工作树，Windows 11 x64、Python 3.12.11、ese-kernel 0.2.0。下列命令用 `python -B tools/limited_run.py` 逐条执行。ESE 使用 `uv --cache-dir .uv-cache run --locked --no-sync python -X utf8 -B`，标准库核对用 `.venv/Scripts/python.exe -X utf8 -B -S`。

- 修改前运行前三项研究和文档测试，排除 `native_matches_hot`，35 项通过。S2 运行 `-m research.scarf.theory`，独立解出每户各配半份，三组试探均衡价 1∶1∶1，拍卖均衡价 40∶20∶1。9 条路径两种 RK4 细分的最大差小于 5×10⁻¹³。
- S3、S4 运行 `-m pytest -q driver/test_scarf.py`，13 项通过。独立核对 `reports/scarf/s3-sample` 和 `s4-sample` 中的试探、跨期拍卖，覆盖原单、余额、先到价、两品预算、当轮交收及下一轮资金可用性。
- S5 依次运行 `-m research.scarf.scarf --batch B --out reports/scarf/s5-B` 和对应的 `-m research.scarf.audit reports/scarf/s5-B --derive`，B 为 `probe-08`、`probe-04`、`auction-100`。12 场共 18,000 轮，8,037 笔成交，峰值 76,120,064 字节。另用 `-m research.scarf.pilot reports/scarf/s5-probe-08 reports/scarf/s5-probe-04 reports/scarf/s5-auction-100 reports/scarf/s5-verdict` 复核。
- [步长](../../../../research/scarf/data/pilot-probe.csv)最大价差 0.0006801，粗步与独立解最大价差约 0.000907，适用不变量最大相对漂移约 0.0000924。[六场](../../../../research/scarf/data/pilot-auction.csv)共 [90 期](../../../../research/scarf/data/pilot-periods.csv)均有两品成交，末 10 轮成交占比最高约 0.325%。据此在 S6 前固定 `h=0.08`、试探 1,000 轮、拍卖 15 期各 100 轮，沿用 §6.2 判据及原定种子。

## S1 规格核对记录

- 对照[文献与实验分组](../../../../research/scarf/SPEC.md#1-依据与范围)，核对三组商品归属、均衡配置和 9 + 30 场的统计口径。初始库存按[完整世界字典](../../../../research/scarf/SPEC.md#3-ese-接入与数据时点)分别登记商品与现金。
- 手算三组在 (2,1,1) 的净需求，核对 CCW 第二轮试探价。按拍卖样例推演先卖后买、共同预算、部分成交和报价不交叉。仅验收文档，程序、运行和复算待 S2–S8。
- Windows 工作树运行 `python -B tools/limited_run.py .venv/Scripts/python.exe -B tools/check_docs.py --links`，本地链接、双语首页同步和 SVG 结构检查通过。

## R4.2 至 R5.3 验收记录

在当前工作树逐项验收。Windows 11 x64、Core i5-12600KF、Python 3.12.11、uv 0.8.22、rustc 1.87.0。命令均由 `python tools/limited_run.py` 串行启动，进程树上限 34 亿字节，33 亿字节停止，Cargo 最多两个构建任务。

### R4.2 运行方式对照

- 沙箱首次拒绝 uv 写入解释器缓存，实验尚未启动。在本机运行 `uv run --locked --no-sync python -u tools/bench_zi.py reports/zi/bench-r42`，使用 R4.1 后已安装的扩展。市场 D、ZI-C、种子 1，关闭哈希和详细报告，保留交收日志。原生 Release 构建 67.947 秒，原生运行 55.476 秒，Python 热替换运行 153.200 秒，峰值 796,622,848 字节。
- 两端各 224,429 轮、18 笔成交，账本重放通过。另用 [独立拍卖程序](../../../../research/zi/theory.py) 的 `auction("D", "ZI-C", 1)` 重演，逐笔核对两端各 72 条流水的轮次、顺序、双方、货物和金额，总剩余 750。按 `benchmark.json` 核对表中合计与耗时比，通过本地链接检查。

### R4.3 数值库与编译限制

- 独立核查三篇研究的 9 个 Python 文件及单场计时工具，均未使用 NumPy 或 SciPy。核对内置映射表，6 组蛛网策略及 SciPy 的 `solve`、`inv` 通过转译。另构造顶层类、`import random`、`numpy.cos`、`scipy.linalg.eig`，均在预期位置被拒绝。这四例用于核查转译范围。
- 运行 `uv --cache-dir .uv-cache run --locked --no-sync python -m pytest -q driver/test_numeric.py -k "unsupported_signatures_fail_at_build or only_import_used_numeric_mappings or scipy_registers_only_referenced_extension"`，13 项通过。对照两个实验的记录字段和策略来源独立复核说明，通过本地链接检查。

### R4.4 建模与接口

独立核对三篇的接口、经济规则归属和案例边界。按[评估中的例子](../../../../research/EVALUATION.md#从模型到策略)调用实验接口，确认两部门需求存储量为 5,500 和 3,000，制造业 50 批耗用 20 蒲式耳小麦。另在临时目录用 `run_suite` 跑蛛网热替换 6 场，经 `theory.check` 核对 36 笔成交，确认三组干预次期交付增加 1、2、3 件。市场 D 种子 1 两组前 30 轮的顺序和候选价相同。单测先到价、等价成交、未交叉和两组判停，全部通过。已核对本地链接。

### R5.1 三篇复现报告

对照三篇原报告逐篇复核假设、方法、对照基准、差异和适用范围。另用标准库读取四张 CSV，独立核算两部门 15 项及少计的 26.5 克排放。用上期成交价递推蛛网 30 笔主实验和 6 笔干预成交，量价和付款相符。由 1,261 笔交易的估值与成本重算 48 场效率，四市场等权均值为 76.39% 和 99.46%，成交量相差 179 件，总剩余相差 3,823，ZI-C 与原文表 2 的最大绝对差为 1.36 个百分点。汇总与本地链接检查通过。

### R5.2 图表和独立复算

- 逐项核对索引中的参数、种子和文献出处，核查三个研究目录的 4 张 CSV、10 张 SVG 均有入口。按表中记录重绘全部 10 张图，逐行与正式图一致。核对两张成交表的流水文件名及行号范围，蛛网 6 组共 174 条、拍卖 48 场共 5,044 条，行号连续。
- 用 Python 3.12.11 实际运行[三条标准库命令](../../../../research/README.md#用标准库独立复算)。两部门 15 项、蛛网 36 笔量价与随附表一致，独立拍卖核对 48 场 1,261 笔成交通过。本项未重跑 ESE 的全部拍卖场次。链接及 SVG 结构检查通过。

### R5.3 中英文首页

- [中文稿](../../../../README.zh-CN.md#三个经典模型的检验结果)和[英文首页](../../../../README.md#three-classic-models-tested-in-ese)对照四张参考表与[本次单场计时原始值](../../../../research/zi/data/benchmark.json)，分别核对指标、构建和运行时间、合计及比值。两版新增区域的 13 个链接逐一对应，中文正文同步。
- 使用 `uv --cache-dir .uv-cache run --locked --no-sync python` 依次运行 `tools/check_docs.py --sync-readme`、`tools/check_docs.py --links`、`tools/check_docs.py --examples README.md README.zh-CN.md` 和 `-m pytest -q driver/test_documentation.py`。链接与 SVG 结构检查通过，两页均输出 `6 0 750` 和 `7 750 750`，文档测试 7 项通过。
- 附加研究回归 `-m pytest -q driver/test_leontief.py driver/test_cobweb.py driver/test_cobweb_summary.py driver/test_zi.py` 在沙箱内通过 28 项，蛛网原生测试因临时路径下链接器无法创建程序（LNK1104）中止。在本机用同一限额及命令重跑，29 项全部通过，峰值 1,532,461,056 字节。本批仅验收当前工作树的上述内容。
