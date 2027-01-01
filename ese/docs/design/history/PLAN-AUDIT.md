# 本轮设计覆盖审计

[任务单](PLAN-14-M8.md#最终验收) · [C4 场景与逐行证据](PLAN-C4.md) · [全局场景](../ACCEPTANCE.md) · [编译专项](../compiler/compiler-acceptance.md) · [Loader 验收](../loader/loader-acceptance.md)

## 版本与边界

- 审计基于 8851318 加本轮 M3、C4 和审计修复，ese_kernel 0.2.0、世界 v9、生成器 v1。Windows 11 与 Debian 12.11，x86_64，Python 3.12.11，rustc 1.87.0。固定源码与独立 uv 环境在 `build/c4-platform-8851318`。按 [C4 的清单算法](PLAN-C4.md)复核 192 份文件，清单 SHA-256 为 `a56bf1c349928ad7f4a10f1393944cb17c75fc58a9f0ec7772a8e8bbfef5a177`。
- 核对 [内核分篇](../kernel/kernel.md)、[Python 策略](../python-policy.md)、[Loader](../loader/loader.md)、[编译层](../compiler/compiler.md)。包含早期批次沿用的规则。按任务单排除 M4–M8、系统性偏差、银行借款、饥荒等官方干预工具、真实经济数据校准和 Loader 独立发包。小型社会结论限于工程正确性与给定排程的经济可行性。
- 三份验收表按源文件行号反查，分别为全局 §1–7 的 102 行加 §8 四组合、编译 21 行、Loader §7.1–7.3 的 25 个阶段、矩阵和清单条目。与 [C4 索引](PLAN-C4.md)逐项取差集，均无遗漏或多列。以下用例定位到本版源码，接口专项与共用内核的断言按实际执行范围列出。

## 差异与复审

| 所属批次 | 复现与原因 | 修复 | 本版复验 |
|---|---|---|---|
| M0 静态诊断 | 企业产品的首个未解析符号阻断同批库存检查，单字段首错又遮住同字段其他问题。两例只报出 2/4 和 4/10 处 | [声明计划](../../../ese/loader/plan.py)分别收集可独立判断的错误，保留已解析产出，不根据缺失值推断抽样数量 | [3 项回归](../../../tests/loader/test_loader_static_diagnostics.py)核对全部 4、10 处诊断、原始来源、顺序和失败无发布。另核对未知商品与价格错误同时报告 |
| 内核 §4.7、14c、15c、C4 | P0 修改配方后旧任务按新产量入库，改变耗时又使旧任务重复发布 | [开工与完工](../../../kernel/src/runtime/business/production.rs)记录每倍产出、用工及耗时。[全局信息](../../../kernel/src/runtime/business/global.rs)和[恢复校验](../../../kernel/src/runtime/business/validation.rs)沿用开工记录，主体和银行视图字段不变 | [6 项回归](../../../tests/native/test_c4_recipe.py)覆盖四组合、两代同轮完工、跨档续跑、无开工记录旧档、非法开工值。旧档只能从其保存的配方恢复，无法追溯保存前已经改写的旧值 |
| 14e、C1 的手册 | 原说明要求版本与作用域匹配，限制比存档契约严格 | [驱动手册 §2](../../SPEC.md#2-配置与续跑)按解码、恢复校验和必需入口说明，区分原成员域与新域 | 对照 `control_save`、`native` 的版本与作用域变化用例 |
| M1 批量示例 | [Schema §1.1](../loader/loader-schema.md#11-基本用法)省略自备模板前提与每户人口 | 明确用户模板、每户 3 人及大规模资源预检和确认步骤 | 按 3 个商品、3 条单产出配方注册示例模板，千万户和百万企业声明校验通过，生成内存上界 17,552,937,088 B。联产模板的完整构建另见 Loader 节 |

## 复验命令与实测

- 修复前后分别在固定副本执行 `uv run python tools/run_gates.py`。修复前 Rust 121、Python 1247 项通过，修复后 Rust 121、Python 1256 项通过。两次均由 uv 重建扩展，另有 1 项手动基准单跑。共享工作区另执行 `uv sync --offline --frozen --reinstall-package ese-kernel`，生产、存档、静态诊断与小型社会相关的 143 项通过。
- 用 [C4 所列命令](PLAN-C4.md#四种组合与复跑)复跑原生宿主 99 项、release 内核 120 项。排程复制基准单独执行通过。第 1 轮深复制 109.6692 ms、共享 9.7 µs，第 1,000,000 轮分别为 119.7695 与 3.3821 ms。该基准没有门禁阈值。
- `tools/check_c4_parallel.py` 再次验证原生 P2 两域与政府并发，两种完成顺序的逐轮报告和存档相同，指纹与 C4 相同。内核调度的同步点、100 轮等价与失败还原由 `runtime::tests` 验证。四组合的五个断点、交叉存取、同档重建、流水开关和实验由 [C4 回归](../../../tests/native/test_c4.py)及同组专项复验。
- `tools/check_compiler_numeric.py --linux docker` 复验 Windows 和 Linux 的 debug、release。四份 44 行输出逐位一致，SHA-256 均为 `9e2f078377aeab01c9d6be17b76f0379fcd75bafa608fe16ec8555cf7570342c`。`tools/check_loader_math.py` 以 MPFR 4.2.2 独立比较 7,168 项运算通过。
- 逐段执行[手册](../../SPEC.md)本轮的 19 个 Python 代码块，C 扩展示例使用同节的 C 源码。按[示例](../../examples.md)补齐名册、世界和省略的配对函数，依次运行逐企决策 2 轮、市场配对及撤单 3 轮、共同决策 2 轮、`allocate` 32 轮。四例均比较两端存档，逐字节相同。首次补写的空组辅助函数无法推断空列表类型，按编译子集改用空元组后通过，四个示例原文保持不变。

## 内核与 Python 策略

核对内核 §0–4、§6 和 `python-policy.md`。对应全局验收 L13–120，另查与本部分有关的 L128–139。版本以本页修复后的固定副本为准。四组合与场景索引见 [C4](PLAN-C4.md)。表内每行以所列用例共同覆盖的行为为界，未把热替换专属用例推及原生回调。

实现位置中 `K` 为 `kernel/src`，`R` 为 `kernel/src/runtime`，`B` 为 `kernel/src/runtime/business`，`D` 为 `driver`，`N` 为 `ese/native/src`。用例 `world:20` 指固定版本 `driver/test_world.py` 第 20 行起的测试，Rust 用例按函数名定位。批次的“沿用”指本轮前已交付且本版继续执行的规则。

### 世界、数据类型与数值

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §0 内核模式与运行方式独立 | 14b、14d、C0–1、C4 | `D/tick_runner.py`、`R/tick.rs`、`N/control.rs` | `public_switch:28`、`native:184`、`c4:149` | 通过。两种内核模式分别跑热替换和原生程序，100 轮逐轮摘要、恢复与末态相符。 |
| §0.1 绑定、编译和权限边界 | 14a–b、C1 | `K/lib.rs`、`K/bindings/policy.rs`、`N/policy.rs`、`ese/native/bridge.rs` | `native:69`、`c4_plans:226`、`native_information:126` | 通过。原生程序去除 Python 路径运行，未链接 PyO3。两端均拒绝私有视图越权与写只读计划。 |
| §0.1 轮间串行、轮内并行、跨种子 | 13d–e、C4 | `R/tick.rs`、`R/decision.rs`、`R/execution.rs`、`D/ese_driver.py` | `Rust hundred_ticks_match_across_execution_orders_and_restore`、`c4:189` | 通过。串行与两种受控完成次序逐轮等价。两个种子 42、91 单独跟踪，跨种子并行不作为轮内并行证据。 |
| §0.1 ID、时钟与上限 | 13g、M0 | `K/orders.rs` Order、`K/ledger.rs` Cell、`R/decision.rs` next_call、`R/tick.rs` | `Rust order_ids_are_monotonic_and_never_reused`、`Rust next_call_checks_positive_interval_and_absolute_tick`、`world:146` | 通过。主体、商品和时间为 u32，订单号 u64，耗尽时拒绝并回滚。已移除订单不复用 ID。 |
| §0.1 确定性和 PRNG | 13d–e、15b–c | `R/random.rs`、`R/noise.rs`、`B/labor.rs`、`B/global.rs` | `information_noise:77`、`execution:88`、`c4_information:325`、`c4:149` | 通过。按 seed、tick、seq 取数，噪声另分通道与阶段。读序、日志和失败重试不改变业务流。双平台摘要见 C4 双平台实测。 |
| §0.1 文件版本与扩展边界 | M0、13c.6 | `K/world.rs`、`K/market.rs`、`R/allocation.rs`、`D/move_log.py` | `Rust wrong_version_rejected`、`world:67`、`market:189`、`native_logs:78` | 通过。v9 旧版不转换。四类主体、唯一机构、用户配对和流水 kind 路径生效。调试配对不在生产调度中。 |
| §0.1 金额、工资、利率、人数与倍数 | M0、C3 | `K/world.rs`、`R/mod.rs` gross、`B/finance.rs` loan_amount、`B/labor.rs` | `c4_world:195`、`c4_business:207` | 通过。金额与每轮利率分别按 p、r 存 i64，10000 本金在第 11 轮到期 10010，2 人开 2 倍。 |
| §0.1 中间值、舍入与溢出 | M0、C3、C4 | `K/fixed.rs`、`B/finance.rs`、`B/production.rs`、`R/checks.rs` | `Rust exact_tax_rounds_only_once`、`c4_world:195`、`c4_world:214`、`information:340` | 通过。按 i128 乘积、商余和累计量核对，12.5、37.5 写为 12、38，利率 7812.5、23437.5 写为 7812、23438。超限重试无副作用。 |
| §0.2 保留商品和汇点 | 13g、M0 | `K/catalogue.rs`、`K/world.rs`、`K/orders.rs`、`R/allocation.rs` validate_direct | `goods:111`、`world:67`、`tick:69`、`execution:12` | 通过。0 号主体为 Sink，挂单必须单边，拟成交双方有效。0 号商品为本金与利率，1 号为人数与工资，普通商品从 2 起。 |
| §1 新建、导出、加载和首次启动 | M0–3、15a、15c | `D/tick_runner.py` build_world、`K/world.rs` encode_world 与 load_world_checked、`R/snapshot.rs` | `loader:32`、`loader_small:20`、`loader_small:108`、`c4_world:157` | 通过。模板展开与抽样限构建期。导出再加载保留 ID、数量、价格与精度，直接构造和文件启动状态相符。 |
| §1.1 必需字段和初始资产 | M0 | `D/tick_runner.py` build_world、`K/world.rs` configure 与 Definition::validate | `world:20`、`world:39`、`world:46`、`world:51`、`Rust incomplete_definition_cannot_be_encoded` | 通过。逐字段删除、未知商品、重复登记、非正发薪周期均在业务前拒绝。显式零税率有效。 |
| §1.1 登记、机构、标签和家庭 | M0、13c.3 | `K/world.rs` EntityKind 与 Definition、`D/scopes.py` | `world:67`、`loader:83`、`business:784`、`c4_world:157` | 通过。直接和文件均拒绝缺类、重复机构和户数不符。两户人口 1、3，总存款 130000 存储单位，各记一次。主体与商品标签独立。 |
| §1.1 企业、配方、工资与政策 | M0、13g | `K/world.rs` Definition::validate、`B/production.rs` planned_recipe、`R/tick.rs` | `world:82`、`world:87`、`world:224`、`c4_rejections:217` | 通过。显式工资、全部产出资格、投入引用、每倍人数与非负耗时核验。首轮按初始税率成交。 |
| §1.2 稀疏商品目录、运输期和双向索引 | 13i、M0、C4 | `K/catalogue.rs` labels_of 与 goods_with_label、`K/bindings/channels.rs`、`ese/compiler/runtime.rs` | `Rust sparse_world_roundtrip_keeps_delivery_duration`、`goods:66`、`c4_world:157` | 通过。查索引无全表扫描，返回升序去重独立列表，无匹配为空。修改查询结果后重新查询、世界字节、seq 均不变。 |
| §1.3 内核模式、配置和拒绝启动 | 14d、15a–c | `R/snapshot.rs` new_with_information、`R/information.rs`、`R/noise.rs`、`N/control.rs` | `public_switch:28`、`c4_world:157`、`c4_world:180`、`c4_world:232` | 通过。未指定内核模式、窗口 0、负噪声、超 1 或超精度均拒绝。默认与显式 1、0、0 等价，同世界不同配置互不改写。 |
| §1.3 首轮读数和恢复 | 15a–c | `R/information.rs` Market::initial、`B/global.rs`、`R/snapshot.rs` | `information:54`、`global_information:29`、`c4_world:157`、`c4_world:232` | 通过。第 1 轮只见初始单价 10，余字段空，gi.tick=0，未虚构成交或消耗业务流。零轮恢复存档逐字节不变。 |

### 运行时结构与队列

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §2.1 订单类型、状态和字段 | 13g、13c.1 | `K/orders.rs` Order、OrderStatus、insert_open、spawn_filled、`R/schedule.rs` | `Rust insert_open_injects_id_and_tick`、`Rust fill_degenerates_price_and_keeps_creator`、`Rust checkpoint_preserves_sparse_direct_trades_and_rejects_market_sources`、`c4_plans:197` | 通过。挂单和成交单持久化，拟成交按来源暂存，已结束订单移除。成交价上下界相等，时间从成交轮计算。 |
| §2.1 期限、工资和三类只读视图 | 13g、14b、C1 | `K/orders.rs` listing_duration、`R/allocation.rs` list、`K/bindings/channels.rs`、`N/views.rs` order | `business:62`、`business:68`、`business:74`、`business:91`、`business:104`、`c4_market:105` | 通过。普通商品用目录运输期，现金两侧都需正期限，劳动期限忽略，企业工资写入两端。内核按原订单借用，回调只读投影不入档。 |
| §2.2 部分成交、撤单和过期 | 13g、13c.8 | `K/orders.rs` commit_reserve、remove_open、take_expired、`R/execution.rs` | `Rust partial_fill_keeps_remainder_and_original_price_range`、`business:187`、`c4_business:163`、`c4_plans:197` | 通过。部分成交仅扣量，保留单号、期限和原报价。期满、主动撤余或用尽时删除，既有债务和交付继续。 |
| §2.2 现金和用工当轮结束 | 13c.8、C4 | `B/finance.rs` lend、`B/labor.rs` hire、`R/execution.rs` | `business:734`、`business:751`、`execution:12`、`c4_business:163` | 通过。买方现金单整笔满足，卖方可跨轮分借。借款立即成债，就业直接登记，两者不占交付表。 |
| §2.2 成交单和结算计数 | 13g、14b | `K/clearing.rs`、`R/delivery.rs` clear、`K/ledger.rs` record_delivery | `Rust clearing_table_is_tick_indexed_and_sorted`、`delivery:7`、`admission:72`、`c4_delivery:79` | 通过。每笔有新单号和到期索引，双方交付只计一次，完结清除在途记录。 |
| §2.3 账格、库存、在途与退出 | 沿用、15d | `K/ledger.rs` Cell、holdings、apply、`R/checks.rs` | `Rust inventory_is_hold_state_view`、`Rust gone_only_grows_and_stays_non_negative`、`goods:59`、`liquidation:344` | 通过。按主体、商品和状态建稀疏账格。库存来自普通商品 hold，无第二份可写库存。现金与商品在途逐单核对，gone 仅归汇点。 |
| §2.4 家庭、企业和持续清算 | 沿用、15d | `B/mod.rs` Business 与 own、`B/liquidation.rs`、`B/global.rs` | `business:784`、`liquidation:229`、`native_liquidation:87` | 通过。人口、就业、收入、现金与经营资格分别记录。企业破产、继续清算、永久退出分开保存。 |
| §2.4 债务、工资段和在制记录 | 沿用、13h、15d | `B/mod.rs` Debt、Pay、Task、`B/validation.rs` | `business:195`、`business:530`、`business:549`、`business:815`、`c4_business:207` | 通过。欠款保留 ID 与原到期日，计薪保留上次时点和未入债额。人员、债务、在制不增加资产账格。产出时点另见 §4.7。 |
| §2.4 初始量与累计生产 | 沿用、15d | `R/snapshot.rs`、`B/production.rs` inventory_change、`R/checks.rs` | `business:511`、`world:117`、`Rust current_ticket_and_production_are_checked_before_publication` | 通过。逐物记初始量、投入与入库。原料原样返还也保留两笔累计。 |
| §2.5 五队列、来源和执行日 | 13a、13c.1、14a–b | `R/policy.rs` TickQueues、`R/schedule.rs`、`R/schedule/plan.rs` | `Rust five_queues_classify_and_preserve_declaration_order`、`intervals:34`、`plan:87`、`c4:149` | 通过。两种内核模式均按绝对执行轮次组织借贷、裁员、商品、雇佣、生产。第 2、3 轮各执行一次，第 31 轮才再次决策。 |
| §2.5 直接安排、银行拍卖和市场来源 | 13c.6、14b、15d | `R/allocation.rs`、`R/schedule/plan.rs`、`B/liquidation.rs` liquidate | `subject_plan:158`、`market:211`、`liquidation:125`、`c4_plans:226` | 通过。主体只能安排同域双方，全局计划可跨域。银行拍卖有专属来源，`allocate()` 不能改删，直接安排不加入市场候选集。 |
| §2.5 挂撤请求与活动订单独立 | 14a–b | `R/schedule.rs` Requests、`R/decision.rs`、`R/allocation.rs` | `plan:157`、`plan:323`、`c4_plans:197` | 通过。登记前可删三类预约且不占 ID，登记后按权属撤余单。预定撤单时若已成交，原票仍交付。 |
| §2.5 队内 FIFO 和消费一次 | 13c.1、13c.8、15d | `R/decision.rs` decisions、`R/tick.rs` advance、`R/execution.rs` | `execution:12`、`subject_plan:158`、`liquidation:154`、`tools/check_c4_parallel.py` | 通过。核对旧安排、银行处置、当轮直接安排、市场拟成交的追加位置。并行逆序下旧单与直接、市场价格依次为 1、3、2、4、6。 |

### 轮次、控制与切换

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §3 P0 先切换、再手动、后条件 | 14c–d、C4 | `D/control.py` _p0、`N/control.rs` step、配置入口 `ese/native/bridge.rs` | `control:46`、`public_switch:356`、`Rust switch_then_manual_pause_then_conditional_breakpoint` | 通过。第 10 轮重复中断合并一次，第 11 轮先切换再暂停。恢复才运行条件宏，业务未提前消费。原生运行中写入 interrupt 见 C4 四组合与复跑。 |
| §3 P0 宏顺序、恢复与终止 | 14c–e | `D/control.py` _advance、`N/control.rs` dispatch | `control:16`、`control:111`、`control_save:97`、`native:116` | 通过。固定、区间、周期和状态条件按声明顺序执行。主动恢复不重入，手动恢复从游标继续，终止时不产生当轮业务。 |
| §3 P0 状态编辑、分支与错误 | 14c–e、C1 | `D/control.py` state 与 _flush_edits、`R/snapshot.rs` edited、`N/control.rs` | `control:46`、`control:130`、`control_save:16`、`native:199` | 通过。可直接改账格、政策、排程及发布值。用户负责关联数据，后续宏可见修改，异常恢复轮前状态。旧配方边界见 §4.7。 |
| §3.1 P1.1 到期完工和过期 | 13b、13d | `R/tick.rs` prepare、`K/orders.rs` take_expired、`B/production.rs` complete | `Rust parallel_paths_wait_only_for_direct_predecessors`、`tick:98`、`business:603` | 通过。用同步点验证两分支可重叠，完成后再进入清算。完工释放占用，过期单在决策前移除。 |
| §3.1 P1.2 旧单、工资、偿债和破产 | 13b、13h、15d | `R/tick.rs` advance、`R/delivery.rs` clear、`B/finance.rs` service | `tick:38`、`c4_business:187`、`liquidation:31` | 通过。旧单先入账，同轮工资入债、偿债、判违约和裁决各一次，四组合对照后续拍卖与调税。 |
| §3.1 P2.1 与 P2.2 | 13d、14a、15c | `R/decision.rs` decisions 与 parallel_map、`K/bindings/channels.rs` observe、`N/policy.rs` | `parallel:12`、`parallel:84`、`tools/check_c4_parallel.py`、`c4_information:315` | 通过。两决策域和政府可同时到达。清算后私有状态、上轮发布值、独立草稿与按最小有效 ID 合并均核对，汇齐前不登记或开工。 |
| §3.1 P3.1 与 P3.2 | 13c.6、14b | `R/tick.rs`、`R/allocation.rs` list 与 allocate、`K/market.rs` | `tick:130`、`market:65`、`market:102`、`c4_market:101` | 通过。先全部撤单再登记，空组也调用 `market`。整份通过才分流，非法末项阻止前面各笔送审。 |
| §3.1 P3.3 至 P3.5 并行依赖 | 13d、C4 | `R/execution.rs` execute、`R/delivery.rs`、`B/production.rs` | `Rust parallel_paths_wait_only_for_direct_predecessors`、`parallel:127`、`c4_delivery:79` | 通过。借贷和裁员重叠。商品只等借贷，雇佣等两者。商品与雇佣可重叠，当轮交付可先完成，生产等待交付和雇佣。 |
| §3.1 P3.6 和收尾 | 13b、15a–d | `R/tick.rs` advance、`R/checks.rs`、`R/information.rs`、`B/global.rs` | `admission:29`、`c4_business:187`、`c4_information:315`、`Rust current_ticket_and_production_are_checked_before_publication` | 通过。本轮按原税率执行，次轮按新税率。收尾先判清算终止并核账，再发布行情和全局信息。 |
| §3.1 整轮提交与回滚 | 13d–e、14d | `R/tick.rs` advance、`K/bindings/engine.rs`、`D/control.py`、`N/control.rs` | `parallel:84`、`execution:88`、`c4:129`、`c4_switch:108` | 通过。失败撤销控制变更、排程编辑、已取指令、随机序号和信号，原始快照与日志未改变。用户回调外部副作用不由内核回滚。 |
| §3.2 入口、参数、切换时点 | 14d | `D/control.py` _switch、`K/bindings/channels.rs`、`N/policy.rs` signal | `public_switch:28`、`public_switch:59`、`public_switch:105`、`c4:111` | 通过。显式选择内核模式，主体越权或缺参数失败。P0 请求当轮可见，宏观请求下一轮生效，挂载本身不改变内核模式。 |
| §3.2 信号归并与冲突 | 14d、C4 | `K/bindings/channels.rs` Switches、`N/policy.rs` signal、`D/control.py` | `public_switch:249`、`public_switch:290`、`public_switch:318`、`c4_market:101`、`c4_switch:108` | 通过。相同请求只执行一次，以当前内核模式为目标的请求保留排程且参与冲突判断。冲突或生产失败后原待生效请求仍在。 |
| §3.2 目标校验、清空或继承 | 13c.10、14d | `R/snapshot.rs` mount、`R/schedule.rs` discard_requests | `public_switch:137`、`public_switch:198`、`switching:112`、`c4_switch:85` | 通过。缺目标入口时保留原排程。keep 保留五队列和原来源，cancel 清空。切入 `allocate` 模式时两者均清除余单与预约，切回不恢复，既有履约继续。 |
| §3.2 `allocate` 调度 | 14b、14d | `R/tick.rs` prepare 与 advance、`R/decision.rs` run_allocate | `allocation:185`、`intervals:34`、`intervals:190`、`c4_switch:78`、`c4:111` | 通过。切入首轮立即调用无参 allocate，随后按间隔执行。跳过主体决策与市场撮合，保留政府和银行，市场队列、旧返回形状与非法间隔拒绝。 |
| §3.2 热替换与分域排程 | 13c.10、14d | `D/tick_runner.py` mount、`R/snapshot.rs` mount | `public_switch:385`、`switching:140`、`switching:182`、`switching:208` | 通过。只重置变化域，新回调在生效轮执行一次，登记余单与其他作用域的下一次调用不变。备用入口替换不改变内核模式。 |
| §3.2 跨域继承的撤销权 | 14a、14d | `R/schedule/plan.rs` visible、writable 与 Removals | `switching:228`、`switching:307`、`public_switch:425`、`Rust shared_trade_removal_does_not_delete_an_identical_neighbor` | 通过。任一方可取消未执行整笔，双撤不重复删除，不可改对方指令或撤销成交单。 |
| §3.2 全局信息不提前发布 | 15c | `B/global.rs` publish_global、`K/bindings/channels.rs`、`N/policy.rs` | `global_information:71`、`c4_information:315`、`c4_information:325` | 通过。七个宏观入口同轮读上轮版本，切换不提前重置，重复读取不改状态或再次取样。 |

### 市场、执行和持续履约

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §4.1 `market` 入口的挂载与切回 | 13c.6、14b、14d | `D/policies.py` Policies、`N/policy.rs` is_allocate、`R/snapshot.rs` mount | `market:17`、`market:46`、`market:231`、`c4_switch:85` | 通过。启动、恢复、热替换和切回 `market` 模式时，缺少 `market` 均失败。原配置和排程保留，重建后可以续跑。 |
| §4.1 三组候选及访问时点 | 13g、14b、15c | `R/allocation.rs` macro_orders、`K/market.rs` listings、`K/bindings/channels.rs` | `market:65`、`plan:157`、`c4_plans:197`、`c4_information:315` | 通过。新旧有效挂单按类别、ID 升序提供。没有挂单仍调用一次。可读本轮挂单和上一轮发布值，不能借此访问配对双方私有 self。 |
| §4.1 用户顺序与直接安排 | 13c.6、14b | `R/allocation.rs` allocate、`R/policy.rs` enqueue_fills | `market:189`、`market:211`、`tick:113`、`execution:12` | 通过。直接安排不进入撮合组，挂单不冻结库存。跨商品与同商品的用户顺序和最终价沿用，不补单。 |
| §4.1 整份校验和匹配剩余量 | 13c.6、14b | `K/market.rs` validate、`K/bindings/policy.rs`、`N/policy.rs` market | `market:102`、`market:128`、`market:243`、`c4_market:101` | 通过。陌生 ID、同向、主体或标的不符、跨类、非法末项和累计超量回滚，未执行前不扣订单剩余量。 |
| §4.1 三类价格交集和期限 | 13g、14b | `K/orders.rs` intersection、`K/market.rs` validate | `market:148`、`market:166`、`c4_market:105`、`c4_business:163` | 通过。普通商品可部分成交。现金单取整笔买单期限和本金。工资 6、9 与家庭区间 5–8 只有 6 可成交。 |
| §4.2 资格、来源和银行审批 | 13c.8、15d | `R/execution.rs` eligible、approved、employ、transactions | `execution:12`、`execution:44`、`allocation:138`、`liquidation:78` | 通过。市场撮合的三类拟成交和直接安排的商品交易逐笔送审，直接借款与雇佣免审。挂撤、裁员和生产不送审，银行拍卖须送审。 |
| §4.2 资源、跳过与原子提交 | 13c.8、C4 | `R/execution.rs`、`B/finance.rs` lend、`B/labor.rs` hire | `resource_checks:8`、`resource_checks:26`、`business:453`、`business:470`、`c4_market:113` | 通过。拒绝、少一件、少一单位资金均保留两张原单，足额才记账扣量。拒贷不阻止无现金雇佣，免审仍检查资源。 |
| §4.2 成交与挂单统计分离 | 15a、15c | `R/information.rs` sample_book 与 record_fill、`R/execution.rs` | `information:117`、`information:320`、`c4_information:291`、`c4_market:121` | 通过。仅成功交易计入量、额、笔数。直接安排不贡献挂单供需，后续交付不重记成交，现金和用工不扣税或入在途。 |
| §4.3 现金买卖和跨轮分借 | 13g、13c.6、C4 | `K/market.rs` validate、`B/finance.rs` lend、`K/orders.rs` commit_reserve | `business:734`、`business:840`、`c4_business:163` | 通过。卖单可多次分借，买单不能拆分或拼接。两张各 3000 的卖单不能合借 5000。成交 100 后原 150 卖单保留 50。 |
| §4.3 单利、到期日和原子建债 | 沿用、M0、C4 | `B/finance.rs` loan_amount、lend 与 debt | `business:156`、`business:751`、`business:903`、`business:914`、`c4_business:163` | 通过。按成交时间计算单利且只舍入一次，第 7 轮放款 100、第 17 轮偿还 105。到期或本息溢出不留下转账及债务。 |
| §4.4 雇佣资格和跨企人数 | 13g、C4 | `B/labor.rs` hire、`R/allocation.rs`、`K/market.rs` | `business:139`、`business:434`、`business:784`、`c4_business:207` | 通过。按户汇总跨企就业上限，雇佣不划付工资，新雇员能参与当轮生产。三人家庭跨企调整后仍为三人。 |
| §4.4 分段计薪与发薪日 | 沿用、C4 | `B/labor.rs` settle_segment、accrue、post_payroll | `business:549`、`business:625`、`business:656`、`business:763`、`c4_business:207` | 通过。人员变动先按旧人数计薪，全球发薪日一次转入债务，解除后已计工资保留。非发薪日跳过入债，银行案件另计算只读应计额。 |
| §4.5 开票、到期与在途 | 13g、13c.8 | `R/delivery.rs` trade、`K/orders.rs` fill_pair 与 issue_delivery | `delivery:18`、`business:68`、`c4_plans:197`、`admission:72` | 通过。等待挂单不计入运输期。第 2 轮成交、运输 3 轮的票据第 5 轮交付，撤余单不影响已开票部分。 |
| §4.5 税和净款 | 沿用、15d、C4 | `K/fixed.rs` tax、`R/delivery.rs` trade、`R/checks.rs` | `world:172`、`admission:29`、`c4_business:187`、全局 L117 补验 | 通过。税额直接由完整乘积计算，政府当轮收税。3 件单价 25 在两次生效税率下税额分别为 8、15，交付不重计税。 |
| §4.5 两批交付与顺序 | 14b、C4 | `R/delivery.rs` clear、`K/ordering.rs`、`K/ledger.rs` record_delivery | `c4_delivery:79`、`c4_delivery:98`、`delivery:7` | 通过。旧单先交付，零时长新单当轮交付。默认和逆序均只处理当批，漏项、重复、多余 ID 均回滚，排序键不入档。 |
| §4.6 偿债集合与排列 | 沿用、C4 | `B/finance.rs` service、repay、pay_debt、`D/policies.py` order_debts | `business:195`、`business:284`、`business:308`、`c4_rejections:250` | 通过。工资与借款统一按期进入。完整排列先校验，逐笔用当前现金限制实付，零付和部分付保留 ID 与到期日，非法额整轮失败。 |
| §4.6 原到期借款违约 | 13h、15a | `B/finance.rs` service、`D/tick_runner.py` step、`N/report.rs` | `business:231`、`c4_information:266`、`native_logs:78`、`native_logs:116` | 通过。偿债后按原到期借款余额记录五字段事件，仅成功轮提交一次。欠薪、补付、后续失败、恢复不重发，事件独立于资产流水。 |
| §4.7 按可用人数随机裁员 | 13c.9、15a | `B/labor.rs` execute_layoffs 与 layoff、`R/random.rs` | `business:716`、`execution:57`、`execution:88`、`c4_business:224` | 通过。占用只按人数限制可裁上限，从全部雇员抽取。两次请求与实际为 100/60、7/0，零值保留在报告，无差额结转和资产流水。 |
| §4.7 投入、用工和资格 | 沿用、13b、C4 | `B/production.rs` planned_recipe、produce、inventory_change | `business:669`、`business:686`、`business:707`、`c4_rejections:217`、`c4_rejections:228` | 通过。所有产出均须有资格。按已交付原料、可用人数和计划倍数取下界，零需求不限制，零倍不开工，未消耗投入保留。 |
| §4.7 立即或延时完工 | 沿用、13b、13c.9 | `B/production.rs` produce 与 complete、`B/labor.rs` release_surplus | `business:434`、`business:511`、`business:585`、`business:603`、`c4_rejections:228` | 通过。零耗时当轮入库并释放人员，延时任务到期由 P1.1 处理。正常企业保留雇佣，破产企业每批完成时释放多余人员。 |
| §4.7 开工时配方与在制读数 | 沿用、14c、15c、C4 | `B/mod.rs`、`B/production.rs`、`B/global.rs`、`B/validation.rs`、`R/snapshot.rs` | `c4_recipe:78`、`c4_recipe:94`、`c4_recipe:103` | 复验通过。修复前以当前配方完工，P0 改产量 1→5 使旧任务产出 2→10，改时长 3→2 后在制读数重复。四组合下第 1 轮旧任务耗时 3 轮，第 2 轮新任务耗时 2 轮，两者同在第 4 轮完工，依次入库 2、15，兼验旧档和损坏存档。 |
| §4.8 裁决、失效与永久退出 | 13c.9、15d | `B/finance.rs` process_bankruptcy、`R/schedule.rs` discard_entities、`K/orders.rs` discard_open_of | `business:341`、`business:349`、`execution:112`、`scopes:307` | 通过。按银行顺序裁决，重复或非法企业失败。清除该企业当轮与未来指令、预约及余单，保留主体登记，其他域继续决策。 |
| §4.8 持续履约、随机释放和报告 | 13c.9、15d、C4 | `B/labor.rs`、`B/production.rs`、`B/mod.rs` bankrupt_outstanding、`D/snapshot_reader.py`、`N/report.rs` | `business:394`、`business:603`、`liquidation:229`、`native_logs:116` | 通过。在途、计薪、在制和债权债务继续履约，不自动转为 gone 或核销。单列破产企业余额、库存和欠款。 |
| §4.8 只读案件和处置顺序 | 15d | `B/liquidation.rs` bankruptcy_cases 与 liquidate、`D/policies.py` declare_bankruptcy | `liquidation:31`、`liquidation:229`、`liquidation:387`、`c4_business:187` | 通过。案件使用本轮偿债后的实值，gi 仍为前轮。先新增裁决再顺序处置，末项错误全部回退。 |
| §4.8 实物抵债和坏账核销 | 15d | `B/liquidation.rs` reduce_debt、move_asset 与 liquidate | `liquidation:31`、`liquidation:218`、`c4_rejections:174` | 通过。核对当前债务人、剩余金额和可用库存。实物与冲债同步发生，核销不产生现金，不改变已判违约。 |
| §4.8 拍卖的来源和库存承诺 | 15d | `B/liquidation.rs` liquidate、`R/schedule/plan.rs`、`R/execution.rs`、`R/delivery.rs` | `liquidation:78`、`liquidation:125`、`liquidation:154`、`liquidation:358`、`native_liquidation:87` | 通过。仅银行能指定破产卖家。不能重复承诺同批库存，须审批、核资源、计税和交付。拒绝不重拍，所得参加以后轮次偿债。 |
| §4.8 资产移交与债权转让 | 15d | `B/liquidation.rs` recipient、move_asset 与 liquidate | `liquidation:176`、`liquidation:218`、`liquidation:395`、`c4_rejections:193`、`c4_rejections:211` | 通过。现金和一般商品只能动用现货。整笔剩余债权保留 ID、债务人、期限及余额，禁止转给债务人或无效主体，非法末项回滚。 |
| §4.8 清算终止与恢复 | 15d | `B/liquidation.rs` disposed_enterprises 与 close_liquidations、`B/validation.rs` | `liquidation:229`、`liquidation:315`、`liquidation:406`、`native_liquidation:110` | 通过。未交付、在制、雇佣、未结薪资、资产和债权债务逐项阻止退出。满足全部条件才结束清算，读档不重放，不能重新开案。 |

### 核账、Python 策略与接口反查

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §6.1 A1 同物搬运 | 沿用、15d | `K/ledger.rs` apply、check_move_sum | `Rust a1_detects_partial_credit_and_restores_both_cells`、`Rust a1_detects_wrong_good_id_on_either_end` | 通过。debug 每笔只核对两个实际账格，模拟少记入账时检出并恢复。release 关闭 A1，跨商品非法搬运仍拒绝。 |
| §6.1 A3 先于 A2 和信息发布 | 15d | `R/tick.rs` advance、`R/checks.rs` check_tick 与 verify | `Rust corrupt_in_transit_net_precedes_production_total_mismatch`、`Rust current_ticket_and_production_are_checked_before_publication` | 通过。破坏同一状态的在途和投入累计，先检出 A3，修复后再检出 A2。检查发生在行情和全局信息发布前。 |
| §6.1 自动与显式核账 | 15d、C4 | `R/checks.rs`、`R/snapshot.rs` validate | `Rust automatic_checks_follow_profile_and_explicit_checks_always_run`、`Rust world_with_negative_hold_rejected`、`c4_world:214` | 通过。debug 自动启用 A1–A3，release 关闭自动项。显式核账、加载校验和越界拒绝仍运行。check 为兼容参数。 |
| §6.2 A2 逐物总量 | 沿用、15d | `R/checks.rs` totals 与 check_totals、`B/production.rs` | `business:511`、`liquidation:229`、`world:117`、`Rust current_ticket_and_production_are_checked_before_publication` | 通过。所有主体含破产户的持有、在途和退出量之和，对照初始量加入库减投入。在制不重计，生产投入不进 gone。 |
| §6.2 A3 逐单追溯与税后净额 | 15d | `R/checks.rs` check_transit、`R/delivery.rs`、`K/clearing.rs` | `admission:29`、`liquidation:344`、`invariants:7`、`Rust current_ticket_and_production_are_checked_before_publication` | 通过。当轮未交付新票也参与核对，数量、到期轮和在途余额按票还原，原净款加实扣税额等于货款。改税不重估旧单。 |
| §6.2 A4 非负、溢出和汇点 | 沿用、15d | `K/ledger.rs` apply、set_balance、change_inventory | `Rust t2_overdraw_is_rejected_by_a4`、`Rust gone_only_grows_and_stays_non_negative`、`Rust overflow_never_debits_source`、`Rust inventory_delta_rejects_overflow_and_overdraw_before_writing` | 通过。两种构建下余额不得为负，汇点 gone 只能增，写回溢出不先扣源，非法装载同样拒绝。 |
| Python 策略 商品与借贷试算入口 | 13c.7、14b、C4 | `K/bindings/channels.rs` quote、`N/policy.rs` quote、`ese/native/bridge.rs` | `quotes:105`、`native:303`、`c4_plans:197` | 通过。仅 market 可用当次原始买卖视图。热端核对方向、跨轮和嵌套世界，编译端原始商品与现金单可试算，复制字典均被拒绝。 |
| Python 策略 买方在前、输入只读 | 13c.7、C1 | `D/policies.py` _quote 与 _view、`N/views.rs` subject、`N/policy.rs` | `quotes:24`、`channels:90`、`native:258` | 通过。定价只收买卖双方，定息另收原条款。回调只读，不能借定价重新取得政府或全市场权限。 |
| Python 策略 默认值与精确比例 | 13c.7、C1 | `D/policies.py` pricing_default、lending_default、_price、`N/policy.rs` quote、`K/fixed.rs` | `quotes:24`、`world:182`、`native:303`、补验甲 | 通过。交集 9–14 的端点为 9、14，中点和二分之一取偶为 12。整数、Fraction、有限 Decimal 和整数对按约定写回，原生限可转译类型。 |
| Python 策略 拒价、直接定价和错误 | 13c.7、14b、C1 | `D/policies.py` _price、`K/market.rs`、`N/policy.rs` | `quotes:68`、`quotes:91`、`quotes:138`、`market:189`、`native:258` | 通过。拒价 None 不扣匹配剩余量，同一对可再试算。直接给价不触发辅助函数，布尔、浮点、非法分母和越界比例均导致失败，策略异常不回退。 |
| 目标接口和 SPEC 的启动、运行与控制 | 14a–e、15a–d、C1 | `D/tick_runner.py`、`D/control.py`、`N/control.rs` | `public_switch:385`、`switching:140`、`control_save:16`、`c4_switch:108`、`c4_world:157` | 通过。target-api 的 mode 与 runtime 独立。SPEC 的 mount 支持 schedule 清空或继承，也支持 pending 同义参数，不能混用。手册旧式 DecisionCtx 仅热替换兼容。 |
| 目标接口与示例 1、3 主体安排 | 14a、13i | `D/scopes.py`、`D/plan.py`、`R/decision.rs` | `scopes:143`、`c4_plans:173`、`c4_plans:197`、补验乙 | 通过。文本标签通过主体名册定位。逐户和共同决策、计划增删改、同域直接交易与登记后撤销订单剩余量均有可执行路径。 |
| 目标接口与示例 2、4 分配 | 14b、15c | `R/allocation.rs`、`R/decision.rs` run_allocate、`D/policies.py` | `quotes:24`、`allocation:185`、`global_information:71`、补验乙 | 通过。示例中的分组、排序和配对由用户补充。`market()` 返回三组，`allocate()` 先查资格再安排生产。两种入口与 SPEC 一致。 |

补验甲在固定副本以 `.venv/Scripts/python.exe -B -` 调 `test_quotes.quote_runner`。对现金和一般商品各用列表比例 `[1,3]`、`[1,2]`、`[0,2]`，闭区间 9–14 两类试算均依次得到 11、12、9。

补验乙使用同一解释器执行 `examples.md` 的核心策略。示例 1、3 使用 `test_scopes.world`、主体 6 和 7，工业标签直接取 ID 1，名册解析另由 `scopes:143` 验证。逐企开工两倍后第 2 轮两户商品 71 的余额为 6、2。集中方案给企业 7 初始现金 20，同域直接交易 2 件后余额为 2、2。示例 2 用 `quote_runner` 的一对挂单代替省略的用户配对算法，2 件以 12 成交。示例 4 按资格查询预排，第 1、31 轮分别安排第 2、32 轮开工两倍，企业 6 持有量从 4 增至 8。

## 策略、信息、续跑与编译

本节按内核 §5、信息分篇、Python 策略、§7 和编译层分组。实现位置中，未写前缀的 Rust 文件位于 `kernel/src/runtime/`，`bindings/` 位于 `kernel/src/`，`native/` 和 `compiler/` 位于 `ese/`，其余 Python 文件位于 `driver/`。`名称:行号` 指固定副本 `driver/test_名称.py` 中的用例，行号定位到函数定义。表中“通过”指本版相应断言通过或下文列明的现场复验成功。挂撤单、主体域及报价只在 `market` 模式下验证，全局计划写入只在 `allocate` 模式下验证。交叉运行逐轮比对见 [C4 四组合](PLAN-C4.md#四种组合与复跑)。

### 内核 §5 与 Python 策略

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §5.1 八个经济入口、阶段和控制边界 | 13b、14a–c、C1 | tick.rs、policy.rs、native/src/policy.rs | tick:8、macros_view:10、global_information:71、c4_information:315 | 通过。清算后才形成主体决策域。七个宏观入口按阶段调用，P0 中断和终止独立处理。 |
| §5.1 银行与政府角色 | 13c.3、13c.6、14b | decision.rs、allocation.rs、business/finance.rs | business:478、execution:44，另用 test_business.world 给主体 2 配置现金 12 并挂商品 2 买单 | 通过。银行不得参与借贷，政府按主体流程登记数量 1、报价 8–9 的 0 号挂单。 |
| §5.1 政府规则与生效轮次 | 13c.2、14b | tick.rs、policies.py、native/src/policy.rs | channels:22、tick:86、admission:29、c4_business:187 | 通过。下一轮才采用新规则，非法政策回滚，已成交的在途净款不变。 |
| §5.1 交付顺序 | 13b、14b、C4 | delivery.rs、policies.py、native/src/policy.rs | c4_delivery:79、98，tick:91 | 通过。P1.2、P3.4 分别核对升序、逆序和非法排列。排序键不入档。 |
| §5.1 统一偿债和破产处置 | 13c.9、13h、15d、C4 | business/finance.rs、business/liquidation.rs | c4_rejections:174、193、211、250，native_liquidation:87、110 | 通过。银行看见偿债后余债 60，核销 25 成功、26 回滚。处置只提交一次，债权转让保留原 ID。 |
| §5.1 `market`、`allocate` 与准入 | 13c.6、13c.8、14b | allocation.rs、execution.rs、kernel/src/market.rs | market:17、189、211，allocation:138、185，execution:12、44，c4_market:113 | 通过。`market` 按用户顺序送审，直接商品仍送审，直接借贷和雇佣免审。`allocate` 不撮合。 |
| §5.2 世界、轮次与回调隔离 | 13c.2、13d、14b | bindings/channels.rs、native/src/policy.rs | channels:22、90、123、151，parallel:12、84 | 通过。首轮为 1，嵌套异常后恢复外层权限，并发世界和主体增量不串用。 |
| §5.2 当前内核模式、主体与私有视图 | 14a、14d、C1 | decision.rs、bindings/views.rs、native/src/views.rs | scopes:184、249、307，subject_plan:32、85，public_switch:28，native:69 | 通过。仅能查看域内账本、挂单与成交、债务、雇佣、生产和企业资格。宏观入口主体序列为空。 |
| §5.2 商品目录和政府公告 | 13i、14b、C4 | bindings/channels.rs、native/src/policy.rs、native/bridge.rs | goods:36、43、50、66，channels:90，c4_world:157 | 通过。商品标签双向查询返回有序去重列表，未命中为空。试算不能越权读取公告和目录。 |
| §5.2 挂单、计划与信息只读权限 | 14a、14b、15c、C1 | bindings/channels.rs、bindings/plan.rs、native/src/plan.rs | macros_view:10、78，native_information:126，c4_plans:226 | 通过。主体不能读全局挂单、全局计划和全局信息。仅 `allocate` 可写全局计划的五队列，跨调用句柄失效。 |
| §5.2 各阶段的业务视图 | 14b、15c、C4 | tick.rs、decision.rs、execution.rs、native/src/policy.rs | macros_view:10、market:65、parallel:127、c4_information:315 | 通过。银行先见撤过期单后的状态，政府未见并行提交，`market` 先撤后挂，准入和本轮交付共享执行前快照。 |
| §5.2 授权切换 | 14c、14d、C1 | control.py、bindings/channels.rs、native/src/control.rs | public_switch:59、105、249，c4_switch:108 | 通过。主体无权切换，宏观请求次轮生效，P0 请求当轮生效，冲突不发布。 |
| §5.3 报价、固定工资与必填价格 | 13g、13c.6–8、15d | kernel/src/market.rs、execution.rs、business/liquidation.rs | business:882、market:102、148、166、189，c4_market:101、105、121 | 通过。缺价或价格、利率、工资非法时回滚，不重定价。清算拍卖沿用银行给价。 |
| Python 策略，试算调用方和身份 | 13c.7、C1、C4 | policies.py、bindings/channels.rs、native/bridge.rs、native/src/policy.rs | quotes:24、105，native:258、303 | 通过。仅本次市场原始同标的买卖单可试算。复制字典、反向、跨世界、跨轮均拒绝。定息另获两张只读条款。 |
| Python 策略，默认比例与精确舍入 | 13c.7、C1 | policies.py 的 _price、native/src/policy.rs 的 quote | quotes:24、pricing:37、43、49，另对商品与借贷各传列表 [1,2] | 通过。区间 9–14 默认中点取偶为 12，列表与二元组相同。热端另验整数、有理数和有限 Decimal。 |
| Python 策略，拒绝和异常 | 13c.7、C4 | policies.py、native/src/policy.rs | quotes:68、91、138，c4_market:121 | 通过。None 不扣匹配剩余量，可继续试算。浮点、布尔、越界、非法分母和策略异常不能静默替代。 |
| §5.4 指定主体、标签、文本名册、优先级 | 13c.3、14a、C0、C4 | scopes.py、compiler/translate.py、native/src/policy.rs | scopes:27、60、80、107、138、143，compiler:150，c4_plans:173、184 | 通过。专属 ID 优先，按实际命中标签去重并取最高项，并列最高报错。文本只查主体名册，缺名或歧义拒绝。 |
| §5.4 调用粒度、空域和动态成员 | 13c.3、14a、C1 | scopes.py、decision.rs、native/src/policy.rs | scopes:27、307，intervals:88，subject_plan:32，native:69 | 通过。each 逐户、once 按域，破产成员不再调用，空域跳过，预编译不冻结名单。 |
| §5.4 纯查询、并行合并与调用顺序 | 13d、14a、C4 | decision.rs、schedule/plan.rs、tick.rs | scopes:287、subject_plan:270、snapshot:150，tools/check_c4_parallel.py | 通过。查询不消耗业务随机流，按域内最小主体 ID 和域内顺序合并。两种强制完成次序报告、指纹一致。 |
| §5.5 调用间隔及提交对象 | 13c.5、14a、14b | policies.py、decision.rs、allocation.rs、native/src/policy.rs | intervals:34、88、119、144、223、242，plan:311，c4_switch:78 | 通过。域独立计时，主体交回本次计划，`allocate` 仅交回间隔。缺失、布尔、非正或加法溢出拒绝。 |
| §5.5 全局计划及拍卖保护 | 14b、15d、C1 | allocation.rs、schedule/plan.rs、native/src/plan.rs | intervals:190、macros_view:78、liquidation:125、native_liquidation:87 | 通过。`allocate` 模式下不得挂撤单，银行拍卖可读但不能修改和删除，失败不提交。 |
| §5.5 绝对轮次、可见增量和筛选 | 13c.4、14a、C4 | schedule/plan.rs、plan.py、native/src/plan.rs | plan:20、63、263、285，subject_plan:112，c4_plans:197 | 通过。ticks 升序去重，add 追加，find 只读，update 原位，delete 限本域本轮本队列。条件取交集，空命中为零。 |
| §5.5 五队列和四类请求字段 | 13c.4、13g、14a、C0 | decision.rs、plan.py、compiler/translate.py、native/src/plan.rs | plan:87、120、157、204，subject_plan:13、239，compiler:139，c4_plans:226 | 通过。现金期限、商品目录时长、工资、配方、人数及标的按队列检查，新增请求不得带登记 ID 或未知字段。 |
| §5.5 跨域继承与撤销 | 13c.10、14d | snapshot.rs、schedule/plan.rs | switching:228、307，public_switch:425，Rust shared_trade_removal_does_not_delete_an_identical_neighbor | 通过。跨域双方可单方删除，重复取消不误删相邻同值项，已成交不再可撤。 |
| §5.5 提交、动态资源和回滚 | 13c.4、14a、C4 | decision.rs、schedule/plan.rs、execution.rs | plan:87、231，subject_plan:158、216，c4:129，c4_rejections:217、228 | 通过。先校验整份计划，再按执行时资源决定实际数量。末项或收尾失败恢复顺序、指令和调用轮次。 |
| §5.5 排程共享 | 13c.1、14a、C4 | schedule.rs 的 Timeline、schedule/plan.rs | Rust discard_entities_keeps_unrelated_batches_shared_and_ordered、overlay_is_private_and_commit_preserves_interleaved_rows、benchmark_schedule | 通过。轮初共享稀疏索引，写入才复制受影响项。release 单独执行排程基准。 |

### §5.2 信息分篇

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| 初始读数和同轮发布时点 | 15a、15c、C4 | tick.rs、information.rs、business/global.rs | information:54、global_information:29、71，c4_world:157、c4_information:315 | 通过。首轮仅有商品初始均价，gi.tick 为 0。交付、偿债、破产、成交及开工期间只读上一轮发布值。 |
| 共同窗口和移出极值 | 15a、C4 | information.rs 的 publish_market、average | information:117、255，c4_information:249 | 通过。窗口 7 时，第 10 轮排除第 2 轮得到 3 件、1 笔、36、均价 12。首笔移至第 3 轮得到 4 件、2 笔、44、均价 11、极值 8 和 12。 |
| 成交范围和空值 | 15a、15d、C4 | execution.rs、information.rs 的 record_fill | information:54、86、320，liquidation:78，c4_market:113 | 通过。撮合、直接安排和拍卖仅在成功执行时计一次。拒绝、资源不足和延期交付不重计，空窗量与笔数为零，均值、极值与期限为空。 |
| 三市场共用六字段、两次挂单采样 | 15a、C4 | information.rs 的 sample_book、tick.rs | information:194、c4_information:291 | 通过。三个市场分别核对量与笔数，四项供需先为 2、13、0、11，撤单和部分成交后为 3、4、0、1，余单不跨轮累加。 |
| 内核模式切换 | 14d、15a、C4 | snapshot.rs、information.rs | information:227、c4_information:300 | 通过。成交历史保留，切换当轮读数不变，切入 `allocate` 的当轮结束后四项为空，切回 `market` 且无挂单时为零。 |
| 商品四个专有字段 | 15a、C4 | information.rs 的 record_fill、average | information:102、117、320、340，c4_information:249 | 通过。逐笔税前金额先取整再累计，单价按全窗数量加权一次取整。独立核对最低、最高、不同商品及宽整数溢出回滚。 |
| 借贷利率与期限四项 | 15a、C4 | information.rs 的 average、term | information:141、native_information:86、c4_information:258 | 通过。本金 100 和 300、利率 1% 和 3%，均值 2.5%，期限约分为 (5,1)。等本金另得 (3,2)。 |
| 借贷到期与违约三项 | 13h、15a、C4 | business/finance.rs、information.rs 的 record_due、record_default | information:154、c4_information:266、c4_rejections:174 | 通过。原到期应还 105、实付 60，计违约 45 一笔。工资、旧欠和补付不重算，清算不改原到期金额。 |
| 雇佣工资与裁员四项 | 15a、15d、C4 | business/labor.rs、business/production.rs、information.rs | information:175、c4_information:274、c4_business:224 | 通过。新雇 4 人、2 笔，工资均值 7，最低 4、最高 8。分轮实际释放 3、1，发薪不计新雇。 |
| 全局家庭、企业、配方和产能 | 15c、C4 | business/global.rs 的 initialize_global、capacity | global_information:29、71、246，native_information:86 | 通过。按已发布库存、就业和占用取单配方上限。无正资源要求返回 None，越权或破产为零。 |
| 全局账格、在途、在制与债务 | 15c、C4 | business/global.rs、bindings/global.rs、native/src/information.rs | global_information:29、71、246，c4_information:315 | 通过。核对金额、库存、交易双方、配方、占用、交付与到期轮次。已登记商品空库存读零，债务按原 ID 查询。 |
| 全局迭代、未知 ID、合计和权限 | 15c、C4 | business/global.rs 的 total、bindings/global.rs、native/src/information.rs | global_information:11、29、246，native_information:86、126，c4_information:315、325 | 通过。ID 升序，未知 ID 报错。现金、逐物库存、人口及就业合计与同版明细一致。主体无权读取。 |
| 噪声参数和离散抽样 | 15b、C4 | noise.rs 的 amplitude、wide、random.rs | Rust decimal_and_zero_stream、sample_uses_closed_range_and_ties_to_even，information_noise:12、21，native_information:105 | 通过。仅接受可精确表示的 0–1 六位小数。5% 取闭区间 ±50000，拒绝多余余数后等概率取值，按原单位取偶，零幅度不取样。 |
| 行情噪声、权重和错误处理 | 15b、C4 | information.rs 的 sample_mi、sample_book、record_fill、noise.rs | information_noise:77、118、139，c4_information:325 | 通过。数量与均值权重复用，独立采样成交额、偿付、违约、人员和余量。事件数准确，正权重至少一单位，溢出回滚。 |
| 全局基础值复用及通道隔离 | 15b、15c、C4 | business/global.rs 的 publish_global、noise.rs | global_information:246、information_noise:77、c4_information:325、c4_world:232 | 通过。轮内放款后收等额货款保留原现金噪声，不变项跨轮复用。交换两通道 0 与 5% 后逐项匹配，业务序列不变。 |
| 失败与恢复 | 15a–c、C4 | tick.rs、snapshot.rs、information.rs、business/global.rs | information:293、340，global_information:274，c4_information:310、315 | 通过。收尾失败不滑出旧贡献、不发布。两端从同档验证失败，替换错误热策略重试后与连续原生结果逐字节相同。 |

### 内核 §7 存档、恢复与分支

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §7.1 世界定义、精度、初始税率、发薪期 | 13f、14e、C4 | mod.rs、snapshot.rs、business/mod.rs | snapshot:119、168，c4_world:195，c4_business:187、207 | 通过。恢复沿用定义与有效税率，按原发薪周期结算。异常结构和不一致账格拒绝。 |
| §7.1 轮次、版本、政策、随机状态、统计配置 | 13f、14e、15b、C4 | mod.rs、random.rs、snapshot.rs、native/src/control.rs | channels:22、native_information:105、c4:149 | 通过。随机种子、业务序号与统计参数随档恢复。续跑不能重新指定窗口或误差幅度。策略与宏使用运行版本和 P0 游标。 |
| §7.1 行情窗口与全局增量基础值 | 15a–c、C4 | information.rs、business/global.rs、snapshot.rs | information:255、global_information:246、c4:149 | 通过。第 4、7、9 轮分别恢复，过窗读数、极值、加权结果以及不变项噪声逐轮相同。 |
| §7.1 当前内核模式、域、调用轮次及待切换信号 | 13f、14d、C1 | snapshot.rs、decision.rs、control.py、native/src/control.rs | intervals:34、88，public_switch:137，c4:111 | 通过。当前内核模式和待生效请求分存，恢复后仅下一轮 P0 消费一次，未改域沿用绝对调用轮次。 |
| §7.1 五队列、来源、请求、执行顺序 | 13c.1、13f、14a | schedule.rs、schedule/plan.rs、snapshot.rs | snapshot:67、93，plan:120、157，subject_plan:158，Rust checkpoint_preserves_sparse_direct_trades_and_rejects_market_sources | 通过。只保存已提交且待执行的指令，跨轮查改及顺序保留。伪造来源、`allocate` 模式下的无效排程被拒。 |
| §7.1 账本、订单、清算表和水位 | 13f、13g、15d、C4 | snapshot.rs、checks.rs、delivery.rs、kernel/src/orders.rs | snapshot:119、134、168，business:156，c4_business:163、187，c4_delivery:79 | 通过。存量、历史计数、生产投入产出、订单剩余量和期限、逐笔在途税后净款均随快照比对。恢复不重新定价或复用已消费 ID。 |
| §7.1 债务、企业、家庭、雇佣与在制记录 | 13f、13h、15d、C4 | business/validation.rs、business/liquidation.rs、snapshot.rs | liquidation:229、315，native_liquidation:110，c4_business:207，c4:149 | 通过。原债务到期日、工资段、收入、占用、完工轮次和清算进度保留。破产后不恢复决策，结案不重复。 |
| §7.1 常规轮末保存与 §7.2 读档约束 | 13f、14e、C1 | tick_runner.py 的 save、load、resume，snapshot.rs、native/src/control.rs | control_save:16、97，snapshot:67、134、168，native:236 | 通过。常规保存限定当前完成轮次，加载不调用业务或宏。拒绝损坏结构和缺当前必需入口，P0 使用独立位置。 |
| §7.2 测试 1、2，往返与 100 对 30+70 | 13e、C4 | snapshot.rs、ese_driver.py、native/src/report.rs | snapshot:211、c4:149 | 通过。种子 42，两种内核模式在 2、4、7、9、30 轮交叉读档。零轮再存相同，连续与分段逐轮摘要和第 100 轮末态相同。 |
| §7.2 测试 3，并行等价 | 13d、13e、C4 | tick.rs、tests.rs、execution.rs | Rust hundred_ticks_match_across_execution_orders_and_restore、parallel_paths_wait_only_for_direct_predecessors，parallel:12、84、127 | 通过。串行与两种强制完成顺序逐轮报告、ID、随机序号、流水、末态一致。第 31 轮失败均回滚。 |
| §7.2 测试 4，跨轮计划 | 13c.5、13f、14a、14b | decision.rs、allocation.rs、snapshot.rs | intervals:34、c4:149 | 通过。第 1 轮提交，间隔 30。第 2 轮末恢复不重放，第 3 轮执行一次，第 31 轮再次决策。 |
| §7.2 测试 5，增量回滚 | 14a、14b、C4 | schedule/plan.rs、tick.rs | intervals:153、subject_plan:158、c4:129 | 通过。未来排程改写后交付失败，已取出的本轮项、未来顺序及调用时点全部保留。两次失败均不写结果和日志。 |
| §7.2 内核模式切换及旧档重建 | 14d、14e、C1 | snapshot.rs 的 restore_snapshot、mount，native/src/control.rs | public_switch:137、198，switching:61、112，native:184、348 | 通过。切换处理前后均可恢复。撤销项不复活，继承项不重复。重建后按成员集合重新绑定。 |
| §7.2 资产流水与回放 | 13e、C4 | move_log.py、ese_driver.py、native/src/report.rs | move_log:4、snapshot:211、native_logs:78、138、153 | 通过。七列流水按原偏移追加、从本次起点两次重放，开关不改模拟快照。输出别名拒绝，零轮与空账本有效。 |
| §7.2 违约外部事件 | 13h、C4 | business/finance.rs、tick_runner.py、native/src/report.rs | business:231、native_logs:78、116，c4_rejections:174、250 | 通过。只记录原到期轮成功提交后的借款违约，欠薪和回滚无事件。事件不入运行存档，补付和恢复不重发。 |
| §7.3 手动、条件与首轮中断 | 14c、14e、C1 | control.py、native/src/control.rs | control_save:16、97、146，public_switch:356，native:199，[C4 第 131、132、139 行补验](PLAN-C4.md#四种组合与复跑) | 通过。首轮为 0、1。第 11 轮宏修改后位置为 (10,11,2)，手动中断在待切换后、宏前，恢复从未检查宏继续。 |
| §7.3 修改、另存、终止和回滚 | 14c、14e、C1、C4 | control.py、tick_runner.py、native/src/control.rs | control:46、111、130，control_save:16，global_information:274，native:116、199 | 通过。工作状态与 P0 前状态分存，原档不变。终止不执行本轮业务，已提交日志保留。续跑跳过已执行宏，后续异常恢复轮初。 |
| §7.3 宏改变或缩短 | 14e、C1 | control.py、native/src/control.rs 的 load、step | control_save:124、native:116、348 | 通过。按数值游标继续。缩短至游标之前直接进入业务，调整代码或版本本身不阻止恢复。 |

### 编译层 §1–4 与编译验收全表

括号里的行号对应 [编译验收](../compiler/compiler-acceptance.md)。跨平台输出见 [C4 编译验收](PLAN-C4.md#编译验收)。

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| §1 显式配置和独立选择（9、16） | C0、C4 | compiler/__init__.py、ese_driver.py、tick_runner.py | compiler:15、23，public_switch:28，c4:111、149 | 通过。两种运行方式分别启动两种内核模式，缺失或非法配置在启动前拒绝。热替换不改变内核模式。 |
| §1 修改运行策略（11、36） | 14d、C0、C1 | tick_runner.py、snapshot.rs、native/src/control.rs | public_switch:385、switching:140、182、208，native:184 | 通过。只重置变化域的调用时点，未受影响的排程保留。同一原生程序可切换再切回。 |
| §2 解析、类型、源码诊断（10、12、13） | C0 | compiler/translate.py、compiler/__init__.py | compiler:28、71、77、122、139 | 通过。生成 Rust 工程，Cargo 构建，无顶层 Python 执行。未知语法、未映射调用和非法静态字段报文件、行列及原因。 |
| §2 定义、参数、装饰器及静态绑定（13、15） | C0、C1 | compiler/translate.py、native/src/policy.rs | compiler:28、82、150，native:69，c4_plans:173、184 | 通过。导入、常量、普通函数、位置和具名参数、条件 lambda、标签与优先级可编译，清算后重取有效名单。 |
| §2 值、流程与表达式（13） | C0、C3 | compiler/translate.py、compiler/runtime.rs | compiler:28、71、82，numeric:128，c4_plans:197 | 通过。核对 None、布尔、整数、字符串、浮点、元组、同型列表、映射、声明和视图。循环、解包、跳出、短路、整除取余、切片和内置函数保持结果与次序。 |
| §2 禁用形式与类型推断（12–13） | C0 | compiler/translate.py | compiler:71、77，另对 async def、yield、class、object() 调用 generate_project | 通过。动态导入、反射、运行时生成代码、生成器、协程、自定义对象和无法推断的空容器均在构建时定位。四个补验分别定位 1:1、2:5、1:1、2:12。 |
| §2 原生宿主、八入口和宏（14–16、35） | C1、C4 | compiler/adapter.py、native/bridge.rs、native/src/policy.rs、native/src/control.rs | native:53、69、116、199，c4_business:187，c4_information:315 | 通过。去除 Python 环境和搜索路径后仍能执行、暂停、保存与续跑。P0 条件依运行状态判断，宏内 run 在返回后继续。 |
| §3 按需注册与依赖（22–24） | C2、C3 | compiler/extensions.py、compiler/numeric.py | extensions:136、numeric:178、185 | 通过。按完整函数名登记，用到的扩展和数值映射才进入工程。SciPy 仅登记所用 solve 或 inv。 |
| §3 扩展签名、符号与依赖（22–23） | C2 | compiler/extensions.py 的 prepare、_signature、_dependency、install | extensions:83、100、125、143、197、209 | 通过。验证 Rust 包、相对路径、平台、链接名、静态库和头文件。重复名称、符号、签名、维度及类型错误定位到源码。 |
| §3 Rust 与 C/C++ ABI（22–23） | C2 | compiler/extensions.py 的 _function、_build_script，compiler/extensions.rs | extensions:83、143、159 | 通过。核对定宽标量、行优先只读数组、维数与各轴长度、调用方输出。C++ 使用 C ABI。状态码 17 不消费输出，已改排程回滚。第三方须自行保证借用期、异常边界与确定性。 |
| §3 数组构造、索引与转置（24–25） | C3 | compiler/numeric.py、compiler/numeric.rs 的 array、fill、subscript、transpose | numeric:128、159、172 | 通过。向量、矩形数组、单位阵、整数与浮点类型、负下标、双轴与非零步长切片、形状和转置结果正确。非法下标及零步长拒绝。 |
| §3 广播与矩阵运算（24、27） | C3 | compiler/numeric.rs 的 elementwise、matmul | numeric:119、128、159 | 通过。末轴对齐，混合和真除法提升为浮点。核对向量点积、矩阵与向量及矩阵乘法，维度错误与整数溢出拒绝。 |
| §3 归约与精度（24–25、27） | C3 | compiler/numeric.rs 的 reduce、fixed | numeric:119、128、159、282 | 通过。核对全量及指定轴 sum、min、max、mean。空归约仅求和返回零。广播形状 (2,2)，行均值 2 和 3 按 p=2 得到 200、300。 |
| §3 求解、求逆和主元选择（26、28） | C3 | compiler/numeric.rs 的 solve | numeric:119、141、159 | 通过。投入产出求解得 [5,4] 并满足原式。并列主元选首行，支持换行及矩阵右端。NumPy 与 SciPy 解和逆逐位相同，奇异输入拒绝。 |
| §3 调用位置、失败及整轮回滚（25、28） | C3 | compiler/numeric.py、compiler/translate.py、compiler/numeric.rs | numeric:159、172、282、330 | 通过。未支持参数构建时报错，越界、空归约、维度不符、除零、溢出、奇异和非有限值运行时有位置。失败不改原档，不提交日志。 |
| §3 运算次序和跨平台确定性（28） | C3、C4 | compiler/numeric.rs、tools/check_compiler_numeric.py | numeric:141、194，C4 编译验收四份数值输出 | 通过。官方映射按行和轴内顺序累加，未用融合乘加或并行重排。Windows 与 Debian 优化级别 0、3 各 44 行，109 个 f64 和 22 个 i64 逐位一致。 |
| §3 定点写入与内核校验（26–27） | C3、C4 | compiler/numeric.rs、native/src/policy.rs、bindings/channels.rs | numeric:194、276、282、308、336 | 通过。有限输入只转换一次，金额和利率分别用 p、r，结果落入 i64。宏内读取修改后的精度，浮点人数或批次和越权指令不能绕过校验。 |
| §4 热替换宏（34） | 14c | control.py、tick_runner.py 的 mount | control:85、switching:140 | 通过。暂停轮继续原宏序列，下一轮才用新列表。省略保留、空列表卸载、失败保留旧配置和排程。 |
| §4 装载、内核模式与冲突（35–36） | 14d、C1、C4 | native/src/control.rs、native/src/policy.rs、snapshot.rs | native:116、184、199、236，c4_switch:85、108 | 通过。同一产物按生效轮次切换，宏暂停与终止保留游标，冲突或缺必需入口报错，原始存档保持不变。 |
| §4 版本变化和域重绑（37–38） | 14e、C1 | snapshot.rs 的 restore_snapshot、native/src/control.rs | native:69、116、236、348，control_save:124、146 | 通过。轮末与 P0 旧档跨版本、跨运行方式读取。宏重排、缩短或代码改变不单独阻止恢复，成员相同的域保留原调用轮次。 |
| §4 固定输入恢复与实验（39） | C4 | compiler/experiment.py、ese_driver.py、native/src/report.rs | c4:111、149、189、208 | 通过。相同世界与策略的连续运行和分段恢复一致，信号与排程不重复。两种子只换 admit，其他策略保持原样。 |

### 目标接口、示例和驱动手册反查

现场复验使用固定副本的 Windows 虚拟环境及 Python `-B`。应用示例各自补齐文中省略的输入，编译示例在临时目录生成独立工程。原生扩展的自定义代码安全和跨平台确定性属于提供者责任。

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| 目标接口启动、策略、规则与实验控制 | 14a–e、15a–d、C4 | ese_driver.py、tick_runner.py、control.py | SPEC §1、§2 热端逐轮运行、行情、全局信息、标签、计划、宏、分支、清算及 §4 热端实验，共 10 个代码段 | 通过。首节 2 件商品、20 货款，恢复后库存为 2。第 8 轮生产 3，终止前运行 3 轮，原档不变，两组准入指纹不同。 |
| 示例 1、3，逐户与共同决策 | 14a、14b | scopes.py、plan.py、decision.rs | examples.md 两段工业企业函数，test_scopes.world 中企业 6、7 同标为工业，企业 7 另有现金 20 | 通过。分别跑 2 轮，逐户各产 2 件，合计 4。共同决策的预排交易将 2 件交给企业 7。 |
| 示例 2、4，`market` 与 `allocate` | 13c.7、14b、15c | policies.py、allocation.rs、business/global.rs | 同一世界按示例补同物配对、原序排序及两类空组。另以 `mode="allocate"` 启动，挂载无参 `allocate()` | 通过。商品 71 以单价 10 成交 2 件，企业 6 收款 20。`allocate` 模式下第 2 轮按配方 8 产出 2 件。 |
| SPEC §2 旧档和排程恢复 | 14e、C1 | snapshot.rs、tick_runner.py、native/src/control.rs | control_save:124、native:348，复核手册“逐轮运行”和“排程续跑” | 已修订并复核。旧文要求版本和作用域一致。现按能否解码、恢复校验及必需入口判定，成员相同的域沿用调用时点，新域首次可决策轮调用。 |
| SPEC §3–4 报告、日志和对照实验 | 13h、C4 | ese_driver.py、compiler/experiment.py、native/src/report.rs | native_logs:78、116、138、153，c4:189、208，C4 两种实验示例 | 通过。Python 编译入口返回原生 JSON 结果，资产流水和违约日志独立，命令行逐轮报告保留。实验只替换指定策略入口。 |
| SPEC §5 C0–C3 四个构建示例 | C0–C3 | compiler/__init__.py、compiler/adapter.py、compiler/extensions.py、compiler/numeric.rs | 逐段执行 scale、factory、scale.c 和 production，使用手册定义的 world、factory_world 与 C 源码 | 通过。依次得到 [0,6,9] 及和 15，保存后续跑至第 3 轮并产出 2，C 返回 42，数值策略发布 500、400、200、300、125000。 |

## Loader

按[架构](../loader/loader.md)、[Schema](../loader/loader-schema.md)、[数值](../loader/loader-numerics.md)和[模板](../loader/loader-templates.md)逐项对照。[验收 §7.1–7.3](../loader/loader-acceptance.md)对应下表及末尾的跨平台复验。行号按验收文件原行号。Python 实现相对 `ese/loader/`，Rust 实现相对 `kernel/src/loader/`。测试列省略 `driver/test_`、`.py` 和函数前缀 `test_`，Rust 测试按函数名定位。

### 声明、初始世界与交付

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| 架构 §0、§0.1、§1、§4，Schema §1.1–1.2 | M0、M2、M3 | `__init__.py`、`plan.py`、`templates.py`、`plan/expand.rs` | `loader.manual_direct_file_snapshot_equivalence`、`loader_templates.required_template_values_and_precision`、`loader_small.initial_records_and_cycle_accounts` | 手工、预设均生成可编辑声明，新建须显式给种子和两项精度。模板解析不依赖策略。仅构建时展开，直接构造、构建、重新加载得到相同初态。 |
| 架构 §2，Schema §1.3，验收 32 | M0、M1 | `plan.py` 的 `_touch`、`_set` 和 `_segments`，`__init__.py` 的 `build`、`BatchView` | `loader.manual_direct_file_snapshot_equivalence`、`loader_plan.override_replaces_entire_stock_and_failed_change_is_atomic`、`loader_rules.failed_override_keeps_bounds_cache_and_revision` | 相同 revision 复用，编辑成功后重建，旧结果及运行器不变。失败不改值、标签、水位或缓存。批次视图按需给 ID，嵌套切片沿用原序号，最后写入生效。 |
| Schema §1.5，验收 32–33 | M0，AUDIT 补修 | `errors.py`、`plan.py` 的 `_collect`、`_holdings`、`_batch`、`_plan`，`__init__.py` 的 `_call` | `loader_plan.multiple_diagnostics_without_publication`、`loader_static_diagnostics` 全部 3 例、`loader_generation.failure_after_first_chunk_never_publishes` | 修复同批产品错误遮蔽库存、同映射首错即停的问题。两个反例从仅报 2/4、4/10 项改为 4/4、10/10。未知商品的非法价格也可独立报告。保留有效的同配方产出供诊断，候选数未知时不推断抽样越界。按声明、序号、字段稳定汇总，无结果发布。 |
| Schema §2.1，验收 33、36 | M0、M1 | `plan.py` 的 `ObjectRef`、`OverrideDecl`、`_source`、`_segments`，`rules.py` | `loader_plan.snapshot_input_and_foreign_references`、`decimal_input_representation`、`interval_resolution_does_not_scale_with_entity_count` | 保存来源和声明快照，拒绝跨世界引用。浮点经 repr，零归一。按覆盖端点合并不相交区间，40 亿户规划不逐户分配，水位越界拒绝。 |
| Schema §2.2，验收 33、40 | M0、M1 | `plan.py` 的 `ExpansionPlan`，`plan.rs`、`plan/validate.rs`、`plan/program.rs` | `loader.native_schema_and_preflight_limits`、`loader_generation.typed_native_rules_invalid_candidates_and_workspace`、Rust `reject_bad_plans_before_reserving_entities` | 校验格式版本、生成器版本、ID 和价格顺序、批次数量、标签、候选与区间。非法 DTO 在展开前失败。计划传递有类型的字段、变量和来源，按块在 Rust 执行。 |
| Schema §2.3、§3.1–3.2，验收 34 | M0 | `plan/expand.rs`、`kernel/src/world.rs` | `loader_plan.symbol_resolution_and_stable_id_order`、`world.entity_registry_required_in_direct_and_file_worlds`、Rust `matches_direct_construction_and_cash_is_posted_once` | 汇点、银行、政府为 0、1、2。空世界 3 个登记位，先排家庭再排企业。现金 0、劳动 1、普通商品从 2 起。登记表和明细一致，零库存不入账，配方、产品与标签按 ID 归一。缺项、重号和非法类别被拒。 |
| Schema §2.4，架构 §1–2，验收 33 | M0、M2 | `mod.rs`、`resource.rs`、`edit.rs`、`__init__.py` | `loader.manual_direct_file_snapshot_equivalence`、`loader.native_schema_and_preflight_limits`、`loader_offline.append_edit_and_resave_do_not_touch_original_world` | `estimate/expand/preflight/load/export` 按计划或世界调用，无逐主体 Python 回调。Rust 持有只读 Arc，加载时独立复制编辑基底。原生层返回三种上界和截取记录，Python 包装生成 `items` 及带严重级、实体 ID 的诊断。已交付世界与编辑状态隔离。 |
| Schema §3.1，验收 35 | M0 | `plan.py` 的 `_price_rule`、`_plan`，`plan/validate.rs`、`kernel/src/world.rs` | `loader_plan.multiple_diagnostics_without_publication`、`loader_offline.append_edit_and_resave_do_not_touch_original_world`、`information.startup_prices_nulls_empty_market_and_default_period` | 缺价、重复或保留引用拒绝。初始单价 1.235 按 p=2 写为 124，编辑另存保留。首次行情由内核建立，模板和运行期统计配置不进初始世界。 |
| 架构 §3.2，验收 38 | M0 | `resource.rs`、`__init__.py` 的 `_policy`、`ResourceEstimate` | `loader.thresholds_per_operation`、`loader.native_schema_and_preflight_limits` | 生成、启动、磁盘分列，运行增量列明无法预测的原因。默认阈值十亿字节。四个操作各测阈值前后与相等，无确认渠道取消，确认单次有效且预警保留。 |
| 架构 §3.3，验收 39 | M0 | `mod.rs` 的 `preflight/load`、`kernel/src/world.rs` | `loader.native_schema_and_preflight_limits`、`loader_offline.native_refuses_corrupt_placements_and_excessive_allocation` | 预检文件头、版本、段长、计数和资源，再分配。四项加载限额、坏头和不兼容版本均拒绝。正常加载不重跑模板、不重新抽样。 |
| 架构 §3.4，验收 39 | M0、M2 | `files.rs`、`roster.py`、`__init__.py` 的 `export` | `loader.overwrite_and_source_aliases`、`loader_roster.atomic_failure_and_source_guard`、Rust `failed_write_never_replaces_or_leaks`、`locked_destination_preserves_old_bytes_until_atomic_replace` | 同目录临时文件独立提交。默认不覆盖，强制覆盖仍保护源路径及别名。写入失败保留旧文件并清理临时文件，Windows 另验目标占用。不能保证父目录落盘时通过 `durable` 和警告告知。 |

### 批量、数值和确定性

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| Schema §3.4，数值 §4.6，验收 36 | M0、M1 | `rules.py`、`plan/decimal.rs`、`plan/arithmetic.rs` | `loader_plan.invalid_static_values`、`decimal_input_representation`、Rust `decimal_rounds_once_and_preserves_population` | 精确路径保留分数至写入。p=2 的 1.25、0.005、±0.015 得 125、0、±2，r=6 的 0.0001 得 100。非有限值、布尔、超 4096 位及溢出拒绝。 |
| 数值 §4.2，Schema §3.1，验收 37 | M0、M1 | `plan/expand.rs`、`kernel/src/world.rs`、`kernel/src/runtime/business/` | `loader.empty_and_manual_hundred_households`、`business.household_capacity_and_deposits_survive_resume`、`business.competing_employers` | 100 户每户 3 人、500 存款，人口和初始可就业人数均为 300，存款 50,000 仅入账一次。工资按每人每轮，续跑沿用人口和余额。 |
| 数值 §4.1，Schema §2.2，验收 40 | M1 | `rules.py`、`plan/program.rs`、`plan/rule.rs` | `loader_rules.typed_rules_preserve_tree_order_and_sample_candidates`、`batch_reproducible_plan_for_variable_and_mapping_orders`、`rule_errors_at_the_expression_boundary`、Rust `invalid_graph_and_numeric_failure_cannot_be_clipped` | 分布只作根规则，变量按规范拓扑序，四则与最小、最大值保留操作数顺序。非法参数、引用、环、除零和类型错误均拒绝。 |
| 数值 §4.3，Schema §1.3、§2.2，验收 41 | M1 | `random.rs`、`plan/program.rs`、`plan/expand.rs` | Rust `philox_and_encoding_vectors`、`segments_use_original_batch_indices`、`loader_generation.wage_stream_matches_golden_vectors`、`original_indices_other_batch_width_and_last_write` | 小端字节编码按种子、类别、批次键和变量或字段键分流，计数用原始批内序号和抽样序号。Philox4x32-10 的工资首字为 `4e61246a58516858`。改其他批次宽度、切片覆盖均不移动其余抽样。 |
| 数值 §4.4 离散与精确路径、§4.6，验收 40–41 | M1 | `random.rs`、`plan/rule.rs` | Rust `uniform_and_strict_choice_golden_vectors`、`rejection_and_shuffle_vectors`、`acceptance_intervals_and_sparse_swaps` | 精确定点均匀抽样得 9225，权重累计恰好等于边界时选 20。整数闭区间按 Lemire 拒绝重试，测试结果 9。稀疏 Fisher–Yates 抽样次序为 9、5，最终按商品 ID 排序入账。 |
| 数值 §4.4 连续路径、§4.6，验收 40–41 | M1 | `continuous.rs`、`continuous/`、`reference.rs` | Rust `continuous_golden_vectors`、`all_exponents_round_trip_and_three_quantile_branches_mirror`、`refinement_distinguishes_sides_of_a_near_midpoint`、`tools/check_loader_math.py` | 软件 binary64 对照 AS241 中央区、两尾、邻值，以及正态、对数正态和 ln、sqrt、exp 的位模式。正态基准 `401df91a00d6c3c3`，对数正态 `409c0f9cb4ce17c1`。C4 的 MPFR 4.2.2 独立对照 7,168 项通过，本次修复未改数学实现。 |
| 数值 §4.5，验收 40 | M1 | `rules.py`、`plan/program.rs`、`plan/rule.rs`、`__init__.py` | `loader_generation.clip_before_use_and_report_first_index_and_count`、`on_boundary_and_exact_vs_continuous_operations`、`limits_do_not_mask_numeric_failure`、Rust `variable_clips_before_reference_without_reseeding` | 随机结果在使用前按闭区间截取，边界本身无警告，首次位置、原值及计数可查。手工越界、算术错误与溢出均不被截取掩盖。 |
| 架构 §3.1–3.2，验收 40–42、48 | M1 | `plan/dimensions.rs`、`plan/expand.rs`、`resource.rs` | `loader_generation.interval_estimate_changes_with_selected_products_not_candidate_count`、`chunk_bytes_independent_of_preview_and_validation`、Rust `sampled_products_and_overrides_bound_sparse_records`、`tools/bench_loader.py` | 默认块长 10,000，另验 1 与 7。按选中商品和区间估算非零账格，百万企业每家 3 种库存得到 K=3,000,000。双平台实测见下。 |

### 模板、离线编辑、产业和预览

| 设计条款 | 交付批次 | 实现位置 | 具体用例 | 本版结果 |
|---|---|---|---|---|
| Schema §4.3，验收 43 | M2 | `templates.py` 的 `TemplateCatalog`、`TemplateMixin` | `loader_templates.alias_version_and_validation_produce_identical_plan_and_file`、`merge_order_and_whole_item_replacement`、`templates_and_outputs_are_snapshots`、`cycle_unpinned_missing_version_and_alias_conflict`、`no_implicit_append_or_key_replacement` | 追溯模板、父版本、生成器和种子。锁定版本，父、子、调用者依次合并，映射按键，序列、配方和分布整体替换。版本缺失、成环、别名冲突及隐式追加均被拒。 |
| 架构 §3.4，Schema §1.3、§3.3，验收 43 | M2 | `roster.py`、`plan.py` 的 `_rename`、`_bind_name`，`offline.py` | `loader_roster.sparse_sorted_csv_and_strategy_labels`、`snapshot_renames_never_affect_world_or_fingerprint`、`only_known_names_in_large_batch`、`invalid_rows_are_located`、`loader_template_streams.alias_and_preview_do_not_change_actual_random_draws` | UTF-8 名册按类别、ID 排列，只写显式名称，主体与商品标签独立。改名保留符号绑定，文件字节和流不变。单独加载二进制文件不猜名称。 |
| Schema §1.4、§3.2，验收 44 | M2 | `offline.py`、`edit.rs` | `loader_offline.append_edit_and_resave_do_not_touch_original_world`、`mixed_append_order_and_roster_roundtrip`、`sparse_catalogue_and_labels_keep_id_high_water_marks`、`failed_changes_are_atomic_and_aliases_protected` | 按类别和 ID 获取。家庭 3–102、企业 103–202，新增十户得到 203–212。混合追加保留类别及顺序，稀疏商品和标签沿既有水位追加。映射整体替换，既有 ID、类别、两项精度及机构不可改，原文件、旧结果和运行器独立。 |
| Schema §1.4，数值 §4.3，验收 43–44 | M1、M2 | `offline.py`、`rules.py`、`edit.rs` | `loader_rules.unseeded_load_allows_static_edits_but_no_new_draws`、`seeded_load_remaps_sparse_candidate_ids_and_new_draws`、`loader_template_streams.load_seed_only_applies_to_new_rules` | 无种子可做静态编辑。只有显式加载种子才允许新抽样，原始字段不重抽。 |
| Schema §1.3、§4.1，验收 45 | M3 | `industry.py` 的 `allocate_industries`、`_replace_industry`、`industry_composition` | `loader_industry.largest_remainder_and_exact_weights`、`invalid_allocation`、`industry_replacement_validates_candidates_and_replans_once`、`loader_rules.replacing_industry_rebinds_inherited_sample_without_changing_k` | 显式数量与权重两种入口互斥。精确最大余数按声明顺序处理并列，10 家等分为 4、3、3。只允许整批替换产业，重新检查可生产候选并保留抽样数量。 |
| Schema §4.2 来源、产能及缺失，验收 45 | M3 | `industry.py`、`industry_checks.py`、`statistics.rs` | `loader_industry_checks.absent_upstream_and_capacity_are_economic_gaps`、`joint_output_requires_a_common_firm_without_expanding_ranges`、`missing_data_only_suppresses_dependent_indicators`、`structural_errors_even_if_other_inputs_are_missing` | 按实际企业范围核对来源。移除上游及产能不足均保留缺口。未知输入仅抑制依赖指标，错误引用仍拒绝。 |
| Schema §4.2 分时库存和用工，验收 45–46 | M3 | `industry_checks.py`、`statistics.rs` | `loader_industry_checks.complete_schedule_checks_scale_seed_balance_and_concurrency`、`zero_duration_releases_immediately_and_same_tick_order_is_preserved`、`unfinished_production_is_not_available_in_the_period`、`late_arrival_cannot_erase_an_earlier_shortage_or_count_twice` | 按统计期及同轮事件顺序核对可开工批数、分时用工和缺口。零耗时即刻释放，未完工和在途货物不可提前使用，迟到货物不能冲掉此前短缺或重复记入。 |
| Schema §4.4，验收 47 | M3 | `preview.py`、`plan/preview.rs`、`industry.py`、`statistics.rs` | `loader_preview.exact_preview_matches_native_ledger_after_rounding`、`preview_sampler_gets_a_private_seed_and_unavailable_values_stay_blank`、`loader_template_streams.preview_work_is_bounded_by_sample_size`、`loader_small.preview_paths_and_aliases_preserve_formal_results`、`skipping_preview_still_checks_resources` | 确定值标单位，估算值附实际样本量、独立种子及区间，缺失留空，未启用为 `not_run`。跳过、单次及重复预览不改变 revision、正式 ID、流和文件。正式检查仍使用实际记录并复核资源。 |
| Schema §4.3、§4.6、§4.6.1，模板 §1.1、§2–3，验收 46 | M3 | `small.py` 的参数说明、`register`、`_checks`，`templates.py` | `loader_small.initial_records_and_cycle_accounts`、`preview_paths_and_aliases_preserve_formal_results`、`overrides_use_actual_records_and_callers_precision` | `small@1`、生成器 1，别名“小型社会”和“Small Society”。基准种子 42，p=2、r=6。两户 6 人、两企、两产业、两种商品与两条配方。参数依据和排程留在 Loader，修改后按实际配置计算。 |
| 模板 §1.2、§2–3，验收 46 | M3 | `small.py`、`plan/expand.rs` | `loader_small.initial_records_and_cycle_accounts` | 两户各 60，农场、面包坊各 30、60，银行 60，政府 0，合计 270。工资每人每轮 2，周期 5，完整周期工资 60，首笔应付 48。单价 2.5、10，单周期产值 90、中间投入 30、最终使用 60。 |
| 模板 §1.3、§3.1，验收 46 | M3 | `small.py` 的 `_checks`、`industry_checks.py` | `loader_small.six_cycles_balance_sources_capacity_inventory_and_labor`、`delayed_wheat_blocks_second_start_without_changing_period_totals` | [1,31) 每 5 轮开工，生产 3 轮，运输 1 轮。来源为企业 5、6，各开工 6 倍，峰值用工 6。按期初、产出、中耗、终用、期末，小麦为 12、72、72、0、12，面包为 0、36、0、36、0。首批小麦到货从第 5 轮推迟至第 7 轮，准确检出第 6 轮缺 12 份，世界指纹不变。 |

### 接口和验收复核

- [SPEC 的 Loader 用法](../../loader.md#用-loader-声明世界)与 Schema §1 的公开入口一致。固定版实际执行手工声明、批量生成、模板名册与离线追加、小型社会四个示例，断言均通过。Schema §1.1 第一、三例及 §1.4 已分别在临时目录中构建、导出或另存。
- Schema §1.1 第二例原先未说明模板前提，并漏传每户人数，已补正。另在 Windows 固定版进程中预先注册“工业基础数据”示例模板版本 1，含银行、政府、三种单价为 1 的商品和一条无投入、同时产出三种商品的配方。按示例 seed=42、p=2、r=6，1,000 万户每户 3 人、存款 5,000，100 万家企业各抽 3 种产品、每种库存 100，前十家工资改为 120。先估算再用 `confirm_large=True` 完整构建成功，家庭和企业首 ID 分别为 3 和 10,000,003。生成、启动和磁盘估算上界依次为 17,552,935,680、28,306,348,448 和 2,648,003,328 B。这一例只实跑构建，未测峰值、导出或启动，四个操作的独立确认由 `loader.thresholds_per_operation` 另验。
- 验收 §7.1 的 M0–M3 门槛、§7.2 第 32–48 行和 §7.3 四组清单，先查 [C4 Loader 验收记录](PLAN-C4.md#loader)，再查下列修复后复测。静态诊断反例归 M0。小型社会通过工程正确性及指定排程下的经济可行性核对，未据此推断策略效果或长期均衡。

### 修复后双平台实测

Windows、Linux 均使用 Python 3.12.11、世界版本 9 和 release 扩展，分别通过 165 项 Loader Python 测试，Rust `loader::` 分别为 22 和 21 项通过。差额来自 Windows 独有的文件占用测试。两端变动的 8 个源文件已核对 SHA-256。下表按 `tools/bench_loader.py` 的构建、导出、加载、启动并运行一轮列毫秒数，fixed 和 small 各用 7 个独立进程取中位数，generated 列块长 1。峰值按同场景全部进程加载后与运行后的最大累计增量列出，0 表示未刷新原进程峰值。

| 场景 | Windows 毫秒 | Linux 毫秒 | Windows 加载后 / 运行后 B | Linux 加载后 / 运行后 B |
|---|---|---|---|---|
| fixed | 7.596 / 10.177 / 21.281 / 13.727 | 6.209 / 15.777 / 14.273 / 16.798 | 7,757,824 / 15,249,408 | 6,742,016 / 13,594,624 |
| small | 0.692 / 6.991 / 3.621 / 0.655 | 0.526 / 9.625 / 0.663 / 0.403 | 950,272 / 1,462,272 | 0 / 0 |
| generated | 37.062 / 4.238 / 17.474 / 11.040 | 19.934 / 18.760 / 4.287 / 16.040 | 2,355,200 / 5,959,680 | 0 / 4,587,520 |

- fixed、small 各 14 份，generated 在两平台各跑块长 1、7、10,000，共 6 份。分组逐字节相同且与 C4 原文件相同，分别为 774,285、671、197,260 B。另验 M2 的初始世界、离线另存、CSV 名册、随机世界和工资库存预览，五份输出也逐字节一致。
- sparse 由 4,096 种商品为 100 万家企业各抽 3 种。Windows 2.594 秒、峰值增量 548,503,552 B，Linux 2.104 秒、418,246,656 B。两端 K=3,000,000，内存上界 4,012,665,343 B，编码 138,216,226 B，磁盘上界 652,920,160 B，指纹均为 `fnv1a64:d6ac16b8dbe57c03`。
- 各场景均通过内存和文件上界断言。相对 C4，Windows small 的导出中位数从 5.306 升至 6.991 毫秒，增加约 32%。本次修改位于声明校验和运行期业务检查，复用已构建结果的导出路径、刷新步骤及输出均未改变。耗时包含文件刷新，单组差值不足以归因到代码。C4 的并发编译负载及同核交替对照详见[双平台实测](PLAN-C4.md#双平台实测)。
- 保持 small 的 seed、精度、块长及导出位置所在磁盘不变。以保留的修复前副本 `build/daily-8851318` 与审计副本按旧、新、新、旧顺序各启动 20 个进程。导出中位数为 4.8765 与 6.1565 ms，范围为 2.626–7.425 与 2.567–7.688 ms。再各保留一个已构建同一世界的进程，按相同顺序交替各导出 100 次，墙钟中位数为 2.5067 与 2.5013 ms。两组试验的每份文件均与原版 671 B 文件逐字节一致。首次导出仍有波动，稳定进程中未观察到相应差距。
