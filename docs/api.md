# ESE Python API 速查

[使用文档](README.md) · [完整调用示例](SPEC.md) · [策略示例](examples.md) · [接口契约与默认行为](design/interfaces.md)

以下入口在仓库根目录通过 `uv run python` 使用。编译器解析的策略源码有独立的导入约定，见[编译手册](compiler.md#c1-原生模拟)。

## 世界与分析

从 `ese.loader` 导入 `World` 和产业求解函数。声明使用实际值，运行时的字典、策略、账本和存档使用定点存储整数。例如精度为 2 时单价 `"1.25"` 写为 `125`。利率单用 `rate_precision`。轮次、人口和生产倍数不缩放。

| 入口 | 输入与结果 |
|---|---|
| `World(seed=…, precision=…, rate_precision=…, pay_period=…, tax_ratio=…, initial_mi=…)` | 声明银行、政府、商品、配方和主体，见[手工声明](loader.md#手工声明和文件往返) |
| `World.preset(key, seed=…, precision=…, rate_precision=…, version=None, **overrides)` | 构造可修改的模板声明。记录具体版本和覆盖参数便于复算，见[四种模板](loader.md#小型社会) |
| `draft.validate()`、`draft.estimate()` | 分别返回诊断报告和资源估计。检查 `.ok`、`.errors`、`.warnings` 和估计的 `.items` |
| `draft.preview(sample_size=10000, seed=0)`、`draft.analyze(…)` | [产业预览](loader.md#产业检查与预览)和[经济分析](loader.md#通用经济分析)使用相同抽样参数。区分计划值、实际成交和样本统计 |
| `industry_inputs(draft, …)`、`solve_industry(data, …)` | 按存储单位求非负总产出。无非负解时，用 `signed_status` 和 `signed_output` 查看[带符号诊断](loader.md#产业平衡方程没有非负解时怎么看) |
| `configure_industry(base, solution, …)` | 按开工倍数、排程和资金假设[配置企业](loader.md#从需求求产出并配置企业)。带符号解只供分析，不能生成候选世界 |
| `draft.build(confirm_large=False)` | 返回构建结果。将 `.world` 交给运行器，`.fingerprint` 标识世界内容 |
| `draft.export(path, overwrite=False, confirm_large=False)`、`draft.export_roster(path, overwrite=False)` | 分别导出 v9 初始世界与可选的 UTF-8 名册 |
| `World.load(path, roster=None, …)` | 返回离线声明，可追加主体再构建。恢复运行中断点用 `TickRunner.load` |

## 选择运行入口

从 `driver.ese_driver` 导入 `run, experiment, decide, kernel`，从 `driver.tick_runner` 导入 `TickRunner, Listing, Fill`。新建世界均显式指定 `mode="market"` 或 `"central"` 和 `runtime="hot"` 或 `"compiled"`。模式与运行方式相互独立。

| 入口与必需参数 | 用途 |
|---|---|
| `run(*, seed, ticks, world, strategies, mode, runtime, …)` | 一次模拟，返回[运行报告](SPEC.md#3-流水与报告)。`ticks` 为本次至多执行的轮数，结果中的 `ticks` 为实际完成轮数。热替换传策略映射。原生传 `ese.compiler.adapter.build_native(source, directory)` 返回的可执行文件 `Path` |
| `experiment(*, world, strategies, entry, alternatives, seeds, ticks, mode, runtime, …)` | [多种子对照](SPEC.md#4-对照实验)，至少两个不同种子。各组开启哈希和报告，按组名返回报告列表。热替换传策略映射和各组函数。原生传整份策略源码和各组替换函数的源码 |
| `TickRunner(world, strategies, *, mode, runtime, …)` | 仅热替换，必须显式传入 `runtime="hot"`。`seed` 默认 0。用 `step()` 尝试一轮，`run(n)` 继续至多 n 轮，`tick` 是下一轮编号 |
| `runner.ledger_of(id)`、`runner.due_at(t)` | 查询账格与待交付记录。账格按商品 ID 索引，零余额可能省略 |
| `runner.save(t, path)`、`TickRunner.load(path, strategies, …)` | 保存刚完成的正轮次，恢复时沿用档内模式。`TickRunner.resume(path, T, strategies)` 续至目标轮次 T |
| `runner.mount(strategies, version, schedule=…)` | [轮界替换](SPEC.md#轮界热替换)使用整份配置。涉及当前决策变化时指定 `"clear"` 或 `"inherit"`，也可单独使用 `pending="cancel"` 或 `"keep"` |

可用 `built.world`、完整世界字典或仅含 `path` 的映射传入世界。噪声、流水、宏、版本和存档路径见[运行配置](SPEC.md#2-配置与续跑)。`compile_program` 用于独立计算函数，带世界的可执行模拟用 `build_native`。

### 输出与存档

`run`、`TickRunner` 和 `TickRunner.load` 接受下列关键字参数。每次启动或读档时重新选择。`hashes` 与 `reports` 独立，传 `True` 或 `False` 显式选择，省略或传 `None` 时按实际内核构建取值，Debug 开、Release 关。

| 参数 | 用法 |
|---|---|
| `hashes=None` | 计算起始和每轮末的状态摘要及运行指纹。关闭时 `state_hash=[]`、`fingerprint=None` |
| `reports=None` | 开启时，单次 `run` 的 `reports` 含逐轮明细，`defaults` 汇集借款违约事件。关闭或流式写出时两项及 `runner.run(n)` 的返回值均为 `[]` |
| `report_log=None` | 传路径开启流式报告，每完成一轮追加一行 JSON。与 `reports=False` 冲突 |
| `log`、`default_log` | 默认关闭。分别传路径追加资产流水、借款违约事件，独立于报告与哈希。开启流水须提供 `kind(template)` |
| `checkpoint_every=0`、`checkpoint=None` | 周期为非负 `u32`，0 关闭。正数须同时指定路径。例如 `checkpoint_every=10, checkpoint="periodic.json"` 在第 10、20、30 等轮次结束时替换同一文件，续跑仍按绝对轮次计算 |

`runner.step()` 成功返回含 `tick` 的字典，开启报告才有裁员、成交等明细。暂停或终止时返回 `None`。用 `runner.completed` 读取本次启动以来的完成轮数。

输入、各日志、周期档和手动存档须用不同文件，包括硬链接。P0 宏可用 `kernel.save_as(path)` 另存，宏成功返回并应用编辑后写档。轮内失败时报告轮次、阶段和原因，当前运行停止。请从有效存档重新加载。原生程序见[命令行参数和续跑示例](compiler.md#c1-原生模拟)。

## 策略、挂单与调用权限

| 入口 | 操作与限制 |
|---|---|
| `@decide(entity_id=e)`、`@decide(labels=[…], mode=…)` | 将装饰后的函数交给 `strategies["decide"]`。前者或 `each` 收单主体视图，`once` 收域内映射。返回 `(plan, 正整数间隔)`。[标签优先级与旧式上下文](SPEC.md#按主体标签挂载决策) |
| `plan.队列[t]` | 指定绝对轮次，用 `add, find, update, delete` 改计划。登记前删除请求，登记后用 `plan.cancels[t].add(entity_id=e, order_id=o)` 撤余量。[队列与字段](design/kernel/kernel-policy.md#python-队列与字段) |
| `Listing(good_id, qty, price_min, price_max, deleted_at, *, seller_id=None, buyer_id=None, duration=None)` | 单边挂单，只指定一方。借贷的报价表示利率。到期轮次由 `deleted_at` 指定 |
| `market()` | 市场模式必需。读 `kernel.orders.goods/loans/labor`，依次返回三组拟成交。调用 `kernel.pricing(buy, sell)`、`kernel.lending(buy, sell)` [试算](design/python-policy.md)时只传本次取得的原始挂单视图 |
| `Fill(seller_id, buyer_id, good_id, qty, price, duration=None, *, ask_order=None, bid_order=None)` | 市场匹配附上原卖、买单 ID。直接交易省略两项，主体决策只可直接安排域内双方 |
| `allocate()` | 中央计划必需。用 `kernel.plan` 直接安排借贷、商品、雇佣、生产和裁员，返回正整数间隔 |
| `regulate()`、`admit(fill)` | 分别发布下轮政策、逐笔决定是否准入。需送审时提供 `admit` 并返回布尔值 |
| `order_due(ids)`、`order_debts(ids, info)`、`declare_bankruptcy(cases)` | 指定交付排列、债务及实付额排列、破产企业与处置。详见[默认值](design/interfaces.md#2-回调输入与缺省行为)和[清算](SPEC.md#破产裁决与持续清算) |

主体可以读取 `kernel.mi`，只有宏观策略和控制入口能读取 `kernel.gi`。第 10 轮、窗口 7 时，行情覆盖第 3–9 轮，全局信息来自第 9 轮末。`kernel.switch` 的权限和生效时点见[切换模式](SPEC.md#切换经济模式)。手动中断和宏在 P0 通过 `kernel.state` 干预，见[中断与分支](SPEC.md#中断另存与分支续跑)。
