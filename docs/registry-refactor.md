> 最近更新：2026-08-18

# 重构：模块级装饰器 + 全局注册表

> 目标：把策略注册从「Engine 实例绑定」改成「库模块级装饰器」，做到**零装配**——任何文件 `import ese` 后直接 `@ese.firm` / `@ese.allocation` / `@ese.allocation.pricing`，不再需要访问某个 Engine 实例。
> 结论：不保留旧写法，不做兼容垫片，不做多引擎逃生舱。当前无用户，做炸了 git 退回即可。

---

## 一、问题

当前注册机制绑定 Engine 实例（`core/engine.py`）：

- `Engine.__init__` 为每个实例新建一份 `_StrategyRegistry`（`engine.py:66`），并创建 `firm/household/government/allocation` 四个槽。
- 装饰器 `@ese.firm` 里的 `ese` 是**实例**，注册进实例自己的注册表。
- 因此装饰器只能出现在实例所在的文件（如 `examples/town/town.py`）。策略函数定义在别的模块（`strategies.py`/`allocation.py`）时无法用装饰器，只能由主程序 `ese.allocation(town_allocation)` 直接调用来注册。

这带来一个结构性循环依赖：入口文件既创建 Engine 实例，又 import 策略模块；策略模块若想用装饰器，就需 `from town import ese`，形成环。

---

## 二、为什么直接上全局注册表

决策依据（与维护者确认）：

1. **多模型用多进程，不用一进程多引擎。** multiprocessing 不共享全局状态，每个进程天然「一个注册表 + 一个引擎」，全局单例没有跨进程副作用。
2. **未来性能优化在计算层**（Cython/Rust 重写热循环），与注册层无关。注册只发生在 setup 阶段，热循环每 tick 只做一次 `reg.get(...)`（`simulator.py:135,206`），全局注册表不挡路。
3. **无用户，无兼容包袱。** 不做 `registry=` 逃生舱、不做 Engine 实例槽别名、不保留旧写法。

因此选**纯方案 2**：库模块装饰器 + 进程级单一注册表 + 一个默认引擎指针。这是最干净的单一路径。

---

## 三、目标体验

```python
# strategies.py —— 任意模块，零装配
import ese


@ese.firm
def firm_macro(mi, goods, market):
    ese.firm.apply("farm", farm_behavior)
    ese.firm.apply("workshop", workshop_behavior)


@ese.household
def hh_macro(mi, goods, market):
    ese.household.apply("default", household_behavior)


@ese.government
def gov_macro(mi, goods, market): ...
```

```python
# allocation.py —— 任意模块，零装配
import ese


@ese.allocation
def town_allocation(mi, supply, demand, goods, market, pricing=None):
    ...
    return matched, remaining_supply, remaining_demand


@ese.allocation.pricing
def mid_pricing(supply, demand, config, market):
    return (supply.price + demand.price) / 2.0
```

```python
# town.py —— 入口只剩装配 + 运行
from ese import Engine

import strategies  # noqa: F401 —— import 即注册
import allocation  # noqa: F401

engine = Engine(
    "config/default.yaml",
    "examples/town/town_world.db",
    output_dir="./examples/town/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=50), prefix="town")
```

`Engine` 退化为「绑定配置 + 跑 + 存」的执行器，不再持有任何策略槽。

---

## 四、设计

进程内三条线：

1. **一个进程级注册表单例**（`core/_registry.py`）：`DEFAULT_REGISTRY = _StrategyRegistry()`。
2. **模块级槽**（`core/engine.py`）：`_firm/_household/_government/_allocation`，绑定 `DEFAULT_REGISTRY`。
3. **一个默认引擎指针**（`core/engine.py`）：`_DEFAULT_ENGINE`，`Engine.__init__` 时赋值。宏函数体里的 `ese.firm.apply(...)` 运行时经它解析 simulator。

### 4.1 `_Slot` 签名调整

现签名 `_Slot(registry, name, get_entities_fn, simulator)` → 改为：

