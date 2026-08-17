> 最近更新：2026-08-18

# 执行计划：packaging 包改造 → registry 重构

> 目标：按 `docs/packaging.md` → `docs/registry-refactor.md` 的顺序落地两次改造。
> 本文把工作拆成批次，**每批 = 一个 AI session 的容量**。批次划分标准：单批 ≤ 4 个文件深度耦合改动、每批有一个**可独立验证**的完成标准、允许跨批的「示例暂时跑不起来」中间态（但 pytest 必须每批全绿）。

---

## 执行规则（开工前先读）

1. **打勾制度**：每个任务都是 `- [ ]` 复选框。AI 完成一个任务并验证通过后，把 `[ ]` 改成 `[x]` 打勾。**没做、或做了但验证没过，一律不许打勾。**
2. **每批收尾必做测试任务**：每个批次的最后一个部分是「测试任务」，是**强制项**。本批所有任务做完后，必须把测试任务逐条跑完、全部达到标注的「期望结果」，本批才算完成，才能进入下一批。测试不过 = 本批未完成，返回修改任务直到通过。
3. **改完文件必须重跑测试**：任何时候改了本批文件，都要把本批的测试任务重新跑一遍，确认结果没变，才能继续。
4. **git 由用户执行**：本计划**不包含任何 git 命令**。AI 不做 add/commit/checkout/回滚；需要提交或回滚时，报告给用户，由用户手动执行。
5. **每批只动本批文件**：批次 1-2 不动示例业务逻辑；批次 3 不动示例；批次 4/5 不动 `ese/core`。批次 3 之后、批次 4 之前示例跑不起来是**预期中间态**，只看 pytest，不要顺手去改示例。
6. **测试命令全部用 `uv run`**，在仓库根目录（`D:\Mywork\ese`）执行。

---

## 批次总览

| 批次 | 内容 | 依赖 | 验证锚点 | 量级 |
|---|---|---|---|---|
| 0 | 基线冻结 | — | 基线 CSV 落盘 | 小 |
| 1 | packaging：core 收编（移目录 + 换 import + pyproject） | 0 | `uv run pytest ese/core -q` = 184 passed | 大（机械） |
| 2 | packaging：删 sys.path hack，示例无 hack 可跑 | 1 | 两示例 CSV 与基线一致 | 小 |
| 3 | registry 核心：注册表单例 + 模块级槽 + 默认引擎 | 1 | `uv run pytest ese/core -q` 全绿（示例挂是预期） | 中（最险） |
| 4 | town 示例改装饰器写法 | 3 | `town.py` CSV 与基线一致 | 中 |
| 5 | plan 示例改装饰器写法 | 3 | `planned_economy.py` CSV 与基线一致 | 中 |
| 6 | 文档：design.md + plan.md | 3 | grep `_simulator` / `self._sim` 零残留 | 小 |
| 7 | 文档：readme.md + 示例 README ×2 + 全库收尾 | 6 | 无 stale 引用 | 小 |
| 8 | 总验收 | 全部 | 验收标准全过 | 小 |

---

## 批次 0：基线冻结

**读**：无（本批不需要 spec）。

**任务**

- [x] 1. 跑两个示例各一次，产出基线输出：
  ```bash
  uv run python examples/town/generate_town.py
  uv run python examples/town/town.py
  uv run python examples/plan/generate_planned_world.py
  uv run python examples/plan/planned_economy.py
  ```
- [x] 2. 把结果复制到基线目录（后续批次用文件哈希做「结果一致」对照）：
  ```powershell
  New-Item -ItemType Directory -Force -Path docs/baseline | Out-Null
  Copy-Item examples/town/results/town_results.csv docs/baseline/town.csv
  Copy-Item examples/plan/results/planned_economy_results.csv docs/baseline/plan.csv
  ```
- [x] 3. 记录当前依赖版本快照（批1 `uv sync` 后须与此一致，防止换版漂移）：
  ```powershell
  uv pip list --format=freeze | Out-File docs/baseline/deps.txt
  ```
