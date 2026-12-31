# 用 Loader 声明世界

[使用文档](README.md) · [运行模拟](SPEC.md) · [API 速查](api.md) · [四套模板的经济分析](../../research/loader/README.md)

[批量生成](#批量生成与抽样) · [模板与名册](#模板名册和离线追加) · [预览](#产业检查与预览) · [官方模板](#小型社会) · [产业求解](#从需求求产出并配置企业) · [分析与图表](#通用经济分析)

在仓库根目录用 `uv run python` 顺序执行。首段建立钢厂世界，第二段复用它。其余各节可单独执行。末节导出到本地 `reports/M7/`。用 `uv run python tools/check_docs.py --examples ese/docs/loader.md` 可在临时目录验证整篇。

## 手工声明和文件往返

`World` 接收实际值。金额、工资和商品数量到写入时才按精度取整，恰好居中取偶。直接构造字典时仍传存储整数。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from driver.tick_runner import TickRunner
from ese.loader import World

draft = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi={"钢": "1.25"})
draft.bank(money=0, stock={})
draft.government(money=0, stock={})
steel = draft.good("钢", delivery=1)
draft.recipe({}, {steel: 1}, workers=1, duration=2)
homes = draft.households(100, people_per_household=3, money=500)
draft.enterprise("钢厂", products=[steel], money=800, wage=10, stock={steel: 5})
assert draft.validate().ok
built = draft.build()
assert built.world.household(3) == (3, 50000)
assert built.actual.deposit(3) == 500 and built.actual.holding(103, 2) == 5
assert built.actual.wage(103) == 10 and built.actual.price(2) == 1.25
assert built.batches[0].ids == range(3, 103)
with TemporaryDirectory() as folder:
    file = draft.export(Path(folder) / "initial.bin")
    restored = World.load(file).build()
    assert restored.fingerprint == built.fingerprint
    sim = TickRunner(restored.world, {"market": lambda: ([], [], [])}, mode="market", runtime="hot")
    sim.step()
homes[0].set(money=600)
assert draft.build().world.household(3) == (3, 60000)
assert built.world.household(3) == (3, 50000)
```

重复构建同一版返回同一结果。`validate()` 不展开主体，错误可从 `ValidationError.report.errors` 读取。加载的初始世界可直接运行或另存，不含名称。导出默认禁止覆盖，`overwrite=True` 也不能覆盖加载来源及其别名。`last_export.durable` 为假时，系统已完成原子替换，但无法保证目录变更在断电后保留。

`draft.estimate().items` 分列构建、启动、磁盘和无法预估的运行增量。达到 `warning_bytes` 时，构建、导出、加载和启动分别复核。无交互渠道时默认取消。可在对应调用单独传 `confirm_large=True`，预警保留在结果或 `last_report.warnings` 中。直接用 `TickRunner({"path": ...}, strategies, mode="market", runtime="hot")` 时，`confirm_load` 只确认加载，`confirm_large` 只确认启动。

## 批量生成与抽样

沿用上面的 `draft` 和商品引用。下例每家企业从可生产商品中无放回选一种。资金和库存共用一次规模抽样，前十家覆盖工资，其他企业的随机序列不变。

```python
from ese.loader import choice, ref, sample, uniform

firms = draft.enterprises(
    1_000, key="mills", products=sample(1, [steel]),
    variables={"size": choice([1, 10], weights=[9, 1])},
    wage=uniform(80, 120), money=10_000 * ref("size"),
    stock_per_product=100 * ref("size"), bounds={"wage": (85, 120)},
)
firms[:10].set(wage=120)
generated = draft.build()
first = generated.batches[-1][0]
assert generated.world.enterprise(first) == ([2], 12_000)
for warning in generated.report.warnings:
    print(warning.batch_key, warning.batch_index, warning.field_path, warning.count)
