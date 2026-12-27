# 驱动与策略的交接契约

本篇约定两条执行路径的输入、输出、默认行为和失败边界。调度、权限、业务公式及持久化字段分别由[内核各篇](kernel/kernel.md)规定。调用示例见[使用文档](../docs/README.md)。

## 1. 启动、挂载和续跑

- 新建模拟时显式选择 `mode∈{market,central}`、`runtime∈{hot,compiled}`。`world` 在三种形式中选一项，即不可变初始世界、完整世界字典、仅含 `path` 的映射。字典含 `n_entities,goods,holdings` 和[定义段全部字段](kernel/encoding.md#1-初始世界-v9)。`goods` 行为 `(ID,标签列表,运输轮数)`，`holdings` 行为 `(主体 ID,商品 ID,数量)`。全部使用存储整数。家庭现金只由 `households[id] = (人口, 整户存款)` 注入，不能再列入 `holdings`。这与编码后的世界文件不同，后者已包含全部非零账格。缺项、多余键和重复账格拒绝。
- `TickRunner` 只承载热替换。策略映射接受八个经济入口及 `priority, roster, pricing, lending, kind`。控制宏经 `macros` 有序传入。原生运行由 `build_native` 接收受支持的策略源码，`run` 的 `strategies` 接收已构建程序的 `Path`。编译器识别策略源码中的 `from ese import …`，热替换代码从 `driver.ese_driver` 和 `driver.tick_runner` 导入。
- 当前模式必需的分配入口须可调用。挂载、切换或恢复校验失败均不得发布半成品。新运行首轮为 1。`step()` 尝试一轮，`run(n)` 继续至多 n 轮，暂停或终止时该轮没有业务报告。`save(t,path)` 的 t 必须是刚完成的正轮次。`load` 不执行业务，`resume(path,T,…)` 的 T 是目标完成轮次。
- `mount` 接收完整策略配置。变更生效中的决策域或函数时，`schedule="clear"|"inherit"` 与 `pending="cancel"|"keep"` 是两组等价拼写，只能选一组。它们与[模式切换](kernel/kernel-tick.md#32-中央计划调度)分别处理。恢复时沿用存档中的模式和随机状态，不能把更换策略版本本身当作加载错误。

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

## 3. 执行结果

- 热替换的 `step()` 返回 `tick, expired, cleared_past, skipped, proposed, layoffs, accepted, cleared_now`。`layoffs` 每条给出 `entity_id, requested, actual`，含实际为零的指令。既往到期与本轮即时交付分别列 ID。搬运与违约由驱动另收集。
- 单次 `run` 的公共结果为 `seed, ticks, state_hash, fingerprint, replay_match, defaults, bankrupt`，见[记录与计算](kernel/encoding.md#3-资产流水与结果)。原生程序另给 `status, tick, mode, reports`。JSON 对象中的整数键写作十进制字符串。
- `experiment` 固定世界、运行方式、模式、观察轮数和种子序列，至少两个不同种子。热替换各组替换指定映射键。原生各组替换唯一同名顶层函数的源码，保留装饰器并逐组构建。返回组名到按输入种子顺序排列的报告列表。对照必须检查实际受影响业务，不能用“不同种子必然不同”作断言。

## 4. 从历史差异中保留的验收算例

以下用例给出无须查旧源码即可判断的输入和预期。证据列定位到发现差异时的记录。旧版 `allocate(plan)` 和内核自动撮合不再作为兼容入口。

| 场景 | 应观察到的结果 | 依据 |
|---|---|---|
| 在两批企业 a、b 的 `products` 和 `stock` 各放一个未知名称 | 按批次及字段得到 4 个 `REFERENCE` 错误。另一例让机构库存、配方输入、配方输出、企业抽样候选和库存各有两个未知名称，得到 10 个独立错误，不追加依赖于候选数的错误，不发布缓存 | [静态诊断](history/PLAN-AUDIT.md#差异与复审) |
| 同轮有借贷、商品、雇佣和即时交付，在准入回调中分别延迟商品或雇佣 | 借贷完成后才执行商品，雇佣还须等待裁员。各队 FIFO，商品与雇佣送审先后允许互换。两种完成顺序的报告与存档一致。不能强制雇佣先送审 | [并行联调](history/PLAN-13.md#并行存档与联调) |
| 第 1 轮开工 2 倍，每倍产 1、耗时 3。第 2 轮 P0 将配方改为每倍产 5、耗时 2，再开工 3 倍 | 第 4 轮分别入库 2 和 15。第 2 轮发布的在制记录无重复。第 1、2 轮末任取存档续跑，结果相同。旧档确无开工记录时按档内配方补齐 | [开工记录](history/PLAN-AUDIT.md#差异与复审) |
| 第 1 轮预排第 2、3 轮，返回 30。在第 2 轮末存档，改变版本但保留域成员。然后使第 3 轮后续阶段失败并重试 | 加载不调用策略，第 2 轮不重放，第 3 轮最终只执行一次，下一次决策仍在 31。更改成员形成的新域在首个可决策轮调用一次 | [排程与续跑](history/PLAN-13.md#并行存档与联调) |
| 两企业共享生产资格，继承后原直接交易双方分属不同域 | 双方均可取消整笔，合并时只删除一次。不得单方改写成交条件或读另一方私有状态。已登记挂单在同模式热替换后仍存在 | [权限复核](history/PLAN-AUDIT.md#内核-5-与-python-策略) |
| 按期初 3 份矿、资金 20 开工，仅将第 3 轮到货改至第 4 轮 | 分别核对库存瞬时缺口、最低周转金和期间差额，详见[手算表](loader/model.md#4-可手算的验收输入) | [M4、M5](history/PLAN-14-M8.md#m4-产业结构求解与-m5-资源配置验收) |

完整矩阵分为[全局](ACCEPTANCE.md)、[编译](compiler/compiler-acceptance.md)和 [Loader](loader/loader-acceptance.md)。以各分篇为准处理超出上述算例的情形。
