> 最近更新：2026-08-18

# 待办：ESE 工具链改进与缺陷

> 给后续 AI 会话的上下文。结论：内核（实体/结算器/账本）已成型，用户侧工具链是半成品。
> 分两类：**Bug**（行为错误，需修）与**改进**（好用性/工业性，需设计）。

---

## Bug

### B1. allocation 匹配订单的 `creation_tick` 恒为 0，账本时间序列报废
- 文件：`core/simulator.py:224-231`（`_execute_allocation`）、`core/entities.py:41`（`creation_tick` 默认 0）、`core/trade_history.py:22-33`（`record_trade` 取 `order.creation_tick`）
- 逻辑：匹配订单在 `_execute_allocation` 只补 `status`/`settlement_tick`，未补 `creation_tick`；`record_trade` 用 `creation_tick` 记录 tick → 所有 ALLOCATED/FULFILLED/DEFAULTED 记录的 tick 都是 0。`get_trades_by_agent`、恩格尔系数的近 n_ticks 统计等时序查询全部失效。
- 修复方向：`_execute_allocation` 对 matched 订单补 `creation_tick = state.tick`（或 `record_trade` 改用 settlement_tick）。

### B2. allocation 返回副本 → 原单抵押金永久冻结 + 原单残留 OPEN
- 文件：`core/simulator.py:205-231`（`_execute_allocation`）、`examples/town/town.py:149-207`、`examples/plan/allocation.py:9-69`
- 逻辑：示例的 allocation 把配对结果构造成**新 Order 副本**返回为 `matched`，引擎对副本只标 ALLOCATED 入 `pending_orders`，从不 `freeze_collateral`；而原单（已通过 `_add_new_order` 冻结抵押金）被 `remaining_supply/demand` 替换后移出池，但仍留在 `all_orders` 保持 status=OPEN、`collateral_pool` 冻结金永不释放、`outstanding_order_ids` 永不清理。结算时对副本 `release_collateral` pop 出 0.0 → 每笔成交泄漏双份抵押金 + 一条幽灵 OPEN 订单。
- 修复方向：明确 allocation 契约——要么要求返回原单对象（引擎负责在原单上结算），要么引擎在匹配后对原单 `release_collateral` + 标 CANCELLED。两个示例的手工 `Order(order_id=f"...")` 构造都需改。

---

## 改进

### I1. WorldBuilder 批量/声明式生成 + 参照完整性校验
- 文件：`core/data_layer.py:193-300`（`WorldBuilder`）、`examples/plan/generate_planned_world.py:44-71`、`examples/town/generate_town.py:35-79`
- 逻辑：只能逐个体 `add_*`，无批量（`add_households(n, wage分布)`）；`employees`/`employer_firm_id`/`inventory` 的引用（家庭/企业/商品 id）不校验，静默通过；`save()`（`data_layer.py:305`）无条件 DROP TABLE 覆盖，无追加模式；无 YAML/JSON 世界描述格式。

### I2. 商品/实体 ID 魔法数字 → 符号化
- 文件：`examples/town/town.py:35-117`（`inventory[2]`、`good_id=1`）、`examples/plan/strategies.py:38`（`V[output_gid - 1]`）、`examples/plan/leontief.py:31-34`
- 逻辑：1-based id 配 0-based numpy 索引，满屏 `-1`；`Good.name` 存在但策略侧只能用 int 查（`goods: Dict[int, Good]`）。缺 `ese.goods["food"].id` 一类符号注册表。

### I3. allocation 标准库 + 订单构造辅助
- 文件：`examples/town/town.py:149-207`、`examples/plan/allocation.py:9-69`
- 逻辑：每个示例手写 60 行匹配样板（价格优先/计划优先级）、手工 f-string `order_id`、手工 `s.quantity -= qty` 扣减。常见分配器（价格优先/FIFO/按比例/劳动价值）应内置复用，并提供构造 matched 订单的工厂。

### I4. label 未匹配静默 → 校验/警告
- 文件：`core/engine.py:26-41`（`_Slot.apply`）
- 逻辑：`apply("farm", ...)` 中 label 拼错 → 零匹配 → 静默空跑，无任何提示。应提供可用 label 查询 + 未匹配 warning。

### I5. 工程化：可安装包、CLI、实验编排、绘图可配
- 文件：无 `pyproject.toml`；`examples/town/town.py:4-6`、`examples/plan/*.py` 开头的 `sys.path.insert` hack；`core/engine.py:97-142`（`save` 硬编码 matplotlib/pandas 四图）
- 逻辑：不是可安装包；无 CLI（跑多 seed、制度 A/B 对比靠手改 Python）；`save` 绘图字段与输出硬编码不可配。

### I6. API：公开实体访问入口（拿 government 等实体实例）
- 文件：`docs/design.md:579`（§4.1 gov 宏函数示例）
- 背景：registry 重构后 `ese` 是模块、不再暴露 `_simulator`，宏函数拿政府实例的公开途径是 `ese.government.apply("default", fn)`——`fn(gov, orders, mi, market)` 回调里收到实体实例（firm/household 同理：`ese.firm.apply` / `ese.household.apply`）。
- 逻辑：仍缺一个更直接的「公共实体访问入口」（如只读快照 / 按 id 查询），当前只能借道 `apply()` 回调拿实体。

---

## 建议优先级
1. **B1 + B2**（数据正确性，先行）
2. **I1 + I2**（直接解决"写 id 累 / 生成世界不好用"）
3. I3 → I4 → I5 → I6

---

## 文档维护记录
- 2026-08-18：删除 `docs/structure.md`（陈旧架构图，引用已不存在的 API）与 `docs/strategy-design.md`（其"待实施方案"已落地，与 design.md §4 重复）。保留 `design.md`（架构）、`description.md`（定位）、`plan.md`（本待办）。
