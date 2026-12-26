# ESE 内核设计

本总纲与下列分篇共同定义内核规则。设计理由见 [kernel-rationale.md](kernel-rationale.md)。

![内核模块。三类挂单请求与五类执行指令分别排队，撤单请求和有效挂单单独管理](../images/zh-CN/kernel.svg)

章节用 `§3.1`，`tick` 阶段用 `P3.1`。`[已定]` 表示已确认，`[待确认]` 表示规则留白，`[TODO]` 表示后续工作。
已命名的字段、变量和函数直接用原名。订单的类型见 §0.2，状态见 §2.1，合写为「类型（状态）」。

- [1 世界初始化数据](kernel-world.md)
- [2 运行时数据结构](kernel-state.md)
- [3 tick 执行流程](kernel-tick.md)
- [4.1–4.2 市场分配与拟成交](kernel-market.md)
- [4.3–4.8 业务规则](kernel-business.md)
- [5 策略接口](kernel-policy.md) 及 [5.2 公开行情与全局信息](kernel-information.md)
- [6 守恒与断言](kernel-invariants.md)
- [7 存档与续跑](kernel-snapshot.md)
- [编译层与运行方式](../compiler/compiler.md) 和 [编译验收](../compiler/compiler-acceptance.md)

## Part 0 技术约束与保留值

用户策略决定经济行为。内核负责调度、校验、执行与记账。用户定义的算法即使由 Rust 执行，决策权限仍由策略入口和作用域限定。

| 模式 | 决策与分配 |
|---|---|
| 默认市场 | `decide` 安排作用域内的指令，`market` 配对有效挂单。纯市场与混合制共用接口，市场策略可表达市场假设或政府干预 |
| 中央计划 | `allocate` 统一安排全社会五类指令，跳过主体决策和市场撮合 |

用户分别决定**经济模式**和**策略运行方式**。启动时显式指定 `market` 或 `central`，两种经济模式都可以用热替换或编译运行。改变策略实现不隐式切换经济模式。`kernel.switch` 仅改变经济模式。切换与调度见 [§3](kernel-tick.md)，权限与提交见 [§5](kernel-policy.md)。

