# `core` 分层改造（执行计划）

> 最近更新：2026-08-18

## 一、现状与目标

`ese/core/` 现在是平铺文件，全部模块塞在一个包里。本次改造把它按**功能**拆成 4 个顶层包：`core` / `data` / `analysis` / `engine`，依赖严格向下。`entities ⇄ trade_history` 循环依赖此前已用依赖注入 + `TYPE_CHECKING` 拆掉，不在本次范围内。

拆包是纯机械迁移：移文件 + 改 import，不改任何业务逻辑与函数签名。

## 二、目标分层

```
ese/core/       entities.py · trade_history.py · clearing_house.py · noise.py
                ← 仿真内核：实体模型 + 不可变账本 + 结算物理规则 + 噪声工具
ese/data/       data_layer.py
                ← SQLite 持久化（WorldLoader / WorldBuilder）
ese/analysis/   market_intelligence.py · reporter.py
                ← 市场情报 + 宏观指标计算（gini/engel/失业率/快照）
ese/engine/     simulator.py · engine.py · _registry.py · order_factory.py
                ← 主循环 + 用户门面 + 策略注册表 + 订单流水工具
```

- 依赖方向：`engine → {core, data, analysis}`，`data/analysis → core`，`data` 与 `analysis` 互不依赖。
- `reporter` 放 analysis：它是宏观指标计算器，主要被 `market_intelligence` 消费，`simulator` 对它是向下的快照输出。
- `Sequence` / `OrderFactory` 从 `data_layer.py` 拆出，归入 `engine/order_factory.py`（simulator 侧的订单流水工具）。
- 门面 `ese/__init__.py` 只改 import 路径，导出名单一字不动。

## 三、迁移步骤

1. 从 `data_layer.py` 拆出 `Sequence` / `OrderFactory`，新建 `ese/engine/order_factory.py`，`simulator.py` 改从新位置引用。
2. 移文件进各顶层包，各自建空 `__init__.py`。
3. 改 import：包内用相对 `from .X import ...`，跨包用 `from ese.<pkg>.X import ...`。
4. 同步测试路径：`simulator_test.py` 的 11 处函数内 `from ese.core._registry` 改 `ese.engine._registry`；`data_layer_test.py` 的 `Sequence` / `OrderFactory` 测试搬去 engine 侧。
5. 同步门面 `ese/__init__.py`。

## 四、验证

- `uv run pytest ese -q` 全绿，用例数不变（190）。
- 两示例 CSV 与 `docs/baseline/` 哈希一致。
- 运行时导入无环。

## 五、不做的事

- ❌ 改业务逻辑 / 函数签名
- ❌ 把 `save()` 的图表渲染改成插件式（plan.md I5 独立条目）
- ❌ 动 `ese/__init__.py` 的公开导出名单