```python
class _Slot:
    def __init__(self, registry, slot_name, get_entities_fn, get_simulator):
        self._reg = registry
        self._name = slot_name
        self._get_entities = get_entities_fn
        self._get_simulator = get_simulator

    def __call__(self, func):
        self._reg.set_primary(self._name, func)
        return func

    def apply(self, label, behavior_fn, **params):
        sim = self._get_simulator()  # 运行时才解析
        state = sim.state
        for entity in self._get_entities():
            ...
```

**原因**：模块级槽在 import 时创建，此刻 Engine 尚不存在，simulator 无法直接传入，必须延迟到 `apply` 调用时经 `_default_engine()` 解析。

### 4.2 模块级槽

```python
_DEFAULT_ENGINE: Optional[Engine] = None


def _default_engine():
    if _DEFAULT_ENGINE is None:
        raise RuntimeError("未创建 Engine，请先实例化 Engine 后再运行")
    return _DEFAULT_ENGINE


_firm = _Slot(
    DEFAULT_REGISTRY,
    "firm",
    get_entities_fn=lambda: list(_default_engine()._simulator.state.firms.values()),
    get_simulator=lambda: _default_engine()._simulator,
)
_household = _Slot(...)  # households
_government = _Slot(...)  # governments
_allocation = _AllocationSlot(...)  # get_entities_fn 恒返回 None
```

### 4.3 `_AllocationSlot`

不变（继承 `_Slot`，加 `.pricing` property 注册定价函数），只是不再由 Engine 实例化，而是作为模块级 `_allocation`。

### 4.4 `Engine` 精简

```python
class Engine:
    def __init__(self, config_path, world_db_path, output_dir="./output"):
        self._simulator = Simulator(config_path, world_db_path, DEFAULT_REGISTRY)
        self.output_dir = output_dir
        global _DEFAULT_ENGINE
        _DEFAULT_ENGINE = self
```

- 不再新建 `_StrategyRegistry`。
- 不再创建/持有 `firm/household/government/allocation` 属性。
- `run`/`save` 不变。

### 4.5 注册时点无关性

`Simulator._execute_strategy`（`simulator.py:134-145`）与 `_execute_allocation`（`simulator.py:205-219`）每 tick 才 `self._reg.get(...)`，所以装饰器在 Engine 创建**之前或之后**执行都行，只要在 `run()` 之前。无 import 顺序陷阱。

---

## 五、改动清单

| 文件 | 改动 | 量 |
|---|---|---|
| `core/_registry.py` | 加 `DEFAULT_REGISTRY = _StrategyRegistry()` 单例；加 `reset_default_registry()`（仅测试用） | ~8 行 |
| `core/engine.py` | `_Slot` 改 `get_simulator`；模块级槽 ×4；`_DEFAULT_ENGINE` 指针；`Engine` 精简（删 4 槽属性） | ~40 行 |
| `ese/__init__.py` | 导出 `firm`/`household`/`government`/`allocation` 四个模块级槽 | ~20 行 |
| `examples/town/strategies.py` | 宏函数（firm/household/government）搬入，用 `@ese.firm` 等装饰 | 中 |
| `examples/town/allocation.py` | 用 `@ese.allocation` + `@ese.allocation.pricing` 装饰 | 中 |
| `examples/town/town.py` | 精简为「import 策略模块 + 建 Engine + 跑」 | 中 |
| `examples/plan/strategies.py` | 同上（宏函数搬入） | 中 |
| `examples/plan/allocation.py` | 同上 | 中 |
| `examples/plan/planned_economy.py` | 同上（入口精简） | 中 |
| `core/engine_test.py` | 适配新 `_Slot` 签名；新增模块级注册测试（fixture 里 `reset_default_registry()`） | 小 |
| `readme.md` | 修正一处 `ese._simulator` 代码片段（具体替换见 §9.11） | 小 |
| `docs/design.md` | §4.1（宏函数示例 + apply() 机制块）+ 第 5-7 节（Engine / _Slot / 注册表）同步为模块级设计（范围见 §9.6） | 小 |

**不动的文件**：`core/simulator.py`（每 tick 运行时读注册表，逻辑不变）、`core/entities.py`、`core/clearing_house.py`、`core/trade_history.py`、`core/market_intelligence.py`、`core/reporter.py`、`core/noise.py`、`core/data_layer.py`、`simulator_test.py`（直接构造 `Simulator`，用显式 `reg` 或 `None`，不受影响）。

