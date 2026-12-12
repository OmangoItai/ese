# 小镇经济 Hello World（ESE）

一个用最简代码在 ESE 中运行的市场制示例。目标不是下制度结论，而是给出一份**可运行、可修改**的市场经济写法参考——与 `examples/plan/` 的计划经济示例构成对称的最小案例。

## 1. 经济结构

一条两商品生产循环，由两个企业承担：

```
        ┌────── 食物(1) ──────┐
        │                     │
        ▼                     │
     农场(101) ──卖工具──▶ 工坊(102)
        ▲                     │
        └────── 工具(2) ◀─────┘
```

| 企业 | label | 生产函数 | 商品 id |
|------|-------|---------|--------|
| 农场 | farm | 1 工具 → 5 食物 | 食物 1 |
| 工坊 | workshop | 2 食物 → 3 工具 | 工具 2 |

10 个家庭（5 就业 + 5 失业）、1 个政府（税率 10%，失业补助 2.0/轮）。

## 2. 数学

生产是两个线性变换，无跨部门技术矩阵：

```
食物产出 = 工具投入 × 5
工具产出 = 食物投入 × 3
```

每个主体行为函数内部直接写这两个系数，没有 Leontief 逆之类的求解——这是市场制与计划制（`examples/plan/`）最本质的区别：**企业按自身利润动机决策，而非由计划者求解后摊派**。

## 3. 文件结构

| 文件 | 职责 |
|------|------|
| `generate_town.py` | 用 WorldBuilder 生成 `town_world.db` |
| `town.py` | 入口：创建 Engine、注册四个策略槽、运行 |
| `strategies.py` | 行为函数：`farm_behavior` / `workshop_behavior` / `household_behavior` |
| `allocation.py` | 价格出清 `town_allocation` + 中间价 `mid_pricing` |

拆分原则：入口只保留「四个策略槽的接线」，行为函数、分配、定价各自独立成纯函数模块，可按需修改。

## 4. 代码骨架：策略如何映射到 ESE

| ESE 策略槽 | 市场经济角色 |
|-----------|-------------|
| `@ese.firm` | 农场/工坊：按生产函数生产、按利润动机买卖 |
| `@ese.household` | 消费者：按预算比例购买食物/工具 |
| `@ese.government` | 政策：税率/失业金在种子库中设定，策略为空 |
| `@ese.allocation` | 价格出清：卖价低者优先、买价高者优先，同商品配对 |
| `@ese.allocation.pricing` | 定价：买卖双方报价的中间价 |

## 5. 建模假设

本示例刻意保持开放，以下每一条都是设计选择，均可替换为其他做法：

| 假设 | 当前取值 | 可替换为 |
|------|---------|---------|
| 生产系数 | `strategies.py` 中 `1 工具→5 食物`、`2 食物→3 工具` | 改系数或引入规模报酬 |
| 报价 | `strategies.py` 中 `FOOD_PRICE=2.0`、`TOOL_PRICE=3.0` | 用 `mi.sector_avg_price[gid]` 或 `market.history` 的近期成交均价 |
| 家庭消费预算 | `household_behavior` 中 `cash * 0.2`，70% 食物/30% 工具 | 按 `mi.engel` 动态调整比例 |
| 卖出阈值 | `farm_behavior`/`workshop_behavior` 中保留 2.0 库存 | 改为按 `market.supply` 同行挂单量决策 |
| 定价 | `allocation.py` 中 `mid_pricing` 取中间价 | 改为固定价、买方价、卖方价或劳动价值价 |

## 6. 运行

```bash
uv run python examples/town/generate_town.py
uv run python examples/town/town.py
```

输出 `examples/town/results/` 下的 CSV（每轮宏观快照）与 PNG（Gini/失业率/恩格尔/活跃企业）。

## 7. 扩展实验

每个扩展都对应到具体的函数位置：

1. **换报价策略**：把 `strategies.py` 中硬编码的 `FOOD_PRICE`/`TOOL_PRICE` 换成 `mi.sector_avg_price[gid]`，让企业按市价报价。
2. **加第三个部门**：在 `generate_town.py` 加一家企业，在 `strategies.py` 的 `firm_macro` 加一行 `ese.firm.apply(...)`，并在 `strategies.py` 加对应行为函数。
3. **换分配规则**：改 `allocation.py` 里 `town_allocation` 的排序键（如 FIFO、按比例），观察宏观指标变化。
4. **换定价**：改 `allocation.py` 的 `mid_pricing` 为固定价或单边价。
5. **对比计划制**：用 `examples/plan/` 的 `planned_world.db` 换用本示例的价格出清 allocation + 利润驱动 firm 策略；或反之，用本示例的世界跑 `examples/plan/` 的计划摊派。

## 8. 声明

本示例不主张任何制度优劣，只提供一种在 ESE 中运行市场经济的**最小实现**。市场制与计划制的比较需要更对称的技术/信息假设与更完整的评价指标，超出本 Hello World 的范围。
