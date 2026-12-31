# 驱动与策略的交接契约

本篇约定两条执行路径的输入、输出、默认行为和失败边界。调度、权限、业务公式及持久化字段分别由[内核各篇](kernel/kernel.md)规定。调用示例见[使用文档](../README.md)。

下文默认使用存储整数。选择[实际值访问](units.md)时按字段换算，沿用本篇的权限、有效期、校验和失败边界。

## 1. 启动、挂载和续跑

- 新建模拟时显式选择内核模式 `mode∈{market,allocate}` 和运行方式 `runtime∈{hot,compiled}`。`world` 在三种形式中选一项，即不可变初始世界、完整世界字典、仅含 `path` 的映射。字典含 `n_entities,goods,holdings` 和[定义段全部字段](kernel/encoding.md#1-初始世界-v9)。`goods` 行为 `(ID,标签列表,运输轮数)`，`holdings` 行为 `(主体 ID,商品 ID,数量)`。全部使用存储整数。家庭现金只由 `households[id] = (人口, 整户存款)` 注入，不能再列入 `holdings`。这与编码后的世界文件不同，后者已包含全部非零账格。缺项、多余键和重复账格拒绝。
- `TickRunner` 只承载热替换。策略映射接受八个经济入口及 `priority, roster, pricing, lending, kind`。控制宏经 `macros` 有序传入。原生运行由 `build_native` 接收受支持的策略源码，`run` 的 `strategies` 接收已构建程序的 `Path`。编译器识别策略源码中的 `from ese import …`，热替换代码从 `driver.ese_driver` 和 `driver.tick_runner` 导入。
- 所选内核模式对应的 `market` 或 `allocate` 必须可调用。挂载、切换或恢复校验失败均不得发布半成品。新运行首轮为 1。`step()` 尝试一轮，`run(n)` 继续至多 n 轮，暂停或终止时该轮没有业务报告。`save(t,path)` 的 t 必须是刚完成的正轮次。`load` 不执行业务，`resume(path,T,…)` 的 T 是目标完成轮次。
- `mount` 接收完整策略配置。变更生效中的决策域或函数时，`schedule="clear"|"inherit"` 与 `pending="cancel"|"keep"` 是两组等价拼写，只能选一组。它们与[内核模式切换](kernel/kernel-tick.md#32-allocate-调度)分别处理。恢复时沿用存档中的内核模式和随机状态，不能把更换策略版本本身当作加载错误。
- 两种内核模式都按[到期批次](kernel/kernel-policy.md#到期调度)调用已挂载的 `decide`。`allocate()` 独立计时。只挂 `allocate()` 时无主体调用。共用主体函数可按 `kernel.mode` 分支。两种运行方式均须执行实际选中的分支并检查权限。

### 1.1 运行选项

`run(*, seed, ticks, world, strategies, mode, runtime, …) -> dict` 为默认调用。`seed` 为 `u64`，`ticks` 为本次至多完成的轮数（`u32`）。`TickRunner(world, strategies, *, mode, runtime, …)` 与 `TickRunner.load(path, strategies, …)` 使用相同的输出约定。原生程序见[命令行](compiler/compiler.md#5-原生命令行与结果)。路径用字符串或文件路径对象。输出选项只在本次运行有效，不从存档继承。

| Python 参数 | 原生参数 | 校验与效果 |
|---|---|---|
| `units="storage"` | `--units storage` 或 `actual` | `actual` 时策略、宏和账格查询按世界的实际单位读写。世界字典、返回报告和持久化数据仍为存储整数。新建和续跑各选一次 |
| `hashes=None` | `--hashes on` 或 `off` | 布尔值，控制起始和轮末的状态摘要及运行指纹 |
| `reports=None` | `--reports on` 或 `off` | 布尔值，控制逐轮明细，与哈希独立。两开关省略时分别按实际内核构建取值，Debug 开、Release 关 |
| `report_log=None` | `--log FILE` | 指定路径即开启报告，逐个完成轮次追加一行 UTF-8 JSON，释放已写明细。与显式 `reports=False` 冲突 |
| `log=False`、`default_log=None` | `--moves FILE`、`--default-log FILE` | 按路径分别启用资产流水和违约事件，不依赖前两开关。开启资产流水必须有 `kind` |
| `checkpoint_every=0`、`checkpoint=None` | `--checkpoint-every N`、`--checkpoint FILE` | 非布尔 `u32`。0 关闭，正数须给出独立路径。仅在成功完成的绝对轮次 `t % N == 0` 时写入该轮末状态 |
| `interactive=False` | `--interactive` | 仅单次模拟可启用。布尔值，开启后按 [§1.2](#12-暂停与唤醒)控制同一实例。`experiment` 沿用原批量接口 |

驱动在执行前检查配置，拒绝无效开关、整数越界和文件冲突。输入、各日志、周期档和其他存档不得指向同一文件，检查包括硬链接。手动轮末存档及 P0 的 `kernel.save_as(path)` 均独立于周期存档。先在目标目录写完临时文件再替换。宏另存在本宏成功返回并应用编辑后执行，恢复从下一条宏继续。详见[存档与续跑](kernel/kernel-snapshot.md)。

配置、装载失败时不启动该次运行。宏、策略或业务执行失败须带出轮次、阶段、原因，结束该次运行。Python 抛出异常，原生程序向标准错误报告并非零退出。不得用失败轮覆盖有效存档、发布成功结果或原地重试。重放从有效存档另建运行，既有追加日志不会自动截断。暂停中的命令错误与唤醒预检失败见 §1.2。

### 1.2 暂停与唤醒

[RC1](../PLAN.md#rc1-运行暂停与恢复) 规定两端共用以下控制接口。单次 `run(..., interactive=True) -> RunControl` 或热替换 `runner.run(n, *, interactive=True) -> RunControl` 启动本次运行并返回控制句柄，调用方可在业务运行中发命令。热替换直接访问同一实例，编译方式由驱动持有同一个[驻留原生进程](compiler/compiler.md#51-交互控制协议)。控制句柄只对应本次运行，无须另建会话。未开启时保留 §3 的同步返回、`runner.interrupt()`、`runner.step()`、`runner.run(n)` 和宏内 `kernel.run()`。`TickRunner.resume(path,T,…)` 始终从档恢复至目标完成轮次 T。

| `RunControl` 操作 | 允许状态、返回值与生效时点 |
|---|---|
| `status() -> dict` | 返回一次一致的 `{status, completed_tick, control_tick, next_macro}`。轮次为 `u32`，宏序号为非负整数。`completed_tick` 是绝对已完成轮次，停稳时另两项为所在轮及下一宏零基序号，其余状态两项均为 `None`。只读属性 `paused: bool` 仅在 `status="paused"` 时为真 |
| `pause() -> None` | 运行中 `running → pause_requested`，与 `interrupt() -> None` 请求同一标志。返回只表示收到。等待停稳或已停稳时重复请求无副作用 |
| `wait() -> dict` | 阻塞至 `paused` 或本次结束。暂停返回上述状态，完成和主动终止均返回 §3 的结果。已达到该状态则立即返回，反复等待不消费结果。执行或通信失败抛出对应异常 |
| `state`、下表读写、`save(path) -> None`、`switch(mode, *, pending) -> None` | 仅 `paused`。访问当前 `kernel.state`，另存等同 `kernel.save_as(path)`，切换按 [§3.2](kernel/kernel-tick.md#32-allocate-调度)立即处理。均保持暂停 |
| `resume() -> None`、`step() -> None` | 仅 `paused`。同步完成[恢复预检](kernel/kernel-state.md#恢复与编辑)，通过后转为 `running` 并返回，调用方用 `wait()` 等待下一次停稳或结束。单步至多完成一轮 |
| `stop() -> None` | 运行或等待停稳时置 `stop_requested`，按 [P0](kernel/kernel-tick.md#p0-运行控制)收尾。已暂停直接结束，无须唤醒。重复终止请求及已终止后再终止无副作用 |

`stop_requested` 只接受 `status()`、`wait()` 和 `stop()`。正常耗尽轮数为 `completed`，显式终止为 `terminated`。终态由驱动保留最后状态与结果，失败时保留异常供 `wait()` 及 `status()` 重新抛出，不再向进程发命令。并发控制调用按受理次序串行处理，等待通知不占用命令通道。交互运行存续期间不能在同一实例另行启动 `run` 或同步单步。交互命令的越序、越权、参数、暂停中另存或预检错误只拒绝该请求，Python 抛出 `ControlError`，字段见[控制错误](compiler/compiler.md#52-控制错误与断连)。已经进入 P0 切换或宏、策略、业务执行的错误按 [§3.1](kernel/kernel-tick.md#31-market-调度)处理。

#### 暂停读写

路径 `StatePath = list[str 或非负整数]` 相对 [v9 的工作状态](kernel/encoding.md#2-运行存档)，不含 P0 外层。对象用字符串键，包括十进制 ID 和轮次键，数组用零基整数下标，布尔值不可作下标。空路径指整个状态。`get` 和 `get_many` 返回独立值，改返回值不写回。直接使用 `kernel.state`、暂停的 `runner.state` 或 `RunControl.state` 时遵守同一[权限和有效期](kernel/kernel-policy.md#51-主体策略宏观策略与实验控制)。

| 句柄方法 | 操作和返回 |
|---|---|
| `get(path: StatePath) -> Value` | 读取一个值或子树。缺键、错层、下标越界报错 |
| `set(path: StatePath, value: Value) -> None` | 替换目标。对象可写入新键，父节点须存在。数组改长度或删除成员用整个容器替换。空值按字段含义写入 |
| `get_many(paths: list[StatePath]) -> list[Value]` | 一次请求按输入顺序返回同一工作状态的值，重复路径重复返回，空输入返回空列表。失败不返回部分结果 |
| `set_many(items: list[tuple[StatePath, Value]]) -> None` | 一次请求按输入顺序试写，后项可见前项，重复路径最后一次写入生效。整批成功才对外可见，空批无操作 |

`Value` 采用状态字段的结构和[单位](units.md#3-各入口的处理顺序)。按输入顺序检查路径、表示范围和写入约束，批内首个失败项报告零基 `index` 和 `path`。失败时整条命令不生效，先前成功命令的修改保留。只暂存涉及的修改，不做全局一致性校验。成功返回后可立即读回。存档、唤醒和正式账格检查分别按 [§7.3](kernel/kernel-snapshot.md#73-中断与分支实验)、[§2](kernel/kernel-state.md#恢复与编辑)和 [§6.1](kernel/kernel-invariants.md#61-检查时点)处理。

## 2. 回调输入与缺省行为

按[可见范围](kernel/kernel-policy.md#52-决策通道)构造只读输入。不得通过嵌套调用、缓存旧句柄或另一个世界借用权限。宏和手动中断可在 P0 编辑工作状态，宏观策略只能按本入口的规则提交操作。

轮前控制函数无参，条件和函数体的顺序、默认动作及冲突见 [P0](kernel/kernel-tick.md#p0-运行控制)。在控制函数体内，`kernel.pause() -> None`、`kernel.run() -> None`、`kernel.stop() -> None` 分别请求暂停、继续和终止。`kernel.save_as(path) -> None` 申请另存。请求在函数成功返回后处理，不递归调用本轮。

| 调用 | 成功返回 | 缺省及边界 |
|---|---|---|
| `decide(self, plan)` 或 `decide(subjects, plan)` | 二元组 `(本次 plan, 正整数间隔)`，布尔值非法 | 无决策挂载的主体不回调。专属和 `each` 接收单一私有视图，`once` 接收以整数 ID 为键的映射。旧式函数或 `entities/labels/default` 映射接收带 `self_, t, mi, gov` 的上下文及同一计划 |
| `regulate()` | `RegulateDecl(tax_ratio=(0, 1), gov_next=None)`。税率为整数对，其他参数为字符串键和整数值，`None` 生成空映射 | 缺省沿用现行税率和政策。显式返回的新政策在下一轮可见。热替换兼容必需一个形参的旧入口，传入 `DecisionCtx(None)`，不向编译层扩展此签名 |
| `market()` | 依次为商品、借贷、雇佣三组有序拟成交，含空组 | `market` 模式下每轮均调用，空订单也要提供此入口。先校验整份，再逐笔执行 |
| `allocate()` | 正整数间隔 | `mode="allocate"` 时必需。到期时从 `kernel.orders` 读 P3.1 后的三组申报，通过 `kernel.plan` 编辑全局五队列，可请求清空申报。空计划也须返回间隔 |
| `admit(fill)` | 布尔值 | 发生需送审的拟成交时必须提供。拒绝只跳过该笔。直接借贷和直接雇佣免审 |
| `order_due(orders)` | 当前到期 ID 的完整排列 | 只读[本批成交单](kernel/kernel-business.md#45-一般商品订单的成交与交付)，按 ID 升序输入，默认同序交付。仅排序，无权改写交付 |
| `order_debts(debts)` | 依次指定 `(debt.id, amount)` 的完整排列 | 按 ID 升序读取[本批记录](kernel/kernel-business.md#46-统一偿债与借款违约--p12)，仅本次调用有效。缺省按 ID 升序逐笔尽付。每笔仍按执行时余额校验 |
| `declare_bankruptcy(cases)` | `(新增破产 ID 序列, 处置序列)` | 缺省均为空。兼容只返回新增 ID 序列。详见[持续清算](kernel/kernel-business.md#持续清算与终止) |

`pricing` 和 `lending` 是 `market` 可选用的[试算函数](python-policy.md)。`kind(template)` 是开启资产流水后必需的分类函数。三者不增加调度阶段。指令的字段见[Python 队列](kernel/kernel-policy.md#python-队列与字段)。`Listing` 仅表达单边请求。市场撮合的 `Fill` 要附原始 `ask_order, bid_order`，直接 `Fill` 不得伪造这两个 ID。

| `allocate` 模式下的操作 | 授权和拒绝条件 |
|---|---|
| 主体 `decide` | 只可写本域 `goods_orders, loan_orders, labor_orders, cancels`。本域五队列只读，对任一队列的直接指令执行 `add/update/delete` 均报错，包括继承项和未命中筛选的写操作。不能访问 `kernel.orders, kernel.plan, kernel.gi`。政府作为主体同样受限，`regulate` 不代主体申报 |
| `kernel.orders.clear() -> None` | 仅当前世界本次 `allocate` 的订单通道可无参调用。标记整体清空 [P3.2 快照](kernel/kernel-policy.md#52-决策通道)中的三组有效申报和全部预约撤单，空组也允许。未来预约新单保留。调用内仍读同一快照。单组、订单记录及过期或跨世界句柄均无此权限 |
| 提交 | 清空标记、全局五队列增量和间隔一并校验、提交。未请求不清空。单笔交易遭拒不撤回清空。回调异常、越权、非法返回或整轮失败按 §1.1 处理，不发布部分结果 |

### 2.1 两端类型与校验

编译入口保留上表的形参和返回语义。适配器将策略值转换为下表类型，核对必填、未知或重复字段、序列形状、数值范围及布尔类型。整数拒绝布尔或浮点代替。内核再核对作用域、权限、来源、排序、匹配剩余量、订单剩余量及业务约束。输入只读，原生借用最迟在回调返回时结束，计划编辑句柄只在本次回调有效。

申报沿用[订单字段与视图](kernel/kernel-state.md#21-统一订单-order)。两端的商品、借贷和家庭劳动力卖单均须填 `price_min, price_max: i64`，单一报价用相等的端点表示。缺项或 `None` 报错，显式零仍读作整数零。借贷期限为正 `u32`，企业工资由内核在登记时写入。直接交易始终要求 `price: i64`。

| 入口 | 原生输入 | 交给内核的结果 |
|---|---|---|
| `decide`、`allocate` | 前者取单主体或按 `u32` ID 排序的主体资料及局部计划，后者在通道内取三组只读申报及全局计划 | 本次计划的有序编辑及非零 `u32` 间隔，拒绝替换计划句柄。`allocate` 另交本次清空标记（`bool`，初值 `false`） |
| `regulate` | 无参数 | 税率 `(i64,i64)`，政策为字符串到 `i64` 的映射。内核登记银行与政府 ID |
| `market`、`admit` | 前者无参数，从通道取三类订单。后者取一笔只读拟成交 | 前者为三组按返回顺序排列的 `Fill`，后者为 `bool` |
| `pricing`、`lending` | 买卖双方只读主体资料，后者另有原始买、卖单 | 依[试算规则](python-policy.md)检查比例或拒绝，`market` 收到定点 `i64` 或 `None` |
| `order_due` | `&[&Order]`，复用[§2.1](kernel/kernel-state.md#21-统一订单-order)字段和 U1 数量、价格精度 | `Vec<u64>`，内核核对全排列 |
| `order_debts` | `&[DueDebt]`，字段类型见 [§4.6](kernel/kernel-business.md#46-统一偿债与借款违约--p12) | `Vec<(u64,i64)>`。两端拒绝旧双参数入口，按 U1 编码实付额，内核核对全排列和实际可付额 |
| `declare_bankruptcy` | 偿债后的企业资料，按 `u32` ID 索引 | `Vec<u32>` 及有序的[处置指令](kernel/kernel-business.md#持续清算与终止)。未挂载则不构造输入 |
| `kind` | 搬运模板名 | 可写入 JSON 的分类值。只影响该条流水 |
| P0 宏 | 条件和动作均无参数，编辑限本世界控制阶段 | 条件返回布尔值。动作经控制通道提交切换、编辑、另存与继续信号 |

## 3. 执行结果

- 热替换的 `step() -> dict | None` 在暂停或终止时返回 `None`，成功时给出 `tick`。详细报告开启时还包括 `expired, cleared_past, skipped, proposed, layoffs, accepted, cleared_now`。`layoffs` 每条给出 `entity_id, requested, actual`，含实际为零的指令。既往到期与本轮即时交付分别列 ID。单次运行的逐轮明细另含 `moves`、`defaults`。
- 单次 `run` 的公共结果为 `seed, ticks, state_hash, fingerprint, replay_match, defaults, bankrupt, reports`，见[记录与计算](kernel/encoding.md#3-资产流水与结果)。原生程序另给 `status, tick, mode`。JSON 对象中的整数键写作十进制字符串。关闭哈希返回 `state_hash=[]` 和 `fingerprint=null`。关闭报告或流式写出时 `reports=[]`、`defaults=[]`，`TickRunner.run(n)` 也返回空列表，完成轮数独立计数。
- 交互运行两端的最终结果均含 `status, tick, mode`。`ticks` 只计本次成功完成的轮数，`tick` 是下一业务轮次。暂停通知不构造最终结果，不追加报告、流水、摘要或周期档。成功结束只结算一次。
- `experiment` 固定世界、运行方式、内核模式、观察轮数和种子序列，至少两个不同种子。热替换各组替换指定映射键。原生各组替换唯一同名顶层函数的源码，保留装饰器并逐组构建。返回组名到按输入种子顺序排列的报告列表。对照必须检查实际受影响业务，不能用“不同种子必然不同”作断言。

## 4. 从历史差异中保留的验收算例

以下用例给出无须查旧源码即可判断的输入和预期。证据列定位到发现差异时的记录。旧版 `allocate(plan)` 和内核自动撮合不再作为兼容入口。

| 场景 | 应观察到的结果 | 依据 |
|---|---|---|
| 在两批企业 a、b 的 `products` 和 `stock` 各放一个未知名称 | 按批次及字段得到 4 个 `REFERENCE` 错误。另一例让机构库存、配方输入、配方输出、企业抽样候选和库存各有两个未知名称，得到 10 个独立错误，不追加依赖于候选数的错误，不发布缓存 | [静态诊断](history/PLAN-AUDIT.md#差异与复审) |
| 同轮有借贷、商品、雇佣和即时交付，在准入回调中分别延迟商品或雇佣 | 借贷完成后才执行商品，雇佣还须等待裁员。各队 FIFO，商品与雇佣送审先后允许互换。两种完成顺序的报告与存档一致。不能强制雇佣先送审 | [并行联调](history/PLAN-13.md#并行存档与联调) |
| 第 1 轮开工 2 倍，每倍产 1、耗时 3。第 2 轮 P0 将配方改为每倍产 5、耗时 2，再开工 3 倍 | 第 4 轮分别入库 2 和 15。第 2 轮发布的在制记录无重复。第 1、2 轮末任取存档续跑，结果相同。旧档确无开工记录时按档内配方补齐 | [开工记录](history/PLAN-AUDIT.md#差异与复审) |
| 第 1 轮预排第 2、3 轮，返回 30。在第 2 轮末存档，改变版本但保留域成员。第 3 轮后续阶段失败后从原档重建 | 加载不调用策略，第 2 轮不重放，成功路径第 3 轮只执行一次，下一次决策仍在 31。更改成员形成的新域在首个可决策轮调用一次 | [排程与续跑](history/PLAN-13.md#并行存档与联调) |
| `market` 模式下，两企业共享生产资格，继承后原直接交易双方分属不同域 | 双方均可取消整笔，合并时只删除一次。不得单方改写成交条件或读另一方私有状态。内核模式不变时，热替换保留已登记挂单 | [权限复核](history/PLAN-AUDIT.md#内核-5-与-python-策略) |
| 按期初 3 份矿、资金 20 开工，仅将第 3 轮到货改至第 4 轮 | 分别核对库存瞬时缺口、最低周转金和期间差额，详见[手算表](loader/model.md#4-可手算的验收输入) | [M4、M5](history/PLAN-14-M8.md#m4-产业结构求解与-m5-资源配置验收) |

完整矩阵分为[全局](ACCEPTANCE.md)、[编译](compiler/compiler-acceptance.md)和 [Loader](loader/loader-acceptance.md)。以各分篇为准处理超出上述算例的情形。