| 用户选择 | 使用方式 |
|---|---|
| 热替换，侧重灵活性 | 由 Python 驱动挂载策略，轮界替换，不重建世界。保留 [§3.2](kernel-tick.md#同一模式下的策略热替换) 的分域排程规则 |
| 编译，侧重性能 | 将受支持的 Python 策略和宏预编译为 Rust 并构建原生程序。运行时无需 Python 解释器，修改后重新构建并通过存档恢复 |

两条路径共用调度、经济规则和状态校验。具体构建、依赖及旧档续跑规则见[编译层](../compiler/compiler.md)。

### 0.1 技术约束

| 项目 | 规定 |
|---|---|
| 内核 / 绑定 | Rust 内核。热替换路径通过 PyO3 暴露 Python 扩展，编译路径原生执行 |
| 用户策略 | 按入口读取授权状态，使用主体计划、策略返回值或 `kernel` 授权操作提交修改。实验控制见 §3 的 P0 |
| 并发 | `tick` 间串行。Rust 内核须实现 §3.1 的轮内并行。多 `seed` 实验可按进程并行 |
| 确定性 | `HashMap` 迭代序、浮点、线程调度不得进入结果 |
| ID 与时间 | `entity_id`、`good_id`、时间字段用 `u32`，`order_id` 用 `u64` |
| 世界文件 | Rust 定义并读写，与内核同版本。不兼容旧 `.bin`，版本不符报错，不静默转换 |
| PRNG | counter-based，`noise = splitmix64(seed, tick, seq)`。`mi`、`gi` 加噪与随机裁员（含破产释放员工）使用相互隔离的随机流。读取已发布的信息、排序、记账、日志不消耗 PRNG |
| 扩展边界 | 当前主体仅限家庭、企业、银行、政府，银行和政府各一个。主体登记见 [§1.1](kernel-world.md#11-启动前必备数据用户提供)。不预设业务事件码或科目。不得复用旧策略槽位、旧门禁 ID、单商品标量或硬编码的业务撮合规则 |
| 实现自由 | 在以上约束内选择 SoA / AoS、排序算法与 `key` 缓存、索引结构、日志压缩 |

| 数值 | 表示与计算 |
|---|---|
| 金额、一般商品数量与单价、工资 | `i64` 定点数，使用世界精度 `p`。现金订单的本金和债务本息均为金额。内核不指定货币单位 |
| 每 `tick` 借贷利率 | 现金订单的 `price_min`、`price_max` 和拟成交 `price` 使用 `i64` 定点数。利率精度 `r` 由用户在 Loader 中单独指定 |
| 人数 | 整数，劳动力订单的 `qty` 用 `i64`，不缩放 |
| 乘法中间值、全局累计量 | `i128`。公式按实际值书写，定点结果按下述规则写入 |
| 溢出 | 运算与写回均检查范围，禁止回绕或静默截断 |

#### 定点结果的写入

```text
d 为小数位数，round_even 取最近整数，恰好居中取偶
存储整数  = round_even(x × 10^d)
实际值    = 存储整数 / 10^d
R(x)      = round_even(x × 10^p) / 10^p
R_rate(x) = round_even(x × 10^r) / 10^r

中间值    保留精确分数或商余，禁用浮点。完整表达式仅在写入时舍入一次
结算      单价取已写入的 price。同笔搬运的预检金额 = 出账金额 = 入账金额
整数      人数、产线倍数不缩放。完整产线数按 §4.7 向下取整
```

<a id="代码结构"></a>

#### 当前代码结构（定位用）

调度入口 `kernel/src/runtime/tick.rs`（§3.1），Python 入口 `driver/tick_runner.py`。

```text
.
├── pyproject.toml              # uv 工作区和 pytest 配置
├── kernel/
│   ├── Cargo.toml              # Rust 依赖与构建配置
│   ├── pyproject.toml          # maturin 扩展配置
│   └── src/
│       ├── lib.rs              # 模块声明、公共导出和扩展入口
│       ├── catalogue.rs        # 商品目录和标签索引
│       ├── ledger.rs           # 账格、余额变动和库存
│       ├── orders.rs           # 订单簿、过期索引和开票
│       ├── clearing.rs         # 按到期 tick 索引成交单
│       ├── market.rs           # 候选挂单、配对校验和价格校验
│       ├── ordering.rs         # ID 排列校验
│       ├── world.rs            # 世界定义和二进制读写
│       ├── runtime/
│       │   ├── mod.rs          # 内核状态
│       │   ├── tick.rs         # 单轮调度
│       │   ├── policy.rs       # 策略接口、声明和拟成交
│       │   ├── decision.rs     # 作用域调度与主体计划增量汇总
│       │   ├── allocation.rs   # 挂撤单、市场配对结果与中央计划校验
│       │   ├── execution.rs    # 按来源送审、资源检查和扣量
│       │   ├── delivery.rs     # 商品成交记账、税款和到期交付
│       │   ├── checks.rs       # 守恒与在途核对
│       │   ├── random.rs       # 确定性随机数
│       │   ├── summary.rs      # 行情、流水和单轮结果
│       │   ├── snapshot.rs     # 初始化、存档恢复和策略切换
│       │   └── business/
│       │       ├── mod.rs      # 业务记录和交易分派
│       │       ├── finance.rs  # 借贷、偿债和破产
│       │       ├── labor.rs    # 雇佣、计薪和人员释放
│       │       ├── production.rs  # 开工、投入和完工
│       │       └── validation.rs  # 业务状态校验
│       ├── bindings/           # PyO3 绑定
│       │   ├── mod.rs          # 注册 Python 类和常量
│       │   ├── engine.rs       # Engine 接口和整轮提交
│       │   ├── policy.rs       # Python 策略回调和异常转换
│       │   ├── declarations.rs # 策略返回值解析
│       │   ├── world.rs        # 世界构建器
│       │   ├── views.rs        # 商品和账本视图
│       │   └── orders.rs       # 订单簿与清算调试接口
│       └── tests/              # 按领域组织的 Rust 单测
├── driver/
│   ├── tick_runner.py          # 装载世界、运行、热替换和续跑
│   ├── ese_driver.py           # 实验和报告
│   ├── declarations.py         # Python 声明与决策上下文
│   ├── policies.py             # 策略选择和只读输入
│   ├── snapshot_reader.py      # 快照读取与摘要
│   ├── move_log.py             # JSONL 流水写入与回放
│   ├── conftest.py             # 共享测试夹具
│   └── test_*.py               # 按领域组织的 Python 验收
├── tools/
│   ├── gen_world.py            # 生成世界文件
│   └── run_gates.py            # Rust 单测、重建扩展和 Python 验收
└── worlds/                     # 世界文件
```

### 0.2 保留值与订单类型

| `good_id` | 类型 | `seller_id` | `buyer_id` | `qty` | 拟成交的 `price` |
|---|---|---|---|---|---|
| 0 | 现金订单 | 出借人 | 借款人 | 立即划转的本金 | 每 `tick` 成交利率 |
| 1 | 劳动力订单 | 家庭 | 企业 | 人数 | 企业每人每 `tick` 的工资 |
| ≥ 2 | 一般商品订单 | 卖方 | 买方 | 一般商品数量 | 每单位商品的成交价 |

```text
账本    entity_id = 0  ⇒ WORLD_SINK，仅作世界汇点，不计入主体
挂单    (seller_id, buyer_id) = (entity_id, 0) 或 (0, entity_id)，entity_id ≠ 0
拟成交、成交    seller_id 和 buyer_id 均为非零有效 entity_id
```
