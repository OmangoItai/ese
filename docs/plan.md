> 最近更新：2026-08-18

# 待办：ESE 工具链改进与缺陷

> 给后续 AI 会话的上下文。结论：内核（实体/结算器/账本）已成型，用户侧工具链是半成品。
> 分两类：**Bug**（行为错误，需修）与**改进**（好用性/工业性，需设计）。

---

## Bug

### B1. allocation 匹配订单的 `creation_tick` 恒为 0，账本时间序列报废
- 文件：`ese/engine/simulator.py`（`_execute_allocation`）、`ese/core/entities.py`（`creation_tick` 默认 0）、`ese/core/trade_history.py`（`record_trade` 取 `order.creation_tick`）
- 逻辑：匹配订单在 `_execute_allocation` 只补 `status`/`settlement_tick`，未补 `creation_tick`；`record_trade` 用 `creation_tick` 记录 tick → 所有 ALLOCATED/FULFILLED/DEFAULTED 记录的 tick 都是 0。`get_trades_by_agent`、恩格尔系数的近 n_ticks 统计等时序查询全部失效。（注：恩格尔系数"能跑"是因为全 0 时窗口 [0,0] 恰好吞进全部记录，退化成全历史均值；一旦出现任一条真实 tick 记录即塌成 0。）
- 修复方向：随 B2 的 Trade 契约一并解决——引擎建成交单时补 `creation_tick = state.tick`。

### B2. allocation 返回副本 → 原单抵押金永久冻结 + 原单残留 OPEN（已定设计，待实施）
- 文件（现状）：`ese/engine/simulator.py`（`_execute_allocation`）、`examples/town/allocation.py:43-52`、`examples/plan/allocation.py:49-59`
- 逻辑：示例把配对结果构造成**新 Order 副本**返回为 `matched`，引擎对副本只标 ALLOCATED 入 `pending_orders`，从不 `freeze_collateral`；而原单（已通过 `_add_new_order` 冻结抵押金）被 `remaining_supply/demand` 替换后移出池，但仍留在 `all_orders` 保持 status=OPEN、`collateral_pool` 冻结金永不释放、`outstanding_order_ids` 永不清理。结算时对副本 `release_collateral` pop 出 0.0 → 每笔成交泄漏双份抵押金 + 一条幽灵 OPEN 订单。
- 根因：**allocation 契约缺失**——示例只是照"返回新订单"的直觉写法走，引擎既不冻结副本押金、也不清理原单；问题在引擎没定义/没校验契约，示例是症状不是病因。
- 已定设计（2026-08-18，勿回退到"副本单"或"强制返回原单"路线）：
  1. **新契约 `Trade`（经济学概念"成交"）**：`@ese.allocation` 返回 `list[Trade(supply_order, demand_order, quantity)]`——纯匹配决策，不再构造 Order、不再拼 f-string id、不再 `s.quantity -= qty`；剩余池由引擎自己算，一单拆多单天然支持。
  2. **`supply`/`demand` 改为 `dict[int, list[Order]]`（按商品分组）**：good_id 匹配由结构保证，用户代码里的 `s.good_id == d.good_id` 冗余判断消失；与 MI 聚合形态（`sector_avg_price`）一致。
  3. **价格归 pricing 槽位**：`Trade` 不带 price；引擎统一调 `@ese.allocation.pricing`，新签名 `(supply: Order, demand: Order, mi: MarketIntelligence, state: WorldState) -> float`——可看行情（`mi.sector_avg_price`）与库存（`state` 查实体），删掉死参数 `config`；未注册时默认 `(s.price + d.price) / 2`。
  4. **引擎全权拆单/对账**（`_execute_allocation` 重写）：逐笔 Trade 建单 → 补 `creation_tick = state.tick`（修 B1）→ `freeze_collateral` → 标 ALLOCATED、`settlement_tick = tick + delivery_lag` → 入 `pending_orders`/账本；对账原单——`release_collateral` 后全消标 CANCELLED + 记录、残量减量后重冻结留池。校验从严（硬报错）：Trade 引用的订单必须在池中、`quantity > 0`、每张原单累计成交 ≤ 原单数量。
- 连带改动：`ese/core/entities.py` 新增 `Trade`；`ese/__init__.py` 导出；`examples/town/allocation.py`、`examples/plan/allocation.py` 及各自 pricing 重写为纯匹配/纯定价；`simulator_test.py`（`_allocation_for_test` 改契约 + 新增回归断言：无押金残留/无幽灵单/账本 tick>0/拆单正确）、`engine_test.py`（mock 返回 `[]`）；`docs/design.md` §4 契约描述与宏函数示例同步更新。

---

## 改进

### I1. WorldBuilder 批量/声明式生成 + 参照完整性校验
- 文件：`core/data_layer.py:193-300`（`WorldBuilder`）、`examples/plan/generate_planned_world.py:44-71`、`examples/town/generate_town.py:35-79`
- 逻辑：只能逐个体 `add_*`，无批量（`add_households(n, wage分布)`）；`employees`/`employer_firm_id`/`inventory` 的引用（家庭/企业/商品 id）不校验，静默通过；`save()`（`data_layer.py:305`）无条件 DROP TABLE 覆盖，无追加模式；无 YAML/JSON 世界描述格式。

### I2. 商品/实体 ID 魔法数字 → 符号化
- 文件：`examples/town/town.py:35-117`（`inventory[2]`、`good_id=1`）、`examples/plan/strategies.py:38`（`V[output_gid - 1]`）、`examples/plan/leontief.py:31-34`
- 逻辑：1-based id 配 0-based numpy 索引，满屏 `-1`；`Good.name` 存在但策略侧只能用 int 查（`goods: Dict[int, Good]`）。缺 `ese.goods["food"].id` 一类符号注册表。

### I3. allocation 标准库
- 文件：`examples/town/allocation.py`、`examples/plan/allocation.py`
- 逻辑：`Trade` 契约落地后，订单构造样板（手工 f-string `order_id`、`s.quantity -= qty` 扣减）已被引擎接管、随 B2 消除，剩余诉求是**常见分配器（价格优先/FIFO/按比例/劳动价值）内置复用**——作为 `ese.allocation` 可直接注册的纯匹配函数，用户只写策略差异。

### I4. label 未匹配静默 → 校验/警告
- 文件：`core/engine.py:26-41`（`_Slot.apply`）
- 逻辑：`apply("farm", ...)` 中 label 拼错 → 零匹配 → 静默空跑，无任何提示。应提供可用 label 查询 + 未匹配 warning。

### I5. 工程化：CLI、实验编排
- 文件：无 CLI 入口（`pyproject.toml` 无 `[project.scripts]`）；`examples/*` 仍靠手改 Python
- 逻辑：无 CLI（跑多 seed、制度 A/B 对比靠手改 Python）。注：可安装包（pyproject.toml）、`sys.path.insert` hack 去除、绘图可配（`ese.data.plot.plot(..., plot_fields=...)`）已完成，不在此列。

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
- 2026-08-18：B1/B2 定为 `Trade` 契约方案（allocation 返回成交决策、引擎全权拆单/押金/账本；dict 按商品分组；pricing 可看行情与库存），设计已定待实施，I3 相应更新为只余"分配器标准库"。
- 2026-08-18：删除 `docs/structure.md`（陈旧架构图，引用已不存在的 API）与 `docs/strategy-design.md`（其"待实施方案"已落地，与 design.md §4 重复）。保留 `design.md`（架构）、`description.md`（定位）、`plan.md`（本待办）。
