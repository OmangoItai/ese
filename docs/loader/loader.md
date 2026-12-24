# ESE Loader 架构

本文是 Loader 的架构入口，只维护目标、组件边界、生命周期、资源与文件语义。本文是**目标设计**，不表示功能已经实现；施工进度只记录在 [PLAN.md](../PLAN.md)。内核输入契约以 [design-world.md §1](../design/design-world.md#01-启动前的世界数据) 为准。

## 文档地图

| 文档 | 唯一负责的内容 | 何时阅读 |
|---|---|---|
| [loader-schema.md](loader-schema.md) | Python API、IR/FFI Schema、核心数据、模板与产业契约 | 写接口、Resolver、DTO 或离线编辑时 |
| [loader-numerics.md](loader-numerics.md) | 分布、家庭生成、随机流、确定性数学和黄金向量 | 写采样、表达式或定点转换时 |
| [loader-acceptance.md](loader-acceptance.md) | M0–M3 交付门槛和验证矩阵 | 拆任务及验收时 |

详细规则只在所属文档维护；开发时读取本文件和当前任务所属文档，不需要把四份文件同时塞进上下文。

## 0. 目标与决策

Loader 的目标：用少量声明构造大规模初始世界；在 Python 与 Rust 之间建立单一数据边界；固定输入后结果不受分块、预览和遍历顺序影响；失败时不发布半成品或破坏已交付世界。

| 决策 | 理由与代价 |
|---|---|
| `World` 可变，`BuildResult` 不可变 | 编辑不影响已启动模拟；构建时需要独立结果 |
| 只有 `build()` 一个展开入口 | 避免多入口重复抽样和缓存歧义 |
| Loader 管名称、模板、分布和 ID 规划；内核管 `WorldDefinition` 校验与编码 | 世界格式和经济不变量各只有一处权威实现 |
| 精确有理数与软件 binary64 分开 | 兼顾十进制正确性和跨平台复现；需要确定性数学实现 |
| 名称不进入世界文件 | 改名不改变世界字节；单独加载 `.bin` 不能恢复名称 |
| 主动产业求解后置 | 假设不全时不承诺唯一经济结构 |

## 1. 组件与数据流

```text
Python World API
    ▼
Declaration IR
    │ 模板、名称、引用、依赖和 ID 规划
    ▼
Expansion Plan
    │ 按批次和块提交，不逐主体调用 Python
    ▼
Rust Expander ── 确定性数值与随机流 ──► Diagnostic / Warning
    ▼
WorldDefinition ── 内核统一校验 ──► Immutable Initial World
                                      ├──► Engine
                                      └──► Kernel Encoder → 原子导出
```

| 组件 | 负责 | 不得负责 |
|---|---|---|
| Python API | 声明、引用、批次视图、编辑和诊断展示 | 字节布局、逐主体生成 |
| Resolver / Planner | 模板合并、名称解析、依赖、ID、流描述和资源预估 | 运行时经济规则 |
| Rust Expander | 分块采样、表达式、定点转换和稀疏记录 | 模板文本解析、Python 回调 |
| Kernel | `WorldDefinition` 校验、启动、编解码和版本检查 | 模板展开、名称解析、重新抽样 |
| Industry / Preview | 产业检查与预览报告 | 自动修改世界、消耗正式随机流 |

三种表示不得合并：`Declaration IR` 随编辑变化；`Expansion Plan` 对应某个 revision；`WorldDefinition` 构建后不可变。字段级定义见 [Schema 文档 §2](loader-schema.md#2-ir-与-ffi-字段级契约)。

`BuildResult` 包含不可变 `world`、惰性 `batches`、`report` 和 `fingerprint`，不得为主体内每个对象创建 Python 包装。

## 2. 构建生命周期

```text
Draft ──validate──► Validated Plan ──build──► BuildResult
  ▲                     │                        │
  └──── set / append ───┘                        ├─► export
       revision + 1，旧计划和缓存失效              └─► Engine 独立启动
```

- 成功修改递增 `World.revision` 并使缓存失效；失败修改不递增。
- 同 revision 重复 `build()` 复用同一结果，不得重新抽样；`export()` 没有缓存时才构建。
- 已返回结果不随原 `World` 改变；Engine 独立持有运行状态。
- `World` 非线程安全；不同实例和结果可以独立使用。
- `validate()` 不做完整展开；`preview()` 使用独立种子，不改变正式 ID 或随机流。
- 完整 API、离线编辑和错误语义见 [Schema 文档 §1](loader-schema.md#1-python-接口)。

## 3. 资源、加载与文件语义

### 3.1 分块和稀疏存储

默认每块 10,000 个对象，`batch_size` 为正整数。分块只改变工作区，不改变 ID、随机流、表达式结果或文件字节。库存只保存非零 `(entity_id, good_id)`，禁止分配 `企业数×商品数` 的稠密表。Python 按批提交规则，禁止逐主体 FFI 回调。

### 3.2 资源模型与预警

生成峰值内存、运行内存和新增磁盘分别估算，不把不同阶段的峰值相加。记录尺寸由 Rust 数据布局和编码器常量统一提供；动态订单、债务、日志和存档增量无法估算时单列，不得标成全程上限。

默认阈值为 1,000,000,000 字节，任一估算上界达到阈值即预警。交互模式明确同意后继续；否定、空输入或无确认渠道取消。`confirm_large=True` 只免本次交互，预警仍保留。`build/export/load` 和内核启动分别在分配或写入前复核；取消不得覆盖旧文件。

M0 建立固定 release 基准环境和基线；实测内存不得突破预估上界，耗时回归超过 15% 必须解释。规模场景用于验证容量和稀疏性，不在普通开发机展开稠密库存。

### 3.3 加载安全

内核提供流式预检入口，先核对 magic、版本、分段长度、计数上限和资源，再分配主体、账格或定义段。Loader 不复制二进制格式，不无界读取整个文件。完整解码仍由内核执行；禁止重跑模板、抽样、产业求解或初始行情生成，旧版本不得由 Loader 静默迁移。

### 3.4 原子导出与持久性

- 在目标目录写本次独有的临时文件，编码、校验和关闭后原子提交。
- `overwrite=False` 时目标存在即失败；`overwrite=True` 使用平台原子替换。加载来源及其路径、大小写、符号链接或硬链接别名永远不得覆盖。
- 支持的平台刷新临时文件和父目录；无法保证断电持久性时必须报告，不能把重命名等同于 `fsync`。
- 失败只清理本次临时文件并保留旧结果；世界文件与名册不构成跨文件事务。

## 4. 实施与阅读路径

完整 Loader 1.0 包含 M0–M3，交付内容和门槛见 [验收文档 §7.1](loader-acceptance.md#71-实施阶段)。

| 当前工作 | 需要读取 |
|---|---|
| M0 核心闭环 | 本文；Schema §1–3；验收 M0 行 |
| M1 批量生成 | 本文；Schema 的 DTO；数值文档全部；验收 M1 行 |
| M2 模板与编辑 | Schema 的离线编辑、名称和模板章节；验收 M2 行 |
| M3 产业与预览 | Schema 的产业与预览章节；验收 M3 行 |

实现任务应引用具体文件和章节，不再以“通读 loader 全部文档”作为开工前提。