```

- `uniform(a, b)` 用于人口时在闭区间内抽整数。连续量还可用 `normal(mu, sigma)` 和 `lognormal(mu, sigma)`。普通数值与表达式在写入时舍入一次，含正态或对数正态的表达式按[软件 binary64 规则](design/loader/loader-numerics.md#44-确定性的采样算法)逐步求值。
- `variables` 中的变量可用 `ref("变量名")` 引用。支持四则运算和 `minimum`、`maximum`。分布只能直接赋给字段或变量。用 `bounds` 指定闭区间，单边留空写 `None`。变量先截取再供下游读取。手工值越界、除零或算术溢出会报错。
- 批内编号从 0 起算。改变 `batch_size` 只影响分块。需要跨声明重排复现时，给批次和商品显式指定稳定的 `key`。加载后追加随机规则须在 `World.load` 显式提供种子。

## 模板、名册和离线追加

用 `World.templates.register` 登记版本。键和别名指向同一份声明，`parent=("键", 版本)` 锁定父版本。子模板或调用参数中，已有对象按键覆盖，新增对象放入 `append`，配方整体替换。模板里的商品、配方和批次使用稳定键，只有显式名称才会写入名册。

下面的钢厂示例把可生产商品清单 `products=["steel"]` 存在模板的 `industries["mills"]` 下。建企业时写 `industry="mills"` 就能[复用这份清单](design/loader/loader-schema.md#41-按产业生成)。也可以直接给企业填 `products`。两种写法都让这三家企业能生产钢，企业持有的其他商品也可以出售。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from ese.loader import World, Parameter, allocate_industries

World.templates.register("steel-example", 1, dict(
    pay_period=30, tax_ratio=(0, 1), initial_mi={"steel": 2},
    bank=dict(money=0, stock={}), government=dict(money=0, stock={}),
    goods={"steel": dict(name="钢", delivery=1)},
    recipes={"make": dict(inputs={}, outputs={"steel": 1}, workers=1, duration=1)},
    industries={"mills": dict(products=["steel"])},
    batches={"homes": dict(kind="Household", count=Parameter("homes"),
                           people_per_household=2, money=500)},
), aliases=["钢厂示例"], default=True)
w = World.preset("钢厂示例", seed=42, precision=2, rate_precision=6, homes=2)
assert w.validate().template.version == 1
counts = allocate_industries(total=3, weights={"mills": 1})
w.enterprises(counts["mills"], industry="mills", wage=10, money=800)
assert w.preview().scale["population"].value == 4
with TemporaryDirectory() as folder:
    root = Path(folder)
    file = w.export(root / "before.bin")
    names = w.export_roster(root / "names.csv")
    edit = World.load(file, roster=names)
    old = edit.build()
    edit.get_entity(5).set(money=900, stock={"钢": 2})
    edit.households(2, people_per_household=3, money=500)
    edit.export(root / "after.bin")
    assert edit.build().batches[0].ids == range(8, 10)
    assert old.world.n_entities == 8

direct = World.preset("钢厂示例", seed=42, precision=2, rate_precision=6, homes=2)
direct.enterprises(3, products=["钢"], wage=10, money=800)
other = direct.build()
for firm in (5, 6, 7):
    assert old.world.enterprise(firm)[0] == other.world.enterprise(firm)[0] == [2]
```

仅加载 `.bin` 时按原 ID 用 `get_entity`、`get_good`、`get_recipe`、`get_entity_label`、`get_good_label` 查找。带名册时可读取 `edit.roster().name("good", 2)`。修改库存时用新映射整体替换。追加商品用 `edit.good("铜", delivery=1, initial_price=3)`。新增主体按追加顺序取得 ID，旧主体类别和 ID 保持不变。

## 产业检查与预览

手工声明时用 `w.industry(key, products=[...])` 保存可复用的商品清单，完整企业批次可调用 `replace_industry(key)` 换用另一份清单。`allocate_industries` 还接受显式数量 `counts={"mills": 3}`。用 `w.industry_composition(targets=counts)` 查看数量、占比和偏差。

`w.preview(sample_size=10_000, seed=0)` 返回规模、现金、库存、工资、初始单价和资源估算。确定数值按实际单位展示，缺失值留空，未启用的产业检查标为 `not_run`。预览不发布世界，正式构建仍检查资源。

随机规则使用独立的预览种子。家庭、企业分别按批内位置等距取样，起点随机，每类最多取 `sample_size` 个样本。估算指标的 `status` 为 `estimated`，`sample_size` 和 `seed` 给出实际样本量和预览种子。`interval` 用样本最小值与最大值按同一口径推算，未改的原始记录和机构资产按实际数值计入。该区间不表示统计置信水平。正式生成后的检查使用实际记录。