---

## 六、边界与代价

- **一进程多 Engine**：共享 `DEFAULT_REGISTRY`（同一套策略），`_DEFAULT_ENGINE` 后者覆盖。按决策，多模型走多进程，此场景不支持，也不防御。
- **`apply` 在无 Engine 时被调**：抛 `RuntimeError`，这是明确的前置条件错误，可接受。
- **测试隔离**：`DEFAULT_REGISTRY` 是进程级全局，测试里需 `reset_default_registry()` 防止用例间串味；`Engine` 类测试（新增）应关注 `_DEFAULT_ENGINE` 覆盖。

---

## 七、验证

```bash
uv run pytest core -q                      # 全绿
uv run python examples/town/generate_town.py
uv run python examples/town/town.py        # 出 CSV + PNG
uv run python examples/plan/planned_economy.py   # 出 CSV + PNG
```

验收标准：

1. `@ese.firm`/`@ese.household`/`@ese.government`/`@ese.allocation`/`@ese.allocation.pricing` 在任意模块可用，无需 Engine 实例。
2. 两个示例从 `import` 即完成注册，入口文件不再出现任何 `@ese.*` 装饰器或 `ese.allocation(...)` 调用。
3. 结果与重构前一致（CSV/PNG 正常生成，宏观指标不漂移）。
4. `pytest` 全绿。

---

## 八、不做的事（显式排除）

- ❌ Engine 实例槽别名（`engine.firm` 等）
- ❌ `Engine(registry=...)` 逃生舱参数
- ❌ 全局注册表之外的默认引擎抽象 / 混合门面
- ❌ 旧写法的兼容垫片

---

## 九、执行歧义与坑（维护者补充）

> 以下是审阅本方案与源码/测试逐条核对后，标记出的**会导致 agent 执行走偏或炸掉**的地方。执行前先读。

### 9.1 前置依赖：先做包改造（docs/packaging.md）

§三目标代码 `town.py` 删掉了 `sys.path.insert`，但当前仓库没有 `pyproject.toml`，`ese` 不是可安装包，`from ese import Engine` 会 ImportError。**本重构以 `docs/packaging.md` 的包改造为先导**：先把 `core` 收编进 `ese/core/` 并完成 editable 安装，`sys.path` 问题自然消失，本节入口文件示例才成立。届时 §五改动清单里的 `core/...` 路径均按 `ese/core/...` 新布局理解。

### 9.2 `reset_default_registry()` 必须原地清空，禁止重绑全局名

§4.2 模块级槽 `_firm = _Slot(DEFAULT_REGISTRY, ...)` 在 `core/engine.py` import 时捕获注册表**对象**。若 `reset_default_registry()` 实现成 `DEFAULT_REGISTRY = _StrategyRegistry()`（重绑全局名），reset 后 `ese.firm` 仍指向旧注册表，而 `Engine/Simulator` 用新注册表 → 装饰器注册静默丢失，测试必挂且难查。

正确实现：在**同一个** `DEFAULT_REGISTRY` 对象上重建 `_slots` 与 `_pricing`：

```python
def reset_default_registry() -> None:
    DEFAULT_REGISTRY._slots = {
        "firm": _Slot("firm"),
        "household": _Slot("household"),
        "government": _Slot("government"),
        "allocation": _Slot("allocation"),
    }
    DEFAULT_REGISTRY._pricing = None
```

**实现位置必须放 `core/_registry.py`**（§五改动清单已写明，但强调一下）：上文的 `_Slot` 是 `_registry._Slot`（单参 `name` 版注册表槽）。若误放进 `core/engine.py`，同文件里 `_Slot` 是四参 `simulator` 版装饰器槽，构造签名对不上直接 TypeError；且引擎侧已有 `_firm/_household/_government/_allocation` 捕获了 `DEFAULT_REGISTRY` 对象，reset 只应改注册表内部结构，与引擎槽无关。

### 9.3 §4.3「_AllocationSlot 不变」与 §4.1 矛盾

