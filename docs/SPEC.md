# ESE 现行 Python 驱动手册

[运行一次](#1-运行一次) · [配置与续跑](#2-配置与续跑) · [流水与报告](#3-流水与报告) · [对照实验](#4-对照实验)

本文只记录当前驱动的可运行用法。开发新接口请查[目标接口速查](target-api.md)和[对应批次](PLAN.md#当前待办)。

## 1. 运行一次

在仓库根目录执行 `uv sync`。用 `uv run python` 进入 Python，依次运行本节和后续示例。下面让主体 3 卖出 2 件商品，主体 4 支付 20。运输耗时 1 轮，第 2 轮交付。

```python
from driver.ese_driver import run, experiment, kernel
from driver.tick_runner import Fill, Listing, TickRunner

world = dict(
    n_entities=5, bank_id=1, government_id=2, labels={},
    goods=[(71, [], 1)], holdings=[(3, 71, 2), (4, 0, 20)],
    entity_kinds=["Sink", "Bank", "Government", "Enterprise", "Enterprise"],
    household_count=0, households={}, enterprises={3: ([], 0), 4: ([], 0)}, recipes={},
    precision=0, rate_precision=6, pay_period=1,
    tax_ratio=(0, 1), initial_mi={71: 10},
)

def sell(c, plan):
    if c.t == 1:
        plan.goods_orders[1].add(Listing(71, 2, 10, 10, 3, seller_id=3))
    return plan, 1

def buy(c, plan):
    if c.t == 1:
        plan.goods_orders[1].add(Listing(71, 2, 10, 10, 3, buyer_id=4))
    return plan, 1

def market():
    goods = kernel.orders.goods
    if not goods:
        return [], [], []
    # 本例只有一张卖单和一张买单，双方约定单价 10。
    ask = next(o for o in goods if o["seller_id"])
    bid = next(o for o in goods if o["buyer_id"])
    trade = Fill(ask["seller_id"], bid["buyer_id"], 71, 2, 10,
                 ask_order=ask["order_id"], bid_order=bid["order_id"])
    return [trade], [], []

strategies = {
    "market": market,
    "decide": {"entities": {3: sell, 4: buy}},
    "admit": lambda fill: True,
    "kind": str,
}
report = run(mode="market", runtime="hot", world=world, strategies=strategies, seed=42, ticks=2)
print(report["fingerprint"], report["replay_match"])
```

未开启流水时，第二个输出为 `None`。主体通过 `plan` 提交挂单，`market` 决定配对、数量和价格，`admit` 决定是否放行。

## 2. 配置与续跑

| `run` 参数 | 用法 |
|---|---|
| `world` | 传 `built.world`、完整字典，或仅传 `{"path": "worlds/dev_world.bin"}`。文件加载时不能再覆盖定义 |
| `strategies` | 策略配置。创建运行器时挂载，`decide` 可按主体 ID 或主体标签指定 |
| `seed`、`ticks` | 随机种子与执行轮数。`ticks` 是非负整数，0 轮只生成初始状态摘要 |
| `log` | 默认 `False`。开启时传 JSONL 路径并提供 `strategies["kind"]`，不能用 `True` 代替路径 |
| `default_log` | 可选的借款违约 JSONL 路径，须与资产流水分开，无需提供 `kind` |
| `version`、`check` | 策略版本默认 `"1"`。`check` 是保留的兼容参数，自动核账由[构建模式](kernel/kernel-invariants.md)决定 |

示例中的 `goods` 按 (商品 ID, 标签 ID 列表, 运输轮数) 填写，`holdings` 按 (主体 ID, 商品 ID, 数量) 填写。商品 ID 0 表示现金，1 表示劳动力，一般商品从 2 起。传入定点存储整数。金额、工资、商品数量和单价使用 `precision`，每轮利率使用 `rate_precision`。人数、倍数和轮次不缩放。

载入文件时沿用文件中的精度、机构 ID、主体登记和全部一般商品的初始单价。世界文件版本为 9，旧文件须用原始声明重新生成。直接构造时 `entity_kinds` 的下标即主体 ID，登记须与两家机构及家庭、企业明细一一对应。

**逐轮运行**。`runner.tick` 是下一轮编号。执行第 1 轮后，`save(1, path)` 保存该轮末状态。示例沿用相同版本和策略。更换策略、版本或运行方式后，可以加载能解码且通过恢复校验的旧档，仍须提供当前模式所需的入口。示例使用临时目录，长期保存时换成自己的新路径。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    runner = TickRunner(world, strategies, mode="market", runtime="hot", seed=42)
    runner.step()
    path = runner.save(1, Path(folder) / "after-1.json")
    resumed = TickRunner.load(path, strategies, version="1")
    resumed.run(1)
    assert resumed.ledger_of(3)[0]["hold"] == 20
    assert resumed.ledger_of(4)[71]["hold"] == 2
```

继续执行用 `run(n)`。当前驱动也支持 `TickRunner.resume(path, T, strategies)`，其中 `T` 为目标轮次。新建运行器显式指定 `runtime="hot"` 和初始经济模式。默认市场用 `mode="market"`，中央计划用 `mode="central"`。恢复时沿用存档模式。

### 用 Loader 声明世界

`World` 接收实际值。金额、工资和商品数量到写入时才按精度取整，恰好居中取偶。直接构造字典时仍传存储整数。

```python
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

#### 批量生成与抽样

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

- `uniform(a, b)` 用于人口时在闭区间内抽整数。连续量还可用 `normal(mu, sigma)` 和 `lognormal(mu, sigma)`。普通数值与表达式在写入时舍入一次，含正态或对数正态的表达式按[软件 binary64 规则](loader/loader-numerics.md#44-确定性的采样算法)逐步求值。
- `variables` 中的变量可用 `ref("变量名")` 引用。支持四则运算和 `minimum`、`maximum`。分布只能直接赋给字段或变量。用 `bounds` 指定闭区间，单边留空写 `None`。变量先截取再供下游读取。手工值越界、除零或算术溢出会报错。
- 批内编号从 0 起算。改变 `batch_size` 只影响分块。需要跨声明重排复现时，给批次和商品显式指定稳定的 `key`。加载后追加随机规则须在 `World.load` 显式提供种子。

#### 模板、名册和离线追加

用 `World.templates.register` 登记版本。键和别名指向同一份声明，`parent=("键", 版本)` 锁定父版本。子模板或调用参数中，已有对象按键覆盖，新增对象放入 `append`，配方整体替换。模板里的商品、配方和批次使用稳定键，只有显式名称才会写入名册。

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
for key, count in counts.items():
    w.enterprises(count, industry=key, key=key, wage=10, money=800)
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
```

仅加载 `.bin` 时按原 ID 用 `get_entity`、`get_good`、`get_recipe`、`get_entity_label`、`get_good_label` 查找。带名册时可读取 `edit.roster().name("good", 2)`。修改库存时用新映射整体替换。追加商品用 `edit.good("铜", delivery=1, initial_price=3)`。新增主体按追加顺序取得 ID，旧主体类别和 ID 保持不变。

#### 产业检查与预览

`allocate_industries` 还接受显式数量 `counts={"mills": 3}`。用 `w.industry(key, products=[...])` 选择有产出配方的商品，完整企业批次可调用 `replace_industry(key)`。用 `w.industry_composition(targets=counts)` 查看数量、占比和偏差。

`w.preview(sample_size=10_000, seed=0)` 返回规模、现金、库存、工资、初始单价和资源估算。确定数值按实际单位展示，缺失值留空，未启用的产业检查标为 `not_run`。预览不发布世界，正式构建仍检查资源。

随机规则使用独立的预览种子。家庭、企业分别按批内位置等距取样，起点随机，每类最多取 `sample_size` 个样本。估算指标的 `status` 为 `estimated`，`sample_size` 和 `seed` 给出实际样本量和预览种子。`interval` 用样本最小值与最大值按同一口径推算，未改的原始记录和机构资产按实际数值计入。该区间不表示统计置信水平。正式生成后的检查使用实际记录。

调用 `w.enable_industry_checks()` 可检查投入来源。按需传入统计期 `period=(起点, 终点)`（不含终点）、排程 `schedule`、产能 `capacity`、产量目标 `targets` 和期末在手库存 `closing_on_hand`。排程使用 `ese.loader.industry_checks` 中的 `Start` 和 `FinalUse`，到货时间按产出商品 ID 指定。产能按配方 ID 提供 `Capacity(企业数, 期间单企开工倍数)`。这些检查参数中的商品数量用存储整数。查看 `w.preview().industry` 和构建后的 `w.last_industry`，后者从实际生成记录汇总。缺口保留在报告里，检查不会调整资产或排程。

#### 小型社会

随附模板 `small` 的默认版本为 1，别名为 `小型社会` 和 `Small Society`。[参数依据](../ese/loader/small.py)和[核算表](loader/loader-templates.md#31-m3-独立核算表)给出两户家庭、一个农场和一个面包坊的基准。每户每周期使用 3 份面包。统计期为第 1 至 30 轮，每 5 轮开工一次。排程只用于资源核对，世界文件不预置雇佣、交易或消费。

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

#### 农业、工业和现代工业社会

三个模板的默认版本均为 1。稳定键、中文名和英文名指向同一份声明。每户 3 人，每 5 轮开工一次，统计期为第 1 至 30 轮。每家企业预存一批原料。见[声明与参数依据](../ese/loader/societies.py)和[各组投入产出表](loader/loader-templates.md#4-农业社会)。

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

#### 从需求求产出并配置企业

`solve_industry` 只在显式调用时求解。用 `industry_inputs` 从已有世界读取商品、定点精度和配方，也可直接传入 `ese.loader.industry_checks.IndustryInputs`。有多条生产路径时，用 `paths={商品 ID: 配方 ID}` 指定其中一条。当前只解固定的单产出路径。

下面按小型社会的一期核算。普通世界声明用实际值，**产业模型和排程用存储整数**。精度为 2 时，12 份小麦写成 1200，工资 2 写成 200。人数、轮次和开工倍数不缩放。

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

#### 通用经济分析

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

### 轮界热替换

`runner.mount(strategies, version)` 用完整配置替换策略，保持当前经济模式。默认市场可以增删备用的 `allocate`，中央计划仍须提供可调用的 `allocate`。

更换当前模式的决策函数或改变其作用域时，须向 `mount` 传入 `schedule="clear"` 或 `schedule="inherit"`。前者清空受影响域未执行的计划，后者保留原排程和预定挂撤单。两者均保留已登记挂单。新决策函数在生效轮调用一次，后续按其返回的间隔调度。其他作用域的排程和调用轮次保持不变。

继承后，若直接安排的拟成交跨越新作用域，双方均可在执行前用 `delete` 取消整笔。双方同时取消只删除一次。任一方均不能单独改写这笔交易或读取对方私有状态。

### 默认市场撮合

启动、恢复、切回或热替换默认市场时，`strategies` 必须提供可调用的 `market`。挂载失败时保留原模式、策略与排程。

- 每轮撤单、登记后调用一次无参 `market()`。通过 `kernel.orders.goods`、`kernel.orders.loans` 和 `kernel.orders.labor` 读三组有效挂单，空组为 `()`。字段见[三类订单的只读视图](kernel/kernel-state.md#三类订单的只读视图)。七个宏观入口可读 `kernel.tick`、`kernel.mi`、`kernel.gi`、`kernel.gov`、`kernel.good`、`kernel.orders` 和全局五队列 `kernel.plan`。仅 `allocate()` 可写全局计划。各阶段的读取时点见[决策通道](kernel/kernel-policy.md#52-决策通道)。
- 按相同分类返回三组有序 `Fill`，无拟成交的组返回空序列。用 `ask_order` 和 `bid_order` 指定卖单和买单 ID。每笔填写最终 `price`，借贷另填买单的 `duration`，由同一卖单满足整张买单。
- 内核按 [§4.1](kernel/kernel-market.md) 校验整份结果，保留各组顺序，商品可跨标的交错。不会补配、重新定价或冻结库存。非法返回或策略异常使整轮回滚。

市场可以直接给价，也可以把本次收到的原始挂单按买方、卖方顺序传给 `kernel.pricing(buy_order, sell_order)` 或 `kernel.lending(buy_order, sell_order)`。结果为存储整数或 `None`。比例函数通过 `strategies` 的同名键挂载，未配置时取交集中点，详见 [Python 定价与定息](python-policy.md)。

`admit(fill)` 逐笔审批市场拟成交和直接安排的商品交易。直接借贷、雇佣免审。内核仍逐笔检查资源，成功时才记账并扣减适用的挂单余量。

### 公开行情

`TickRunner`、`run`、`experiment` 接受 `mi_period`，默认 1，范围为 1 至 4,294,967,295。三个市场共用窗口。第 1 轮只有商品初始均价，其余字段为 `None`。随后读数覆盖最近已完成的轮次，成交按数量加权，挂单供需仅取最后一轮撮合前及执行后两次采样。中央计划没有挂单，供需为 `None`。切换模式和存档续跑保留窗口。

启动时可分别传 `mi_noise="0.05"` 和 `gi_noise="0.03"`，表示两通道相对误差幅度为 5% 和 3%。取 0 到 1 之间的十进制值，最多六位小数，默认均为 0。初始商品单价始终准确。成交数量与均价权重共用一次取样，成交笔数和违约笔数保持准确。查询、窗口保留和读档都不会重新取样。统计配置与发布值随运行存档保存，不写入初始世界。

沿用第 1 节的世界和策略，在撮合时观察上轮数据。

```python
def observe_market():
    q = kernel.mi.goods[71]
    if kernel.tick == 1:
        assert q.price_avg == 10 and q.trades is None
    if kernel.tick == 2:
        assert (q.volume, q.trades, q.turnover, q.price_avg) == (2, 1, 20, 10)
        assert (q.supply, q.unfilled_supply) == (2, 0)
        assert kernel.mi.loans.duration_avg is None
        assert kernel.mi.labor.layoffs == 0
    return market()

TickRunner(world, dict(strategies, market=observe_market),
           runtime="hot", mode="market", mi_period=7).run(2)
```

借贷平均期限以约分后的整数对表示。旧写法 `kernel.mi[71]` 仍可读取有报价商品的均价。其余字段见[三类市场字段](kernel/kernel-information.md#三类市场字段)。

### 全局信息

七个宏观入口和轮前控制读取同一份 `kernel.gi`。启动时 `gi.tick == 0`，每轮核账通过后与行情一起发布。主体 `decide` 不能查询。ID 映射按升序迭代，未知 ID 报错。下例沿用第 1 节世界，展示在途商品与库存的区别。

```python
def inspect_market():
    g = kernel.gi
    assert g.tick == kernel.tick - 1
    if g.tick == 0:
        assert g.total("cash") == 20
        assert g.entities[3].inventory[71] == 2
    elif g.tick == 1:
        assert g.total("inventory", good_id=71) == 0
        assert sum(order.qty for order in g.transit.values()) == 2
    elif g.tick == 2:
        assert g.entities[4].inventory[71] == 2
    return market()

TickRunner(world, dict(strategies, market=inspect_market),
           runtime="hot", mode="market").run(3)
```

`g.enterprises[e].capacity[r]` 表示该企业仅开工配方 `r` 的上限，不能把多个配方的上限相加。未变化的基础数值沿用原读数，启用噪声后汇总也按同一份已发布明细计算。查询范围见[全局信息](kernel/kernel-information.md#全局信息-gi)。

### 查询商品标签

在主体和七个宏观入口中，用 `kernel.good.getLabelById(good_id)` 查商品标签，用 `kernel.good.getIdByLabel(label_id)` 查商品 ID。两者都返回升序去重的列表，无匹配返回 `[]`。查询只读当前世界的商品目录，与主体标签无关。定价、定息试算不可使用该通道。

### 按主体标签挂载决策

沿用第 1 节的世界。主体 3、4 都有标签 1，主体 4 另有优先级更高的标签 2，所以 `group` 只收到主体 3。装饰器只描述挂载方式，启用的函数放入 `strategies["decide"]`。

```python
from driver.ese_driver import decide, kernel

@decide(labels=[1], mode="once")
def group(subjects, plan):
    assert tuple(subjects) == kernel.subjects == (3,)
    if kernel.tick == 1:
        plan.goods_orders[1].add(Listing(71, 2, 10, 10, 3, seller_id=3))
    return plan, 30

@decide(labels=[2], mode="each")
def buyer(me, plan):
    assert me["entity_id"] == 4
    if kernel.tick == 1:
        plan.goods_orders[1].add(Listing(71, 2, 10, 10, 3, buyer_id=4))
    return plan, 30

tagged = dict(world, labels={3: [1], 4: [1, 2]})
policy = dict(market=market, decide=[group, buyer], priority={1: 10, 2: 20}, admit=lambda fill: True)
runner = TickRunner(tagged, policy, mode="market", runtime="hot")
runner.run(2)
assert runner.ledger_of(4)[71]["hold"] == 2
```

- `@decide(entity_id=4)` 优先于标签。多个挂载项竞争时，须给实际命中的标签配置 `priority`，数值最大者优先。同一挂载项只计一次，不同挂载项并列最高时挂载失败。
- 标签可用数字 ID。使用文本时，在策略配置中传入 `roster=名册路径`，对应 [UTF-8 CSV 名册](loader/loader-schema.md#33-名称与名册) 的 `kind,id,name` 三列。只查 `entity_label`。恢复时仍需提供文本所用的名册。
- `kernel.subjects` 是本次调用的有效主体 ID 元组，按升序去重，排除清算后退出的成员。宏观入口返回空元组。
- `each` 接收一个主体的只读视图，`once` 用 `subjects[id]` 读取作用域内的成员。第 1 节的普通函数首参为 `DecisionCtx`，通过 `c.self_` 读取该主体。三种写法均用第二个参数 `plan` 安排域内指令。

### 轮内并行

默认市场中，到期的各作用域 `decide` 与 `regulate` 可同时执行。各域读取清算后的状态，只能查询和修改本次调用的 `plan`。内核汇齐结果后，按各域本轮最小主体 ID 升序合并增量，保留域内提交顺序。

商品与雇佣的 `admit` 可能重叠，当轮交付的 `order_due` 也可能在雇佣结束前调用。策略应避免依赖并行回调的先后次序。同一队列仍按 FIFO 执行，详见[单轮依赖图](kernel/kernel-tick.md#31-默认市场调度)。

### 查询和修改主体计划

`decide` 须返回 `(plan, next_tick)`，没有修改时也一样。`plan` 必须是本次收到的对象，仅在本次调用中有效。`next_tick` 是正整数间隔。各作用域第 1 轮首次决策，下次调用轮次为 `kernel.tick + next_tick`，结果须在 `u32` 范围内。上例第 31 轮才再次决策，期间已排指令照常执行，政府、银行和默认市场仍按各自阶段运行。

中央计划只调用到期的无参 `allocate()`，经 `kernel.plan` 查改并直接返回正整数间隔，可对全社会安排五类直接指令，不提供各主体的 `self`。该模式不调用主体决策，不允许挂撤单，也不撮合。任一策略返回非法计划或间隔时整轮回滚。

沿用第 1 节的世界和上面的导入。第 1 轮给企业 6 安排第 8 轮生产，第 2 轮把计划倍数从 2 改为 3。下标 `[8]` 始终指第 8 轮。

```python
factory_world = dict(world, n_entities=7, enterprises={**world["enterprises"], 5: ([], 0), 6: ([71], 5)},
                     entity_kinds=world["entity_kinds"] + ["Enterprise", "Enterprise"],
                     recipes={8: ({}, {71: 1}, 0, 0)})

@decide(entity_id=6)
def factory(me, plan):
    if kernel.tick == 1:
        plan.production[8].add(entity_id=6, recipe=8, batches=2)
    elif kernel.tick == 2:
        batch = plan.production[8]
        batch.update({"batches": 3}, entity_id=6, recipe=8)
        assert batch.find(entity_id=6)[0]["batches"] == 3
    return plan, 1 if kernel.tick == 1 else 30

factory_runner = TickRunner(factory_world, dict(decide=factory, market=lambda: ([], [], [])),
                            mode="market", runtime="hot")
factory_runner.run(8)
assert factory_runner.ledger_of(6)[71]["hold"] == 3
```

- `plan.production.ticks()` 按升序列出本作用域内仍有生产安排的轮次。`find` 返回只读记录，包含本次之前的修改。只能操作当轮及未来尚未执行的安排。
- 查询、覆盖和清零直接填写筛选条件，所有条件须同时满足。例如 `plan.production[8].delete(entity_id=6, recipe=8)` 取消上例的生产安排。省略条件会选中该轮该队列在作用域内的全部指令。`update` 原位更新指定字段，和 `delete` 一样返回匹配条数。
- 借贷、商品、雇佣分别用 `loans`、`goods`、`employment` 追加 `Fill`。裁员用 `layoffs` 填写 `entity_id`、`count`。生产用 `production`。整份计划校验通过才提交，余额、员工等资源在执行时检查。
- 默认市场用 `loan_orders`、`goods_orders`、`labor_orders` 分别追加 `Listing`。登记前用 `delete` 删除请求。登记后用 `plan.cancels[t].add(entity_id=6, order_id=order_id)` 安排在第 `t` 轮撤销该订单的剩余数量。

`runner.step()["layoffs"]` 按指令顺序返回裁员记录。每项含企业 `entity_id`、请求人数 `requested` 和实际人数 `actual`。每次最多裁减当时未被在制任务占用的人数，实际为零也记录。差额不结转，裁员记录不写入资产流水。

破产裁决生效后，涉及该企业的当轮及未来指令、挂单和挂撤单请求失效。已有交付、债权债务、在制任务及工资按[持续履约规则](kernel/kernel-business.md#48-破产裁决与持续履约)处理。

**[排程续跑](kernel/kernel-snapshot.md#72-接口与等价测试)**　`save` 保存当前模式、各决策作用域及下次调用的绝对轮次，以及已提交、尚未执行的五队列和预定挂撤单请求。恢复时，成员名单相同的域沿用原调用轮次，新域在首个可决策轮调用。缺少调度或排程信息的旧存档无法完整续跑，加载时会报错。

延时生产在开工时记录每倍产出、每倍用工和生产耗时。中断期间只改配方表时，已有任务仍按开工记录完工，后续新开工采用新配方。加载没有开工记录的旧任务时，使用存档中对应的配方补齐这三项。旧档若已改过配方，无法从中追溯改动前的数值。

`load` 不触发决策，也不重放已生效的切换。续跑时，指令按原执行轮次、来源和队内顺序处理。决策函数到期后，可按当前作用域查询和修改尚未执行的排程。例如第 1 轮返回间隔 30，安排第 2、3 轮执行。在第 2 轮末存档并恢复后，第 3 轮只执行该轮安排，第 31 轮再次调用决策函数。

### 切换经济模式

`kernel.mode` 与 `runner.mode` 表示当前生效模式。两种策略可以同时挂载。在宏或手动中断中调用 `kernel.switch("central", pending="keep")` 会立即切到中央计划。宏观策略请求 `kernel.switch("market", pending="cancel")` 则在下一轮 P0 生效，早于手动中断和宏。主体策略不能切换。

`keep` 保留待执行的五队列，`cancel` 清空。切入中央计划同时撤销市场余单及挂撤请求。同一生效轮次的相同请求只处理一次，冲突或业务失败时回到 P0 前。待生效请求随轮末存档保存。分域热替换也可用 `runner.mount(strategies, "2", pending="keep")`，只改变受影响作用域。

### 轮前中断与终止

用 `macros=[...]` 按顺序挂载条件宏。每轮进入业务前先处理手动中断，再判断条件。下例在第 2 轮开始前检查世界，在第 4 轮开始前终止，实际完成 3 轮。

```python
from driver.ese_driver import interrupt, terminate

@interrupt(when=lambda: kernel.tick == 2)
def inspect_rules():
    kernel.state["gov"]["limit"] = 8
    kernel.run()

@terminate(when=lambda: kernel.tick == 4)
def finish():
    assert kernel.gov["limit"] == 8

controlled = TickRunner(world, strategies, mode="market", runtime="hot", macros=[inspect_rules, finish])
assert len(controlled.run(10)) == 3 and controlled.terminated
```

- `runner.interrupt()` 请求在下一个轮界暂停，同轮重复请求合并。宏内调用 `kernel.run()` 会在函数返回后继续剩余宏。未调用时 `step()` 返回 `None`，`run(n)` 仅返回已完成的报告。暂停后用 `runner.step()`、`runner.run(n)` 或 `kernel.run()` 继续。
- `kernel.state` 和暂停时的 `runner.state` 提供完整存档结构，账格、排程、政策等均可编辑。字典中序列化的 ID 和轮次键为字符串。用户负责维护关联和守恒。
- `runner.mount(macros=[...])` 整组替换宏，省略保留，空列表卸载。已暂停的一轮继续原列表。通过 `on_terminate=路径` 启用终止存档，终止轮没有业务流水。

### 中断另存与分支续跑

`kernel.save_as(path)` 在宏返回后保存该次编辑。手动暂停后也可以直接用 `runner.save_as(path)`。另存路径不能指向加载时的原档。下面从第 1 轮末分出一份修改了政策的存档，两份分别续跑。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    base = TickRunner(world, strategies, mode="market", runtime="hot")
    base.step()
    original = base.save(1, Path(folder) / "original.json")
    previous = original.read_bytes()
    branch = TickRunner.load(original, strategies)
    branch.interrupt()
    assert branch.step() is None
    branch.state["gov"]["limit"] = 9
    edited = branch.save_as(Path(folder) / "edited.json")
    resumed = TickRunner.load(edited, strategies, version="2")
    assert resumed.state["gov"]["limit"] == 9
    resumed.step()
    base.step()
    assert original.read_bytes() == previous
```

轮前存档包含已完成轮次、控制轮次、下一条宏的位置、已处理的切换、工作状态和回滚状态。加载时不调用策略或宏，继续运行从保存位置开始。恢复时检查存档结构、内核约束和当前模式的必需入口。已提交计划按原顺序执行，成员相同的作用域保留下次调用轮次，新域在首次可决策轮调用。策略版本或宏列表变化本身不阻止续跑。

### 破产裁决与持续清算

银行每轮在偿债、判定违约后调用 `declare_bankruptcy(cases)`。返回 `(new_ids, actions)`，先按顺序裁决新增破产，再按顺序处理处置。旧策略仅返回企业 ID 序列时，处置为空。仍在清算的企业会再次出现在 `cases` 中，新裁决须排除 `bankrupt` 为真的企业。

`cases[e]` 是只读映射，含本次偿债后的 `cash`、`inventory`、`debts`、`claims`、`pending_orders`、`production`、`employed`、`accrued_wages` 和 `bankrupt`。债务和债权按整数 ID 查双方、到期轮、未偿额及是否工资，在途按订单 ID 查。此时 `kernel.gi` 仍对应上轮末。

沿用第 1 节世界，银行在第 1 轮裁决企业 3 破产并拍卖库存，第 2 轮交付后把现金转给政府。

```python
from driver.tick_runner import Auction, TransferAsset, SettleInKind, WriteOff, AssignClaim

def liquidate_firm(cases):
    if 3 not in cases:
        return [], []
    firm = cases[3]
    if not firm["bankrupt"]:
        return [3], [Auction(3, 4, 71, 2, 10)]
    if firm["cash"]:
        return [], [TransferAsset(3, 2, 0, firm["cash"])]
    return [], []

bank = dict(allocate=lambda: 1, declare_bankruptcy=liquidate_firm, admit=lambda fill: True)
liquidation = TickRunner(world, bank, mode="central", runtime="hot")
liquidation.run(3)
assert liquidation.ledger_of(2)[0]["hold"] == 20
assert liquidation.ledger_of(4)[71]["hold"] == 2
```

实物抵债用 `SettleInKind(e, debt_id, good_id, qty, amount)`，核销用 `WriteOff(e, debt_id, amount)`，整笔转让债权用 `AssignClaim(e, recipient_id, debt_id)`。现金还款仍只通过 `order_debts` 执行。拍卖占用本轮可安排的库存，须经准入、资源检查和计税，跳过后不自动重拍。其余处置不产生市场成交。详见[持续清算与终止](kernel/kernel-business.md#持续清算与终止)。

## 3. 流水与报告

**资产流水**默认关闭。传 `log="moves.jsonl"` 后按执行顺序追加，每行一个 JSON 对象，可读取追查，不提供修改接口。开启或关闭流水不改变模拟结果，也不影响存档。

| 字段 | 含义 |
|---|---|
| `tick`、`seq` | 执行轮次与轮内序号，序号从 0 开始 |
| `kind` | 用户的 `kind(template)` 返回值，内核不预设业务事件码 |
| `good_id`、`qty` | 资产 ID 和正整数存储量 |
| `src`、`dst` | 出账与入账位置，各为 `[entity_id, state]`。生产投入的 `dst`、生产入库的 `src` 为 `null` |

从起始快照和本次追加的起始字节偏移重放，逐格比较末态余额。流水只重建账格，完整续跑使用存档。

**[借款违约事件](kernel/kernel-business.md#借款违约)** 在原到期轮偿债后按笔判定，整轮提交后追加到 `runner.defaults`。每笔含 `tick`、`debt_id`、`creditor_id`、`debtor_id`、`default_amount`，金额为该笔未偿余额。欠薪不记，补付不撤销。传 `default_log="defaults.jsonl"` 可另存为每笔一行的文件。事件不进入存档或资产流水，恢复时可指定同一路径继续追加，不读取或补发历史事件。

| `run` 报告字段 | 读取方法 |
|---|---|
| `seed`、`ticks` | 本次种子和执行轮数 |
| `state_hash` | 从初始快照到第 T 轮共 T+1 个 SHA-256 摘要，按原始快照字符串的 UTF-8 字节计算，以十六进制显示 |
| `fingerprint` | 按轮次拼接上述摘要的原始字节，再取 SHA-256，输出十六进制 |
| `replay_match` | 本次流水两次重放结果均与实际末态账格相同时为 `True`，不一致为 `False`，未开启为 `None` |
| `defaults` | 本次运行提交的借款违约事件列表 |
| `bankrupt` | 按破产企业 ID 列出现金 `cash`、库存 `inventory` 和未偿债务 `outstanding` |

## 4. 对照实验

固定世界和轮数，只替换一个策略入口。每组使用相同的种子序列，至少两个不同种子。按组名和种子顺序读取报告。

```python
groups = experiment(
    mode="market", runtime="hot",
    world=world, strategies=strategies, entry="admit",
    alternatives={"放行": lambda f: True, "拒绝": lambda f: False},
    seeds=[42, 43], ticks=2,
)
assert groups["放行"][0]["fingerprint"] != groups["拒绝"][0]["fingerprint"]
```

本例的准入决定会改变实际交易。检查策略接入时先确认用例触发了差异，不要求所有策略或种子都产生不同结果。

编译对照实验中，`strategies` 传完整策略源码，`entry` 指定其中唯一的顶层函数名。每个对照组提供一个同名函数的源码，沿用原来的装饰器和其他函数。驱动在临时工程中逐组构建，每组的所有种子复用同一个原生程序。下例沿用第 1 节的 `world`，中央计划的商品指令也需经过准入。

```python
from driver.ese_driver import experiment

program = """
from ese import kernel

def allocate():
    kernel.plan.goods[1].add(seller_id=3, buyer_id=4, good_id=71, qty=1, price=10)
    return 30

def admit(fill):
    return True
"""
groups = experiment(
    world=world, strategies=program, mode="central", runtime="compiled",
    entry="admit", seeds=[42, 43], ticks=2,
    alternatives={"放行": "def admit(fill): return True",
                  "拒绝": "def admit(fill): return False"},
)
assert groups["放行"][0]["fingerprint"] != groups["拒绝"][0]["fingerprint"]
```

## 5. 编译策略与原生运行

### C0 运行方式与策略构建

新建模拟时分别指定策略运行方式 `runtime` 和经济模式 `mode`。用 `validate_config` 可在准备世界之前检查选择。热替换使用 `hot`，原生程序使用 `compiled`。两者都可以选择 `market` 或 `central`。

用 `compile_program` 检查纯策略函数，返回原生可执行文件路径。默认调用无参函数 `main`，也可以用命令行第一个参数选择其他无参函数。结果写到标准输出，采用 JSON。示例需要已安装 Cargo 和 rustc。

```python
import json
import subprocess
from ese.compiler import compile_program, validate_config

validate_config(runtime="compiled", mode="market")
source = """
def scale(x, factor=2):
    return x * factor

def main():
    out = []
    for i in range(4):
        if i != 1:
            out.append(scale(i, factor=3))
    return out, sum(out)
"""
exe = compile_program(source, "build/scale", filename="scale.py")
assert json.loads(subprocess.check_output([exe])) == [[0, 6, 9], 15]
```

只生成工程时用 `generate_project(source, directory, filename=...)`，再用 `build_project(directory)` 构建。使用独立的工程目录，同一目录重新构建会更新生成文件。Cargo 优先使用离线缓存，缺包时按本机 Cargo 配置重试。编译期间无需导入用户策略。文件名、行号、列号和原因随错误一起报告。

普通函数支持位置和具名实参、常量、分支、循环、解包、短路布尔运算、下标和切片。可调用 `len`、`min`、`max`、`sum`、`range`、`enumerate` 和列表的 `append`。空容器须能从写入或调用上下文推断用途。动态导入、反射、生成器和未映射调用在构建时拒绝。详见[自动转译范围](compiler/compiler.md#首版自动转译范围)。

策略入口、装饰器和宏可随普通函数一起构建。主体标签写成文本时传入 `roster` 名册路径。需要世界、`kernel` 通道、排程或宏的模拟请使用下节的内核执行入口。

### C1 原生模拟

以下示例使用第 2 节的 `factory_world`，其中企业 6 能执行配方 8。发布的二进制可直接通过命令行启动。

```python
from pathlib import Path
from subprocess import run

from ese.compiler.adapter import build_native

source = """
from ese import decide, kernel, interrupt

@decide(entity_id=6)
def produce(me, plan):
    plan.production[kernel.tick + 1].add(entity_id=6, recipe=8, batches=2)
    return plan, 30

def market():
    return [], [], []

@interrupt(when=lambda: kernel.tick == 2)
def inspect():
    kernel.state["gov"]["quota"] = 8
    kernel.run()
"""
from driver.tick_runner import build_world
from tempfile import TemporaryDirectory

exe = build_native(source, Path("build/factory"), filename="factory.py")
with TemporaryDirectory() as folder:
    root = Path(folder)
    build_world(factory_world).write(str(root / "world.bin"))
    run([exe, "--world", root / "world.bin", "--mode", "market", "--ticks", "1",
         "--seed", "7", "--save", root / "after-1.json"], check=True)
    run([exe, "--load", root / "after-1.json", "--ticks", "2",
         "--save", root / "after-3.json"], check=True)
```

新建须选择 `--mode market` 或 `--mode central`。当前模式分别需要无参 `market()` 或 `allocate()`。续跑使用 `--load`，沿用存档的模式和随机状态。`--ticks` 是本次继续执行的轮数。`--version` 指定本次策略版本，默认 `1`。修改源码后重新构建即可加载可恢复的旧档。

原生程序新建时可传 `--mi-period 7 --mi-noise 0.05 --gi-noise 0.03`，语义与[公开行情](#公开行情)相同。使用 `--load` 时只沿用存档中的统计配置，不能再传这三个参数。跨运行方式续跑须使用含本版统计和清算数据的运行存档。初始世界文件仍为 v9。

程序在标准输出中给出 `status`、`tick`、`mode`、逐轮 `reports` 和[运行报告](#3-流水与报告)的各字段。原生 JSON 的 `bankrupt` 中，企业和商品 ID 作为对象键时是字符串。传入 `--save` 时，运行完成保存轮末状态，中断或终止则保存当前 P0 和下一条宏的位置。`--interrupt` 在首次进入业务前暂停。宏内可调用 `kernel.save_as(path)` 另存，在函数返回后取状态。输出路径不能覆盖来源世界或存档。

命令行可分别指定三个追加写入的 JSONL 文件，路径须彼此独立，且与存档分开。

| 选项 | 内容 |
|---|---|
| `--log` | 每个已完成轮次的报告 |
| `--moves` | 七列资产流水，须在策略源码中定义 `kind(template)` |
| `--default-log` | 逐笔借款违约事件 |

开启资产流水时，从本次追加位置独立重放两次，核对末态账格。未开启时 `replay_match` 为 `null`。P0 人工修改账格不产生资产流水，此时应使用存档恢复。

需要在运行途中手动暂停时，启动原生程序时加 `--control-stdin --save paused.json`。向标准输入写入一行 `interrupt`，程序会在下一个 P0 先应用待生效切换，再暂停并保存。到该轮界前收到的多次请求合并为一次。可用 `--load paused.json --ticks 10` 从尚未处理的宏继续执行 10 轮。

`status` 为 `paused` 或 `terminated` 时，可加载对应 P0 存档继续。中断宏内的 `kernel.run()` 在当前函数返回后直接检查下一条宏。发生异常时，程序以非零状态退出，将原因写到标准错误，并保留来源存档。


也可从 Python 调用 `driver.ese_driver.run(world={"path": path}, strategies=exe, runtime="compiled", mode="market", seed=7, ticks=1)`，其中 `exe` 为 `build_native` 返回的可执行文件路径对象。返回值与原生程序输出一致。宏随程序构建。Python 的 `log` 和 `default_log` 分别对应 `--moves` 和 `--default-log`。如需原有的逐轮日志，使用命令行 `--log`。续跑和分支另存使用上述命令行选项。

### C2 原生扩展

`compile_program`、`generate_project` 和 `build_native` 接受 `extensions`。用完整 Python 函数名注册，允许传入映射或名称与配置的二元组序列。只有源程序实际调用的扩展会进入生成工程。依赖路径相对于 `filename` 所指的策略文件。保留这些依赖，才能在另一台机器重新构建。

以下例子在 `policy.py` 同一目录创建 `scale.c`，再用 Python 构建并执行。需要 C 编译器 Clang、LLVM 归档工具 `llvm-ar` 和对应平台的系统开发库。

```c
#include <stdint.h>

int32_t scale(int64_t x, uint32_t factor, int64_t *out) {
    if (x < 0 || (factor != 0 && x > INT64_MAX / factor)) return 1;
    *out = x * factor;
    return 0;
}
```

```python
import json
import subprocess
from ese.compiler import compile_program
from ese.compiler.extensions import target_platform

extensions = {
    "local_math.scale": dict(
        symbol="scale", abi="c",
        args={"x": "i64", "factor": "u32"}, returns="i64",
        dependency=dict(path="scale.c", link="local_scale", platform=target_platform()),
    )
}
source = """
from local_math import scale

def main():
    return scale(6, factor=7)
"""
exe = compile_program(source, "build/scale_c", filename="policy.py", extensions=extensions)
assert json.loads(subprocess.check_output([exe])) == 42
```

| 字段 | 调用规则 |
|---|---|
| `symbol` | Rust 公开函数路径或 C 链接符号。C++ 由提供者导出 `extern "C"` 包装函数 |
| `args` | 按参数次序列出类型，或使用形参名到类型的有序映射。类型列表按 `arg0`、`arg1` 等名称绑定 |
| `returns` | 标量或数组类型。数组默认与首个数组输入同形。也可用 `{"type": "f64[]", "like": 0}` 指定输入位置，或在 `like` 填形参名 |
| `abi="rust"` | `dependency=dict(name="math_lib", path="math_lib")` 指向带 `Cargo.toml` 的 crate，或用 `version="1.2.3"` 替换 `path` 锁定版本 |
| `abi="c"`、`abi="c++"` | `dependency` 提供 Rust 目标三元组 `platform`、链接名 `link` 和源码 `path`。静态库用 `path` 指向 `.lib` 或 `.a`，同时填 `header` 头文件路径。C++ 使用 `clang++` |

标量支持 `i64/u32/u64/f64`，C 侧对应 `int64_t/uint32_t/uint64_t/double`。数组支持 `i64[]` 和 `f64[]`，均为一维或矩形二维、行优先、连续缓冲区。每个数组占用的形参如下。

| 接口 | 数组输入 | 数组输出 |
|---|---|---|
| Rust | `&[T], &[usize]`，依次给出数据和各轴长度 | 末尾追加 `&mut [T], &[usize]`，函数返回 `()` |
| C ABI | `const T*, uint32_t, const uint64_t*`，依次给出数据、维数和各轴长度 | 末尾追加 `T*, uint32_t, const uint64_t*` |

Rust 标量结果直接返回。C ABI 标量结果由末尾的 `T *out` 写回，函数一律返回 `int32_t` 状态码。零表示成功，非零使本次调用失败，输出缓冲区被丢弃，模拟按整轮失败处理。外部库的声明和最终符号分别在编译、链接时核对，二进制库与头文件的一致性由提供者负责。

调用方分配输出。输入只读，所有借用只在本次调用中有效。禁止保存指针或让异常越过 ABI。第三方原生代码与模拟在同一进程执行，引入者负责安全、正确性、性能和确定性。

### C3 NumPy、SciPy 与定点写入

编译策略可以直接写 `import numpy as np`、`from scipy.linalg import inv`。构建时只注册策略用到的映射。下列调用使用 Rust 标准库实现，SciPy 的 `solve` 和 `inv` 经内置扩展映射到同一求解器。原生程序无需安装 Python、NumPy 或 SciPy。

下面复用第 1 节的 `world`，设置金额精度为 2 位、利率精度为 6 位。投入系数矩阵为 `A`，最终需求为 `y`，解 `(I - A) @ x = y` 得到总产出 `[5, 4]`。政府将总产出、两行均值和利率按世界精度写入下一轮政策。

```python
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from driver.tick_runner import build_world
from ese.compiler.adapter import build_native

source = """
from ese import kernel, RegulateDecl
import numpy as np
from scipy.linalg import inv

def regulate():
    A = np.array([[0, 0.5], [0, 0]])
    y = np.array([3, 4])
    B = np.eye(2) - A
    x = np.linalg.solve(B, y)
    check = inv(B) @ y
    table = np.array([[1], [2]]) + np.array([0.5, 1.5])
    means = np.mean(table, axis=1)
    return RegulateDecl((0, 1), {
        "first": kernel.fixed(x[0], precision="p"),
        "second": kernel.fixed(check[1], precision="p"),
        "low": kernel.fixed(means[0], precision="p"),
        "high": kernel.fixed(means[1], precision="p"),
        "rate": kernel.fixed(0.125, precision="r"),
    })

def market():
    return [], [], []
"""
exe = build_native(source, "build/production", filename="production.py")
with TemporaryDirectory() as folder:
    initial = Path(folder) / "world.bin"
    saved = Path(folder) / "after-1.json"
    build_world(dict(world, precision=2, rate_precision=6)).write(str(initial))
    subprocess.run([exe, "--world", initial, "--mode", "market",
                    "--ticks", "1", "--save", saved], check=True)
    assert json.loads(saved.read_bytes())["gov"] == {
        "first": 500, "second": 400, "low": 200, "high": 300, "rate": 125000,
    }
```

| 调用 | 参数与结果 |
|---|---|
| `np.array(data)`、`np.zeros(shape)`、`np.ones(shape)`、`np.eye(n)` | 一维向量或矩形二维数组。可传 `dtype=np.int64` 或 `dtype=np.float64`。`array` 默认按元素推断类型，其余默认浮点。 `eye` 创建方形单位阵 |
| `+ - * /`、`@` | 前四种按末轴对齐广播，各轴长度相等或其中一个为 1。混合类型或真除法提升为浮点。`@` 做内维相同的点积或矩阵乘法 |
| 下标、切片、`.shape`、`.T` | 可用负下标、非零步长和双轴切片。向量转置不变，矩阵交换两轴 |
| `np.sum`、`np.min`、`np.max`、`np.mean` | 默认对所有元素归约，`axis` 可指定单个轴。均值返回浮点，其他保留输入类型。空归约仅 `sum` 返回零 |
| `np.linalg.solve(a, b)`、`np.linalg.inv(a)` | `a` 为非空方阵，`b` 为同长度向量或同行数矩阵。解与 `b` 同形，逆矩阵与 `a` 同形，均为浮点 |

`kernel.fixed(x, precision="p")` 对应金额与商品数量，`precision="r"` 对应每轮利率。转换按实际输入的精确值缩放，最终只舍入一次，恰好居中取偶。结果须在 `i64` 范围内。人数、生产倍数、期限直接填整数。指令仍须通过内核的权限和业务校验。

未映射的函数和不支持的参数会在构建时报告源码位置。运行中出现越界、维度不符、除零、整数溢出、非有限值或奇异矩阵时，策略调用失败，整轮回滚。关于求解时的主元选择和累加顺序，见[数值函数契约](compiler/compiler.md#数值函数契约)。
