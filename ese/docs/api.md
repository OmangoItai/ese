# ESE Python API 速查

[使用文档](README.md) · [完整调用示例](SPEC.md) · [策略示例](examples.md) · [接口契约与默认行为](design/interfaces.md)

以下入口在仓库根目录通过 `uv run python` 使用。编译器解析的策略源码有独立的导入约定，见[编译手册](compiler.md#c1-原生模拟)。

## 世界与分析

从 `ese.loader` 导入 `World` 和产业求解函数。声明使用实际值，世界字典、账本和存档使用定点存储整数。策略可[按实际单位读写](#按实际单位读写)。例如精度为 2 时单价 `"1.25"` 写为 `125`。利率单用 `rate_precision`。轮次、人口和生产倍数不缩放。

| 入口 | 输入与结果 |
|---|---|
| `World(seed=…, precision=…, rate_precision=…, pay_period=…, tax_ratio=…, initial_mi=…)` | 声明银行、政府、商品、配方和主体，见[手工声明](loader.md#手工声明和文件往返) |
| `World.preset(key, seed=…, precision=…, rate_precision=…, version=None, **overrides)` | 构造可修改的模板声明。记录具体版本和覆盖参数便于复算，见[四种模板](loader.md#小型社会) |
| `draft.validate()`、`draft.estimate()` | 分别返回诊断报告和资源估计。检查 `.ok`、`.errors`、`.warnings` 和估计的 `.items` |
| `draft.preview(sample_size=10000, seed=0)`、`draft.analyze(…)` | [产业预览](loader.md#产业检查与预览)和[经济分析](loader.md#通用经济分析)使用相同抽样参数。区分计划值、实际成交和样本统计 |
| `industry_inputs(draft, …)`、`solve_industry(data, …)` | 默认按存储单位，传 `units="actual"` 可分别输入实际库存和实际需求。用 `solution.actual.output` 读实际产出。无非负解时查看[带符号诊断](loader.md#产业平衡方程没有非负解时怎么看) |
| `configure_industry(base, solution, …)` | 按开工倍数、排程和资金假设[配置企业](loader.md#从需求求产出并配置企业)。带符号解只供分析，不能生成候选世界 |
| `draft.build(confirm_large=False)` | 返回构建结果。将 `.world` 交给运行器，`.fingerprint` 标识世界内容 |
| `draft.export(path, overwrite=False, confirm_large=False)`、`draft.export_roster(path, overwrite=False)` | 分别导出 v9 初始世界与可选的 UTF-8 名册 |
| `World.load(path, roster=None, …)` | 返回离线声明，可追加主体再构建。恢复运行中断点用 `TickRunner.load` |

## 按实际单位读写

在 `run`、`experiment`、`TickRunner`、`TickRunner.load` 或 `TickRunner.resume` 传 `units="actual"`。策略中直接填写份数、金额、每轮利率和每人工资，内核从当前世界取精度。热替换与[原生模拟](compiler.md#c1-原生模拟)均支持。省略时沿用 `units="storage"`，定点字段收存储整数。换策略或切换内核模式沿用本次选择，读档时重新选。

下面让企业 6 每份收 2.5，卖出 1 份小麦。策略与实际值视图都可以直接读写数值。原始成交记录保留整数，便于回放和核对。

```python
from driver.ese_driver import kernel, run
from ese.loader import World
from ese.units import Units

built = World.preset("small", version=1, seed=42, precision=2, rate_precision=6).build()
assert built.actual.holding(6, 2) == 12

def allocate():
    kernel.plan.goods[1].add(seller_id=6, buyer_id=3, good_id=2, qty=1, price=2.5)
    return 30

result = run(world=built.world, seed=42, ticks=1, mode="allocate", runtime="hot",
             strategies={"allocate": allocate, "admit": lambda fill: fill["price"] == 2.5},
             units="actual", reports=True)
assert result["reports"][0]["accepted"][0]["price"] == 250
actual = Units.from_world(built).result(result)
trade = actual["reports"][0]["accepted"][0]
assert trade["price"] == 2.5 and trade["qty"] == 1
```

读回的定点值是精确分数。普通浮点数按传入时已有的值舍入，例如两位小数时 `2.675` 得 `267`，精确字符串 `"2.675"` 得 `268`。正好居中取偶。人数仍传整数。试算保留原单，按原权限读取。P0 可编辑的 `kernel.state` 和热替换的 `runner.ledger_of` 也随选择换算。完整[字段、精度与错误约定](design/units.md)适用于下列入口。

| `ese.units` 入口 | 用法 |
|---|---|
| `world(source)`、`snapshot(source)` | 按需读已构建的初始世界或存档。路径可直接传入。存档中的 JSON 对象保留字符串键，如 `snapshot(path)["business"]["debts"]["0"]["outstanding"]` |
| `u = Units.from_world(source)` 或 `Units.from_snapshot(source)` | 绑定报告所属世界。仅有独立记录时可显式用 `Units(precision=2, rate_precision=6)`，缺所需精度或与世界冲突会抛 `UnitError` |
| `u.result(result)`、`u.report(row)`、`u.move(row)` | 按需读完整结果、单轮报告或一条资产流水。输出关闭时不会补生成记录 |
| `u.lines(path, kind="report")` | 逐行读报告。资产流水选 `"move"`，借款违约日志选 `"default"` |
| `u.encode_world(data)` | 将显式填写实际值的世界字典转为运行入口所需的存储字典 |
| `u.read("Fill.price", 250, good_id=2)`、`u.encode("Fill.price", 2.5, good_id=2)` | 处理独立标量。热替换的实际值回调可用 `u = kernel.units` 取得当前世界的上下文。编码结果交给整数接口，日常策略直接写 `price=2.5` |

## 选择运行入口

从 `driver.ese_driver` 导入 `run, experiment, decide, kernel`，从 `driver.tick_runner` 导入 `TickRunner, Listing, Fill`。新建时分别指定内核模式和策略运行方式。`mode` 取 `"market"` 或 `"allocate"`，`runtime` 取 `"hot"` 或 `"compiled"`。

| 入口与必需参数 | 用途 |
|---|---|
| `run(*, seed, ticks, world, strategies, mode, runtime, interactive=False, …)` | 一次模拟，默认返回[运行报告](SPEC.md#3-流水与报告)。`interactive=True` 返回[控制句柄](#交互控制)。`ticks` 为本次至多执行的轮数，结果中的 `ticks` 为实际完成轮数。热替换传策略映射。原生传 `ese.compiler.adapter.build_native(source, directory)` 返回的可执行文件 `Path` |
| `experiment(*, world, strategies, entry, alternatives, seeds, ticks, mode, runtime, …)` | [多种子对照](SPEC.md#4-对照实验)，至少两个不同种子。各组开启哈希和报告，按组名返回报告列表。热替换传策略映射和各组函数。原生传整份策略源码和各组替换函数的源码 |
| `TickRunner(world, strategies, *, mode, runtime, …)` | 仅热替换，必须显式传入 `runtime="hot"`。`seed` 默认 0。用 `step()` 尝试一轮，`run(n)` 继续至多 n 轮，`tick` 是下一轮编号 |
| `runner.ledger_of(id)`、`runner.due_at(t)` | 查询账格与待交付记录。账格按商品 ID 索引，零余额可能省略 |
| `runner.save(t, path)`、`TickRunner.load(path, strategies, …)` | 保存刚完成的正轮次，恢复时读取[存档](design/kernel/encoding.md#2-运行存档)中的 `mode`（轮末）或 `state.mode`（P0）。`TickRunner.resume(path, T, strategies)` 续至目标轮次 T |
| `runner.mount(strategies, version, schedule=…)` | [轮界替换](SPEC.md#轮界热替换)使用整份配置。涉及当前决策变化时指定 `"clear"` 或 `"inherit"`，也可单独使用 `pending="cancel"` 或 `"keep"` |

可用 `built.world`、完整世界字典或仅含 `path` 的映射传入世界。噪声、流水、宏、版本和存档路径见[运行配置](SPEC.md#2-配置与续跑)。`compile_program` 用于独立计算函数，带世界的可执行模拟用 `build_native`。两者及 `build_project`、`experiment(runtime="compiled", …)` 默认构建 Release，显式传 `debug=True` 才构建 Debug。`run` 直接使用给定的程序，若需摘要和逐轮报告可传 `hashes=True, reports=True`。

### 交互控制

从 `driver.ese_driver` 导入 `RunControl` 和 `ControlError`。`c = run(..., interactive=True)` 启动模拟并返回 `RunControl`。热替换也可用 `c = runner.run(n, interactive=True)`。运行期间使用该句柄控制同一实例，不能在同一实例另行启动运行或同步单步。参见[两端可运行示例](examples.md#暂停编辑和原地继续)。

| 调用 | 返回值与时点 |
|---|---|
| `c.pause()` | 请求暂停。`running` 转为 `pause_requested`，重复请求合并。返回仅确认收到请求，须等待停稳 |
| `c.wait()` | 阻塞到停稳或结束。停稳返回状态字典，结束返回最终结果。可反复等待。检查 `["status"]`，只有 `"paused"` 才能编辑 |
| `c.status()`、`c.paused` | 查询状态字典或是否已停稳。字典含 `status`、绝对已完成轮次 `completed_tick`。仅停稳时 `control_tick`、`next_macro` 给出控制轮次和下一宏的零基序号，其他状态两项均为 `None` |
| `c.resume()`、`c.step()` | 仅停稳时可用。预检通过后继续本次运行，前者继续剩余轮次，后者至多完成一轮。若下一宏也请求暂停，可能仍停在同一轮。再次用 `c.wait()` 取得结果 |
| `c.stop()` | 运行中请求停止，停稳后可直接结束。`stop_requested` 只接受 `status()`、`wait()`、`stop()`。重复停止无副作用 |

`pause()`、`resume()`、`step()`、`stop()` 成功时均返回 `None`。正常完成的 `status` 为 `"completed"`，主动终止为 `"terminated"`。最终结果含 `mode`、控制所在或下一轮 `tick` 和本次完成轮数 `ticks`。结束后不能原地继续。用 `TickRunner.resume(path, T, strategies)` 从档另起实例并续至目标轮次 T。

| 停稳期间的调用 | 操作 |
|---|---|
| `c.state` | [工作状态](SPEC.md#轮前中断与终止)的可写视图。视图和子视图限本实例本次暂停，唤醒成功或结束即失效。经济策略不得借用控制权限 |
| `c.get(path)`、`c.get_many(paths)` | 读取一个独立值或按输入顺序返回独立值列表。重复路径重复返回。修改返回值不会写回，空批返回 `[]` |
| `c.set(path, value)`、`c.set_many([(path, value), …])` | 按顺序试写，后项可见前项，重复路径以最后一次为准。整批成功才生效，空批无操作。无效写入不能由后项抵消 |
| `c.save(path)`、`c.switch(mode, pending=…)` | [主动另存](SPEC.md#中断另存与分支续跑)或立即[切换内核模式](SPEC.md#切换内核模式)，均保持暂停。切换须指定 `pending="keep"` 或 `"cancel"` |

读写路径是相对 [v9 工作状态](design/kernel/encoding.md#2-运行存档)的列表，省略 P0 外层的 `state`。对象键用字符串，如 `["mi", "2"]`。数组用非负整数下标，如 `["ledger", "rows", 3, 0, "bal", 0]`。布尔值不能作下标。`[]` 指整个状态。父节点须存在，对象可加键，数组改长度或删除成员用整个容器替换。`units="actual"` 下定点值读为 `Fraction`，ID、轮次、人数和自定义政策参数不缩放。

读写多处时用 `get_many` 或 `set_many`，原生模式每批只需一次往返。写入、另存与切换成功均返回 `None`。

命令被拒时捕获 `ControlError`，读取 `code`、`tick`、`message`，可定位时另有 `path` 和批内零基 `index`。失败批次不返回部分结果，先前成功的命令仍有效。`VALIDATION_FAILED` 表示唤醒预检未通过，原视图仍可修正。执行失败结束本次运行，原生通信失败抛 `ConnectionError`，详见[错误与断连](design/compiler/compiler.md#52-控制错误与断连)。

### 输出与存档

`run`、`TickRunner` 和 `TickRunner.load` 接受下列关键字参数。每次启动或读档时重新选择。`hashes` 与 `reports` 独立，传 `True` 或 `False` 显式选择，省略或传 `None` 时按实际内核构建取值，Debug 开、Release 关。

| 参数 | 用法 |
|---|---|
| `hashes=None` | 计算起始和每轮末的状态摘要及运行指纹。关闭时 `state_hash=[]`、`fingerprint=None` |
| `reports=None` | 开启时，单次 `run` 的 `reports` 含逐轮明细，`defaults` 汇集借款违约事件。关闭或流式写出时两项及同步 `runner.run(n)` 的返回值均为 `[]` |
| `report_log=None` | 传路径开启流式报告，每完成一轮追加一行 JSON。与 `reports=False` 冲突 |
| `log`、`default_log` | 默认关闭。分别传路径追加资产流水、借款违约事件，独立于报告与哈希。开启流水须提供 `kind(template)` |
| `checkpoint_every=0`、`checkpoint=None` | 周期为非负 `u32`，0 关闭。正数须同时指定路径。例如 `checkpoint_every=10, checkpoint="periodic.json"` 在第 10、20、30 等轮次结束时替换同一文件，续跑仍按绝对轮次计算 |

`runner.step()` 成功返回含 `tick` 的字典，开启报告才有裁员、成交等明细。暂停或终止时返回 `None`。用 `runner.completed` 读取本次启动以来的完成轮数。

输入、各日志、周期档和手动存档须用不同文件，包括硬链接。P0 宏可用 `kernel.save_as(path)` 另存，宏成功返回并应用编辑后写档。轮内失败时报告轮次、阶段和原因，当前运行停止。请从有效存档重新加载。原生程序见[命令行参数和续跑示例](compiler.md#c1-原生模拟)。

## 策略、挂单与调用权限

| 入口 | 操作与限制 |
|---|---|
| `@decide(entity_id=e)`、`@decide(labels=[…], mode=…)` | 将装饰后的函数交给 `strategies["decide"]`。前者或 `each` 收单主体视图，`once` 收域内映射。返回 `(plan, 正整数间隔)`。[标签优先级与旧式上下文](SPEC.md#按主体标签挂载决策) |
| `plan.队列[t]` | 指定绝对轮次，用 `add, find, update, delete` 改计划。登记前删除请求，登记后用 `plan.cancels[t].add(entity_id=e, order_id=o)` 撤销订单剩余量。[队列与字段](design/kernel/kernel-policy.md#python-队列与字段) |
| `Listing(good_id, qty, price_min, price_max, deleted_at, *, seller_id=None, buyer_id=None, duration=None)` | 单边挂单，只指定一方。借贷的报价表示利率。到期轮次由 `deleted_at` 指定 |
| `market()` | `mode="market"` 时必需。读 `kernel.orders.goods/loans/labor`，依次返回三组拟成交。调用 `kernel.pricing(buy, sell)`、`kernel.lending(buy, sell)` [试算](design/python-policy.md)时只传本次取得的原始挂单视图 |
| `Fill(seller_id, buyer_id, good_id, qty, price, duration=None, *, ask_order=None, bid_order=None)` | 市场撮合时附上原卖、买单 ID。直接交易省略两项。仅在 `market` 模式下，主体可直接安排同一决策域内的交易 |
| `allocate()` | `mode="allocate"` 时必需。独立于主体按间隔调用，读 `kernel.orders.goods/loans/labor` 的有效申报，用 `kernel.plan` 直接安排借贷、商品、雇佣、生产和裁员，返回正整数间隔 |
| `kernel.orders.clear() -> None` | 仅本次 `allocate()` 调用可用。提交时移除全部已登记申报和全部预约撤单，保留未来预约新单。回调内仍读原三组。可对空组调用。未调用时不因分配自动扣量或清空 |
| `regulate()`、`admit(fill)` | 分别发布下轮政策、逐笔决定是否准入。需送审时提供 `admit` 并返回布尔值 |
| `order_due(orders)`、`order_debts(debts)`、`declare_bankruptcy(cases)` | 指定[交付排列](SPEC.md#银行交付排序)、[逐笔实付方案](SPEC.md#银行偿债)、破产企业与处置。详见[默认值](design/interfaces.md#2-回调输入与缺省行为)和[清算](SPEC.md#破产裁决与持续清算) |

两种内核模式都调用已挂载且到期的主体策略。`allocate` 模式下 `decide` 仅可写本域 `goods_orders, loan_orders, labor_orders, cancels`，本域五队列只读。可按 `kernel.mode` 分支。见[申报示例](examples.md#5-申报分配与续跑)。

主体可以读取 `kernel.mi`，只有宏观策略和控制入口能读取 `kernel.gi`。第 10 轮、窗口 7 时，行情覆盖第 3–9 轮，全局信息来自第 9 轮末。`kernel.switch` 的权限和生效时点见[切换内核模式](SPEC.md#切换内核模式)。手动中断和宏在 P0 通过 `kernel.state` 干预，见[中断与分支](SPEC.md#中断另存与分支续跑)。
