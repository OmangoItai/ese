# 驱动与策略的交接契约

本篇约定两条执行路径的输入、输出、默认行为和失败边界。调度、权限、业务公式及持久化字段分别由[内核各篇](kernel/kernel.md)规定。调用示例见[使用文档](../README.md)。

## 1. 启动、挂载和续跑

- 新建模拟时显式选择 `mode∈{market,central}`、`runtime∈{hot,compiled}`。`world` 在三种形式中选一项，即不可变初始世界、完整世界字典、仅含 `path` 的映射。字典含 `n_entities,goods,holdings` 和[定义段全部字段](kernel/encoding.md#1-初始世界-v9)。`goods` 行为 `(ID,标签列表,运输轮数)`，`holdings` 行为 `(主体 ID,商品 ID,数量)`。全部使用存储整数。家庭现金只由 `households[id] = (人口, 整户存款)` 注入，不能再列入 `holdings`。这与编码后的世界文件不同，后者已包含全部非零账格。缺项、多余键和重复账格拒绝。
- `TickRunner` 只承载热替换。策略映射接受八个经济入口及 `priority, roster, pricing, lending, kind`。控制宏经 `macros` 有序传入。原生运行由 `build_native` 接收受支持的策略源码，`run` 的 `strategies` 接收已构建程序的 `Path`。编译器识别策略源码中的 `from ese import …`，热替换代码从 `driver.ese_driver` 和 `driver.tick_runner` 导入。
- 当前模式必需的分配入口须可调用。挂载、切换或恢复校验失败均不得发布半成品。新运行首轮为 1。`step()` 尝试一轮，`run(n)` 继续至多 n 轮，暂停或终止时该轮没有业务报告。`save(t,path)` 的 t 必须是刚完成的正轮次。`load` 不执行业务，`resume(path,T,…)` 的 T 是目标完成轮次。
- `mount` 接收完整策略配置。变更生效中的决策域或函数时，`schedule="clear"|"inherit"` 与 `pending="cancel"|"keep"` 是两组等价拼写，只能选一组。它们与[模式切换](kernel/kernel-tick.md#32-中央计划调度)分别处理。恢复时沿用存档中的模式和随机状态，不能把更换策略版本本身当作加载错误。

### 1.1 运行选项

`run(*, seed, ticks, world, strategies, mode, runtime, …) -> dict` 的 `seed` 为 `u64`，`ticks` 为本次至多完成的轮数（`u32`）。`TickRunner(world, strategies, *, mode, runtime, …)` 与 `TickRunner.load(path, strategies, …)` 使用相同的输出约定。原生程序见[命令行](compiler/compiler.md#5-原生命令行与结果)。路径用字符串或文件路径对象。输出选项只在本次运行有效，不从存档继承。

| Python 参数 | 原生参数 | 校验与效果 |
|---|---|---|
| `hashes=None` | `--hashes on` 或 `off` | 布尔值，控制起始和轮末的状态摘要及运行指纹 |
| `reports=None` | `--reports on` 或 `off` | 布尔值，控制逐轮明细，与哈希独立。两开关省略时分别按实际内核构建取值，Debug 开、Release 关 |
| `report_log=None` | `--log FILE` | 指定路径即开启报告，逐个完成轮次追加一行 UTF-8 JSON，释放已写明细。与显式 `reports=False` 冲突 |
| `log=False`、`default_log=None` | `--moves FILE`、`--default-log FILE` | 按路径分别启用资产流水和违约事件，不依赖前两开关。开启资产流水必须有 `kind` |
| `checkpoint_every=0`、`checkpoint=None` | `--checkpoint-every N`、`--checkpoint FILE` | 非布尔 `u32`。0 关闭，正数须给出独立路径。仅在成功完成的绝对轮次 `t % N == 0` 时写入该轮末状态 |

驱动在执行前检查配置，拒绝无效开关、整数越界和文件冲突。输入、各日志、周期档和其他存档不得指向同一文件，检查包括硬链接。手动轮末存档及 P0 的 `kernel.save_as(path)` 均独立于周期存档。先在目标目录写完临时文件再替换。宏另存在本宏成功返回并应用编辑后执行，恢复从下一条宏继续。详见[存档与续跑](kernel/kernel-snapshot.md)。

配置、装载失败时不启动该次运行。进入轮次后失败须带出轮次、阶段、原因，结束该次运行。Python 抛出异常，原生程序向标准错误报告并非零退出。不得用失败轮覆盖有效存档、发布成功结果或原地重试。重放从有效存档另建运行，既有追加日志不会自动截断。

## 2. 回调输入与缺省行为

按[可见范围](kernel/kernel-policy.md#52-决策通道)构造只读输入。不得通过嵌套调用、缓存旧句柄或另一个世界借用权限。宏和手动中断可在 P0 编辑工作状态，宏观策略只能按本入口的规则提交操作。

| 调用 | 成功返回 | 缺省及边界 |
|---|---|---|
| `decide(me, plan)` 或 `decide(subjects, plan)` | 二元组 `(本次 plan, 正整数间隔)`，布尔值非法 | 无决策挂载的主体不回调。专属和 `each` 接收单一私有视图，`once` 接收以整数 ID 为键的映射。旧式函数或 `entities/labels/default` 映射接收带 `self_, t, mi, gov` 的上下文及同一计划 |
| `regulate()` | `RegulateDecl(tax_ratio=(0, 1), gov_next=None)`。税率为整数对，其他参数为字符串键和整数值，`None` 生成空映射 | 缺省沿用现行税率和政策。显式返回的新政策在下一轮可见。热替换兼容必需一个形参的旧入口，传入 `DecisionCtx(None)`，不向编译层扩展此签名 |
| `market()` | 依次为商品、借贷、雇佣三组有序拟成交，含空组 | 市场模式每轮均调用，空订单也要提供此入口。先校验整份，再逐笔执行 |
| `allocate()` | 正整数间隔 | 中央计划必需。通过 `kernel.plan` 提交增量，空计划也须返回间隔 |
| `admit(fill)` | 布尔值 | 发生需送审的拟成交时必须提供。拒绝只跳过该笔。直接借贷和直接雇佣免审 |
| `order_due(ids)` | 当前到期 ID 的完整排列 | 默认按 ID 升序。仅排序，无权改写交付 |
| `order_debts(ids, info)` | 依次指定 `(债务 ID, 实付存储额)` 的完整排列 | `info[id]` 给出排序前的 `outstanding, cash`。缺省按 ID 升序逐笔尽付。每笔仍按执行时余额校验 |
| `declare_bankruptcy(cases)` | `(新增破产 ID 序列, 处置序列)` | 缺省均为空。兼容只返回新增 ID 序列。详见[持续清算](kernel/kernel-business.md#持续清算与终止) |

`pricing` 和 `lending` 是市场主动选择的[试算函数](python-policy.md)。`kind(template)` 是开启资产流水后必需的分类函数。三者不增加调度阶段。指令的字段见[Python 队列](kernel/kernel-policy.md#python-队列与字段)。`Listing` 仅表达单边请求。市场 `Fill` 要附原始 `ask_order, bid_order`，直接 `Fill` 不得伪造这两个 ID。

### 2.1 两端类型与校验

编译入口保留上表的形参和返回语义。适配器将策略值转换为下表类型，核对必填、未知或重复字段、序列形状、数值范围及布尔类型。整数拒绝布尔或浮点代替。内核再核对作用域、权限、来源、排序、余量及业务约束。输入只读，原生借用最迟在回调返回时结束，计划编辑句柄只在本次回调有效。

| 入口 | 原生输入 | 交给内核的结果 |
|---|---|---|
| `decide`、`allocate` | 前者取单主体或按 `u32` ID 排序的主体资料及局部计划，后者在通道内取全局计划 | 本次计划的有序编辑及非零 `u32` 间隔，拒绝替换计划句柄 |
| `regulate` | 无参数 | 税率 `(i64,i64)`，政策为字符串到 `i64` 的映射。内核登记银行与政府 ID |
| `market`、`admit` | 前者无参数，从通道取三类订单。后者取一笔只读拟成交 | 前者为三组按返回顺序排列的 `Fill`，后者为 `bool` |
| `pricing`、`lending` | 买卖双方只读主体资料，后者另有原始买、卖单 | 依[试算规则](python-policy.md)检查比例或拒绝，市场收到定点 `i64` 或 `None` |
| `order_due`、`order_debts` | `u64` ID 序列，债务另附按 ID 索引的两项 `i64` | 分别为 `Vec<u64>`、`Vec<(u64,i64)>`。内核核对全排列和实际可付额 |
| `declare_bankruptcy` | 偿债后的企业资料，按 `u32` ID 索引 | `Vec<u32>` 及有序的[处置指令](kernel/kernel-business.md#持续清算与终止)。未挂载则不构造输入 |
| `kind` | 搬运模板名 | 可写入 JSON 的分类值。只影响该条流水 |
| P0 宏 | 条件和动作均无参数，编辑限本世界控制阶段 | 条件返回布尔值。动作经控制通道提交切换、编辑、另存与继续信号 |

## 3. 执行结果

- 热替换的 `step() -> dict | None` 在暂停或终止时返回 `None`，成功时给出 `tick`。详细报告开启时还包括 `expired, cleared_past, skipped, proposed, layoffs, accepted, cleared_now`。`layoffs` 每条给出 `entity_id, requested, actual`，含实际为零的指令。既往到期与本轮即时交付分别列 ID。单次运行的逐轮明细另含 `moves`、`defaults`。
- 单次 `run` 的公共结果为 `seed, ticks, state_hash, fingerprint, replay_match, defaults, bankrupt, reports`，见[记录与计算](kernel/encoding.md#3-资产流水与结果)。原生程序另给 `status, tick, mode`。JSON 对象中的整数键写作十进制字符串。关闭哈希返回 `state_hash=[]` 和 `fingerprint=null`。关闭报告或流式写出时 `reports=[]`、`defaults=[]`，`TickRunner.run(n)` 也返回空列表，完成轮数独立计数。
- `experiment` 固定世界、运行方式、模式、观察轮数和种子序列，至少两个不同种子。热替换各组替换指定映射键。原生各组替换唯一同名顶层函数的源码，保留装饰器并逐组构建。返回组名到按输入种子顺序排列的报告列表。对照必须检查实际受影响业务，不能用“不同种子必然不同”作断言。

## 4. 从历史差异中保留的验收算例

以下用例给出无须查旧源码即可判断的输入和预期。证据列定位到发现差异时的记录。旧版 `allocate(plan)` 和内核自动撮合不再作为兼容入口。

| 场景 | 应观察到的结果 | 依据 |
|---|---|---|
| 在两批企业 a、b 的 `products` 和 `stock` 各放一个未知名称 | 按批次及字段得到 4 个 `REFERENCE` 错误。另一例让机构库存、配方输入、配方输出、企业抽样候选和库存各有两个未知名称，得到 10 个独立错误，不追加依赖于候选数的错误，不发布缓存 | [静态诊断](history/PLAN-AUDIT.md#差异与复审) |
| 同轮有借贷、商品、雇佣和即时交付，在准入回调中分别延迟商品或雇佣 | 借贷完成后才执行商品，雇佣还须等待裁员。各队 FIFO，商品与雇佣送审先后允许互换。两种完成顺序的报告与存档一致。不能强制雇佣先送审 | [并行联调](history/PLAN-13.md#并行存档与联调) |
| 第 1 轮开工 2 倍，每倍产 1、耗时 3。第 2 轮 P0 将配方改为每倍产 5、耗时 2，再开工 3 倍 | 第 4 轮分别入库 2 和 15。第 2 轮发布的在制记录无重复。第 1、2 轮末任取存档续跑，结果相同。旧档确无开工记录时按档内配方补齐 | [开工记录](history/PLAN-AUDIT.md#差异与复审) |
| 第 1 轮预排第 2、3 轮，返回 30。在第 2 轮末存档，改变版本但保留域成员。第 3 轮后续阶段失败后从原档重建 | 加载不调用策略，第 2 轮不重放，成功路径第 3 轮只执行一次，下一次决策仍在 31。更改成员形成的新域在首个可决策轮调用一次 | [排程与续跑](history/PLAN-13.md#并行存档与联调) |
| 两企业共享生产资格，继承后原直接交易双方分属不同域 | 双方均可取消整笔，合并时只删除一次。不得单方改写成交条件或读另一方私有状态。已登记挂单在同模式热替换后仍存在 | [权限复核](history/PLAN-AUDIT.md#内核-5-与-python-策略) |
| 按期初 3 份矿、资金 20 开工，仅将第 3 轮到货改至第 4 轮 | 分别核对库存瞬时缺口、最低周转金和期间差额，详见[手算表](loader/model.md#4-可手算的验收输入) | [M4、M5](history/PLAN-14-M8.md#m4-产业结构求解与-m5-资源配置验收) |

完整矩阵分为[全局](ACCEPTANCE.md)、[编译](compiler/compiler-acceptance.md)和 [Loader](loader/loader-acceptance.md)。以各分篇为准处理超出上述算例的情形。
