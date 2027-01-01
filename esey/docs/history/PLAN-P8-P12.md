# P8–P12 开发、试用与验收

[当前待办](../PLAN.md#当前待办) · [验收用例](../PLAN.md#验收用例) · [历史索引](../PLAN.md#历史记录) · [当前验证命令](../../../tools/README.md#平时检查)

以下命令、版本、结果和资源限额按执行时记录。P9 的 `ese/driver/test_loader_solver.py` 已移至 [ese/tests/loader/test_loader_solver.py](../../../ese/tests/loader/test_loader_solver.py)。

## P8 编译策略适配

[ESE C6](../../../ese/docs/PLAN.md#c6-原生策略转译优化)主责 Rust 代码生成、单位换算和联合性能对照。esey 只调整[策略适配](../../src/esey/compiled.py)及本方用例，沿用[编译与诊断](../syntax.md#编译与诊断)契约。

- [x] **P8.0 构建选择。** 对接 ESE C6.0。`run` 默认仍用热替换。原生模式默认 Release，显式 `debug=True` 构建 Debug。2027-01-01，[启动与重试](../../tests/test_native_control.py)三项及[实际值成交与交货](../../tests/test_compiled.py)一项通过。省略参数、传 False、传 True 依次取 Release、Release、Debug，三份存档逐字节一致。见 `build/strategy-profile/esey.log`。
- [x] **P8.1 主体取数。** 逐主体和共同决策读取 `money`、`stock`、`orders` 时，让 ESE 能确定实际读取的字段。保留成员顺序、缺货时的零值、访问权限和原始报错位置。无法确定字段时保留原行为。
- [x] **P8.2 单一报价。** 单价表达式只求值一次，供报价上下限共用。区间两端保持原求值顺序。交给 ESE 按当前世界精度编码，避免在框架中重复缩放。
- [x] **P8.3 交接。** 复验 Y12、Y13 和 Y21，记录两端输入、生成代码及实测证据。向 C6 交付同版适配结果和可复算的 Release 样例。

### P8 验收记录

2027-01-01，Windows x64、Python 3.12.11、Rust 1.87.0。用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 -m pytest -p no:cacheprovider -vv --tb=short esey/tests/test_compiled.py -k "y21 or source_locations"` 复验，9 项通过。日志在 `build/c6/p8-first.log`。

[Y21 可复算样例](../../tests/test_compiled.py)用种子 42 跑两轮。逐主体用事件序列核对数量、报价、期限及登记轮次的求值顺序，短路分支不调用报价函数。共同决策按成员顺序解包并使用字面量。两例生成的 Rust 只取 `entity_id`、`ledger`，均只生成一份 `2.5`。仅读订单时排除账本。热替换及默认 Release 买价上下限均为 250，卖价区间为 200 至 300，首轮以 2.5 成交 1 件，次轮交货 1 件。

**P8.1–3 交付。** 同版产品索引 `a922d059157b85d9` 导出 356 个文件。用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 esey/verify.py` 在隔离副本重建基础与选装环境。184 项全部通过，含 Y12 的内存与文件报告、Y13 的成交和诊断、Y21 的逐户与共同决策。六个示例、原生蛛网、双端市场专项、输出与终局读取、入门示例及文件比对均通过。总耗时 2,243.99 秒，进程树提交峰值 1,549,545,472 B，系统可用物理内存最低 516,419,584 B。日志见 `build/c6/joint.log`。

补测 `build/c6/test_group_price.py` 中共同决策的函数报价，同一策略按 2、3、2 位精度依次换世界。热替换与 Release 每次挂单的事件顺序均为 0 至 7，报价只执行一次，首轮成交和次轮交货一致。见 `build/c6/group-price.log`。

## P9 静态产业求解

- [x] **P9.1 提供 esey 静态求解入口。** [Y19 原型](../prototypes.md#y19-列昂惕夫两部门)直接调用 Loader。按 [ESE R7.1](../../../ese/docs/PLAN.md#r7-正式研究迁移摘要与双语首页) 的需要，在 esey 内复用 [Loader 的产业求解](../../../ese/docs/loader.md#从需求求产出并配置企业)，让调用方通过 esey 完成静态求解，无需挂载策略或启动交易。沿用 Loader 的单位、精度和求解状态。公开调用、返回值和错误条件见[核心语法](../syntax.md#静态产业求解)。
- [x] **P9.2 独立验收与交接。** 用框架自带样例验 [Y22](../PLAN.md#验收用例)，向 R7.1 交付版本、调用示例和实测结果。正式研究的历史对照、代码和报告由 R7 统一维护。

2027-01-01，Windows 11 x64、Python 3.12.11、ESE 和 esey 0.0.0。用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -I -X utf8 esey/examples/industry.py` 独立运行[两部门样例](../../examples/industry.py)。两次总产量均为 100、50，中间消耗均为 45、20，需求翻倍后产量为 200、100。未启动交易。日志在 `build/r7-leontief/industry.log`。

改前对 Loader 求解器验 36 项，对 esey Y01、Y02 验 3 项。改后用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 -m pytest -q -p no:cacheprovider ese/driver/test_loader_solver.py esey/tests/test_experiment.py research/leontief/test_leontief.py -k "not test_experiment or y01 or y02 or y22" --basetemp=build/r7-leontief/after` 验 50 项通过，含新增两项 Y22 单位、缺项、不可行解与错误诊断及研究专项 9 项。进程树提交峰值 52,264,960 B，日志在同目录 `before.log`、`loader-before.log` 和 `after.log`。

## P10 原生扩展与构建复用

- [x] **P10.1 原生扩展。** 按[编译与诊断](../syntax.md#编译与诊断)将策略中显式注册的模块函数交给 [ESE C2](../../../ese/docs/compiler.md#c2-原生扩展)。保留原函数位置及依赖相对路径，失败不执行 Python 函数体。
- [x] **P10.2 独立启动。** 同线程同源同配置复用生成工程，Cargo 检查本地依赖。每次启动测量构建时间，独立启动原生进程。向 [R7](../../../ese/docs/PLAN.md#r7-研究验收) 交付 Y23 结果。

Windows x64，`python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 -m pytest -p no:cacheprovider -q esey/tests/test_extensions_native.py esey/tests/test_compiled.py esey/tests/test_native_control.py -k "y23 or source_locations or rebuild_retries or debug_requires or projects_orders" --tb=short`。原有 9 项改前通过，改后含 Y23 共 11 项通过。补验只读扩展映射和依赖重建后，同一组 11 项再次通过，进程树提交峰值 823,128,064 B，最低可用物理内存 4,169,302,016 B，见 `build/r7-validation/p10.log`。

## 只读属性诊断

2027-01-01，按 [R7.5 试读反馈](../../../ese/docs/PLAN.md#r73-至-r75-试读与验收记录)修正 [Y14 权限检查](../syntax.md#指定主体与共同决策)。[ESE](../../../ese/docs/PLAN.md#python-只读属性诊断)提供共享的只读异常处理，esey 覆盖回调、挂单、查询记录、暂停视图及结果。对只读字段赋值和删除，均须给出属性名和“只读”，原值不变。对受限字段拒绝写入时不能先读取。保持政府税率、计划更新和暂停后编辑有效。

- 复跑 `build/r75-trial/permissions.py`。对 `ctx.tick` 赋值由内部 TypeError 改为 `FrozenInstanceError: ctx.tick 是只读属性`。策略直接写库存提示只读，暂停时库存 6 → 7 → 6，恢复后旧句柄仍失效。见 `build/readonly/{old,new}.log`。
- Windows x64、CPython 3.12.11。用 `python -B tools/limited_run.py .venv/Scripts/python.exe -B -X utf8 build/readonly/no_build.py -p no:cacheprovider -q --tb=short` 运行 pytest，临时脚本禁止启动子进程。测试模块为 `test_bank`、`test_decisions`、`test_experiment`、`test_market`、`test_outputs`、`test_paused`、`test_control_switch`、`test_branches`，排除 compiled 参数及两项跨端用例。改前 100 项通过，收紧只读断言后专项 15 败、1 过，改后 102 项通过。沙箱创建硬链接报 WinError 5，两个产品共四项在独立目录补验通过。见 `build/readonly/{before0,before-more0,fail-experiment2,after0,before-links,after-links}.log`。
- [策略转译测试](../../tests/test_experiment.py)仅运行 Python 源码转换，核对上下文、嵌套行情、主体现金和库存诊断及合法税率写入。按用户要求未重编 Rust，未执行原生运行回归。

## P11 使用者 Skill

只改本任务单和[使用者 Skill](../../skills/esey/SKILL.md)。复用[快速入门](../quickstart.md)、[核心语法](../syntax.md)和现有样例。用已选装的工作区环境，试用脚本、流水和运行档仅放系统临时目录，验后清理。

- [x] **P11.1 实验流程。** 从用户问题确定对照、假设、观测时点和独立预期，给出可复算的交付方法。验 Y24。
- [x] **P11.2 按问题查用法。** 将建世界、生产、交易、分配、政策、银行、控制和运行方式对应到公开手册与示例，指出各自的核对依据。验 Y25。
- [x] **P11.3 易错规则。** 核对信息权限、轮次、单位、混合成交、申报、政策生效和运行档分支。验 Y26。
- [x] **P11.4 独立试用。** 让未参与编写的 Agent 各自从 Skill 出发做新实验，记录尝试、求助、结果和修订。复核格式、链接与清理情况。验 Y27。

[Y27 试题与核对值](../PLAN.md#p11-使用者-skill)见当前任务单。

### P11 验收记录

2027-01-01，Windows x64，工作区 CPython 3.12.11，ESE 与 esey 均为 0.0.0。以 `python -B tools/limited_run.py .venv/Scripts/python.exe -I -B -X utf8 -` 从标准输入运行。动态实验用 `hot`，未安装依赖或重编 Rust。

- **Y24。** 提取入门三段代码，将需求分别设为 10 和 6，次轮实收从 3 增至 8 和 6。暂停结果只含首轮，恢复后可重读。漏开流水得到指定 `log` 的提示。
- **Y25。** 首次清点时目录新增了计划外样例，改按 Skill 链接与原六项清单比对。六项均通过。蛛网次期分别多交 1、2、3 件，拍卖成交笔数 1 → 0，预算减半后每品挂单 1 → 1/2，两部门产量 100、50 → 200、100。延长卖单多收 4 只，分厂销量从 1、7 变为 4、4。
- **Y26。** 两种报告均读到本金 20、商品 1 件。分支重传 42 提示“运行档不允许指定 seed”，略去后完成第 2 轮，原档未变。另用 `pytest -p no:cacheprovider` 复核主体、银行和实验模块的调度、挂撤单、分配、税率、偿债、分支和权限等 12 项，全部通过。
- **Y27。** 每题由一名新 Agent 从 Skill 进入公开手册与教学样例。试用者看不到本表答案，独立编写策略、观测和断言，未求助，调度和交收均由框架执行。中央分配、存档分支首次通过。清空前后实收均为 50，距原需求均差 40。两分支第 2 轮各收 2，第 3 轮分别收 3、5，原档逐字节不变。
- **调税反馈。** 初试把当前税率当成对象属性，读数断言失败。第 2 次按映射取值通过。Skill 补入 `ctx.gov["tax_ratio"]` 的读法和混合成交字段。另一名新 Agent 复测首次通过。调税组三轮税率为 0、15%、15%，税额为 0、3、0。两组首轮借款各 30，实收均为 0、2、2 件。
- **材料与清理。** `quick_validate.py esey/skills/esey` 通过。全仓链接检查曾遇首页中英文档同步中，复查通过。另在检查进程中将 `esey/skills` 加入 `tools/check_docs.py` 的扫描范围，Skill 内 33 个链接全部通过。脚本未落盘，各次试验均确认临时目录已删除，未在仓库留下测试产物。

## P12 结构化规则与代码示例

范围限本任务单和[使用者 Skill](../../skills/esey/SKILL.md)。保留既有接口和样例。脚本经标准输入运行，输出限系统临时目录，使用已选装的热替换环境。

- [x] **P12.1 规则表。** 用条件、调用、时点和核对字段组织实验流程，压缩散文，保留 P11 的适用范围。验 Y28。
- [x] **P12.2 可执行示例。** 在 Skill 中给出带断言的 Python 示例，核对正常、边界及失败路径。验 Y29。
- [x] **P12.3 复杂实验盲测。** 三名新 Agent 各自只用 Skill、公开手册及教学示例独立完成一题。隔离答案，记录尝试、实际结果和反馈。验 Y30–Y32。
- [x] **P12.4 复验与清理。** 按试用反馈修订，重跑受影响项。核对格式、链接、工作区差异和临时目录清理。验 Y33。

[Y30–Y32 盲测核对表](../PLAN.md#p12-结构化规则与代码示例)见当前任务单。

### P12 验收记录

2027-01-01，Windows x64，CPython 3.12.11，ESE 与 esey 0.0.0。用 `python -B tools/limited_run.py .venv/Scripts/python.exe -I -B -X utf8 -` 从标准输入运行，动态实验用 `hot`。三题各由一名新 Agent 对照公开材料独立写策略和断言，第四名新 Agent 复测 Y30。均未提供预期答案。

| 用例 | 实测与修订 |
|---|---|
| Y28 | 4 张规则表覆盖入口、时序、取证和运行。原有 33 个引用目标均保留 |
| Y29 | 从 Skill 原文提取 3 段 Python，独立执行通过，共 20 条断言。产量 4、8，市场实收 3、6、0，分支第 3 轮实收 1、4。仅在内存中分别改错期末库存、税率、运输时间和分支采购量，4 次均触发断言。另跑通 7 个关联样例 |
| Y30 | 首次按撮合调用顺序比对成交，断言失败。改按轮次、类别和条款计数，保留重复笔，第 2 次通过。示例补入 `Counter` 和卖方实收筛选。新 Agent 首次复测通过，每组核对 4 笔成交、12 条流水。两组耗料 6、12，产量与到货均为 2、4，税额 2、4，工厂净收 18、36 |
| Y31 | 首次通过。甲乙实收 (70, 10)、(30, 50)，违约额均 40，债权人分别为乙、甲。第 3 轮先回款再按原债务编号补付，第 4 轮无待偿项。补列双方 ID 和共享现金约束 |
| Y32 | 首次通过。两组拟配余量均为 7 → 3 → 0，实售 7、3。暂停时仅甲收 2，恢复后乙收 4、0，丙均收 3，丁均未成交。过期 1、3 笔，`skipped` 均为 0。旧结果和原档未变。补列审批记录及买卖双方过期口径 |
| Y33 | `quick_validate.py`、`tools/check_docs.py --links`、额外纳入 Skill 的 49 个链接及两份文档的 `git diff --check` 通过。各次试验退出后确认临时目录已移除。本次仅改 PLAN 和 Skill，保留工作区原有及并行改动 |
