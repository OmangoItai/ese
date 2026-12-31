# 世界文件、存档与运行报告

本篇固定 ESE 0.2.0 的互操作细节。先按[世界约束](kernel-world.md)和[存档语义](kernel-snapshot.md)实现行为，再用文末向量检查字节。初始世界文件、可续跑的运行存档、可回放的资产流水各有用途，三者不能互相替代。

## 1. 初始世界 v9

整数均为小端、定宽、无对齐填充。下表中 `U` 为 `u32`，`L` 为 `u64`，`I` 为有符号 `i64`。主体数含 0 号汇点。目录只收一般商品。每段紧接上一段。

| 顺序 | 字节布局 | 一致性条件 |
|---|---|---|
| 1 | 8 字节 ASCII `ESEWRLD2`，接 `U version, U n_entities, U n_goods` | 版本恰为 9，主体数至少 3，商品数不超过 2³²−2 |
| 2 | 重复 `n_goods` 次，每次 `U good_id, U delivery_duration, U label_count, U[label_count] labels` | ID 从 2 起可稀疏，商品及各自标签严格升序 |
| 3 | `U row_count`，每行 `U entity_id, U slot_count`，接对应数量的账格 | 只列非空主体，ID 递增且小于主体数。每行有 1 到 `n_goods+1` 格 |
| 4 | 每个账格 `U good_id, I hold, I in_transit, I gone`，共 28 字节 | 行内按 ID 递增，现金为 0，其余须已登记。初始资产只写正的 `hold`，全零格省略 |
| 5 | `L definition_bytes`，接恰好这么多字节的 UTF-8 JSON 对象，至文件末尾 | 紧凑写出，无 BOM、尾随换行或额外字节。定义段至少占 `6 × n_entities` 字节 |

