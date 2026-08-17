> 最近更新：2026-08-18

# 包改造：`core` 收编进 `ese`（单顶层包 + 可安装）

> 目标：消灭「`ese` + `core` 两个顶层包」的别扭布局，把 `core` 移为 `ese` 的子包 `ese/core/`，让 `ese` 成为唯一顶层包；同时补 `pyproject.toml` 支持 `uv sync` 的 editable 安装，从而删掉示例里的 `sys.path.insert` hack。
> 结论：纯机械的 import 路径替换，不改任何业务逻辑，不改任何函数签名。先于 registry-refactor 执行。

---

## 一、现状与问题

当前仓库有两个顶层 Python 包：

```
ese/            # 纯门面：只做 re-export，把 core 里的对象集中导出
├── __init__.py # from core.engine import Engine；from core.entities import ... 等
core/           # 真正的实现：数据层 / 结算 / 模拟器 / 引擎全在这
├── entities.py / clearing_house.py / data_layer.py / engine.py / simulator.py ...
```

问题：

1. **`core` 语义上从属于 `ese`，却被放在平行的顶层。** 用户 `import ese` 拿到的实体类、`Engine` 实际全在 `core` 里，`ese` 只是个搬运工。
2. **`core` 这个名字太通用。** 一旦做成可安装包，`core` 会被装进 `site-packages` 成为全局顶级名，极易与其它库的 `core` 撞名。
3. **无法作为第三方包安装。** 无 `pyproject.toml`，`ese` 不是可安装包；示例靠文件开头的 `sys.path.insert(...)` 才能 `from ese import ...`（`town.py:4-6`、`planned_economy.py:4-6`、两个 `generate_*.py`）。

`core` 内还隐含多层职责（`data_layer.py` 集成 sqlite、`simulator.py` 主循环、`engine.py` 用户入口等）。本次**只做收编**，不做分层拆分；分层拆分是收编之后可选的后续演进（见 §六）。

---

## 二、方案

1. 把 `core/` 整个目录移入 `ese/`，成为 `ese/core/`（`core/__init__.py` 是空文件，一并移过去）。
2. 全量替换内部 import 前缀：`from core.X import ...` → `from ese.core.X import ...`。
3. `ese/__init__.py` 的四处 `from core.X` 同步改为 `from ese.core.X`。
4. 测试文件随之移动到 `ese/core/*_test.py`，import 同样替换；pytest 调用路径从 `core` 改为 `ese/core`。
5. 示例文件（`examples/**`）**无需改动**——它们本来就 `from ese import ...`，走门面，门面内部怎么变它们无感。
6. 新增 `pyproject.toml`，声明单一顶层包 `ese`；`uv sync` 以 editable 方式安装后，删除示例里的 `sys.path.insert` hack。

### 决策：内部用绝对 import 还是相对 import？

- **本次用绝对 `from ese.core.X import ...`**，与现有代码风格（现在就是绝对 `from core.X`）一致，diff 最小、最机械、最不易出错。
- 相对 import（`from .entities import ...`）留到「未来把 `ese.core` 按数据层/结算层/引擎层再拆」时再引入——那才是相对 import 真正发挥价值的场景。

---

## 三、改动清单

### 3.1 目录移动

```
core/  →  ese/core/
```

移动后 `ese/core/__init__.py` 保持空文件。

### 3.2 内部模块 import 替换（`from core.X` → `from ese.core.X`）

| 文件 | 涉及 import |
|---|---|
| `ese/core/clearing_house.py` | `entities`、`ledger` |
| `ese/core/data_layer.py` | `entities` |
| `ese/core/entities.py` | `ledger`（注意：`_get_trade_history()` 里的**惰性** import，`entities.py:227`） |
| `ese/core/engine.py` | `_registry`、`entities`、`simulator` |
| `ese/core/ledger.py` | `entities` |
| `ese/core/market_intelligence.py` | `entities`、`ledger`、`noise`、`reporter` |
| `ese/core/reporter.py` | `entities` |
| `ese/core/simulator.py` | `clearing_house`、`data_layer`、`entities`、`market_intelligence`、`noise`、`reporter` |

### 3.3 门面 `ese/__init__.py`

`from core.engine / core.entities / core.market_intelligence / core.data_layer` 四处前缀改为 `ese.core`。导出名单（`Engine`、各实体类、`MarketIntelligence`、`WorldBuilder`）不变。

### 3.4 测试文件（随目录一起移动）

测试文件从 `core/*_test.py` 移动到 `ese/core/*_test.py`，import 同样替换：