现 `_AllocationSlot.__init__(registry, get_entities_fn, simulator)` 把 `simulator` 透传给 `super().__init__(registry, "allocation", get_entities_fn, simulator)`（`core/engine.py:44-51`）。基类第 4 参改 `get_simulator` 后，`_AllocationSlot` **必须同步改**，否则 §4.2 的 `_allocation = _AllocationSlot(...)` 位置对不上，`apply` 一调就 `TypeError: 'Simulator' object is not callable`。

### 9.4 §4.1 `_Slot.apply` 的省略号正文需写全

`apply` 体内除 `state = sim.state` 外，还要经 `sim` 取 `mi`、`order_factory`、`state.all_orders`、`_dispatch_agent_result`（对照现 `core/engine.py:26-41`）：

```python
def apply(self, label, behavior_fn, **params):
    sim = self._get_simulator()
    state = sim.state
    results = []
    for entity in self._get_entities():
        if hasattr(entity, "is_active") and not entity.is_active:
            continue
        if label not in entity.labels:
            continue
        my_orders = entity.outstanding_orders(state.all_orders)
        orders = AgentOrders(my_orders, sim.order_factory, entity_id=entity.id)
        result = behavior_fn(entity, orders, sim.mi, state.market, **params)
        results.append(result)
        sim._dispatch_agent_result(state, orders._consume())
    return results
```

### 9.5 `strategies.py` 搬入后的 import 依赖

plan 侧宏函数用到 `SECTORS/A/POPULATION/PER_CAPITA/compute_targets/np`（现 `examples/plan/planned_economy.py:34-53`）。搬进 `examples/plan/strategies.py` 后需补 `import ese`、`import numpy as np`、`from leontief import A, SECTORS, GOOD_IDS, POPULATION, PER_CAPITA, compute_targets`（`OrderSide`、`V` 已 import）。town 侧补 `import ese`。

### 9.6 design.md 的 `ese._simulator` 不在「第5-7节」内

改动清单只写「design.md 第5-7节同步」，但 gov 宏函数示例 `gov = list(ese._simulator.state.governments.values())[0]` 在 **§4.1（design.md:576）**，重构后 `ese` 是模块、无 `_simulator`，必炸。同步范围需扩到 §4.1。连带 `docs/plan.md` 的 I6 引用了过时行号 `design.md:567`（实际 576），重构后该待办整条失效，需重写。

**§4.1 的 `apply()` 机制代码块（design.md:583-600）也不能漏**：里面是 `self._sim.state` / `self._sim.order_factory` / `self._sim.mi`，重构后 `_Slot` 没有 `_sim`，需改为 `self._get_simulator()` 先取 `sim` 再取 `sim.state` / `sim.order_factory` / `sim.mi`（对照 §9.4 的完整 `apply` 正文）。执行时 grep `self._sim\b` 把 design.md 里残留的引用一并清掉。

`docs/plan.md` I6 **是重写不是删除**：重构后 `ese._simulator` 这条路彻底没了，示例改用什么拿 government 实例，反而更要写清楚（可建议 `ese.government.apply("default", fn)` 内拿实体，或另立「公共实体访问入口」的改进条目）。I6 重写时一并把行号引用修正。

### 9.7 模块级槽的定义顺序

`core/engine.py` 中 `_default_engine()`、`_Slot` 类、`_AllocationSlot` 类必须先于 `_firm/_household/_government/_allocation` 四个模块级槽定义。§4.2 展示顺序正确，但改动清单里应明说。

### 9.8 `engine_test.py` 适配要点

- 新签名下 `_Slot(reg, "firm", lambda: [], sim)` 的第 4 参变为 `get_simulator`，需传 `lambda: sim`；`_AllocationSlot(reg, lambda: None, sim)` 同理。
- 新增的「模块级注册测试」要真实 `Simulator`（需 db + config），现有测试只有 `_MockSimulator`，需另造 fixture 或复用 `simulator_test` 的造库方式。
- **决定**：直接从 `core/simulator_test.py` 复用造库助手——`engine_test.py` 顶部加 `from core.simulator_test import _make_temp_db, _make_temp_config`（可选再加 `_make_one_firm_one_hh_db`）。不复制、不抽 conftest，避免动 `simulator_test.py`。测试助手 import 测试模块是既定惯例，接受即可。

### 9.9 命名与行号小修

