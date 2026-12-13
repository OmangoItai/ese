# PLAN.md — 施工任务单

本文件是**进度的唯一记录**。做完一批就把 `[ ]` 改成 `[x]`，其他文档不记进度。

规则：

```
一批 = 一个可独立验证的行为单元组，约 300~500 行代码，对应一个测试文件
条目粒度 = "给一句判据就能自己推出该写什么"，不抄 design 的字段清单
每条固定三段：判据（怎么算做完）/ 验证（一条命令）/ 状态
一批没过完，整批不打钩
```

设计权威是 `design.md`，本文件不重复它的内容。
施工契约见 `CONTRACT.md` + `contract.yaml`，验收见 `ACCEPTANCE.md`。

---

## 已完成

### [x] 第 0 批 · 清场

| 判据 | 验证 | 状态 |
|---|---|---|
| 旧 kernel 移到 `v2/archive/kernel_m1_old/`（只移不删） | `ls v2/archive/kernel_m1_old/src/lib.rs` | [x] |
| 旧世界文件移到 `v2/archive/worlds_m1_old/` | `ls v2/archive/worlds_m1_old/` | [x] |
| driver / run_gates / gen_world 不再引用 `specs/2x2`、`a9_threshold`、`ESEWRLD1` | `grep -rn "specs/2x2\|a9_threshold" v2/tools v2/driver` 无命中 | [x] |

### [x] 第 1 批 · 商品目录 + 库存 + 标签查询（design 1.2）

产出：`GoodsCatalogue` / `Ledger::holdings` / `GoodView`

| 判据 | 验证 | 状态 |
|---|---|---|
| 商品 = 目录项，只有 `good_id` + `labels`；无名称字段 | `cargo test` | [x] |
| 正向 + 反向索引加载期建好，查询升序去重、不扫全表 | `pytest test_step1_goods.py` | [x] |
| 查不到返回空数组，不报错（含 `good_id = 0` 货币） | `pytest test_step1_goods.py` | [x] |
| 用户商品 id 从 1 起、必须连续；`0` 保留给货币 | `cargo test` | [x] |
| 库存 = 账本 hold 态视图，不存第二套（且不含货币） | `cargo test` | [x] |
| 世界文件 v2 格式由 Rust 定义，旧格式/版本不符一律报错 | `cargo test` | [x] |

验证：`cd v2/kernel && cargo test` + `uv run pytest v2/driver/test_step1_goods.py -q`

### [x] 第 2 批 · 账本四态 + T1 / T2 + A1 / A4（design 1.5 / 1.6）

产出：`Ledger` / `MoveKind` / `Move` / `Cell`

| 判据 | 验证 | 状态 |
|---|---|---|
| 四态 `hold` / `frozen` / `in_transit` / `gone`，下标与名字绑定 | `cargo test` | [x] |
| 写入口只有一个 `Ledger::apply(Move)`，五类模板具名构造 | `cargo test` | [x] |
| T1 挂出 hold→frozen；T1 逆（撤单/到期退回）frozen→hold | `pytest test_step2_ledger.py` | [x] |
| T2 成交 frozen→在途；主体自己的在途恒为 0 | `cargo test` | [x] |
| **A1** 每笔搬运后两格之和不变，失败回滚且不计笔数 | `cargo test` | [x] |
| **A4** 每格非负；`gone` 与 sink 例外（列举，非范围） | `cargo test` | [x] |
| A1 / A4 确实在跑（关掉检查后非法搬运会通过） | `cargo test` | [x] |
| 违约不进账：`settled_count` / `default_count` 只在实体上 | `cargo test` | [x] |
| 货币与商品共用 key 空间，`good_id = 0` 不串格 | `cargo test` | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_step2_ledger.py -q`

### [x] 第 3 批 · 订单表 + 清算表 + 状态机（design 1.3 / 1.4 / 4.3）

产出：`Order` / `OrderStatus` / `OrderBook` / `ClearingTable`

| 判据 | 验证 | 状态 |
|---|---|---|
| 字段集与 design 1.3 完全一致，不增不减 | `pytest test_step3_orders.py` | [x] |
| 供需同一套字段，不按买卖拆字段 | `pytest test_step3_orders.py` | [x] |
| 两形态靠 status 区分：挂出单带区间、成交单区间退化为一点 | `cargo test` | [x] |
| 部分成交后剩量留表且**保持原价区间**，吃净即出表 | `cargo test` | [x] |
| 成交价必须落在挂出单区间内（闭区间，端点合法） | `pytest test_step3_orders.py` | [x] |
| 终态（已交付/已违约）落账即出内存 | `cargo test` | [x] |
| `deleted_at` 一个字段两种取义；跨度只在成交单上有意义 | `cargo test` | [x] |
| 零跨度不作特殊处理：清算键永远是 `deleted_at` | `cargo test` | [x] |
| 清算表按 tick 索引，同 tick 内 id 升序 | `cargo test` | [x] |
| `order_id` 单调递增不回收 | `cargo test` | [x] |
| 订单表与账本联调：T1→T2→T3 每步 A3 口径成立 | `pytest test_step3_integration.py` | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_step3_orders.py v2/driver/test_step3_integration.py -q`