**测试任务（本批收尾必做）**

- [x] T0-1. `uv run pytest core -q`
  - 期望：`184 passed in ~3s`（作为后续批次的对照基准，**184 是当前基线数**）。
- [x] T0-2. 核对基线文件存在且非空：
  ```powershell
  Get-Item docs/baseline/town.csv, docs/baseline/plan.csv | Select-Object Name, Length
  ```
  - 期望：两个文件都存在，`Length > 0`。

---

## 批次 1：packaging —— core 收编（机械层）

**读**：`docs/packaging.md` §二、§三.1-3.5、§四、§五。

**任务**

- [x] 1. 移动目录：`core/` → `ese/core/`（含 `core/__init__.py` 空文件）。
- [x] 2. 全量替换内部 import：`from core.X import ...` → `from ese.core.X import ...`。
  - 用 `Get-ChildItem ese -Recurse -Filter *.py | Select-String -Pattern "from core\.|import core" | Select-Object -ExpandProperty Path -Unique` 枚举**所有**命中文件后再逐文件替换，别靠记忆。（`core` 已移入 `ese/core`，枚举范围只需 `ese`）
  - 覆盖两类：实现模块 + `ese/core/*_test.py`。
  - 特别注意函数内**惰性 import**：`entities.py:227`（`from core.ledger import TradeHistory`）、`simulator_test.py` 内 762/786/787/988 起共 11 处 `from core._registry ...`。
  - `ese/__init__.py` 的四处 `from core.X` 一并改。
- [x] 3. 新增 `pyproject.toml`（内容照 `docs/packaging.md` §3.5，`packages = ["ese"]`）。
- [x] 4. `uv sync`（生成 `uv.lock` + editable 安装 `ese`）。
  - 若 `uv sync` 解析到与批0快照 `docs/baseline/deps.txt` 不一致的版本（numpy/pandas 等升级），**必须重跑批0的示例任务重冻结基线 CSV**，否则后续哈希对照必挂。可先 `uv sync` 后执行批1 T1-4 校验版本再决定。

**不做**：删 `sys.path.insert`（批次 2）；删 `examples/town/__init__.py`（批次 2）；动任何业务逻辑或签名。

**测试任务（本批收尾必做）**

- [x] T1-1. `uv run pytest ese/core -q`
  - 期望：`184 passed in ~3s`，0 failed，用例数 = 批次 0 记录的 184（只换路径，不增不减）。
- [x] T1-2. `uv run python -c "import ese; print(ese.Engine)"`
  - 期望：打印出 Engine 类（形如 `<class 'ese.core.engine.Engine'>`），无 ImportError。
- [x] T1-3. 目录结构核对：
  ```powershell
  Write-Output ("core exists: " + (Test-Path core))
  Write-Output ("ese/core exists: " + (Test-Path ese/core))
  ```
  - 期望：`core exists: False`，`ese/core exists: True`。
- [x] T1-4. 依赖版本与批0快照一致：
  ```powershell
  foreach ($pkg in @("numpy","pandas","pyyaml","matplotlib")) {
    $now = (uv pip list --format=freeze | Select-String "^$pkg==").Line
    $old = (Select-String -Path docs/baseline/deps.txt -Pattern "^$pkg==").Line
    if ($now -ne $old) { "$pkg CHANGED: $old -> $now" }
  }
  ```
  - 期望：四个包都无输出（版本没变）。若有 `CHANGED`：说明 `uv sync` 换了运行时依赖版本，**先重跑批0示例任务重冻结基线**，再继续批2；不要直接进批2。（`uv sync` 新增的 `ruff` 等 dev 依赖属预期，不在此列。）

> 注意：批1任务 1→4 之间 `pytest`/`import ese` 处于中间态、必然红或 ImportError，这是**预期**；按顺序一口气做完 1-4 再跑本批测试任务，不要在中间步骤停下来验证。

---

## 批次 2：packaging —— 删 sys.path hack