- `_Slot` 有两个：`core/_registry.py` 的注册表槽与 `core/engine.py` 的装饰器槽。§4.1 代码块应标注 `core/engine.py`，避免改错类。
- §4.5 行号：`_execute_allocation` 实为 `simulator.py:205-231`（文档写 205-219）。

### 9.10 example README 与 plan.md 的联动

- 宏函数搬走后，`examples/town/README.md`、`examples/plan/README.md` 里「在 `town.py`/`planned_economy.py` 的宏函数里加一行」的描述会指向不存在的函数位置，需同步更新。
- `docs/plan.md` 的 **B1/B2 恰在本次要搬的文件里**（`allocation.py`/`town.py`）。本重构**只搬不改语义**，B1/B2 另立条目处理，避免 agent 顺手改动导致验收漂移。

### 9.11 `readme.md` 的 `ese._simulator` 修复要给出具体替换

改动清单写「修正一处 `ese._simulator` 代码片段」，但**没说换成什么**。现 `readme.md:206` 在「§五 中央计划经济」的伪代码宏函数里：`targets = solve_io(A, cap, population=len(ese._simulator.state.households))`。重构后 `ese` 是模块、无 `_simulator`，直接替换成什么需要定死（该示例本来就是伪代码，`solve_io`/`estimate_tech_matrix` 均未定义，无需追求真实可跑）：

```python
# 3. (I−A) 迭代求解 → 各商品生产计划
targets = solve_io(
    A, cap, population=10
)  # 家庭数：从世界 DB 加载（公开实体访问入口见 docs/plan.md I6）
```

不要用 `ese.government.apply` 之类的弯道——拿不到 household 总数；也不要发明 `ese.households`（I6 未落地前没有这个公开接口）。`population=10` 字面量 + 注释即可。

---

## 十、函数级精确规格（防 AI 脑补）

> 第九节是「坑提示」，本节直接给出精确签名/代码，杜绝 AI 自行发挥。凡文档正文用 `...` 省略的地方，一律以本节为准。

### 10.1 致命陷阱：`from ese import X` 不绑定 `ese` 这个名字

`examples/town/strategies.py:3` 现有 `from ese import OrderSide`、`examples/town/allocation.py:5` 现有 `from ese import Good, MarketIntelligence, Order`、`examples/plan/strategies.py:3` 现有 `from ese import OrderSide`、`examples/plan/allocation.py:5` 现有 `from ese import Good, MarketIntelligence, Order`。

**`from ese import X` 执行了 `ese/__init__.py`，但不会在当前模块命名空间里创建 `ese` 这个名字。** 直接写 `@ese.firm` / `@ese.allocation` 会 `NameError: name 'ese' is not defined`。

这四个文件**都必须显式追加一行 `import ese`**（不能省略、不能指望已有的 `from ese import ...` 生效）。

### 10.2 四个模块级槽的精确构造（`core/engine.py` 模块尾部）

```python
_DEFAULT_ENGINE: Optional[Engine] = None  # 需 from typing import Optional


def _default_engine() -> Engine:
    if _DEFAULT_ENGINE is None:
        raise RuntimeError("未创建 Engine，请先实例化 Engine 后再运行")
    return _DEFAULT_ENGINE


_firm = _Slot(
    DEFAULT_REGISTRY,
    "firm",
    get_entities_fn=lambda: list(_default_engine()._simulator.state.firms.values()),
    get_simulator=lambda: _default_engine()._simulator,
)
_household = _Slot(
    DEFAULT_REGISTRY,
    "household",
    get_entities_fn=lambda: list(
        _default_engine()._simulator.state.households.values()
    ),
    get_simulator=lambda: _default_engine()._simulator,
)
_government = _Slot(
    DEFAULT_REGISTRY,
    "government",
    get_entities_fn=lambda: list(
        _default_engine()._simulator.state.governments.values()
    ),
    get_simulator=lambda: _default_engine()._simulator,
)
_allocation = _AllocationSlot(
    DEFAULT_REGISTRY,
    get_entities_fn=lambda: None,
    get_simulator=lambda: _default_engine()._simulator,
)
```

`_AllocationSlot.__init__` 精确签名（与基类第 4 参对齐，`get_simulator` 透传，虽 allocation 槽从不调 `apply`，但保持一致免踩坑）：

