# R4.1 内核优化与文档验收

本页归档 R4.1 的任务、设计依据、测试入口与实测结果。继续开发见[当前待办](../../PLAN.md#当前待办)。

## 已交付任务

先[修订设计和验收文档](#1-修订设计和验收文档)，再[逐项实现与测试](#2-逐项实现与测试)。公共任务和九个环节全部通过后，[核对其余文档和架构图](#3-核对其余文档和架构图)。

### 1 修订设计和验收文档

先将三条原则写入[内核总纲 §0.1](../kernel/kernel.md#01-技术约束)。

- [x] 有归属的数据可按主体直接查询。双边关系从双方均可查，业务记录只存一份。
- [x] 持续公开的视图优先增量维护。复用未变化的记录，按需提供只读对象，保证各阶段快照相互隔离。
- [x] `mi`、`gi` 随业务动作记录变化，按规定时点采样，轮末统一发布。保留随机流顺序和上轮已发布读数。

按以下范围修订分篇，统一行为、接口和验收条件后再动代码。

| 设计文档 | 待修订内容 |
|---|---|
| [x] [执行流程](../kernel/kernel-tick.md) · [存档与续跑](../kernel/kernel-snapshot.md) · [确定性](../kernel/determinism.md) | 取消整轮回滚和原地重试。明确失败终止、错误定位、周期存档、P0 另存、确定性重放及旧档处理。清理各分篇中冲突的失败约定。 |
| [x] [运行时数据](../kernel/kernel-state.md) · [业务规则](../kernel/kernel-business.md) · [守恒与断言](../kernel/kernel-invariants.md) | 规定订单池、到期队列、主体索引的维护与恢复，区分预约开工与完工。统一人员计数、雇佣计薪、欠薪入债、在途余额及破产结案规则。 |
| [x] [策略通道](../kernel/kernel-policy.md) · [市场](../kernel/kernel-market.md) · [Python 策略](../python-policy.md) | 明确各阶段视图的权限和有效期、作用域调度、计划查询与修改、试算来源校验、匹配剩余量及实际扣量时点。 |
| [x] [公开信息](../kernel/kernel-information.md) · [文件与运行结果](../kernel/encoding.md) | 规定窗口移入移出、极值、挂单两次采样及全局信息增量更新。明确哈希和详细报告各自的开关、默认值及关闭时的返回字段。 |
| [x] [驱动契约](../interfaces.md) · [编译层](../compiler/compiler.md) | 列明 Python 与原生入口的参数、返回类型、校验责任，统一失败、存档、日志和输出选项。 |
| [x] [全局验收](../ACCEPTANCE.md) · [编译验收](../compiler/compiler-acceptance.md) | 将下列验收条件对应到具体用例，核对切换、跨端续跑、非法输入、索引一致性与增量复算。 |

### 2 逐项实现与测试

**改完一条，验收一条。** 本轮不跑优化前基线。先落实共用结构，再接入依赖它的环节。下表编号沿用 tick 顺序。

- 每条改动先跑小规模单测，再单独构造该项负载。固定当轮业务量、增加无关存量，检查访问和复制次数。另测集中处理时的耗时、分配量与峰值内存。
- 正确性用固定种子、核账、逐轮哈希与存档续跑核对。专项计时使用 Release，关闭逐轮哈希、详细报告和日志。表中规模只用于对应专项，均受 4 GB 上限约束。
- 每个环节完成后回归受影响的上下游。通过后勾选原行并附测试文件链接，记录命令、环境、实际规模和结果。未通过项保留失败原因。

#### 公共任务

| 改代码 | 验收重点 |
|---|---|
| [x] 原生策略直传 Rust 数据。同步修改 `ese/compiler`、`ese/native/bridge.rs` 和原生宿主。已知类型直接传递，只读数据优先借用，移除不必要的 JSON 中转。 | 逐入口对照 Python 与原生的正常返回、非法字段、权限、调用顺序和末态。记录转换与分配次数。 [native](../../../tests/native/test_native.py) · [c4_business](../../../tests/native/test_c4_business.py) · [c4_rejections](../../../tests/native/test_c4_rejections.py) |
| [x] 分页 Slab 存订单。ID 映射槽位，双向链表保持活单 ID 顺序，复用空槽、释放空页，外部 ID 不复用。 | 订单从 100 万笔降至 1 万笔，检查空页回收、遍历耗时、旧 ID 失效和读档顺序。 [订单单测](../../../kernel/src/tests/orders.rs) |
| [x] 企业按家庭 ID 的 `BTreeMap` 保存雇佣人数、上次计薪时间与累计未结工资。家庭维护反向索引，移除独立工资表。 | 同户多雇主、重复雇佣、离职后再雇和跨期读档。人数归零但工资待发时保留记录，不计在职人数。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [c4_business](../../../tests/native/test_c4_business.py) |
| [x] 企业维护雇佣总数与在制占用，家庭维护已就业人数。直接算出企业闲置和家庭未就业人数。读档或编辑后核对计数。 | 逐步对照雇佣和在制明细。雇佣、裁员、破产释放更新双方，开工和完工只改企业占用。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [business](../../../tests/driver/test_business.py) |

#### 第一至三项　轮前控制、到期处理与清算

| 环节 | 改代码 | 验收重点 |
|---|---|---|
| [x] 1 · P0 | 两端取消逐轮世界副本和宏额外备份。失败时报告 tick、阶段及原因，终止运行，保护有效存档。支持可关闭的周期存档、手动存档和宏另存。 | 空转及宏未命中均无回滚副本。第 53 轮失败后，从第 50 轮末存档重放，在第 53 轮 P0 另存并复现错误。 [runtime_outputs](../../../tests/driver/test_runtime_outputs.py) · [native](../../../tests/native/test_native.py) · [control_save](../../../tests/driver/test_control_save.py) |
| [x] 2 · 过期撤单 | 按到期 tick 取批，删除挂单并回收槽位。 | 零到期、稀疏到期、10 万单集中到期。旧记录不得误删新单。 [订单单测](../../../kernel/src/tests/orders.rs) · [orders](../../../tests/driver/test_orders.py) |
| [x] 2 · 到期完工 | 保留 `production[t]` 预约开工，另用 `completion[t]` 取完工任务。按开工时配方入库、释放占用，破产企业按剩余占用留人。 | 100 万条在制任务分别完工 0 条、5 条和集中完工。只取到期任务，核对多家企业释放及续跑不重不漏。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [c4_recipe](../../../tests/native/test_c4_recipe.py) |
| [x] 3 · 旧单交付 | `clearing[t]` 按交付轮次取批，与第八项共用交付逻辑。 | 10 万单集中交付，核对货物、净款、税及在途余额。 [调度及交付](../../../kernel/src/runtime/regression.rs) · [c4_delivery](../../../tests/native/test_c4_delivery.py) |
| [x] 3 · 发薪 | 按企业、家庭 ID 顺序计薪并预留债务 ID。工资与其他到期债务统一偿付，实付记收入，仅欠薪建持久债务。 | 80 万笔工资中 79 万笔付清，只新增 1 万笔欠薪。核对借款先偿、部分支付、离职待发工资和债务 ID。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [c4_business](../../../tests/native/test_c4_business.py) |
| [x] 3 · 偿债与违约 | 合并当轮到期批次与逾期未清集合。结清或核销同步移除，借款仅在原到期轮偿债后记一次违约。 | 100 万笔未到期债务不扫全表。跨轮还款、核销与续跑不重复记违约。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [business](../../../tests/driver/test_business.py) |
| [x] 3 · 破产裁决 | 先查有无 `declare_bankruptcy`，按需构造只读资料，Python 用 PyO3 直传。 | 无策略时不汇总资料。有策略时核对两端偿债后读数、破产名单及处置顺序。 [liquidation](../../../tests/driver/test_liquidation.py) · [native_liquidation](../../../tests/native/test_native_liquidation.py) |
| [x] 3 · 破产撤单 | 维护主体活跃挂单索引，仅撤本企业挂单，复用人员计数释放员工。 | 集中破产时不逐家扫描无关订单。保留其他主体挂单和仍须交付的成交单。 [订单单测](../../../kernel/src/tests/orders.rs) · [liquidation](../../../tests/driver/test_liquidation.py) |

#### 第四至六项　决策、挂撤单与撮合

| 环节 | 改代码 | 验收重点 |
|---|---|---|
| [x] 4 · 决策调度 | 按下次调用轮次取作用域，过滤破产成员，按有效成员最小 ID 合并提交，按 `next_tick` 重新排程。 | 百万作用域零到期不扫全表。核对分组、切换、热替换和续跑的名单与顺序。 [调度及交付](../../../kernel/src/runtime/regression.rs) · [scopes](../../../tests/driver/test_scopes.py) · [c4_switch](../../../tests/native/test_c4_switch.py) |
| [x] 4 · 主体资料 | 按主体索引债权债务、在途双方和在制任务，复用账本、挂单及雇佣索引。Python 用 PyO3 按需提供只读 `self`。 | 10 万主体决策、80 万条雇佣关系下只查相关记录。核对债权转让、离职及未读字段不转换。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [native](../../../tests/native/test_native.py) · [subject_plan](../../../tests/driver/test_subject_plan.py) |
| [x] 4 · 计划查询 | `plan` 按主体、执行 tick、类别索引，按权限合并已排指令和本次编辑。 | 10 万作用域各查同一批 10 万条指令时不逐域全扫。核对增删改、跨域权限和队内顺序。 [调度及交付](../../../kernel/src/runtime/regression.rs) · [c4_plans](../../../tests/native/test_c4_plans.py) · [plan](../../../tests/driver/test_plan.py) |
| [x] 4 · 公开视图 | 增量更新 `kernel.orders`，保留政府每轮一次决策和各阶段只读时点。 | 10 万笔不变挂单经过四个阶段不重建。核对局部更新、P3.3 与 P3.4 共用快照及 `allocate` 模式下的空视图。 [订单单测](../../../kernel/src/tests/orders.rs) · [channels](../../../tests/driver/test_channels.py) · [c4_market](../../../tests/native/test_c4_market.py) |
| [x] 5 · 挂撤单 | 按轮先撤后挂。记录到期批次内位置，提前出池时用末项补位并更新位置，空批释放。部分成交只改订单剩余量。 | 长有效期挂单因撤销、破产、内核模式切换或成交耗尽而出池后，主体和到期索引同步清理。到原过期轮复查。 [订单单测](../../../kernel/src/tests/orders.rs) · [c4_market](../../../tests/native/test_c4_market.py) |
| [x] 5 · 挂单采样 | 按标的和买卖方向增减订单剩余量合计，撮合前与执行后分别读取并独立加噪。 | 百万挂单不变时不扫订单簿。开关噪声分别对照全量复算，覆盖部分成交、拒绝成交和清空。 [采样](../../../kernel/src/runtime/information.rs) · [c4_information](../../../tests/native/test_c4_information.py) |
| [x] 6 · 撮合输入 | 撮合、试算和校验共享同阶段挂单视图，消除重复分组、整份复制及无试算时的索引构造。 | 空市场、仅读一组、重复读取与零试算均保持分组及 ID 顺序。 [market](../../../tests/driver/test_market.py) · [sorting](../../../tests/driver/test_sorting.py) |
| [x] 6 · 定价与定息 | 索引定位并校验本次原始挂单。默认按交集中点舍入，自定义 `pricing`、`lending` 按需读取双方资料。 | 5 万对默认试算不构造主体资料。核对舍入、拒绝报价及伪造、跨轮、跨世界订单。 [market](../../../tests/driver/test_market.py) · [quotes](../../../tests/driver/test_quotes.py) · [native](../../../tests/native/test_native.py) |
| [x] 6 · 拟成交校验 | 仅记录涉及订单的匹配剩余量。按返回顺序扣减，整批通过后分组入队，不改真实挂单。 | 百万同类挂单仅一笔拟成交只记双方匹配剩余量。拆单超额、跨类、末笔非法均不得部分入队。 [订单单测](../../../kernel/src/tests/orders.rs) · [c4_market](../../../tests/native/test_c4_market.py) |

#### 第七至九项　执行、生产与轮末发布

| 环节 | 改代码 | 验收重点 |
|---|---|---|
| [x] 7 · 雇佣与裁员 | 直接查家庭未就业人数。按家庭 ID 累计人数逐人随机裁员，人数变动前先结算工资段。 | 同一家庭跨企业就业、超额雇佣、同轮再就业。固定种子核对被裁家庭、随机序号、工资和占用。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [execution](../../../tests/driver/test_execution.py) |
| [x] 7 · 准入与交易 | Python 用 PyO3 直传只读 `admit` 参数，按需创建计划视图。借贷和商品交易复用订单池，开票按交付轮次登记。 | 10 万笔送审核对两端审批次数及顺序。覆盖免审、拒绝、资源不足和部分成交，跳过时不扣量、不记账。 [execution](../../../tests/driver/test_execution.py) · [原生审批](../../../ese/native/src/policy.rs) · [c4_market](../../../tests/native/test_c4_market.py) |
| [x] 8 · 当轮交付 | 默认直接按批次 ID 升序交付，只有自定义 `order_due` 才调用策略并校验完整排列。 | 覆盖空批、逆序、遗漏和重复 ID。核对即时交付后当轮可用库存。 [调度及交付](../../../kernel/src/runtime/regression.rs) · [c4_delivery](../../../tests/native/test_c4_delivery.py) |
| [x] 8 · 在途账本 | 在途余额按商品 ID 单独索引，保留逐单明细供核账。 | 同品多单及多品集中交付，逆序新增、顺序清空、税款和读档后逐物对账。 [ledger](../../../tests/driver/test_ledger.py) · [调度及交付](../../../kernel/src/runtime/regression.rs) |
| [x] 8 · 开工 | 用企业闲置人数按指令顺序开工，零工期立即入库和释放。 | 10 万条计划和 10 万条在制任务下不逐笔全扫。核对人员竞争、缺料和零工期。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [c4_recipe](../../../tests/native/test_c4_recipe.py) |
| [x] 8 · 配方共享 | 借用投入表，同版本共享只读产出、用工与工期，跨轮任务绑定开工版本。 | 10 万任务共用配方时核对分配量。修改配方并续跑，旧任务按旧配方完工。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [c4_recipe](../../../tests/native/test_c4_recipe.py) |
| [x] 9 · 政策与核账 | 保持次轮政策生效，Debug 自动检查 A2、A3，Release 默认跳过。保留 A4 和显式核账。 | 对照两种构建，报告开关不改变核账行为。 [内核单测](../../../kernel/src/runtime/tests.rs) · [invariants](../../../tests/driver/test_invariants.py) |
| [x] 9 · 清算结案 | 按业务变化登记待复核的未结案企业，按主体索引核对资产、雇佣、工资、在制、债务及在途记录。 | 结案后无变化不扫全表。覆盖欠薪、债权转让、跨轮履约和最终结案。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [native_liquidation](../../../tests/native/test_native_liquidation.py) |
| [x] 9 · 行情 | `mi` 窗口加新减旧，按标的用单调队列维护极值。 | 对照逐轮全量复算，覆盖空轮、窗口为 1、重复极值、加噪和续跑。 [runtime_outputs](../../../tests/driver/test_runtime_outputs.py) · [information_noise](../../../tests/driver/test_information_noise.py) · [c4_information](../../../tests/native/test_c4_information.py) |
| [x] 9 · 全局信息 | `gi` 合并本轮净变化，按稳定顺序发布增删改。释放过期引用，保留的版本按块共享。 | 零变化、单户变化与集中变化。检查复制量、旧快照隔离及未变化项不重采样。 [业务单测](../../../kernel/src/runtime/business/tests.rs) · [global_information](../../../tests/driver/test_global_information.py) |
| [x] 9 · 状态哈希 | 两端支持独立开关，Debug 默认开、生产 Release 默认关。关闭时跳过为哈希生成的全状态快照和序列化。 | 开启时核对初态、逐轮摘要和运行指纹。关闭后不产生哈希开销，存档与末态一致。 [runtime_outputs](../../../tests/driver/test_runtime_outputs.py) · [native_logs](../../../tests/native/test_native_logs.py) · [experiment](../../../tests/driver/test_experiment.py) |
| [x] 9 · 运行报告 | 两端支持独立开关，Debug 默认开、生产 Release 默认关。关闭时跳过报告构造、转换及留存，开启时支持流式输出。 | 交叉核对报告、哈希、流水和违约日志。关闭或流式输出时，历史明细不随轮次积累。 [runtime_outputs](../../../tests/driver/test_runtime_outputs.py) · [native_logs](../../../tests/native/test_native_logs.py) · [experiment](../../../tests/driver/test_experiment.py) |

### 3 核对其余文档和架构图

公共任务和九个环节全部完成后，先完成回归测试，再以修订后的设计文档和已验收行为为准逐项核对。

- [x] 核对[开发入口](../../../../AISTART.md)、[文档索引](../../README.md)、[快速开始](../../quickstart.md)、[使用手册](../../SPEC.md)、[API](../../api.md)、[编译说明](../../compiler.md)、[示例](../../examples.md)及研究和工具文档，修正过时的参数、默认值、存档、错误处理与返回示例。
- [x] 逐图对照 [README](../../../../README.md) 和[中文稿](../../../../README.zh-CN.md)引用的[中文架构图](../../images/zh-CN/architecture.svg)与[英文架构图](../../images/en/architecture.svg)。一并检查两种语言的内核、单轮调度、队列依赖、编译、交易和世界生成图。按需同步修改图源、SVG、图注及链接，渲染检查两种语言版本。
- [x] 复核示例输出、文档链接与中英文一致性，记录验收结果，归档已完成任务。

整体压力测试由项目负责人另行设计。本轮不安排、不执行。

### R4.1 验收记录

- 设计依据见[分项验收](../ACCEPTANCE.md#r41-分项验收)和[编译验收](../compiler/compiler-acceptance.md)。已核对两端失败停用、旧 P0 读取、轮次游标、计薪留号、双边索引、两次采样、跨域撤销和输出开关。首次 `uv run --locked --no-sync python tools/check_docs.py --links` 通过 48 篇 Markdown、956 条本地引用、29 张 SVG 的结构检查。
- 所有专项和构建顺序运行，Windows Job 对子进程树设 3,400,000,000 字节提交上限，3,300,000,000 字节停止。Rust 测试单线程。分配数据为测量区间内调用线程累计请求量，包含重新分配，不等于峰值内存。未运行优化前基线或整体压力测试。
- Windows x64，Python 3.12.11、uv 0.8.22、maturin 1.16.0、Rust/Cargo 1.87.0。构建并发 2，测试单线程。复算按[分项命令](../../../../tools/README.md#r41-专项)。主工作树内核 Debug 134 项通过，Release（含专项）141 项通过。原生宿主 Debug 114 项通过，9 项忽略项由内核及宿主 Release 分别覆盖。
- 首轮 `uv run --locked python tools/run_gates.py` 的 11 项 Python 失败分别涉及原生错误定位多出的源码位置、缺字段消息改用直传校验、整次运行报告多出的流水和违约明细。修正参考值后，逐项核对双端阶段、原因、失败存档和日志。另修正了新增用例中提前撤销未来订单和无配方企业登记生产能力的无效输入。定向复测通过。跨端双向读档及第 53 轮错误重放见 [C1](../../../tests/native/test_native.py)。
- 计时取工作树 Release 的一次实测，仅代表各自测量区间。Rust 分配为本线程的请求次数与累计字节。原生审批测适配器，热端测当轮执行，二者计时边界不同。已知参数通过 Rust 值和只读视图传递，不经 JSON。按字段动态访问仍可构造完整可见资料。

| 专项和实际规模 | 观测结果 | 分配及复制 |
|---|---|---|
| 百万活单移除前 99 万，再复用一槽 | 页数 3,907 → 40，遍历 10,001 笔耗时 189.9 µs。10 万单同轮过期 59.981 ms | 集中过期 2,346 次、197,064 B。四阶段共享未改挂单，10 万和百万档均无新增视图分配 |
| 百万挂单只校验一对，按买卖方向采样 | 单对校验探测 5.3 µs，5% 噪声采样 0.8 µs。5 万对 Python 默认试算含建单 0.765 s | 匹配剩余量 2 条，1 次、192 B。采样只复制 2 键，1 次、416 B。默认试算未构造主体参数 |
| 10 万主体、80 万雇佣 | 私有资料查询 81.085 ms。79 万笔全额发薪、1 万笔欠薪，145.875 ms | 查询 300,000 次、25,600,000 B。计薪 135,035 次、204,397,904 B |
| 百万未到期借款和一笔到期，随后仅一笔逾期 | 当轮 6.1 µs，次轮 0.8 µs | 分别 5 次、2,368 B 和 1 次、104 B |
| 百万域调度和 10 万域各查 10 万条中的一条 | 零到期无决策资料。含首次建立主体索引的 10 万次查询 56.174 ms | 零到期 0 B。查询 616,666 次、47,428,208 B |
| 10 万笔按数量递增送审 | 原生 41.685 ms，Python 233.856 ms。逐笔核对次序和交替准入结果 | 原生 300,000 次、14,700,000 B。热端未读计划不构造全局计划 |
| 10 万笔即期商品成交、10 万笔旧单交付 | 成交及即时交付 170.650 ms。独立旧单交付 73.412 ms。卖方净收 90 万，税 10 万，在途清零 | 即时 169,491 次、101,380,652 B。旧单 19,031 次、4,573,344 B |
| 已有 10 万在制再开工 10 万，共享同版配方。分批建至百万 | 开工 24.570 ms。到期 0、5、999,995 条分别用时 0.5 µs、14.2 µs、153.632 ms | 开工 33,335 次、16,917,208 B。完工分别 0 B、3,672 B、167,771,232 B |
| 10 万家企业结案，80 万雇佣变化发布 | 结案 8.101 ms。集中发布 268.209 ms，不变再发布 2.1 µs | 结案后 1,000 次空检查合计 0 B。发布分别 36,988,816 B、96 B。旧版隔离和单户变更另以小例核对 |

- [构建输出复核](../../../../tools/checks/check_output_modes.py)在临时环境用 maturin 生成 Debug 轮子，以 uv 隔离加载，并编译同一原生策略的 Debug 和 Release 程序。两端两种构建的零轮、两轮结果、开关组合、流式行数及默认值均通过。
- 使用 `uv run --locked --no-sync python tools/check_docs.py --sync-readme` 同步首页中文，再运行 `uv run --locked python tools/check_docs.py`。归档前通过 48 篇 Markdown、1,049 条本地引用和 29 张 SVG 结构检查，8 页共 37 个示例代码块通过。Chrome 无头模式按 1,280 × 800 逐图渲染 14 个中英文 SVG，检查文字边界、分支标签、箭头和图注。内核、调度、队列双语图各修订一对。
- 干净副本复验使用临时 Git 索引收录本轮工作树和新增文件，原仓库不暂存、不提交。用 `python tools/verify_delivery.py` 导出 324 个文件，按 [验收流程](../../../../tools/README.md#从-git-索引独立验收)新建环境并重建扩展。内核 Debug 134 项、Python 1,455 项、原生宿主 114 项、内核 Release 141 项及原生审批专项 1 项均通过。再跑 5 万对默认试算与热端 10 万笔审批，四种构建的输出检查和全部文档示例通过。
- M8 四个官方模板的只读复算及 `--write --html` 均与随附表格和图形一致，离线报告均含 SVG。验收结束时 324 个导出文件的 SHA-256 全部未变。该次独立验收耗时 1,645 秒，进程树峰值 1,507,352,576 B。归档在这次验收后完成。