注：挂出单只有一方（design 1.3）。第 3 批测试用 `list()` 挂单、`fill_pair` 产出成交单；
`fill(open, counterparty, ...)` 单边成交必须显式给对手，成交单两边都非零。

### [x] 第 4 批 · 撮合候选集 + 三硬条件（design 2.3 前半）

产出：候选集构造 + 三硬条件判定

**起点说明**：A 段声明对象（`ctx` 里的 declarations）在第 9 批才建。本批只拿 `OrderBook` 里结转的挂出单做候选集，
测试直接往 `OrderBook` 塞订单来代表声明，**不要在本批实现声明结构**；报告里注明「声明入口留到第 9 批」。

| 判据 | 验证 | 状态 |
|---|---|---|
| 参与撮合的集合 = 该 good 的挂出单（声明对象待第 9 批接入） | `pytest test_batch4_matching.py` | [x] |
| 挂出单只填一方，另一方为 `0`；配对只看一方 seller、另一方 buyer | 同上 | [x] |
| 硬条件 1：没挂出单 = 不存在（内核不替主体补单） | 同上 | [x] |
| 硬条件 2：双方区间不重叠 = 不成交（闭区间相接算重叠） | 同上 | [x] |
| 硬条件 3：多个满足时**才**由排序挑，排序不能越过前两条 | 同上 | [x] |
| 一张挂出单可反复撮合、逐次消耗，每次产出一张成交单 | 同上 | [x] |
| 同 tick 同 good 允许多个成交价 | 同上 | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_batch4_matching.py -q`

注：本批只产「拟成交」，不开票、不动账本；声明入口留到第 9 批。

### [x] 第 5 批 · 两段排序（design 2.3 / 2.4）

产出：key 求值入口 + 两段 sort，key 由用户 Python 代码给

| 判据 | 验证 | 状态 |
|---|---|---|
| 产业顺序：good 的处理先后，全局唯一一个函数 | `pytest test_batch5_sorting.py` | [x] |
| 同产品交易顺序：同 good 表内订单先后，全局唯一一个函数 | 同上 | [x] |
| key 是隐式比较算子，排完即弃；内核不保留、不返回、不落盘 | 同上（查无 key 外泄接口） | [x] |
| 排序是数组进数组出：内核核对返回的是入参的一个排列 | 同上 | [x] |
| 换 key 函数 → 逐 tick 快照哈希必须分叉（抓接线错误） | 同上 | [x] |
| 主体策略不产出排序 key（主体只给订单） | 同上 | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_batch5_sorting.py -q`

注：本批把「key 求值」留给调用方（用户 Python 代码），内核只收「id → key」表、排完即弃；
真正按 `(t, ctx) -> None` 挂载的入口在第 14 批。`good_sequence` 对表里没有的 good 直接忽略、其余按 id 补全。

### [x] 第 6 批 · 价格钩子（design 2.3 / SPEC §2）

产出：成交时刻的钩子调用

