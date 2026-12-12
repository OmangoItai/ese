# 计划经济 Hello World（ESE）

一个用最简代码在 ESE 中运行的计划经济示例。目标不是下制度结论，而是给出一份**可运行、可修改**的计划经济写法参考。

## 1. 经济结构

一条三部门生产链，每个部门由一个企业承担：

```
能源 ──0.3──→ 钢铁 ──0.4──→ 机器 → 家庭消费
  │                          ↗
  └──────── 0.1 ────────────┘
```

| 部门 | 商品 id | 产能 | 直接劳动 ℓ | 劳动含量价 v |
|------|--------|------|-----------|-------------|
| 能源 | 1 | 30 | 2.0 | 2.0 |
| 钢铁 | 2 | 50 | 5.0 | 5.6 |
| 机器 | 3 | 120 | 8.0 | 10.44 |

10 个家庭（9 就业 + 1 失业）、1 个政府（税率 10%，失业补助 3.0/轮）。

## 2. 数学

### 2.1 技术系数矩阵

$$A = \begin{bmatrix} 0 & 0.3 & 0.1 \\ 0 & 0 & 0.4 \\ 0 & 0 & 0 \end{bmatrix}$$

列 j 表示「生产 1 单位商品 j 所需的各商品投入」：$A_{0,1}=0.3$ 即 1 单位钢需 0.3 单位能源。

### 2.2 总产出（Leontief 逆）

给定最终需求 $d$，总产出 $x$ 满足 $x = Ax + d$，即

$$x = (I - A)^{-1} d$$

### 2.3 劳动含量核算价

$$v = (I - A^T)^{-1} \ell$$

这是投入产出分析中标准的核算构造，本示例用作管理价格。**注意**：它是「一种可选定价」，并非唯一答案——Kantorovich 的影子价格、行政定价、市场出清价都可替代它。

## 3. 文件结构

| 文件 | 职责 |
|------|------|
| `generate_planned_world.py` | 用 WorldBuilder 生成 `planned_world.db` |
| `planned_economy.py` | 入口：创建 Engine、注册四个策略槽、运行 |
| `leontief.py` | 技术矩阵 A、劳动含量价 v、`compute_targets`（纯计算） |
| `strategies.py` | 行为函数：survey / execute / household_consume / adjust_tax |
| `allocation.py` | 计划调配 `planned_allocation` + 定价 `labor_value_pricing` |

拆分原则：入口只保留「四个策略槽的接线」，行为函数、分配、定价、数学各自独立成纯函数模块，可按需修改。

## 4. 代码骨架：计划如何映射到 ESE

| ESE 策略槽 | 计划经济角色 |
|-----------|-------------|
| `@ese.firm` | 计划者：摸底 → 求解 Leontief → 摊派 |
| `@ese.household` | 消费者：按 v 购买最终品 |
| `@ese.government` | 政策：根据 `mi.unemployment_rate` 调税率 |
| `@ese.allocation` | 计划调配：按商品优先级匹配（中间品先于最终品） |
| `@ese.allocation.pricing` | 定价：劳动含量价 v |

### 4.1 三阶段计划

核心是 `strategies.py` 里 `@ese.firm` 的三阶段：

```
Phase 1 摸底    apply(sector, survey)            → 收集产能
Phase 2 拟定    d̂ = 人均定额×人口
                x = (I−A)⁻¹ d̂                    → Leontief 核心
                x = min(x, 产能)
Phase 3 摊派    apply(sector, execute, target, inputs=A[:,j])
```

### 4.2 execute：一个函数如何适配不同部门

不需要为每个部门写不同的 execute。`plan_macro` 遍历 `SECTORS`，对每个部门从 A 矩阵取出其列作为 `inputs`（非零元素即该部门所需的投入及系数），再通过 `apply` 把**同一个 `execute` 函数**分发到对应企业，并注入不同参数：

| 部门 | apply 调用 | 行为差异 |
|------|-----------|---------|
| 能源 | `apply("energy", execute, output_gid=1, inputs={})` | `inputs` 为空，无投入消耗，纯开采 |
| 钢铁 | `apply("steel", execute, output_gid=2, inputs={1:0.3})` | 消耗 0.3 能源/单位，挂能源买单 |
| 机器 | `apply("machine", execute, output_gid=3, inputs={1:0.1, 2:0.4})` | 消耗能源+钢铁，挂两者买单 |

`execute`（`strategies.py`）内部按 `inputs` 计算「消耗哪些投入、为下一轮挂哪些需求单」，因此参数不同，各企业的行为随之不同：

```
生产: produce = min(target, 投入库存/系数, 产能)
供应: 挂卖单（产出，价格=v）
需求: need = max(0, target×系数 − 库存) → 挂买单
```

`apply` 的 label 机制负责「按部门找到企业」，参数（`output_gid`、`inputs`）负责「决定该企业如何生产」。

## 5. 建模假设

本示例刻意保持开放，以下每一条都是设计选择，均可替换为其他做法：

| 假设 | 当前取值 | 可替换为 |
|------|---------|---------|
| 规划者掌握技术矩阵 A | `strategies.py` 的 `plan_macro` 直接使用 `leontief.A` | 用 `market.history` 的 FULFILLED 记录统计各企业「买入/卖出」比，构建 Â 替代 `A` |
| 需求来源 | `strategies.py` 中 `d[2] = POPULATION * PER_CAPITA`（人均定额 × 人口，常量在 `leontief.py`） | 统计 `market.history` 中商品3 的近期成交数量，作为 d̂ 的最终品分量 |
| 定价 | `allocation.py` 的 `labor_value_pricing` 返回 `V` | 返回固定管理价格；或 `market.history` 的近期成交均价 |
| 分配优先级 | `allocation.py` 的 `planned_allocation` 中 `GOOD_IDS` 的顺序 | 调整 `GOOD_IDS` 的遍历顺序（如关键部门提前） |
| 政府行为 | `strategies.py` 的 `adjust_tax` 按失业率调税率 | 在 `adjust_tax` 中实现任意基于 `mi` 的规则 |

## 6. 运行

```bash
uv run python examples/plan/generate_planned_world.py
uv run python examples/plan/planned_economy.py
```

输出 `examples/plan/results/` 下的 CSV（每轮宏观快照）与 PNG（Gini/失业率/恩格尔/活跃企业）。

## 7. 扩展实验

每个扩展都对应到具体的函数位置：

1. **从 market.history 估计 A**：在 `strategies.py` 的 `plan_macro` Phase 2 前，用 `market.history` 的 FULFILLED 记录统计各企业「买入/卖出」比，构建 Â 替代 `leontief.A`。
2. **需求用成交观测**：把 `strategies.py` 中 `d[2] = POPULATION * PER_CAPITA` 换成对 `market.history` 的统计。
3. **加信息摩擦**：在 `strategies.py` 的 `plan_macro` 中给 d̂ 乘噪声（如 `np.exp(N(0, σ))`），模拟观测误差。
4. **换分配优先级**：改 `allocation.py` 里 `planned_allocation` 的 `GOOD_IDS` 顺序。
5. **对比市场制**：用同一 `planned_world.db`，换用 `examples/town/allocation.py` 的价格出清 allocation + `examples/town/strategies.py` 的利润驱动 firm 策略。

## 8. 声明

本示例不主张任何制度优劣，只提供一种在 ESE 中运行计划经济的**最小实现**。计划经济与市场经济的比较需要更对称的技术/信息假设与更完整的评价指标，超出本 Hello World 的范围。