调用 `w.enable_industry_checks()` 可检查投入来源。按需传入统计期 `period=(起点, 终点)`（不含终点）、排程 `schedule`、产能 `capacity`、产量目标 `targets` 和期末在手库存 `closing_on_hand`。排程使用 `ese.loader.industry_checks` 中的 `Start` 和 `FinalUse`，到货时间按产出商品 ID 指定。产能按配方 ID 提供 `Capacity(企业数, 期间单企开工倍数)`。这些检查参数中的商品数量用存储整数。查看 `w.preview().industry` 和构建后的 `w.last_industry`，后者从实际生成记录汇总。缺口保留在报告里，检查不会调整资产或排程。

## 小型社会

随附模板 `small` 的默认版本为 1，别名为 `小型社会` 和 `Small Society`。[参数依据](../ese/loader/small.py)和[核算表](design/loader/loader-templates.md#31-m3-独立核算表)给出两户家庭、一个农场和一个面包坊的基准。每户每周期使用 3 份面包。统计期为第 1 至 30 轮，每 5 轮开工一次。排程只用于资源核对，世界文件不预置雇佣、交易或消费。

```python
from ese.loader import World

options = dict(version=1, seed=42, precision=2, rate_precision=6)
w = World.preset("小型社会", **options)
assert w.validate().template.key == "small"
assert w.preview().scale["population"].value == 6
built = w.build()
assert [f.produced for f in w.last_industry.flows] == [7200, 3600]

late = World.preset("small", first_wheat_arrival=7, **options)
late.build()
assert (6, 2, -1200) in late.last_industry.inventory
```

小麦和面包的商品 ID 依次为 2、3。精度为 2 时，`-1200` 表示第 6 轮面包坊缺 12 份小麦。首批小麦默认第 5 轮到货。可用 `households=1` 改户数，或用 `batches={"S01": {"count": 0}}` 移除农场。模板按 `preset` 合并后的户数汇总需求，供给仍按原计划核对。之后手工追加主体时，如要修改排程，可重新调用 `enable_industry_checks`。查看 `labor_gap`、`unserved_inputs` 和 `outputs` 判断缺口。

## 农业、工业和现代工业社会

三个模板的默认版本均为 1。稳定键、中文名和英文名指向同一份声明。每户 3 人，每 5 轮开工一次，统计期为第 1 至 30 轮。每家企业预存一批原料。见[声明与参数依据](../ese/loader/societies.py)和[各组投入产出表](design/loader/loader-templates.md#4-农业社会)。

| 稳定键 | 中文名 / 英文名 | 户数 / 企业数 | 只改首批的对照参数 | 第 6 轮缺口 |
|---|---|---:|---|---|
| `agrarian` | 农业社会 / Agrarian Society | 100 / 20 | `first_paddy_starts=9`，稻田少开工 1 家 | 稻谷 40 份 |
| `industrial` | 工业社会 / Industrial Society | 1,000 / 100 | `first_steel_arrival=7`，钢材延迟 2 轮 | 钢材 750 份 |
| `modern-industrial` | 现代工业社会 / Modern Industrial Society | 10,000 / 1,000 | `first_wind_arrival=7`，只延迟风电 2 轮 | 电能包 25,000 份 |

下面用名册把商品 ID 转成名称。库存按事件记录，同一轮多次取用同一商品时，取当轮最低余额核对缺口。精度为 2 时，100 个存储单位等于 1 份。

```python
from ese.loader import World

options = dict(version=1, seed=42, precision=2, rate_precision=6)
base = World.preset("现代工业社会", **options)
late = World.preset("modern-industrial", first_wind_arrival=7, **options)
assert base.build().fingerprint == late.build().fingerprint
assert base.last_industry.labor_gap == 0
names = late.roster()
low = min(q for t, g, q in late.last_industry.inventory
          if t == 6 and names.name("good", g) == "电能包")
assert low == -25_000 * 100
```

对照参数只改变检查排程，初始世界不预置交易或雇佣。稻田首轮开工数可取 0 至 10，钢材和风电首批到货轮次至少为 5。钢材迟到影响 20 家企业、780 人的生产任务。电能包按总量核对，不指定下游获配顺序。两项延迟到第 7 轮都能补齐，期间总量平衡仍可能伴随分时缺口。

用 `households` 改户数，家庭需求按户数汇总。用 `batches={"D03": {"count": 24}}` 减少风电企业，原开工计划和目标保留，查看 `last_industry.over_capacity` 和 `outputs` 核对产能不足。商品和产业用表中中文名作键，配方和企业批次各以表中代号为键。调用 `enable_industry_checks` 时可用 `recipe_batches={"D02": "D02", "D03": "D03"}` 将配方限定到对应企业批次。三个模板已按各自全部代号绑定，燃气和风力分别计 50 家和 25 家。未绑定的配方按企业产品范围查找来源。

## 从需求求产出并配置企业

`solve_industry` 只在显式调用时求解。用 `industry_inputs` 从已有世界读取商品、定点精度和配方，也可直接传入 `ese.loader.industry_checks.IndustryInputs`。有多条生产路径时，用 `paths={商品 ID: 配方 ID}` 指定其中一条。当前只解固定的单产出路径。

下面按小型社会的一期核算。普通世界声明用实际值，期间模型用存储量，排程和配置用存储整数。精度为 2 时，12 份小麦写成 1200，工资 2 写成 200。人数、轮次和开工倍数不缩放。

在 `industry_inputs` 传 `units="actual"` 可直接填期初和期末库存，在 `solve_industry` 单独传同一选项可直接填最终或人均需求。两处都只换算本次传入的量。纯期间求解保留分数，精确小数可传字符串。输入、期间解与产业检查报告均可用 `.actual` 读取实际量。[经济分析](#通用经济分析)已用实际单位展示的值可直接使用。

```python
from ese.loader import (World, industry_inputs, solve_industry, configure_industry,
                        FirmPlan, Payroll, Trade)
from ese.loader.industry_checks import Start, FinalUse

base = World(seed=42, precision=2, rate_precision=6, pay_period=5,
             tax_ratio=(0, 1), initial_mi={"小麦": 2.5, "面包": 10})
base.bank(money=60, stock={})
base.government(money=0, stock={})
base.good("小麦", delivery=1)
base.good("面包", delivery=1)
base.recipe({}, {"小麦": 12}, workers=3, duration=3)
base.recipe({"小麦": 12}, {"面包": 6}, workers=3, duration=3)
base.households(2, people_per_household=3, money=60)

model = industry_inputs(base, period=(1, 6), population=6,
                        opening={2: 1200, 3: 0}, closing_on_hand={2: 1200, 3: 0})
solution = solve_industry(model, per_capita={2: 0, 3: 100})
assert solution.output == {2: 1200, 3: 600}
assert solution.consumption == {2: 1200, 3: 0}
assert solution.multiples == {0: 1, 1: 1}
assert solve_industry(model, final_demand={2: 0, 3: 600}).output == solution.output

actual_model = industry_inputs(base, period=(1, 6), population=6, units="actual",
                               opening={2: 12, 3: 0}, closing_on_hand={2: 12, 3: 0})
same = solve_industry(actual_model, per_capita={2: 0, 3: 1}, units="actual")
assert same.output == solution.output
assert same.actual.output == {2: 12, 3: 6}
assert same.actual.multiples == solution.multiples

schedule = (Start(1, 0, 1, {2: 5}), Start(1, 1, 1, {3: 5}), FinalUse(5, 3, 600))
firms = {
    0: FirmPlan("farm", per_firm=1, utilization=1, wage=200, stock={}, money=3000,
                events=(Payroll(5, 3, 4), Trade(5, "sale", 2, 1200, 250))),
    1: FirmPlan("bakery", per_firm=1, utilization=1, wage=200,
                stock="required", money="required",
                events=(Trade(4, "purchase", 2, 1200, 250), Payroll(5, 3, 4),
                        Trade(5, "sale", 3, 600, 1000))),
}
candidate = configure_industry(base, solution, firms=firms, schedule=schedule, rounding="ceil")
assert candidate.status == "solved" and candidate.labor_peak == 6
assert candidate.industry.actual.flows[1].final_use == 6
assert candidate.required_stock[1] == {2: 1200}
assert candidate.cash[1].required == 5400
w = candidate.world
assert w.validate().ok and w.preview().industry == candidate.industry
first = w.build()
candidate.batches[1].set(stock={"小麦": "11.99"})
w.build()
assert w.last_industry.flows[0].before_first_arrival_gap == 1
assert first.world.n_entities == 7
```

- 每种商品都要写明期初库存、期末库存和需求，零也要写。最终需求与人均需求二选一，支持精确分数。求解按「总产出 = 中间消耗 + 最终需求 + 期末库存 − 期初库存」逐项平衡，返回有理数。存在多组非负解时返回一组可行解。传入产能或排程时另行核对，缺口不改变原目标。
- 配置从尚无企业的新建或模板声明出发，沿用其中的家庭和机构。每条所选配方对应一个专用批次。单企可完整开工的倍数为 `floor(per_firm × utilization)`，企业数按 `ceil` 或 `floor` 取整。`available` 列出取整后的期间产能，`industry` 核对给定排程和实际可供人口。若目标需要非整数倍开工，须重新审视输入条件。
- 库存和现金按企业批次给总量。显式选择 `"required"` 时，库存按首批到货前的投入、资金按最低累计余额推导。优先分配完整的备料，余量按批内序号分摊。候选期初汇总与原模型不符时会列出差异。
- `Trade` 依次写扣款或回款轮、采购或销售、商品 ID、数量和单价。销售按世界税率计净收入。`Payroll` 写实付轮、人数和计薪轮数。同轮按声明顺序核算。示例面包坊先付 30 料款、24 工资，随后才收到 60 货款。资金按批次核算，`cash[配方 ID].entries` 保留逐笔余额和缺口。排程和收付款都是外部假设，初始世界不预置运行期行为。
- `status` 区分 `solved`、`missing`、`infeasible` 和 `resource_gap`。查 `missing`、`conflicts`、`capacity_gaps`（求解）及各项报告定位原因。无法生成声明时 `world` 为空。可保留的短缺随候选返回，修改后用预览和正式构建重查产业情况。求解、配置与现金流报告均为调用时的结果。

### 产业平衡方程没有非负解时怎么看

`solve_industry` 先求所有商品产出都非负的解。只有确认这样的解不存在，Loader 才会允许产出取负值，再解一次原方程。此时 `status` 仍为 `infeasible`，`output`、`consumption` 和 `multiples` 都为空。先看 `conflicts` 中的 `balance[商品 ID]`，再用两个只读字段 `signed_status` 和 `signed_output` 区分以下情况。

| `solution.signed_status` | 怎样理解结果 |
|---|---|
| `unique` | 方程只有一组解，至少有一种商品的产出为负。用 `solution.signed_output[商品 ID]` 查看该商品的产出，单位与 `solution.output` 相同 |
| `multiple` | `solution.signed_output` 列出把自由变量设为零后的一组解。换一组解时，出现负数的商品可能不同 |
| `inconsistent` | 即使允许负产出，各商品的平衡条件仍互相矛盾。请核对投入比例、需求和库存目标。`solution.signed_output` 为空 |
| `not_run` | Loader 没有启动诊断。按原有 `status` 和报告查看结果，`solution.signed_output` 为空 |

**为什么算出 −25 吨，停产后却只多出 20 吨？** 计算多余库存时，要按选定的生产方案重新核算中间消耗。假设精度为零，每个存储单位代表 1 吨粮食。期初有 100 吨，计划消费 60 吨，期末要留 20 吨。每生产 5 吨粮食要用掉 1 吨粮食作种子。若总产出为 `x` 吨，库存平衡要求 `100 + x − x/5 − 60 = 20`，解得 `x = −25` 吨。

如果本期停产，就无需留出种子。消费后还剩 40 吨，比期末目标多 **20 吨**。若有买家，你可以把这 20 吨计入出口，将最终需求从 60 吨调到 80 吨。若选择储存，也可以只把期末目标调到 40 吨。任选一种调整后重新调用 `solve_industry`，所需产出都是零。Loader 不会替你处置库存，`configure_industry` 也不会把负产出当作开工计划。

```python
from dataclasses import replace
from ese.loader import solve_industry
from ese.loader.industry_checks import FinalUse, IndustryInputs, Recipe, check_industry

grain = IndustryInputs(
    goods=(2,), recipes={0: Recipe(inputs={2: 1}, outputs={2: 5}, workers=1, duration=1)},
    precision=0, period=(1, 6), opening={2: 100}, closing_on_hand={2: 20},
)
solution = solve_industry(grain, final_demand={2: 60})
assert solution.status == "infeasible" and solution.conflicts == ("balance[2]",)
assert solution.signed_status == "unique" and solution.signed_output[2] == -25
assert not solution.output and not solution.multiples

# 停产时，排程只有消费，没有开工和种子消耗。
idle = replace(grain, schedule=(FinalUse(tick=5, good_id=2, qty=60),))
flow = check_industry(idle).flows[0]
assert flow.produced == flow.consumed == 0
assert flow.on_hand == 40 and flow.balance_error == 20

# 出口和增加储备是两个独立方案，每次只调整一项。
export = solve_industry(grain, final_demand={2: 60 + flow.balance_error})
storage = solve_industry(replace(grain, closing_on_hand={2: flow.on_hand}), final_demand={2: 60})
for adjusted in (export, storage):
    assert adjusted.status == "solved" and adjusted.output == {2: 0}
    assert adjusted.signed_status == "not_run" and not adjusted.signed_output
```

## 通用经济分析

对模板、手工声明和加载的世界都可调用 `w.analyze()`。当前修订已构建或刚加载时，读取正式初始记录。尚未构建或修改后，自动做一次独立预览，可用 `sample_size` 和 `seed` 指定抽样上限与预览种子。分析不会触发正式构建或运行模拟。

```python
from pathlib import Path
from ese.loader import World

w = World.preset("小型社会", version=1, seed=42, precision=2, rate_precision=6)
draft = w.analyze(sample_size=100, seed=7)
assert draft.source == "preview" and draft.fingerprint is None
built = w.build()
report = w.analyze()
assert report.source == "generated" and report.fingerprint == built.fingerprint
assert report.input_output[2].consumed == 72
assert report.totals["gross_output"].value == 540
assert report.paths[1].inputs == {2: 12}

folder = Path("reports/M7")
folder.mkdir(parents=True, exist_ok=True)
(folder / "small.html").write_text(report.to_html(), encoding="utf-8")
(folder / "industry.svg").write_text(report.network_svg(), encoding="utf-8")
```

HTML 内含投入产出表、产业关系图、现金分布、计划金额和用工图，可离线打开。SVG 可单独保存。数据口径如下。

| 字段 | 来源与单位 |
|---|---|
| `scale`、`money`、`wages`、`stock`、`initial_mi` | 与预览同名指标一致，按实际单位显示。正式统计从生成记录读取，家庭存款只计一次 |
| `input_output[商品 ID]` | `opening` 是期初库存指标。期间产出、中间消耗、最终使用、期末在途与在手库存依排程核算，按各商品的份数列示。差额为期末在手减去在手目标 |
| `paths[配方 ID]` | `inputs`、`outputs` 是每倍用量和产量。`starts`、`completions` 分别为计划开工与期内完工倍数。`suppliers` 给出候选企业 ID 区间，未知为 `None`，无候选为 `()`。图中相同商品连接上下游配方，候选关系不能证明发生了交易 |
| `totals` | `cash` 为期初总现金，`labor_peak` 为计划并发用工峰值。`gross_output`、`intermediate`、`final_use` 按初始单价乘以全统计期的计划数量后汇总，单位为货币 |
| `industry`、`industry_status`、`missing` | 原产业检查保留存储整数。未启用检查时状态为 `not_run`。缺少统计期、排程或其他必要资料时列出缺项，受影响的数值为 `None`，表格留空 |

估算指标沿用预览的 `status`、`sample_size`、`seed` 和 `interval`。估算合计值按分项区间同口径折算，样本量合计只含抽样分项。库存和人口估算不充当缺口检查的确定输入。即使已有正式初始记录，排程中的数量也只表示计划。世界文件不保存基准排程，加载后可用 `enable_industry_checks()` 重新提供。