**读**：`docs/packaging.md` §3.6、§四。

**任务**

- [x] 1. 删四个文件的 `sys.path.insert(...)` 块：`examples/town/town.py`、`examples/town/generate_town.py`、`examples/plan/planned_economy.py`、`examples/plan/generate_planned_world.py`。
- [x] 2. 删 `examples/town/__init__.py`（空文件，让 `examples` 不再被当包）。
- [x] 3. 删除 `requirements.txt`（pyproject 是单一事实来源，见 packaging.md §3.5）。

**测试任务（本批收尾必做）**

- [x] T2-1. `uv run pytest ese/core -q`
  - 期望：`184 passed in ~3s`，0 failed。
- [x] T2-2. 跑全部四个示例脚本（从仓库根目录，**无 sys.path hack**）：
  ```bash
  uv run python examples/town/generate_town.py
  uv run python examples/town/town.py
  uv run python examples/plan/generate_planned_world.py
  uv run python examples/plan/planned_economy.py
  ```
  - 期望：四个都正常结束，退出码 0；`town.py` 打印 `Saved examples/town/results/town_results.csv ...`，`planned_economy.py` 打印 `Saved examples/plan/results/planned_economy_results.csv ...`。
- [x] T2-3. CSV 与基线一致：
  ```powershell
  $h1 = (Get-FileHash docs/baseline/town.csv -Algorithm SHA256).Hash
  $h2 = (Get-FileHash examples/town/results/town_results.csv -Algorithm SHA256).Hash
  if ($h1 -eq $h2) { "TOWN MATCH" } else { "TOWN DIFF" }
  $h3 = (Get-FileHash docs/baseline/plan.csv -Algorithm SHA256).Hash
  $h4 = (Get-FileHash examples/plan/results/planned_economy_results.csv -Algorithm SHA256).Hash
  if ($h3 -eq $h4) { "PLAN MATCH" } else { "PLAN DIFF" }
  ```
  - 期望：输出 `TOWN MATCH` 和 `PLAN MATCH`。（若出现 DIFF：先确认是否是同一台机器同一 Python 环境的浮点抖动；若是，报告用户并改用「宏观指标数值 diff」方式，不要私自改基线。）

---

## 批次 3：registry 核心改造（最险）

**读**：`docs/registry-refactor.md` 全文，重点是 §三（目标体验）、§四（设计）、§9.2-9.4、§9.7-9.9、§10.2-10.4。所有 `core/...` 路径按 `ese/core/...` 理解。

**任务（4 个文件，一次 session 内完成）**

- [ ] 1. `ese/core/_registry.py`：加 `DEFAULT_REGISTRY = _StrategyRegistry()` 单例；加 `reset_default_registry()`（**原地重建** `_slots`/`_pricing`，禁止重绑全局名；实现里 `_Slot` 指 `_registry._Slot`，见 §9.2）。
- [ ] 2. `ese/core/engine.py`：
  - [ ] 2a. `_Slot` 第 4 参 `simulator` → `get_simulator`，`apply()` 正文按 §9.4 完整改写（`sim = self._get_simulator()`）。
  - [ ] 2b. `_AllocationSlot` 同步改 `get_simulator` 透传（§9.3）。
  - [ ] 2c. 类定义之后加 `_DEFAULT_ENGINE` / `_default_engine()` / `reset_default_engine()` / 四个模块级槽（§10.2、§10.4、§9.7 顺序）。
  - [ ] 2d. `Engine.__init__` 精简：不再建 `_StrategyRegistry`、不再建四个实例槽，`global _DEFAULT_ENGINE; _DEFAULT_ENGINE = self`（§4.4）。
  - [ ] 2e. 顶部 import 加 `DEFAULT_REGISTRY`、`Optional`。