先按剩余字节和计数做流式预检，每次跳过或读取前检查长度，计算资源上界并按 [Loader 预警规则](../loader/loader.md#32-资源模型与预警)确认，再从同一文件重读。完整解码须核对段计数和实际内容，拒绝截断、重复 ID、未知定义字段、错误引用、非法余额和机构不一致。家庭存款已经写在账本里，加载只核对一次，不能重新注资。旧版文件只能从原始声明另建。

定义段按下列顺序写出。ID 映射按**数值**升序，JSON 对象键是十进制字符串，元组写成数组。直接构造世界的 Python 字典则用整数键，另有 `n_entities`、`goods`、`holdings`，见[字段契约](../loader/loader-schema.md#23-worlddefinitionexpander--kernel)。

| 字段顺序 | 内容 |
|---|---|
| `entity_kinds, bank_id, government_id, labels` | 主体类别名数组，银行、政府 ID，主体到标签数组的映射 |
| `household_count, households, enterprises` | 户数，家庭到 `[人口,整户存款]`，企业到 `[产品 ID 数组,工资]` |
| `recipes` | 配方到 `[投入映射,产出映射,每倍人数,耗时]`。投入、产出映射为商品到正存储量 |
| `precision, rate_precision, pay_period, initial_mi, tax_ratio` | 两项小数位数、发薪周期、商品到非负单价、税率 `[分子,分母]` |

精度均须使 `10^d` 能用 `i128` 表示，因而 `0 ≤ d ≤ 38`。分母为正，分子在 0 到分母之间。每个非零主体恰有一种登记。名称、模板、构建种子、排程、策略和行情窗口配置不进该文件。

`BuildResult.fingerprint` 对**整个世界文件**做 FNV-1a 64。初值 `0xcbf29ce484222325`，逐字节异或后乘 `0x100000001b3` 并保留低 64 位。显示为 `fnv1a64:` 加 16 位小写十六进制。它只标识生成内容，复现实验还须保存策略、种子和覆盖参数。

## 2. 运行存档

常规轮末保存一个紧凑的 UTF-8 JSON 对象。`tick` 为下一轮。以[带在途商品的完整样本](../vectors/small-v9-t1.json)为字段顺序和空值对照。下表补充样本中的空集合、可选字段及关联。计数和金额保持整数，映射的键按原键类型排序，数组保留先后。恢复先检查结构、世界、关联和[守恒](kernel-invariants.md)，再绑定当前策略。

| 部分 | 如何读写 |
|---|---|
| `version, tick, ledger` | 版本 9。`rows[e]` 按商品 ID 列出 `{good_id,bal}`，三态顺序同初始账格。另有逐主体 `settled_count`、`sink`、累计 `move_count` |
| `book, clearing, pending` | 订单簿保留双向商品目录、按 ID 升序的订单、下一可用 `next_id` 和过期索引 `[deleted_at, order_id]`，按两项升序。`status` 取 `Open` 或 `Filled`。`clearing.entries` 按 `[到期轮,成交单 ID]` 排列。`pending[id]` 保存 `goods, net, tax`，与未交付的成交单逐一对应 |
| `schedule.queues[t]` | 依次为 `loans, layoffs, goods, employment, production` 五个数组。直接拟成交字段依次为 `seller_id, buyer_id, good_id, qty, price`，借贷另有 `duration`。裁员为 `[企业,人数]`，生产为 `[企业,配方,倍数]`。不保存市场挂单来源 ID 或仅当轮有效的拍卖授权 |
| `schedule.requests[t]` | 按两类请求的绝对轮次并集升序写出，同轮先写 `listings` 再写 `cancels`，缺一组写空数组，拒绝两组皆空。挂单依次写 `duration, good_id, seller_id, buyer_id, qty, price_min, price_max, deleted_at`。无期限写 `null`，未填的一方写 0。撤单为 `[主体,挂单 ID]` 数组。恢复按各组原序拆回两条时间线，清空后不重建已移除的预约撤单 |
| `scopes, next_decision, next_allocation` | 两种内核模式均按完整成员 ID 数组标识各域，与主体绝对调用轮次一一对应。`allocate` 模式下，`next_allocation` 单列 `allocate()` 下次调用的绝对轮次，`market` 模式下该字段为 `null`。策略函数或 Python 对象不入档 |
| `business` | `definition` 同世界定义。`debts[id]` 含 `creditor, debtor, due, outstanding, wage`，`next_debt` 为水位。`bankrupt, closed` 分别记破产、清算结束的 ID。`employment` 按企业和家庭记录在职人数。仅在存档中把同一雇佣记录拆为人数和计薪两部分。`payroll` 按关系保存 `{enterprise, household, last, earned}`，其中 `last` 是上次计薪轮次，`earned` 是已计未入债金额。`income` 按家庭累计实收工资，`inputs, outputs` 按商品累计消耗与完工量 |
| `business.tasks` | 任务含 `enterprise, recipe, batches, workers, due` 和 `started`。开工记录固定每倍产出、人数和耗时。跨档不得把后来修改的配方应用到已开工任务。确实缺开工记录的旧档只能按所存配方补齐 |
| `tax, gov, seed, seq` | 当前税率与其他政策分开存，裁员序号跨轮递增。策略级 `kernel.gov` 可读 `tax_ratio` |
| `mi, mi_period, mi_noise, gi_noise, gi, basis, market, history` | 均价快捷表、窗口长、两个百万分幅度、全局读数、增量基数、完整行情、从旧到新的各轮贡献。按[取样顺序](determinism.md)复用读数 |
| `strategy_version, mode, pending_switch` | `mode` 必填，保存当前生效的内核模式，值为字符串 `"market"` 或 `"allocate"`。缺失、类型错误或取值非法时拒绝恢复。可选 `pending_switch=[目标是否为 allocate,是否清空]`，没有请求就省略。恢复时不重复消费已生效信号 |
| `initial_hold, initial` | 初始非零 `[主体,商品,持有量]` 按前两项排序，及按商品汇总的初始总量。用于核账和恢复检查 |

`allocate` 模式下的申报沿用 v9 的 `Open` 和 `schedule.requests`，报价字段沿用整数，缺字段或 `null` 不表示零。存档不含清空标志，只记录清空后留存的明细、预约与原 ID 水位。订单槽位、反向索引、批次位置、派生计数和极值队列均从有序明细重建，不改变 v9 字节顺序。两份参考档分别见 §4、§5。

暂停中另存沿用 v9，不写进程、通信连接、控制消息、编辑句柄、剩余轮数或 Python 调用栈。编辑中间值的写出与加载校验见[§7.3](kernel-snapshot.md#73-中断与分支实验)。P0 档是外层对象 `{completed_tick, control_tick, next_macro, applied_switch, state}`。`control_tick = completed_tick + 1 = state.tick`。`state` 为已编辑工作状态，`state.mode` 与轮末存档的 `mode` 遵守同一规则。`before` 不参与恢复。`next_macro` 从零开始，已执行宏不重放。切换决议和续接规则见[中断与分支](kernel-snapshot.md#73-中断与分支实验)。P0 外层的 JSON 空白不参与轮末状态摘要。交互命令的路径从 `state` 内部起算。命令应答、暂停事件均不计入报告、流水或摘要，也不修改 v9 字段或顺序。

## 3. 资产流水与结果

资产流水为追加写入的 UTF-8 JSONL。每次正量搬运一条 `{tick,seq,kind,good_id,src,dst,qty}`，轮内 `seq` 从 0 开始，用户的 `kind(template)` 提供分类。位置是 `[主体 ID,状态名]`。生产耗料的 `dst`、完工入库的 `src` 为 `null`。违约流水另写 `{tick,debt_id,creditor_id,debtor_id,default_amount}`，见[债务规则](kernel-business.md#借款违约)。

`kind(template)` 收到一个模板字符串，返回可写入 JSON 的用户分类。原生和热替换路径共用下表。零额搬运不写行，不占序号。单轮内按下表所述的业务发生次序记账，不能把同一商品的不同搬运合为净额。

| 模板 | 产生时点与次序 |
|---|---|
| `t2_fill` | 成交时先转移卖方商品，再转移买方含税货款，目的均为汇点在途 |
| `t4_tax` | 紧接该笔成交，把税款从在途现金转给政府 |
| `t3_settle` | 按交付排列逐单处理。先向买方交货，再向卖方划付净货款 |
| `cash` | 借入本金或实付债务时，直接在两方的持有现金间搬运，包括实付工资 |
| `production` | 按商品 ID 顺序记录每次开工耗料或完工入库。每个商品按该任务的生产倍数汇总 |
| `liquidation` | 破产企业实物抵债或直接转移资产。清算拍卖另按普通商品执行，核销与转让债权没有资产搬运行 |

从本次起始快照和文件原有字节数起，独立回放资产流水两遍，逐格比较两次结果与实际末态。关闭流水时 `replay_match=null`。每轮提交后才对外发布。流水无法恢复策略、排程、宏编辑或随机状态。

`state_hash` 先记录起始快照，再按顺序记录每轮提交后的快照。每项是对原始 UTF-8 快照字节求出的 SHA-256 小写十六进制摘要。`fingerprint` 对这些摘要的**原始 32 字节**依次拼接后再做一次 SHA-256。只计完成的轮次，零轮仍有一项摘要。`defaults` 和 `bankrupt` 分别列本次违约和末态破产企业资产债务。此运行指纹与 §1 的初始世界指纹分别计算。

| 选项 | 开启 | 关闭 |
|---|---|---|
| `hashes` | 计算初态和逐轮摘要、运行指纹 | `state_hash=[]`、`fingerprint=null`。跳过仅供摘要用的快照、序列化和散列 |
| `reports` | 逐轮明细按完成顺序存入 `reports`，违约记入 `defaults` | `reports=[]`、`defaults=[]`，单步只返回 `tick`，跳过明细构造、转换和留存 |
| `report_log` | 逐轮写一行 UTF-8 JSON，`reports=[]`、`defaults=[]`，不积累明细 | 缺省不写报告文件 |

前两项独立，省略时 Debug 开、生产 Release 关。指定报告文件隐含开启报告，与显式关闭冲突。资产流水、违约日志、核账、存档和经济行为均独立于上述选择。算例及逐轮对照显式开启所需输出。

## 4. 两轮互操作算例

取[小型社会](../loader/loader-templates.md#3-小型社会) v1，生成种子和运行种子均为 42，精度 2/6，初始世界 671 字节，指纹 `fnv1a64:59399cc6c4d21910`。商品 2、3 的运输均为 1，标签为空。初始账格和完整定义可分别取样本的 `initial_hold` 和 `business.definition`。

采用 `allocate`，策略版本 `"1"`，窗口 2，两通道误差幅度各 0.05。第 1 轮仅安排企业 6 向家庭 3 出售商品 2，存储数量 100、单价 250。银行放行，`allocate` 返回间隔 30。无其他干预。这里主动交易一份库存，模板排程不会自行执行。

| 时点 | 预期 |
|---|---|
| 第 1 轮前 | 现金共 27000，小麦 1200。下一轮为 1 |
| 第 1 轮末 | 买方现金 5750，卖方小麦 1100。汇点在途现金 250、小麦 100，成交单 0 到期轮为 2，`allocate` 下次调用为 31。按[现行随机流](determinism.md)发布数量、均价、货款、在途数量，分别为 96、246、250、96 |
| 第 2 轮末 | 先交付 0 号单，买方小麦 100，卖方现金 6250。两方结算次数各 1，在途和未交付单均为空，下一轮为 3。滑窗仍只含一笔成交 |

现行 Philox 的摘要如下。

```text
初始   89259e2d55af3f91b0efaae696bc5fb442e1b75fffb4ae7251055007d29e3416
轮末1  4187168662d58ea8a8f9274a95a8f88f24c68f42c8ce81620dc3bdcb68d608d3
轮末2  bedb074735142be5d9c1f017a7169638b5975f5ba866b5c5f5e68700d9aec612
运行   c1ed7e4c1b07cf9eac1b087981e6e14bc429ea86ff1ce4404258c6dc4533a27f
```

[`allocate` 首轮参考档](../vectors/small-v9-t1.json)为 3430 字节，`mode` 为 `"allocate"`。载入后原样保存应保持字节不变。再跑一轮，末态应与同版本、策略和配置的连续运行逐字节相同。改变业务策略后的可恢复性按[装载与跨版本续跑](../compiler/compiler.md#4-装载与跨版本续跑)判断。

## 5. 市场排程与欠薪算例

保留 §4 的小型世界，只为 3、4、5、6 号主体各加标签 7，为商品 2 加标签 7、8。初始文件 710 字节，指纹 `fnv1a64:aa1a1d3a3a5972d2`。采用 `market`，种子 42，策略版本 `"1"`，统计窗口 1，两个通道无噪声。全部数量、工资、利率都用存储整数。

按主体标签 7 挂载一个 `once` 决策域，第 1 轮一次性提交下表，返回间隔 30。在第 31 轮前无其他主体决策。`market` 每轮均返回三个空队列，故有效挂单不会自动配对。银行放行，交付和偿债用缺省顺序，其他入口均缺省。

| 执行轮 | 指令 |
|---|---|
| 1 | 家庭 3 借出 500 给企业 5，利率 10000、期限 3。企业 5 以工资 200 从家庭 3 雇 3 人，开工配方 0 一批。同时企业 6 挂卖商品 2，数量 100，报价 200 至 300，第 7 轮过期 |
| 2 | 家庭 4 挂买商品 2，数量、报价、过期轮次同卖单 |
| 4 | 企业 5 裁 1 人。企业 6 直接向家庭 4 卖 100 份商品 2，单价 250 |
| 5 | 企业 5 再从家庭 4 雇 1 人，工资 200 |
| 6 | 企业 5 再开工配方 0 一批 |

[`market` 首轮参考档](../vectors/market-v9-t1.json)为 4296 字节，`mode` 为 `"market"`。订单 0 为卖单，过期索引为 `[[7,0]]`。预约买单尚无订单 ID。`scopes=[[3,4,5,6]]`，`next_decision=[31]`。债务 0 的到期轮为 4，未偿余额为 `500 × (1 + 0.01 × 3) = 515`。在制任务固定每倍产量 1200、人数 3、耗时 3。

| 轮末 | 按执行次序核对 |
|---|---|
| 4 | 企业 5 入库 1200，偿还 515 后剩余现金 2985。裁员前的已计未入债工资为 `3 × 200 × (4 − 1) = 1800`。两张挂单和一张在途成交单并存 |
| 5 | 发薪时再计 `2 × 200 × (5 − 4) = 400`。家庭 3 实收 2200，企业 5 剩 785。家庭 4 收到 100 小麦，企业 6 收到 250。新员工本次不领薪 |
| 7 | 两张挂单均过期，订单簿清空。第 6 轮开工的任务仍在制 |
| 10 | 企业 5 累计完工 2400，工资应付 2000 和 1000。先付家庭 3 剩余的 785，债务 2、3 分别欠家庭 3、4 共 1215 和 1000。均是工资债务，借款违约流水为空 |

从参考档再跑 9 轮，每轮报告与连续路径相同。下列是两个轮末快照的 SHA-256。

```text
轮末1   ff0a689de4c8b2be4fc480bf9ec243eae2daa8a9342f52176123fc10ba3c4e4c
轮末10  a39bbe4484723a1b1ec521a839f60f89e9cc5215df85f8d636e6c273da77d4bd
```