```python
class _AllocationSlot(_Slot):
    def __init__(self, registry, get_entities_fn, get_simulator):
        super().__init__(registry, "allocation", get_entities_fn, get_simulator)
```

注意：`core/engine.py` 顶部需**新增** `from core._registry import DEFAULT_REGISTRY, _StrategyRegistry`（原来只有 `_StrategyRegistry`）。

### 10.3 `ese/__init__.py` 精确导出

```python
from core.engine import Engine, _allocation, _firm, _government, _household
# ...其余原导入（entities / MarketIntelligence / WorldBuilder）不变...

firm = _firm
household = _household
government = _government
allocation = _allocation

__all__ = [
    # ...原名单不变...
    "firm",
    "household",
    "government",
    "allocation",
]
```

对外名字是公开的 `firm/household/government/allocation`（`@ese.firm` 用的就是它），不是下划线私有名。

### 10.4 `_DEFAULT_ENGINE` 的测试隔离

`_DEFAULT_ENGINE` 是模块级全局，`Engine` 类测试之间会互相污染。`core/engine.py` 加一个测试用 reset（与 `reset_default_registry()` 配套）：

```python
def reset_default_engine() -> None:
    global _DEFAULT_ENGINE
    _DEFAULT_ENGINE = None
```

测试 fixture 里 `reset_default_registry()` 与 `reset_default_engine()` 成对调用。

### 10.5 每个文件的 import 增删清单

| 文件 | 新增 import | 删除 import |
|---|---|---|
| `examples/town/strategies.py` | `import ese`；`from typing import Dict`、`from ese import Good, MarketIntelligence`（若保留宏函数类型注解） | 无 |
| `examples/town/allocation.py` | `import ese` | 无 |
| `examples/town/town.py` | 无 | `from typing import Dict`、`Good, MarketIntelligence`（`from ese import` 只剩 `Engine`）、`from strategies import ...`、`from allocation import ...` |
| `examples/plan/strategies.py` | `import ese`、`import numpy as np`、`from typing import Dict`、`from ese import Good, MarketIntelligence`、`from leontief import A, SECTORS, GOOD_IDS, POPULATION, PER_CAPITA, compute_targets` | 无（`from ese import OrderSide`、`from leontief import V` 保留） |
| `examples/plan/allocation.py` | `import ese` | 无 |
| `examples/plan/planned_economy.py` | 无 | `import numpy as np`、`from typing import Dict`、`Good, MarketIntelligence`、`from leontief import ...`、`from strategies import ...`、`from allocation import ...` |

### 10.6 宏函数搬移的精确边界

- **town**：从 `town.py` 搬 `firm_macro`/`hh_macro`/`gov_macro`（共 3 个）进 `strategies.py`；`gov_macro` 原为 `pass`，搬入后保留 `pass`。`farm_behavior`/`workshop_behavior`/`household_behavior` **本来就在** `strategies.py`，不动。
- **plan**：从 `planned_economy.py` 搬 `plan_macro`/`hh_macro`/`gov_macro`（共 3 个）进 `strategies.py`；`survey`/`execute`/`household_consume`/`adjust_tax` **本来就在** `strategies.py`，不动。
- 搬移**保留宏函数签名与类型注解原样**：`def firm_macro(mi: MarketIntelligence, goods: Dict[int, Good], market)` 三参数 `(mi, goods, market)` 不变；仅把 `@ese.firm` 装饰器一并搬过去。
- `plan_macro` 里的 `ese.firm.apply(label, survey)` 依赖 `apply()` 返回结果列表（`sum(r["capacity"] ...)`），重构后 `apply` 仍返回 `results`，此模式不受影响——不要改成不返回。

### 10.7 入口文件最终形态

`examples/town/town.py`（`planned_economy.py` 结构相同，仅 `n_ticks`/`prefix`/db 路径不同）：

```python
import os
import sys

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
# ↑ 包改造（docs/packaging.md）完成前保留；完成后删除

from ese import Engine

import strategies  # noqa: F401 —— import 即注册
import allocation  # noqa: F401

engine = Engine(
    "config/default.yaml",
    "examples/town/town_world.db",
    output_dir="./examples/town/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=50), prefix="town")
```
