## Part 5 策略接口

### 5.1 主体策略、宏观策略与实验控制

八个经济策略入口按权限分为两类。`decide` 是主体策略。政府、订单分配和银行的其余七个入口是宏观策略，按职责获得全局操作权限。政府和银行的背景性职责与其经济实体身份分开。宏和用户中断属于[实验控制](kernel-tick.md#p0-运行控制)，不计入八个入口。`run_tick` 是内核总调度入口。

| 角色 | 入口 | 调用阶段 | 输入范围 → 返回值 |
|---|---|---|---|
| 主体 | `decide` | P2.1 | 作用域内的 `self`、`plan` → `(plan, next_tick)` |
| 政府 | `regulate` | P2.2 | 政府职责范围内的只读输入 → 下一 `tick` 的税率与规则参数 |
| 订单分配 | `allocate()`（中央计划） | P3.2 | 无参，经 `kernel.plan` 查改全局五队列，返回正整数 `next_tick` |
| 订单匹配 | `market()`（默认市场必需） | P3.2 | 无参，经 `kernel.orders` 读取三组有效挂单，返回三组有序拟成交，顺序见 [§4.1](kernel-market.md) |
| 银行 | `order_due` | P1.2、P3.4 | 本次 `clearing[tick]` 的 `order_id` 数组 → `order_id` 排列 |
| 银行 | `order_debts` | P1.2 | §4.6 待偿债务 ID 数组（可读取每笔未偿余额及对应债务人的可用现金）→ `(债务 ID, 实付额)` 序列 |
| 银行 | `declare_bankruptcy(cases)` | P1.2 | 偿债后企业记录 → `(new_ids, actions)`，按 [§4.8](kernel-business.md#48-破产裁决与持续履约) 先裁决、再处置 |
| 银行 | `admit` | P3.3 | §4.2 需送审的当前拟成交 → 放行或拒绝 |

| 角色边界 | 规则 |
|---|---|
| 银行 | 不作为借贷主体。`admit` 只负责拟成交准入，不参与配对、定价、裁员或生产 |
| 政府 | 默认市场下可按主体流程提交挂单 |

`[TODO]` 未来允许银行作为现金订单的 `buyer_id` 借款。

### 5.2 决策通道

内核把 `kernel` 绑定到当前世界、轮次和入口。`kernel.*` 不占用策略函数形参。不同世界和并行调用相互隔离，调用其他函数不扩大权限。

**全部七个宏观策略函数均可读取 `kernel` 信息。** 这包括 `regulate`、`market`、`allocate`、`order_due`、`order_debts`、`declare_bankruptcy` 和 `admit`，两种经济模式遵守同一规则。各入口可做的修改仍由职责决定。主体私有 `self`、本次 `plan` 增量和银行回调参数只随各自调用提供。

| 通道 | 可见内容 | 噪声与范围 |
|---|---|---|
| `kernel.tick` | 当前绝对轮次，`u32`，首轮为 1 | 同一世界同轮所有入口读数一致 |
| `kernel.mode` | 当前生效的经济模式 `market` 或 `central` | 只读，发出次轮信号不改变本轮读数 |
| `kernel.subjects` | 本次 `decide` 的有效主体 ID，见 §5.4 | 宏观入口没有主体决策域，返回空序列。全社会主体可查 `kernel.gi.entities` |
| `kernel.orders.goods`、`kernel.orders.loans`、`kernel.orders.labor` | 当前已登记的商品、借贷、劳动力有效挂单 | 全部宏观入口只读，字段见 [§2.1](kernel-state.md#21-统一订单-order) |
| `kernel.plan` | 已提交且尚未执行的全局五队列 | 宏观入口可查询，只有 `allocate()` 可在本次增量上查改 |
| `kernel.good` | [§1.2 商品标签查询](kernel-world.md#12-商品目录与标签索引) | 主体和全部宏观入口只读访问商品目录 |
| `self` | 自身账本、挂单、一般商品订单（成交）、债务、雇佣、生产状态。企业另可读本企业可生产的 `good_id` 和人员工资 | 无噪声。`decide` 按 §5.4 确定可读主体 |
| `kernel.mi` | 首轮读取初始行情，之后读截至上一轮末的滚动行情 | 全体相同 |
| `kernel.gi` | 首轮读取启动状态，之后读上一轮末的全社会经济状态 | 全部宏观入口共享同一版读数 |
| `kernel.gov` | 当前生效的公开规则。参数名与值由用户定义 | 无噪声，全体相同 |

`decide` 通过 `self` 读取域内主体的已登记挂单，在传入的 `plan` 安排操作，不能访问 `kernel.orders`、`kernel.plan` 或 `kernel.gi`。宏观入口按下表读取本轮业务视图，中央计划的三组挂单始终为空。

| 调用阶段 | 挂单和排程的只读时点 |
|---|---|
| P1.2 的三个银行入口 | P1.1 已撤过期单，本轮新增破产裁决尚未执行 |
| P2.2 `regulate` | 清算结束，破产失效项已移除，未合并并行决策 |
| P3.2 `market()` 或 `allocate()` | 分配开始前。默认市场已先撤后挂，中央计划可查改全局排程 |
| P3.3 `admit` 与 P3.4 `order_due` | 共用 P3.3 执行前的快照，不随并行分支完成顺序改变。逐笔准入、到期交付仍使用各自的当前业务参数，实际余量由内核执行时复核 |

公开行情的 33 个字段、全局信息及随机误差统一见 [§5.2 信息分篇](kernel-information.md)。`gi` 的按企业查询不授予任意主体的完整 `self`。

| 授权操作 | 权限边界 |
|---|---|
| 主体提交 | `decide` 仅通过本域 `plan` 安排操作，无权切换经济模式 |
| 全局安排 | 仅 `allocate()` 可写 `kernel.plan`，由内核暂存并校验本次修改，按五队列执行 |
| 切换 | 宏观策略可请求下一轮 P0 切换。宏和用户中断在当前 P0 操作，见 [§3.2](kernel-tick.md#32-中央计划调度) |

### 5.3 拟成交价格与利率

| 阶段 | 价格与利率 |
|---|---|
| 提交挂单 | 报价字段的写入方及取值见 [§2.1](kernel-state.md#21-统一订单-order) |
| 市场撮合 | `market` 返回三组有序 `Fill` 序列。每笔 `price` 已确定，现金为每轮利率，劳动力为企业工资，一般商品为单价 |
| 直接安排 | `decide` 经 `plan`、`allocate()` 经 `kernel.plan` 提交已定价的 `Fill`。劳动力按买方企业工资执行。[清算拍卖](kernel-business.md#持续清算与终止)由银行在 `declare_bankruptcy` 中指定买家和价格 |
| 准入与执行 | 内核校验价格与利率。`admit` 只决定放行或拒绝，执行阶段沿用已确定的 `price` |

每笔 `Fill` 必须包含有效的 `price`。缺失、`None` 或不符合业务约束时整轮回滚。内核不重新定价。

### 5.4 调用与排序契约

#### 主体决策作用域

默认市场下，先为需要决策的主体（如企业、家庭）选择 `decide`，再确定作用域。指定 `entity_id` 优先于匹配 `labels`。每个主体最多归入一个决策作用域。

Python 挂载策略时，按 [Loader §3.3](../loader/loader-schema.md#33-名称与名册) 的主体标签映射将 `labels` 和优先级表中的文本解析为数字 ID。文本无法唯一解析时报告挂载错误，不按商品标签查找。

用户集中维护主体标签的优先级表 `priority[label]`，将标签层级映射为数值。策略挂载时按标签自动查表，决策函数无需声明优先级。未命中 `entity_id` 时，仅比较该主体实际命中的标签，数值最大者优先。同一挂载项命中多个标签只计一次。不同挂载项并列最高时，配置校验报错。标签优先级仅用于选择函数，不参与队列排序。

| 挂载方式 | 作用域 | 到期时的调用次数 |
|---|---|---|
| 指定主体 | 该主体 | 一次 |
| 按 `labels` 逐主体调用 | 每个匹配主体各自构成独立作用域 | 每个到期主体一次 |
| 按 `labels` 多主体调用 | 选择该挂载项的全部主体组成一个作用域 | 整个作用域一次 |

`decide` 的私有状态读取域、指令权限域均等于其作用域。可读取域内各主体的完整 `self`，仅可为域内主体提交指令。不得读取其他作用域的本轮决策或未提交增量。

`kernel.subjects` 是本次 `decide` 有效主体的只读 ID 序列，按 `entity_id` 升序、无重复。`each` 时仅含 `self["entity_id"]`，`once` 时逐个 ID 可用 `subjects[entity_id]` 读取对应视图。清算后退出的成员（含破产企业）即使仍有账本或待履约记录也不参与迭代。

`allocate()` 的指令权限域为全社会，不接收主体的 `plan`。经济状态通过 `kernel.mi` 和 [§3.2 的 `kernel.gi`](kernel-tick.md#32-中央计划调度) 读取，不授予全体主体的 `self` 读取权。

#### 挂载语法

指定单一主体用 `@decide(entity_id=6)`。按标签挂载时用 `@decide(labels=[...], mode="each")` 或 `mode="once"`，以下两例任选其一。`entity_id` 与 `labels` 互斥。装饰器的 `mode` 仅指定调用粒度。

```python
priority = {"工业": 10, "汽车": 20}  # 统一配置一次

@decide(labels=["工业"], mode="each")
def industrial(self, plan):
    ...
    return plan, 30

@decide(labels=["工业"], mode="once")
def industrial_group(subjects, plan):
    ...
    return plan, 30
```

指定主体及 `each` 每次传入一个主体的 `self`。`once` 一次传入以 ID 为键的只读映射 `subjects`。把启用的函数列入 `strategies["decide"]`，多项按同一张 `priority` 表选择。两种运行方式都在清算后取有效名单，空域不调用。

#### 调用约束

- 每个入口每次只选择一个挂载函数。通过配置挂载策略，不逐轮传入策略代码。用户负责组合、纯度与确定性。查询不消耗 PRNG。
- `order_due` 必须返回本次到期 ID 的完整排列，未挂载时按 `order_id` 升序。只能改变顺序，不能改写数量或价格。排序键不入档。
- `order_debts` 按 §4.6 校验并逐笔偿债。`declare_bankruptcy` 按 §4.8 逐家处置。返回值非法按 §3.1 回滚。

用户选择热替换或编译运行，详见[编译层](../compiler/compiler.md)。预编译可提前解析静态绑定，仍须按本轮实际名单执行。

### 5.5 主体计划接口与调用间隔

主体计划（`plan`）供 `decide` 查询和调整本域各主体当轮及未来尚未执行的安排。两种经济模式共用[五个指令队列](kernel-state.md#25-内核固定的五个队列)，各自从以下入口提交。

```text
decide(作用域内的 self, plan) → (plan, next_tick)
allocate()                   → next_tick
下次调用轮次 = kernel.tick + next_tick
```

以上为逻辑输入输出。首次启动在第 1 轮调用当前模式下已启用的决策函数。`next_tick` 是必填的正整数间隔，按作用域独立调度。轮次加法按 §0.1 检查溢出。即使没有修改排程，也须返回调用间隔。

`allocate()` 通过 `kernel.gi.recipes[recipe_id]` 读配方，通过 `kernel.gi.enterprises[entity_id].products` 读生产资格。用户自行求解和分配。`kernel.plan` 提供[五个指令队列](#python-队列与字段)及相同的查改方法，范围为全社会，禁止访问挂撤单请求。银行清算拍卖仅可读，不得更新或删除。函数正常返回间隔时一并提交增量，无需再次调用提交函数。返回 `(plan, next_tick)`、布尔值或非正整数均非法。

`decide` 返回的 `plan` 必须是本次传入的对象。两个入口的排程视图都只在当前调用内有效，不能跨世界、跨入口或跨轮复用。

#### 主体计划视图

队列下标使用绝对轮次，`next_tick` 使用相对间隔。

内核向 `decide` 传入 `plan`，包含作用域内已提交且尚未执行的排程只读视图和本次调用的增量日志。操作按调用顺序生效，仅写入本次增量日志。

| 操作 | 指定范围内的语义 |
|---|---|
| `ticks()` | 按升序列出该队列在权限范围内仍有安排的执行轮次，去重。`kernel.tick` 只表示当前轮次 |
| `add(...)` | 在末尾追加，保留已有指令 |
| `find(...)` | 返回满足全部条件的只读记录序列，未命中时为空 |
| `update(修改字段, **筛选条件)` | 原位更新全部匹配项的指定字段，保留相对顺序，返回影响条数 |
| `delete(...)` | 删除全部匹配项，返回影响条数。无条件时删除指定轮次、指定队列中本域可取消的全部安排 |

```python
p = plan.production[8]
p.add(entity_id=6, recipe=8, batches=2)
p.find(entity_id=6)
p.update({"batches": 3}, entity_id=6, recipe=8)
p.delete(entity_id=6, recipe=8)
```

- 按业务字段筛选，各条件同时满足，无需内核位置或全局指令 ID。策略可合并执行效果等价的指令。不得修改已执行指令或在制任务。
- 商品、借贷、劳动力的预约挂单请求分别排程。登记前用 `delete` 取消请求，不产生撤单请求。已登记挂单按 `order_id` 提交撤单请求，在指定轮次的 P3.1 执行。
- 执行轮次不得早于当前轮次。禁止越域读写。继承的跨域拟成交按 [§3.2](kernel-tick.md#作用域变更后的撤销权限) 行使单方取消权。

#### 校验与提交

1. 校验返回结构、`next_tick`、作用域、执行轮次及操作范围。`None` 或任一非法项导致整轮回滚。
2. 校验挂撤单请求、`Fill` 字段与双方资格、请求裁员人数（非负整数）、配方引用、产出权限和计划倍数。实际余额、在职人数和可用员工等动态资源在执行时核对。
3. 整份通过后，将增量和下次调用轮次一并写入本轮工作状态。未变更的指令不重复入队。整轮成功后发布，失败按 [§3.1](kernel-tick.md#31-默认市场调度) 回滚。

实现约束：决策读取和整轮回滚备份均不得依赖深拷贝全部未来排程。底层存储结构由基准测试确定。

#### Python 队列与字段

下表的 `t` 是绝对执行轮次。用 `队列[t].add(**字段)` 追加一条，`find`、`update`、`delete` 共用同名字段。`find` 按队内顺序返回只读记录，可用 `记录["字段名"]` 取值。更新不能改变队列、执行轮次或来源，跨轮改期用删除后追加。未知字段报错。

| 队列 | `add` 的业务字段 |
|---|---|
| `goods`、`loans`、`employment` | `seller_id, buyer_id, good_id, qty, price`。借贷另填 `duration`。分别要求 `good_id ≥ 2`、`0`、`1` |
| `layoffs` | `entity_id, count` |
| `production` | `entity_id, recipe, batches`，`recipe` 是配方 ID |
| `goods_orders`、`loan_orders`、`labor_orders` | `good_id, qty, deleted_at` 和 `seller_id`、`buyer_id` 中的发单方，另一方为 0。报价与期限见下文 |
| `cancels` | `entity_id, order_id`，仅能撤销本主体已登记挂单的余量 |

前五队列在主体侧用 `plan`，中央计划侧用 `kernel.plan`。后四个请求队列只在 `decide` 的 `plan` 上提供。三类挂单均按 [§2.1](kernel-state.md#21-统一订单-order) 登记，`deleted_at` 须晚于 `t`。商品、现金和家庭劳动力卖单填 `price_min, price_max`，企业劳动力买单由内核写入工资。现金双方必填正 `duration`，商品从目录取值，劳动力忽略该字段。新挂单请求不接受 `order_id`、`created_at` 或 `status`。撤单请求必填已登记的 `order_id`。