- [ ] 3. `ese/__init__.py`：从 `ese.core.engine` import 四个私有槽并导出公开名 `firm/household/government/allocation`（§10.3）。
- [ ] 4. `ese/core/engine_test.py`：
  - [ ] 4a. 现有 `_Slot(reg, "firm", lambda: [], sim)` 第 4 参改 `lambda: sim`；`_AllocationSlot(reg, lambda: None, sim)` 同理（§9.8）。
  - [ ] 4b. 新增模块级注册测试：fixture 里成对调 `reset_default_registry()` + `reset_default_engine()`；真实 `Simulator` 用 `from ese.core.simulator_test import _make_temp_db, _make_temp_config`（§9.8 决定）。

**不做**：改示例文件（批次 4/5 再做）；改 `ese/core/simulator.py`。

**测试任务（本批收尾必做）**

- [ ] T3-1. `uv run pytest ese/core -q`
  - 期望：全绿，`184 + N passed`（N = 新增模块级注册测试数），0 failed。
- [ ] T3-2. `uv run python -c "import ese; print(ese.firm, ese.household, ese.government, ese.allocation)"`
  - 期望：打印 4 个对象（`core.engine._Slot` / `core.engine._AllocationSlot` 实例），无 AttributeError。
- [ ] T3-3. **不跑示例修**（预期挂）。确认预期中间态：`uv run python examples/town/town.py`
  - 期望：以非 0 退出码失败，报 `AttributeError: 'Engine' object has no attribute 'firm'`（`town.py` 里 `@ese.firm` 落在无槽的 Engine 实例上）。**记录即可，不修**——批次 4 会改掉它。

---

## 批次 4：town 示例改装饰器写法

**读**：`docs/registry-refactor.md` §10.1、§10.5、§10.6、§10.7、§三（strategies.py/allocation.py 目标形态）。

**任务（3 个文件）**

- [ ] 1. `examples/town/strategies.py`：加 `import ese`、`from typing import Dict`、`from ese import Good, MarketIntelligence`（保留 `OrderSide`）；把 `firm_macro`/`hh_macro`/`gov_macro` 从 `town.py` 搬入，签名与类型注解原样保留，`@ese.firm`/`@ese.household`/`@ese.government` 装饰器一并搬入（§10.6 town 侧；`gov_macro` 保留 `pass`）。
- [ ] 2. `examples/town/allocation.py`：加 `import ese`；给 `town_allocation` 加 `@ese.allocation`、给 `mid_pricing` 加 `@ese.allocation.pricing`。
- [ ] 3. `examples/town/town.py`：精简为 §10.7 最终形态（import 策略模块 + 建 Engine + 跑；`sys.path.insert` 已删，不要加回来）。

**测试任务（本批收尾必做）**

- [ ] T4-1. `uv run pytest ese/core -q`
  - 期望：与批次 3 同数全绿（`184 + N passed`），0 failed。
- [ ] T4-2. `uv run python examples/town/town.py`
  - 期望：正常结束，退出码 0，打印 `Saved examples/town/results/town_results.csv ...`，无 NameError/AttributeError。
- [ ] T4-3. CSV 与基线一致：
  ```powershell
  $h1 = (Get-FileHash docs/baseline/town.csv -Algorithm SHA256).Hash
  $h2 = (Get-FileHash examples/town/results/town_results.csv -Algorithm SHA256).Hash
  if ($h1 -eq $h2) { "TOWN MATCH" } else { "TOWN DIFF" }
  ```
  - 期望：`TOWN MATCH`。
- [ ] T4-4. 入口文件无装饰器残留：
  ```powershell
  Select-String -Path examples/town/town.py -Pattern "@ese\.|ese\.allocation"
  ```
  - 期望：零命中（无输出）。

---

## 批次 5：plan 示例改装饰器写法

**读**：`docs/registry-refactor.md` §9.5、§10.1、§10.5、§10.6、§10.7、§三。

**任务（3 个文件）**

