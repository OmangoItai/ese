# 第 13 批验收记录

[返回当前待办](../../PLAN.md#当前待办) · [更早的施工记录](PLAN-history.md)

以下仅供追溯，接口、未定规则和测试数均为当时状态。Rust 路径相对 `kernel/src/`。13c.10 仅验收了内核切换行为。新公开语法、P0 和新策略接口另行验收。

### 13b 单轮调度

- [x] **13a 轮内五队列**。`runtime/policy.rs` 的 `TickQueues` 已供两种内核模式共用。
- [x] **13b 执行时点**。`runtime/tick.rs` 和 `runtime/execution.rs` 按 [§3.1 两张依赖图](../kernel/kernel-tick.md#31-market-调度) 串行执行。完整门禁基线 Rust 71、Python 350，改后 Rust 71、Python 352 全通过。场景 4、5 相关用例覆盖新雇员、即时与在途原料、零耗时产出不回流、拒贷后无现金再雇。

13b 验收见 [场景 4](../ACCEPTANCE.md#4-调度与内核模式切换) 和 [场景 5](../ACCEPTANCE.md#5-业务与守恒)。

1. P2 只收集决策并暂存政策。P3.1 先撤后挂，P3.2 分配后再执行指令。
2. P3.3 借贷先于商品，借贷和裁员均先于雇佣。借款可用于当轮采购，拒贷不撤销雇佣。裁员释放的人员可再雇，雇佣不检查现金。
3. P3.4 交付当轮零时长商品。P3.5 生产可用新员工及已交付原料，不可用在途原料。零耗时产出不回流本轮商品队列。P3.6 发布政策，次轮生效。

### 13c 跨轮排程与策略接入

按 [§2.5 五队列](../kernel/kernel-state.md#25-内核固定的五个队列)、[§3 调度](../kernel/kernel-tick.md)、[§4 市场](../kernel/kernel-market.md) 和 [§5 策略](../kernel/kernel-policy.md) 拆分原 13c。13g 是 13c.6 的前置项，可独立提前完成。对应 [场景 2](../ACCEPTANCE.md#2-决策作用域与跨轮排程)、[场景 3](../ACCEPTANCE.md#3-挂单配对与准入) 和场景 4、5。

| 任务 | 依赖 | 代码差距与完成条件 |
|---|---|---|
| [x] 13c.1 排程存储 | 13b | `State` 通过 `runtime/schedule.rs` 按绝对轮次分别保存五队列和挂撤单请求，索引与各轮数据写时复制。完整门禁从 Rust 71、Python 352 到 Rust 73、Python 352 全通过。覆盖稀疏远期、来源及 FIFO、交付失败后重试、挂撤单和不重复消费。策略排程接口见 13c.4，存档见 13f。 |
| [x] 13c.2 只读通道 | 13b | `bindings/channels.rs` 按策略入口绑定当前世界，Python 可用 `from ese_driver import kernel` 读取 `kernel.tick/mi/gov`。兼容旧策略，商品索引见 13i，`gi` 仅为 `allocate` 预留读取权限。修正 PyO3 行情表转换后，完整门禁从 Rust 73、Python 352 到 Rust 73、Python 359 全通过。场景 1、2 覆盖两种内核模式下的直接构建与文件加载、首轮与恢复、只读权限、嵌套异常恢复及并发世界隔离。 |
| [x] 13c.3 决策作用域 | 13c.2 | `driver/scopes.py` 在挂载时按主体名册、专属配置与集中式 `priority` 选取、去重并拒绝并列最高。`runtime/decision.rs` 按清算后的最终名单调用 `each/once`，限制完整 `self` 与声明权限，按域内最小主体 ID 合并。场景 2 独立验收 Rust 1、Python 36 通过，含越域回滚、名册隔离、恢复与替换失败。完整门禁基线 Rust 73、Python 359，改后 Rust 74、Python 385 通过。 |
| [x] 13c.4 主体计划 | 13c.1、13c.3 | `runtime/schedule/plan.rs`、`runtime/decision.rs`、绑定与 `driver/plan.py` 支持域内五队列和挂撤单的查询、追加、覆盖、清零。只读底表叠加本次修改，按业务字段筛选。登记前可删除挂单请求，登记后按 ID 撤销订单剩余量。整份校验通过才提交，动态资源留到执行时检查。场景 2 独立验收 Rust 4、Python 59 通过，含跨域隔离、顺序、非法末项回滚和失败重试。完整门禁基线 Rust 74、Python 385，改后 Rust 76、Python 418 通过，另有 1 项手动基准未运行。 |
| [x] 13c.5 到期调用 | 13c.4 | `decide` 与 `allocate(plan)` 统一返回 `(plan, next_tick)`，移除单参数声明旁路。两种内核模式均验证第 1 轮排程、第 2、3 轮各执行一次、第 31 轮再次决策，政府和银行照常履职。覆盖分域改期、非正间隔、溢出、回滚重试和 `allocate` 的五类指令。`allocate` 无权读取主体私有视图，调度跳过市场撮合。场景 2、4 相关用例独立验收 Rust 4、Python 164 通过。完整门禁基线 Rust 77、Python 456，改后 Rust 77、Python 463 通过，均有 1 项手动基准未运行。排程和调用轮次存档见 13f。 |
| [x] 13c.6 用户撮合 | 13c.2、13g | `market` 模式每轮调用一次 `market()`，三组只读有效挂单含空组。`market.rs` 整份校验来源、方向、标的、主体、价格、期限及匹配剩余量，现金买单不可拆分。按用户顺序追加，不补配、不重定价、不冻结库存。旧订单簿模拟仅供调试。覆盖启动、恢复、切回、热替换、非法末项回滚及重试。完整门禁基线 Rust 78、Python 465，改后 Rust 79、Python 518 全通过，均有 1 项手动基准未运行。场景 3 及相关回归独立验收 Rust 2、Python 329 通过，SPEC 前四节 5 段示例通过。用户试算接口见 13c.7。 |
| [x] 13c.7 定价与定息 | 13c.6 | 用户的 `market` 主动调用 `kernel.pricing`、`kernel.lending`。试算限当次同标的买卖挂单，按需提供双方完整只读视图，定息另给条款。Python 按精确比例一次舍入。验中点、端点、拒绝后重试、异常回滚和嵌套世界隔离。 |
| [x] 13c.8 分来源执行 | 13c.5、13c.6 | 市场撮合的三类拟成交和直接安排的商品交易逐笔送审，直接借贷与雇佣免审。验旧排程、当轮直接安排、市场拟成交的队内顺序，以及拒绝、资源不足和成功扣量。 |
| [x] 13c.9 裁员与破产 | 13c.1 | 按可用人数裁员，单轮 `layoffs` 记录 `entity_id`、`requested`、`actual`，含零结果。验 100/60、再次请求为零、固定种子与回滚。破产清理当轮及未来安排、挂撤单与余单，保留交付、在制占用、工资和债务。 |
| [x] 13c.10 切换与热替换 | 13c.8、13c.9 | 轮界双向切换按选择清空或继承，切入 `allocate` 模式时均撤销余单与挂撤单请求。热替换不改变内核模式，受影响域当轮调用一次，保留其他域的排程与调用轮次。验切换失败原样保留、跨域单方取消、双边重复取消和回滚重试。按用户确认仅实现内核切换行为，公开信号语法保留 [待确认]。 |

13c.7–13c.10 合批验证。完整门禁 `uv run python tools/run_gates.py` 基线 Rust 79、Python 518，改后 Rust 81、Python 585 全通过。场景 2–5 本批相关用例独立验收 Rust 11、Python 426 通过。上述 Rust 测试均有 1 项手动排程基准未运行。SPEC 前四节 5 段示例通过。轮内并行和排程存档分别见 13d、13f。

13c.1 另跑 `cargo test --manifest-path kernel/Cargo.toml --release benchmark_schedule -- --ignored --nocapture` 通过。1024 个稀疏轮次各存 128 条生产指令，复制排程并取指定轮次 100 次。空轮深拷贝 100.87 ms、共享 0.018 ms，到期轮深拷贝 94.71 ms、共享 2.64 ms。只测排程，不含完整世界。

### 独立修正

| 任务 | 代码差距与完成条件 |
|---|---|
| [x] 13g 挂单字段与状态 | `orders.rs`、声明绑定、`driver/declarations.py`、主体计划及存档校验已对齐 [§2](../kernel/kernel-state.md)。劳动力期限忽略且业务视图不可读，商品期限由目录写入，现金双方必须提交正期限。登记时企业买价两端写为企业工资，家庭卖价保留区间；存档拒绝篡改固定工资。状态统一为挂单、成交、结束，结束只留流水。完整门禁基线测试 Rust 77、Python 463 全通过，默认临时目录清理触发安全保护；改后以独立临时根目录运行完整门禁，Rust 78、Python 465 全通过，1 项手动基准未运行。场景 3 相关 Python 231 项通过。 |
| [x] 13h 借款违约 | 按 [§4.6](../kernel/kernel-business.md#借款违约) 在偿债后、破产裁决前取原到期轮未清借款，成功提交后逐笔追加到驱动的 `defaults`，可用 `default_log` 单独追加 JSONL。场景 5 验部分付、零付、全付、多笔、欠薪排除、后续失败回滚、补付和恢复不重发，存档和资产流水不含事件。 |
| [x] 13i 商品标签查询 | `kernel.good.getLabelById` 和 `getIdByLabel` 按当前入口权限共享 [§1.2](../kernel/kernel-world.md#12-商品目录与标签索引) 双向索引。场景 1 验两种内核模式下的直接构建、文件加载、恢复、稀疏 ID、升序去重、空结果、主体标签隔离、只读、并发世界隔离与 PRNG 不变。 |

13h、13i 合批验证。沙箱内 uv 缓存写入受限，获准在沙箱外运行相同门禁 `uv run python tools/run_gates.py`。基线 Rust 81、Python 585，改后 Rust 81、Python 586 全通过，均忽略 1 项手动基准。场景 1、5 相关 Python 用例单独复跑 172 项全通过。

### 并行、存档与联调

- [x] **13d 轮内并行**。接 13c.8、13c.9。按 §3.1 仅等待直接前驱。用同步点验证过期撤单与完工、各到期决策域与政府回调、借贷与裁员实际重叠。商品不等裁员，交付不等雇佣，生产等交付和雇佣。隔离分支写入，按域内最小主体 ID 合并。
  - 已改 `runtime/{tick,decision,execution,policy,mod}.rs`、`runtime/business/{mod,labor,finance}.rs`、`orders.rs`、`bindings/{engine,policy,channels,plan}.rs` 和 [SPEC 轮内并行](../../SPEC.md#轮内并行)。测试涉及 `runtime/{tests,schedule}.rs`、`driver/test_{parallel,tick,scopes,intervals,switching,business,sorting}.py`。
  - 完整门禁 `uv run python tools/run_gates.py` 基线 Rust 81、Python 586 通过。改后 Rust 82 通过，扩展重建成功，Python 590 通过、1 失败。两次均有 1 项手动排程基准未运行。分项已验 Rust 运行时 11 项、Python `driver/test_parallel.py` 5 项通过，含同步点、合并顺序、句柄隔离、失败回滚与重试。
  - 首次中断及 13f 初测均因 `driver/test_sorting.py` 的 `test_market_called_once_across_all_categories` 要求雇佣先于商品送审。按 [§3.1](../kernel/kernel-tick.md#31-market-调度) 和 [§2.5](../kernel/kernel-state.md#25-内核固定的五个队列) 修正断言，检查借贷在前、各队 FIFO、全部来源 ID 和五次送审，保留 `market` 调用及分组检查。完整门禁 Rust 82、Python 591 通过。[场景 2](../ACCEPTANCE.md#2-决策作用域与跨轮排程)、[场景 4](../ACCEPTANCE.md#4-调度与内核模式切换) 相关回归 Rust 11、Python 216 通过。
- [x] **13f 排程存档**。接 13c.10。按 [§7](../kernel/kernel-snapshot.md) 保存当前内核模式、作用域成员与下次调用的绝对轮次、已提交的五队列和预定挂撤单。恢复时核对成员并重新绑定策略，保留指令关联、来源与队内顺序。见 [SPEC 排程续跑](../../SPEC.md#查询和修改主体计划)。
  - 初测 Rust 82 通过、Python 590 通过 1 失败，停在上述 13d 断言。修复后完整门禁基线 Rust 82、Python 591 通过。施工后 `uv run python tools/run_gates.py` Rust 83、扩展重建、Python 631 全通过。沙箱内 uv 缓存写入受限，获准在沙箱外执行。上述 Rust 验收均有 1 项手动排程基准未运行。
  - [场景 2](../ACCEPTANCE.md#2-决策作用域与跨轮排程)、[场景 4](../ACCEPTANCE.md#4-调度与内核模式切换)、[场景 6](../ACCEPTANCE.md#6-续跑回放与实验) 相关用例独立复跑 Rust 12、Python 373 通过。覆盖两种内核模式下第 2 轮末存档、第 3 轮仅执行一次、第 31 轮再次决策，逐字节往返、分域改期、恢复后查改、挂撤单关联、双向切换清空与继承、跨域取消、失败回滚重试及损坏存档拒绝。SPEC 前四节 5 段示例通过。不同并行度与完成顺序的联调见 13e。
- [x] **13e 联调**。接 13c 全部、13d、13f、13g–13i。按 [§7](../kernel/kernel-snapshot.md) 和 [场景 6](../ACCEPTANCE.md#6-续跑回放与实验) 验证两种内核模式下连续 100 轮与 30+70 轮等价，第 30 轮末存档往返逐字节相同。
  - Rust 从已提交的排程出发，五队列分别用单执行单元、双执行单元雇佣先完成和双执行单元交付先完成。逐轮快照及完整报告（含流水）一致。覆盖未交付、欠款、在制、破产和未来排程，第 31 轮交付漏项整轮回滚后重试。单执行单元仅用于测试。
  - Python 反转商品和初始持有量的遍历顺序，逐轮核对 SHA-256、订单与债务 ID 水位、PRNG 和报告。回归跨发薪日续跑、调税、两次交付、分支失败、七列流水追加与两次回放、多种子准入实验及报告指纹。按 [§6](../kernel/kernel-invariants.md) 补验 A1 错量、A2 生产累计量与 A3 在途净款，修正 debug 下 A1 失败时两格余额的恢复。
  - 完整门禁 `uv run python tools/run_gates.py` 基线 Rust 83、Python 631，改后 Rust 86、Python 631，扩展重建均成功。沙箱拒绝写入 uv 缓存，获准在沙箱外运行。场景 6 及相关回归独立复跑 Rust debug 36、release 35、Python 315 全通过。各次 Rust 验收均忽略 1 项手动排程基准。