| 判据 | 验证 | 状态 |
|---|---|---|
| 只在成交时刻由内核调一次，不产出声明、不占入口、不进排序 | `pytest test_batch6_price_hook.py` | [x] |
| 输入双方体量，输出**一个比例** | 同上 | [x] |
| 成交价 = 交集区间内该比例点（比例 0 / 1 分别取交集两端） | 同上 | [x] |
| 钩子不消费 PRNG、不影响排序结果 | 同上 | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_batch6_price_hook.py -q`

注：钩子在本批用「比例」表示——`("fixed", num, den)` 定点，或 `("by_volume", ·, ·)` 按双方体量比。
两侧各给一个比例、内核取中点在交集里落价；缺省两侧 1/2（交集中点），内核不预设谁让价。
钩子只在成交成立那一刻被调，`match_good` 返回 `hook_calls` 供验收核对（= 成交笔数）。

### [x] 第 7 批 · 银行准入（design 2.3 / 3.1）

产出：准入 + 成交记账三件事

| 判据 | 验证 | 状态 |
|---|---|---|
| 对拟成交逐笔准入：救活 / 否决；被否的不产生成交单 | `pytest test_batch7_bank.py` | [x] |
| 通过后按序：生成成交单（区间退化）→ 按 gov 比例抽税 → 挂 `清算[deleted_at]` | 同上 | [x] |
| 税是记账规则：不生成订单、不进偏序、不占 key、无生命周期 | 同上 | [x] |
| 成交只开票不动库存（T2 只到在途，交付才到 hold） | 同上 | [x] |

验证：`cargo test` + `uv run pytest v2/driver/test_batch7_bank.py -q`

注：本批的准入只做一件事——**两侧冻结够才放行**（卖方冻货、买方冻 量×价 的钱）。
它不加任何业务判断，作用是把 A4 会拦的透支提前变成「逐笔否决」，保证被否的不留半个状态。
逐笔「读实时账本 -> 判 -> 立刻落账」：一个主体有多少钱花多少，前一笔记账落完再判下一笔。
真实的银行策略（额度、抵押率、信用）属用户代码，第 14 批接挂载面。

---

## 待做

### [ ] 第 8 批 · 违约代偿与回收（design 1.5 T5）

产出：`t5_default` 三段合成一个模板

| 判据 | 验证 | 状态 |
|---|---|---|
| 银行先赔对手：在途 → 对手 hold | `pytest test_batch8_default.py` | [ ] |
| 从违约方冻结回收：违约方 frozen → 银行 hold | 同上 | [ ] |
| 回收不足的缺口：在途 → sink gone（正数累计） | 同上 | [ ] |
| 银行净敞口在银行实体 `money/hold` 格上可见，不藏 | 同上 | [ ] |
| 违约只在实体 `default_count` 上体现，账本无违约条目 | 同上 | [ ] |

### [ ] 第 9 批 · tick 主循环（design 2.1 / 2.3）

产出：两段结构 + 六段顺序，把 4~8 串起来

| 判据 | 验证 | 状态 |
|---|---|---|
| 决策期只读、无写；barrier 后声明收齐 | `pytest test_batch9_tick.py` | [ ] |
| 执行期六段固定顺序：清算过去 → 市场 → 主体 → 银行 → 清算本次 → 政府 | 同上 | [ ] |
| 清算过去取 `清算[t]` 中先前存在的单；清算本次取本 tick 新挂进去的那批 | 同上 | [ ] |
| 两项清算的先后影响结果：过去的违约削减余额后，今天能成交的量随之变化 | 同上 | [ ] |
| 每轮 tick = 本轮新成交（开票） + 过去成交单到期交付 | 同上 | [ ] |
| 同 tick 三类事：先处理过去的契约 → 再履行今天立即发生的 → 最后向未来订立 | 同上 | [ ] |
| 政府规则 `t+1` 生效；决策期读到的是本 tick 生效值 | 同上 | [ ] |

### [ ] 第 10 批 · A2 / A3 两条断言（CONTRACT 7.2）

产出：tick 末检查

| 判据 | 验证 | 状态 |
|---|---|---|
| **A2** 逐物总量恒定，`good_id = 0` 一起算；默认关，debug/验收开 | `pytest test_batch10_invariants.py` | [ ] |
| **A3** 在途 = 该 tick 前所有未结算成交单剩余量；默认开 | 同上 | [ ] |
| A3 能抓出「成交开票但清算漏掉」（漏 T3） | 同上 | [ ] |
| 任一断言失败能定位到造成它的那笔搬运 / 那张单 | 同上 | [ ] |

### [ ] 第 11 批 · 日志 / 重放（design 5 / ACCEPTANCE §8）

产出：JSONL 日志 + 重放

| 判据 | 验证 | 状态 |
|---|---|---|
| 日志默认关；开关本身不改变模拟结果 | `pytest test_batch11_log.py` | [ ] |
| 列 `tick / seq / kind / good_id / src / dst / qty`；`kind` 由用户代码给 | 同上 | [ ] |
| 只追加、不提供改日志接口 | 同上 | [ ] |
| 同一日志重放两次结果一致；换序遍历结果逐字节一致 | 同上 | [ ] |

### [ ] 第 12 批 · 存档 save / load / resume（design 5）

产出：存档三接口

| 判据 | 验证 | 状态 |
|---|---|---|
| 存档含：tick / 全部账本 / 挂出单与清算表 / gov 当前值 / PRNG 位置 / 版本号 | `pytest test_batch12_save.py` | [ ] |
| `load` 后立刻 `save`，两份存档逐字节相同 | 同上 | [ ] |
| 连续跑 T 轮 == 中途存档再续跑，末态哈希一致 | 同上 | [ ] |
| 存档与日志互不影响 | 同上 | [ ] |

### [ ] 第 13 批 · 实验 runner + 报告（ACCEPTANCE §7 / §9）

产出：对比实验与报告

| 判据 | 验证 | 状态 |
|---|---|---|
| 同一个世界 / 每次只改一处 / 多个种子 | `pytest test_batch13_experiment.py` | [ ] |
| `state_hash[t] = hash(serialize(state_t))`；`F = hash(concat(state_hash[0..T]))` | 同上 | [ ] |
| 只换一处策略 → 每 tick 快照哈希序列必须不同 | 同上 | [ ] |
| 报告字段 `seed / ticks / fingerprint / replay_match` | 同上 | [ ] |
| 不看指标显著性反推结构成立 | 同上 | [ ] |

### [ ] 第 14 批 · 收口：SPEC 可见面 + driver 接线

产出：`ese_driver.py` 接回真入口，`run_gates.py` 按新判据重建

| 判据 | 验证 | 状态 |
|---|---|---|
| 用户可见面只有 4 类策略 + 1 个价格钩子；`LedgerView` / `OrderBookView` 不作公开面 | `pytest test_batch14_surface.py` | [ ] |
| 六个入口签名 `(t, ctx) -> None`，策略挂载走配置 | 同上 | [ ] |
| driver 能跑一个完整实验并产出报告 | 跑一次实验 | [ ] |

---

## 依赖与顺序

```
已完  0 清场 ─ 1 商品 ─ 2 账本 ─ 3 订单/清算 ─ 4 候选集+三硬条件 ─ 5 两段排序 ─ 6 价格钩子 ─ 7 银行准入
待做  8 违约代偿
      9 tick 主循环   ← 把 4~8 串起来，第一个能跑完整轮次的批
      10 A2/A3 ─ 11 日志 ─ 12 存档 ─ 13 实验 ─ 14 收口
```

- 4~8 批彼此只依赖 3 批，可独立做；但**9 批之前不能跑完整 tick**。
- 10 批必须在 9 批之后（A3 要 tick 末跑）。
- 11 / 12 / 13 三批互不依赖，顺序可换。

## 不允许的事项

```
不修旧 bug（archive/kernel_m1_old 里的 lib.rs:402 / A9 内存溢出）
不搬 9 列事件日志、旧事件枚举、旧科目枚举、旧门禁编号
不把实体 ID 当排序兜底
不把订单价拆成买卖两套字段
不让主体策略产出排序 key
不把价格钩子做成入口或塞进排序
不拿指标差异反推结构正确
不为过门禁调参、改世界数据、造指标
```