- [ ] 1. `examples/plan/strategies.py`：加 `import ese`、`import numpy as np`、`from typing import Dict`、`from ese import Good, MarketIntelligence`、`from leontief import A, SECTORS, GOOD_IDS, POPULATION, PER_CAPITA, compute_targets`（保留 `OrderSide`、`V`，§10.5 表）；把 `plan_macro`/`hh_macro`/`gov_macro` 从 `planned_economy.py` 搬入并加装饰器（§10.6 plan 侧）。
- [ ] 2. `examples/plan/allocation.py`：加 `import ese`；给 `planned_allocation` 加 `@ese.allocation`、给 `labor_value_pricing` 加 `@ese.allocation.pricing`。
- [ ] 3. `examples/plan/planned_economy.py`：精简为 §10.7 形态（`n_ticks=24`、`prefix="planned_economy"`、db 路径 `examples/plan/planned_world.db`）。

**注意**：`plan_macro` 里 `ese.firm.apply(label, survey)` 依赖 `apply()` 返回结果列表做 `sum(r["capacity"] ...)`，**不要**把 `apply` 改成不返回（§10.6）。

**测试任务（本批收尾必做）**

- [ ] T5-1. `uv run pytest ese/core -q`
  - 期望：与批次 3 同数全绿（`184 + N passed`），0 failed。
- [ ] T5-2. `uv run python examples/plan/planned_economy.py`
  - 期望：正常结束，退出码 0，打印 `Saved examples/plan/results/planned_economy_results.csv ...`，无 NameError/AttributeError。
- [ ] T5-3. CSV 与基线一致：
  ```powershell
  $h1 = (Get-FileHash docs/baseline/plan.csv -Algorithm SHA256).Hash
  $h2 = (Get-FileHash examples/plan/results/planned_economy_results.csv -Algorithm SHA256).Hash
  if ($h1 -eq $h2) { "PLAN MATCH" } else { "PLAN DIFF" }
  ```
  - 期望：`PLAN MATCH`。
- [ ] T5-4. 入口文件无装饰器残留：
  ```powershell
  Select-String -Path examples/plan/planned_economy.py -Pattern "@ese\.|ese\.allocation"
  ```
  - 期望：零命中（无输出）。

---

## 批次 6：文档同步 design.md + plan.md

**读**：`docs/registry-refactor.md` §9.6。

**任务**

- [ ] 1. `docs/design.md`：
  - [ ] 1a. §4.1 宏函数示例（现 :576 的 `ese._simulator`）改为模块级槽的写法。
  - [ ] 1b. §4.1 `apply()` 机制代码块（现 :583-600）`self._sim.X` → `self._get_simulator()`（grep `self._sim\b` 清干净）。
  - [ ] 1c. §5（Engine）、§6（_Slot / _AllocationSlot）、§7（_registry）同步为模块级设计：`DEFAULT_REGISTRY` 单例、`_get_simulator`、`_DEFAULT_ENGINE`、`Engine` 无槽。
- [ ] 2. `docs/plan.md`：
  - [ ] 2a. **I6 重写**（不是删除）：行号引用修正；示例改为无 `_simulator` 的拿 government 途径（建议 `ese.government.apply("default", fn)` 内拿实体，或另立「公共实体访问入口」条目）。
  - [ ] 2b. B1/B2 条目**保持语义不动**，仅确认与本次搬移无关（§9.10）。

**测试任务（本批收尾必做）**

- [ ] T6-1. `Select-String -Path docs/design.md, docs/plan.md -Pattern "_simulator|self\._sim"`
  - 期望：零命中（无输出）。
- [ ] T6-2. `Select-String -Path docs/plan.md -Pattern "design\.md:567"`
  - 期望：零命中（无输出，行号引用已修正）。

---

## 批次 7：文档同步 readme.md + 示例 README + 全库收尾

**读**：`docs/registry-refactor.md` §9.10、§9.11。

**任务**

- [ ] 1. `readme.md:206`：`population=len(ese._simulator.state.households)` 替换为 §9.11 指定写法（`population=10` + 注释指向 I6）。
- [ ] 2. `examples/town/README.md` §7.2、`examples/plan/README.md` §4.1/§5/§7：把「在 `town.py`/`planned_economy.py` 的宏函数里加一行」的指引改为指向 `strategies.py`（§9.10）。