| 文件 | 涉及 import |
|---|---|
| `clearing_house_test.py` | `clearing_house`、`entities`、`ledger` |
| `data_layer_test.py` | `data_layer`、`entities` |
| `engine_test.py` | `_registry`、`entities`、`data_layer`、`engine` |
| `entities_test.py` | `entities`（×2）、`data_layer` |
| `ledger_test.py` | `ledger`、`entities` |
| `noise_test.py` | `noise` |
| `reporter_test.py` | `reporter`、`entities`、`ledger` |
| `simulator_test.py` | `clearing_house`、`data_layer`、`entities`、`ledger`、`noise`、`simulator`、`market_intelligence`（×2）、`_registry`（×11，函数内 import） |

### 3.5 新增 `pyproject.toml`

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "ese"
version = "0.1.0"
description = "Economic Simulation Engine"
requires-python = ">=3.11"
dependencies = [
    "numpy",
    "pandas",
    "pyyaml",
    "matplotlib",
]

[dependency-groups]
dev = ["pytest", "ruff"]

[tool.hatch.build.targets.wheel]
packages = ["ese"]
```

要点：

- `packages = ["ese"]` **显式只打包 `ese`**，避免把 `examples` 误收进发行物。
- 顺手删掉 `examples/town/__init__.py`（当前为空文件，会让 `examples.town` 被误当成包）。`examples/plan` 本就没有 `__init__.py`，示例是脚本而非包，两边应保持一致。
- 依赖与现有 `requirements.txt` 一致。`pyproject.toml` 落地后，`requirements.txt` 可删或保留作参考（建议删，单一事实来源）。
- `requires-python >= 3.11` 是因为 `entities.py` 用了 `from enum import StrEnum`（3.11+）。若目标解释器版本更低，需改为自定义 `str, Enum` 子类。

### 3.6 删除示例里的 `sys.path.insert` hack

`examples/town/town.py`、`examples/town/generate_town.py`、`examples/plan/planned_economy.py`、`examples/plan/generate_planned_world.py` 四个文件开头的 `sys.path.insert(...)` 删除，并删除 `examples/town/__init__.py`（空文件）。

前提：`uv sync` 已完成 editable 安装。之后 `uv run python examples/town/town.py` 时，`ese` 已装在项目 venv 里，`from ese import ...` 直接可用。

---

## 四、验证

```bash
uv sync                                      # 生成 uv.lock 并 editable 安装 ese
uv run pytest ese/core -q                    # 全绿（原 `core` 路径改为 `ese/core`）
uv run python examples/town/generate_town.py
uv run python examples/town/town.py          # 无 sys.path hack 也能跑，出 CSV + PNG
uv run python examples/plan/generate_planned_world.py
uv run python examples/plan/planned_economy.py
```

验收标准：

1. `python -c "import ese; from ese.core.entities import Order; print(ese.Engine, Order)"` 能跑通（装到 venv 后处处可 import，不依赖 CWD）。
2. `pytest ese/core -q` 全绿，测试数量与改造前一致。
3. 两个示例正常出 CSV + PNG，宏观指标与改造前一致（本次不涉及业务逻辑，纯路径替换）。
4. 仓库根目录不再有顶层 `core/` 目录。

---

## 五、已知限制（本次不做）

- **`config/default.yaml` 不是包数据。** 示例通过相对路径 `"config/default.yaml"` 从 CWD 读取（`simulator.py` 的 `_load_config` 也是按传入路径读文件），不会随包分发。第三方使用者在仓库外运行时需自行提供 config 路径。是否把 config 打包为资源，留待后续。
- **分层拆分不在本次范围。** `ese/core` 内部仍是平铺文件（数据层、结算、模拟器、引擎同层）。收编完成后，下一步可按 `ese/core/data`、`ese/core/clearing`、`ese/core/engine` 等子包演进，届时再改用相对 import。

---

## 六、与 registry-refactor 的先后关系

1. **先做本包改造**，因为它是最机械、波及面最广（~45 处 import + 目录移动）的一步，做完给后续打好地基。
2. `registry-refactor.md` 里所有 `core/engine.py`、`core/_registry.py`、`ese/__init__.py`、`core/engine_test.py` 的路径，届时都按 `ese/core/...` 新布局理解；refactor 执行时文档会同步这些路径。
3. 两个改造「验证结果一致」的基准不同：本包改造的基准是**当前（改造前）**的两示例输出；refactor 的基准是本包改造完成后的输出。不要混在同一提交里做。

---

## 七、不做的事（显式排除）

- ❌ 发布到 PyPI（与可安装化无关，editable 安装即可本地使用）
- ❌ 把 `core` 拍平进 `ese/`（`ese/engine.py` 这种）——那是另一套方案，改动更大，暂不采用
- ❌ 分层拆分（数据层/结算层/引擎层分子包）
- ❌ config 打包为包数据
- ❌ 改任何业务逻辑或函数签名