**测试任务（本批收尾必做）**

- [ ] T7-1. 全库 stale 引用扫描：
  ```powershell
  Get-ChildItem -Recurse -File -Include *.py,*.md | Where-Object { $_.FullName -notmatch 'docs\\baseline|results' } | Select-String -Pattern "_simulator|self\._sim|ese\._registry"
  Get-ChildItem -Recurse -File -Filter *.py | Select-String -Pattern "from core\.|import core"
  ```
  - 期望：两条都零命中（无输出）。
- [ ] T7-2. 装饰器落点核对：
  ```powershell
  Get-ChildItem examples -Recurse -File -Filter *.py | Select-String -Pattern "@ese\.(firm|household|government|allocation)"
  ```
  - 期望：只命中 `examples/town/strategies.py`、`examples/town/allocation.py`、`examples/plan/strategies.py`、`examples/plan/allocation.py` 这四个文件；**不命中**任何入口文件。

---

## 批次 8：总验收

**读**：`docs/registry-refactor.md` §七。

**任务**

- [ ] 1. 跑一遍完整验收清单：
  ```bash
  uv run pytest ese/core -q
  uv run python examples/town/generate_town.py
  uv run python examples/town/town.py
  uv run python examples/plan/generate_planned_world.py
  uv run python examples/plan/planned_economy.py
  ```
- [ ] 2. 结果与基线比对：
  ```powershell
  $h1 = (Get-FileHash docs/baseline/town.csv -Algorithm SHA256).Hash
  $h2 = (Get-FileHash examples/town/results/town_results.csv -Algorithm SHA256).Hash
  if ($h1 -eq $h2) { "TOWN MATCH" } else { "TOWN DIFF" }
  $h3 = (Get-FileHash docs/baseline/plan.csv -Algorithm SHA256).Hash
  $h4 = (Get-FileHash examples/plan/results/planned_economy_results.csv -Algorithm SHA256).Hash
  if ($h3 -eq $h4) { "PLAN MATCH" } else { "PLAN DIFF" }
  ```
- [ ] 3. 静态检查（可选，若 ruff 报**既有**问题不属本次范围，只记录不动）：
  ```bash
  uv run ruff check ese examples
  ```

**测试任务（本批收尾必做）**

- [ ] T8-1. `uv run pytest ese/core -q`
  - 期望：`184 + N passed`（与批次 3-5 一致），0 failed。
- [ ] T8-2. 上一步哈希比对输出
  - 期望：`TOWN MATCH` 与 `PLAN MATCH`。
- [ ] T8-3. 对照 `docs/registry-refactor.md` §七验收标准逐条核对：
  1. `@ese.firm`/`@ese.household`/`@ese.government`/`@ese.allocation`/`@ese.allocation.pricing` 在任意模块可用，无需 Engine 实例（两个示例已证明）。
  2. 两个示例入口文件不再出现任何 `@ese.*` 装饰器或 `ese.allocation(...)` 调用。
  3. 结果与基线一致（哈希比对 = MATCH）。
  4. `pytest ese/core -q` 全绿。
  - 期望：四条全过；有任一不过，回到对应批次修，**不要在本批打勾蒙混**。

---

## 跨批次注意

- **批次 3 后、批次 4 前**：两个示例跑不起来，是**预期中间态**。验证标准只看 `uv run pytest ese/core -q`。不要为了"让示例活着"顺手改示例。
- **每批只动本批文件**。批次 1-2 不动示例业务逻辑；批次 3 不动示例；批次 4/5 不动 `ese/core`。
- **git 不做**：所有 commit / 回滚由用户手动执行。做炸了，停止并报告用户（描述现象 + 本批改过的文件清单），等用户处理。
- **不做的事**：不做 Engine 实例槽别名、不做 `Engine(registry=...)` 逃生舱、不做兼容垫片（registry-refactor.md §八）。B1/B2 bug 修复是独立任务，不在本计划内。
