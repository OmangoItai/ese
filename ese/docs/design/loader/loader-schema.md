# ESE Loader Schema 与接口

本文是 Loader 的公共 API、声明结构、跨语言 DTO 和模板契约。架构与生命周期见 [loader.md](loader.md)，数值和随机算法见 [loader-numerics.md](loader-numerics.md)，验收见 [loader-acceptance.md](loader-acceptance.md)。

## 1. Python 接口

### 1.1 基本用法

前三段分别展示模板、规模预检和手工声明。在空目录内按顺序执行，§1.4 使用第三段的世界文件。第一段使用[小型社会](loader-templates.md#3-小型社会)。使用模板的基准户数与企业数，调用方显式给出种子和两项精度。

```python
from ese.loader import World

w = World.preset(
    "小型社会", seed=42, precision=2, rate_precision=6,
)
built = w.build()
w.export("small.bin")
assert built.world.n_entities == 7
```

下面注册最小的三商品模板，预估千万户和百万企业所需资源。这里只校验声明和预估上界。若要实际展开，另行核对内存并按资源预警流程确认。

```python
from ese.loader import World, sample, uniform

keys = ("ore", "steel", "car")
World.templates.register("industrial-inputs", 1, dict(
    pay_period=30, tax_ratio=(0, 1), initial_mi={key: 1 for key in keys},
    bank=dict(money=0, stock={}), government=dict(money=0, stock={}),
    goods={key: dict(delivery=1) for key in keys},
    recipes={key: dict(inputs={}, outputs={key: 1}, workers=1, duration=1) for key in keys},
), aliases=["工业基础数据"], default=True)
w = World.preset("工业基础数据", seed=42, precision=2, rate_precision=6)
w.households(10_000_000, people_per_household=3, money=5000)
firms = w.enterprises(
    1_000_000, products=sample(3), stock_per_product=100,
    wage=uniform(80, 120), money=uniform(10_000, 50_000),
)
firms[:10].set(wage=120)
assert w.validate().ok
assert w.estimate().items
```

手工构建：

```python
from ese.loader import World

w = World(
    seed=42, precision=2, rate_precision=6, pay_period=30,
    tax_ratio=(1, 10), initial_mi={"石油": 5, "铁": 10, "汽车": 100},
)
w.bank("央行", money=0, stock={})
w.government("政府", money=0, stock={})
w.good("石油", delivery=1)
w.good("铁", delivery=2)
w.good("汽车", delivery=5)
w.recipe({"石油": 1, "铁": 1}, {"汽车": 1}, workers=1, duration=10)
w.households(100, people_per_household=3, money=500)
w.enterprise("汽车厂", products=["汽车"], wage=100, money=50000,
             stock={"石油": 20, "铁": 20})
w.export("world.bin")
```

### 1.2 调用契约

所有新建入口必须显式提供 `seed`、`precision` 和 `rate_precision`。`seed` 为 `u64`；两项精度为非负整数小数位数，并须通过内核范围检查。

| 调用 | 返回值与副作用 |
|---|---|
| `World(*, seed, precision, rate_precision, pay_period, tax_ratio, initial_mi, batch_size=10_000, warning_bytes=1_000_000_000)` | 新建空声明集 |
| `World.preset(key, *, seed, precision, rate_precision, version=None, batch_size=10_000, warning_bytes=1_000_000_000, **overrides)` | 合并模板和覆盖项，返回可编辑 `World` |
| `World.load(path, *, seed=None, batch_size=10_000, warning_bytes=1_000_000_000, confirm_large=False, roster=None)` | 加载初始世界并生成可编辑声明；不得重跑模板或抽样 |
| `w.validate()` | 返回声明校验报告，不发布结果 |
| `w.build(*, confirm_large=False)` | 返回当前 revision 的不可变 `BuildResult` |
| `w.export(path, *, overwrite=False, confirm_large=False)` | 构建或复用结果，原子导出，返回输出路径 |
| `w.export_roster(path, *, overwrite=False)` | 导出当前会话可得的名称，不改变世界文件 |
| `w.preview(*, sample_size=10_000, seed=0)` | 返回预览报告，不展开全部主体 |
| `w.analyze(*, sample_size=10_000, seed=0)` | 按当前修订选择正式记录或预览，返回[经济分析](model.md#3-经济分析) |

对象入口：

- `bank`、`government`、`good`、`recipe` 返回本世界内的对象引用；名称可省略。
- `households(count, ...)`、`enterprises(count, ...)` 返回 `Batch`；单户、单企入口返回对象引用。
- 所有引用不得跨世界使用。用户不得指定新对象的数字 ID。
- 模板生成所需但未提供的参数属于合并后缺失项，不得由 Loader 静默补默认值。

### 1.3 批次与修改

- `Batch` 使用从 0 开始的原始批内序号。索引返回对象引用，切片返回同一批次的视图，切片不重新编号。
- `set(**fields)` 适用于对象、批次和切片。对同一对象同一字段，多次显式赋值按调用顺序取最后一次。
- 一次 `set()` 必须先完整验证字段和结构，再提交；失败不得部分赋值。
- `rename(name)` 只修改 Loader 名称元数据，递增 revision，但不改变世界文件字节或随机流。`replace_industry(key)` 只能作用于完整企业批次，解析新候选集并重建计划，不得作用于切片。
- 分布始终按原始批内序号求值。改变其他批次的数量、分块大小或是否预览，不得改变本批随机结果。
- `BuildResult.batches` 只提供 ID 范围和惰性视图；不得为了提供该接口生成百万个 Python 包装对象。

### 1.4 离线编辑

`World.load` 只接受初始世界文件，不接受 Engine 或运行存档。加载保留数字 ID、人口、存款、库存、配方、企业参数、两项精度、发薪周期、初始税率和初始单价。

```python
w = World.load("world.bin")
w.get_entity(103).set(money=80000)
w.households(10, people_per_household=2, money=500)
w.export("world_v2.bin")
```

已加载对象通过类别和 ID 获取：`get_entity(id)`、`get_good(id)`、`get_recipe(id)`、`get_entity_label(id)`、`get_good_label(id)`。注册入口与查询入口不得依靠参数类型重载猜测语义。

首版规则：

1. 允许修改初始值和追加对象；禁止删除、重编号、改变主体类别、修改已有 ID 或两项精度。
2. 集合字段整体替换；映射字段按 `set()` 明确给出的映射整体替换，不做隐式键合并。
3. 单独 `.bin` 不含名称，已加载对象不能按原名称查询。新对象可在当前会话命名；名称仍不写入世界文件。
4. 新声明引入随机规则时，`World.load` 必须显式提供 `seed`；该种子只服务本次新增规则，不影响已加载字段。
5. 修改后重新校验全部引用、ID 水位和汇总量。只允许另存新路径，禁止源文件及其规范化路径、大小写别名、符号链接或硬链接别名。
6. 原文件、已交付 `BuildResult`、已启动 Engine 和运行随机序列均不受编辑影响。

### 1.5 诊断与失败

诊断至少包含严重级别、稳定错误码、声明位置、批次键、批内序号或 ID、字段路径、实际值和约束。错误按声明顺序、批内序号和字段路径稳定排序；重复项可合并，但须保留首次位置和次数。

- 静态校验应收集所有可独立判断的错误。上游缺失时跳过依赖检查，继续检查无关对象。
- 非法值、非法引用、版本不兼容、非有限数、算术溢出和资源检查失败不得被边界截取或确认操作掩盖。
- 存在错误时抛出携带汇总报告的 `ValidationError`；警告不隐式升级为错误。
- 文件、版本和不可恢复资源错误可以立即终止；不得发布未通过内核校验的结果。

首版至少提供以下错误码类别：`SCHEMA`、`REFERENCE`、`NUMERIC`、`CAPACITY`、`TEMPLATE`、`VERSION`、`RESOURCE`、`IO`、`INTERNAL`。稳定错误码和机器可读字段属于公共接口，诊断文案可以迭代。

## 2. IR 与 FFI 字段级契约

以下使用 Rust 风格声明描述逻辑 Schema，字段名、类型、可空性和排序均属于契约。`String` 必须为有效 UTF-8；`Vec` 不隐含去重，重复项是否合法由各项约束明确给出。

### 2.1 通用值与声明表示

```text
Decimal {
    negative: bool,
    digits: String,       // 仅 ASCII 数字，零为 "0"，非零无前导零
    exponent: i32,        // value = ±integer(digits) × 10^exponent
}

SourceSpan {
    origin: String,       // 模板键加版本，或用户脚本提供的逻辑来源名
    line: u32,
    column: u32,
}

ObjectRef {               // 仅 Python 使用，不进入 FFI
    world_uid: u128,
    kind: ObjectKind,
    declaration_ordinal: u32,
}

OverrideDecl {
    sequence: u64,        // World 内单调递增，决定 last-write-wins
    start: u32,
    stop: u32,            // 批内左闭右开区间
    field: FieldPath,
    value: OverrideValue,
    source: SourceSpan,
}
FieldPath =
    PeoplePerHousehold | Money | Wage | Products | StockPerProduct
  | Stock { good_key: String } | Labels
OverrideValue = Numeric(NumericRule) | Products(ProductRule) | Labels(Vec<u32>)
```

零的规范形式固定为 `negative=false, digits="0", exponent=0`。Python 浮点先经 `repr` 再规范化成 `Decimal`；映射在声明边界转成按声明键排序的 `Vec`，禁止把 Python dict 的迭代序带入生成。

`Declaration IR` 由以下顶层字段组成：

| 字段 | 类型与含义 |
|---|---|
| `revision` | `u64`，每次成功编辑递增 |
| `world` | 生成种子、两项精度、发薪周期、税率和 Loader 选项 |
| `institutions` | 恰好一个 `BankDecl` 和一个 `GovernmentDecl`，含符号引用、名称、初始资产和标签 |
| `goods / recipes / labels` | 各自按声明顺序保存，使用稳定声明键和符号引用 |
| `batches` | `Vec<BatchDecl>`，家庭和企业统一表示；单个对象等价于 `count=1` 的批次 |
| `initial_mi` | `Vec<InitialPriceDecl>`，商品可为键、唯一名称或已加载 ID |
| `overrides` | 各批次内的 `Vec<OverrideDecl>`，保留原始 `sequence` 和源码位置 |

Resolver 将符号引用解析为 ID，并将同一字段的 overrides 合并为有序、互不重叠的区间；后写区间覆盖先写区间，未覆盖部分使用 base rule。此合并复杂度不得依赖批次主体数。

### 2.2 Expansion Plan：Python → Rust

```text
ExpansionPlan {
    format_version: u32,
    generator_version: u32,
    revision: u64,
    seed: u64,
    precision: u32,
    rate_precision: u32,
    pay_period: u32,
    tax_ratio: (i64, i64),
    institutions: [InstitutionPlan; 2],
    goods: Vec<GoodPlan>,
    recipes: Vec<RecipePlan>,
    batches: Vec<BatchPlan>,
    initial_mi: Vec<InitialPricePlan>,
    sources: Vec<SourceSpan>,
}

InstitutionPlan {
    kind: Bank | Government,
    entity_id: u32,
    money: Decimal,
    stock: Vec<StaticHolding>,
    label_ids: Vec<u32>,
    source: u32,                  // sources 下标
}

StaticHolding { good_id: u32, qty: Decimal }
GoodPlan {
    key: String,                  // 模板稳定键或 good:{declaration_ordinal}
    good_id: u32,
    delivery_duration: u32,
    label_ids: Vec<u32>,
    source: u32,
}
RecipePlan {
    key: String,
    recipe_id: u32,
    inputs: Vec<StaticHolding>,
    outputs: Vec<StaticHolding>,
    workers: i64,
    duration: u32,
    source: u32,
}

BatchPlan {
    key: String,
    kind: Household | Enterprise,
    count: u32,
    first_entity_id: u32,
    variables: Vec<VariableDecl>,
    fields: BatchFields,
    source: u32,
}
VariableDecl { key: String, rule: NumericRule, bounds: Option<Bounds> }
Bounds { low: Option<Decimal>, high: Option<Decimal> }

FieldPlan<T> {
    base: T,
    segments: Vec<OverrideSegment<T>>,
}
NumericFieldPlan {
    base: NumericRule,
    segments: Vec<OverrideSegment<NumericRule>>,
    bounds: Option<Bounds>,       // 整个字段共用；普通 set() 不修改 bounds
}
OverrideSegment<T> {
    start: u32,
    stop: u32,
    rule: T,
    source: u32,
}

BatchFields =
    Household {
        people_per_household: NumericFieldPlan,
        money: NumericFieldPlan,
        labels: FieldPlan<Vec<u32>>,
    }
  | Enterprise {
        products: FieldPlan<ProductRule>,
        wage: NumericFieldPlan,
        money: NumericFieldPlan,
        stock: Vec<StockField>,
        stock_per_product: Option<NumericFieldPlan>,
        industry: Option<String>,
        labels: FieldPlan<Vec<u32>>,
    }
StockField {
    good_id: u32,
    good_key: String,
    rule: NumericFieldPlan,
}

NumericRule =
    Constant(Decimal)
  | Ref(String)
  | Distribution(Distribution)
  | Expr(Expr)
Expr =
    Constant(Decimal)
  | Ref(String)
  | Binary { op: Add | Sub | Mul | Div | Min | Max,
             left: Box<Expr>, right: Box<Expr> }
Distribution =
    Uniform { low: Decimal, high: Decimal }
  | Normal { mu: Decimal, sigma: Decimal }
  | Lognormal { mu: Decimal, sigma: Decimal }
  | Choice { values: Vec<Decimal>, weights: Option<Vec<Decimal>> }

ProductRule =
    Explicit(Vec<u32>)
  | Sample { k: u32, candidates: Vec<CandidateGood> }
CandidateGood { good_id: u32, good_key: String }
InitialPricePlan { good_id: u32, rule: NumericRule, source: u32 }
```

约束如下：

- `goods`、`recipes` 按各自 ID 升序；`batches` 保持 ID 规划顺序；`initial_mi` 按 `good_id` 升序，其流内对象序号就是该 Vec 下标。
- 所有 ID 列表、显式 `products` 和 `candidates` 按 ID 升序且不得重复。`segments` 按 `start` 升序、互不重叠，并满足 `start < stop ≤ count`。
- `variables` 按规范拓扑序排列，每个键在批内唯一；`Expr::Ref` 只能引用当前对象已经求值的变量。
- `Distribution` 只允许作为变量或直接字段的根规则；`Expr` 通过 `Ref` 引用随机变量，避免出现无法定位随机流的嵌套分布。
- `stock_per_product` 对每个实际选中的商品分别求值，流字段为 `f:stock_per_product:<good_key>`；显式 stock 使用 `f:stock:<good_key>`。固定值规则不消耗随机数。
- `good_key` 只用于稳定随机流和诊断，不是展示名称。模板商品必须提供稳定键；手工商品缺省使用声明序号键，其稳定性规则与自动批次键相同。
- `set()` 只接受 `FieldPath` 已列出的字段；`industry` 只能替换整个批次的声明后重新规划，不能做局部覆盖。名称通过独立的 `rename()` 修改，不进入 FFI。
- `format_version` 是 FFI Schema 版本，不等于内核世界文件版本；任一字段破坏性变更都必须提升该版本，混合版本直接拒绝。

规范字段路径固定为：`people_per_household`、`money`、`wage`、`products`、`stock_per_product:<good_key>`、`stock:<good_key>` 和 `initial_mi`；进入随机流时添加 `f:` 前缀，变量添加 `v:` 前缀。

### 2.3 WorldDefinition：Expander → Kernel

```text
WorldDefinition {
    n_entities: u32,
    entity_kinds: Vec<EntityKind>,       // Vec 下标即 entity_id
    catalogue: Vec<GoodDef>,
    holdings: Vec<HoldingDef>,
    bank_id: u32,
    government_id: u32,
    entity_labels: Vec<EntityLabels>,
    household_count: u32,
    households: Vec<HouseholdDef>,
    enterprises: Vec<EnterpriseDef>,
    recipes: Vec<RecipeDef>,
    precision: u32,
    rate_precision: u32,
    pay_period: u32,
    tax_ratio: (i64, i64),
    initial_mi: Vec<PriceDef>,
}

EntityKind = Sink | Bank | Government | Household | Enterprise  // Sink 仅用于 0 号位
GoodDef { good_id: u32, delivery_duration: u32, label_ids: Vec<u32> }
HoldingDef { entity_id: u32, good_id: u32, qty: i64 }
EntityLabels { entity_id: u32, label_ids: Vec<u32> }
HouseholdDef { entity_id: u32, population: i64, money: i64 }
EnterpriseDef { entity_id: u32, products: Vec<u32>, wage: i64 }
RecipeDef {
    recipe_id: u32,
    inputs: Vec<QuantityDef>,
    outputs: Vec<QuantityDef>,
    workers: i64,
    duration: u32,
}
QuantityDef { good_id: u32, qty: i64 }
PriceDef { good_id: u32, price: i64 }
```

`WorldDefinition` 必须包含 [kernel-world.md §1.1](../kernel/kernel-world.md#11-启动前必备数据用户提供) 的完整数据，不得包含名称、模板路径、分布表达式或 Python 对象。

此层全部数值已经是存储整数。`population` 和 `workers` 不缩放，其余数量、金额、工资和价格使用 `p`。`holdings.qty` 必须为正，零值记录不得出现；`good_id=0` 表示现金，普通库存使用 `good_id≥2`。

`n_entities` 含汇点，须等于 `3 + household_count + enterprises.len`。`entity_kinds.len == n_entities`，`households.len == household_count`。按 [§1.1](../kernel/kernel-world.md#11-启动前必备数据用户提供) 逐个 ID 核对，只有 0 号位是 `Sink`，`Bank` 和 `Government` 各一次且分别对应 `bank_id`、`government_id`，其余登记与家庭、企业记录一一对应。禁止缺项、重叠或未知类别。

所有记录按主键升序且主键唯一，`holdings` 按 `(entity_id, good_id)` 排序。家庭 `money` 必须与对应现金 holding 一致。`products`、`label_ids`、配方输入和输出分别按 `good_id` 或 `label_id` 升序去重。

### 2.4 NativeBuildResult 与跨语言所有权

```text
NativeBuildResult {
    world: InitialWorld,               // Rust 拥有的不可变对象
    batches: Vec<BatchView>,
    diagnostics: Vec<Diagnostic>,
    stats: BuildStats,
    fingerprint: String,
}
BatchView { key: String, kind: Household | Enterprise,
            first_entity_id: u32, count: u32 }
BuildStats { generated_entities: u64, nonzero_holdings: u64,
             peak_resident_bytes: Option<u64>, encoded_bytes: Option<u64> }
Diagnostic {
    severity: Warning | Error,
    code: String,
    source: Option<u32>,
    batch_key: Option<String>,
    batch_index: Option<u32>,
    entity_id: Option<u32>,
    field_path: Option<String>,
    actual: Option<String>,
    expected: Option<String>,
    message: String,
}
```

FFI 的辅助返回类型：

```text
ResourceEstimate { items: Vec<ResourceItem> }
ResourceItem { kind: GenerationMemory | RuntimeMemory | Disk,
               scope: String, value: EstimateValue }
EstimateValue = Known { low: u64, high: u64 } | Unavailable { reason: String }
LoadLimits { max_file_bytes: u64, max_entities: u64,
             max_goods: u64, max_holdings: u64 }
LoadPreflight { world_version: u32, file_bytes: u64,
                estimate: ResourceEstimate }
LoadedWorld { world: InitialWorld, definition: WorldDefinition }
ExportReceipt { path: String, fingerprint: String,
                written_bytes: u64, durable: bool }
```

FFI 固定为以下粗粒度入口：

```text
estimate(plan: &ExpansionPlan) -> ResourceEstimate
expand(plan: ExpansionPlan, policy: ExecutionPolicy) -> NativeBuildResult
preflight(path: Path, limits: LoadLimits) -> LoadPreflight
load(path: Path, policy: ExecutionPolicy) -> LoadedWorld
export(world: &InitialWorld, path, overwrite: bool) -> ExportReceipt
```

`ExecutionPolicy` 包含 `batch_size: u32`、`warning_bytes: u64` 和 `confirmed: bool`。`export` 只读取已构建世界；`LoadedWorld.definition` 是加载时生成的独立结构化副本，供 Python 重建离线编辑声明，不与初始世界共享可变内存。

- 交互确认由 Python 在 `expand/load` 前完成；Rust 不调用 Python 回调。需要确认但未确认时返回 `RESOURCE_CONFIRMATION_REQUIRED`，Python 提示后以 `confirmed=true` 重试。
- Plan 中的字符串和容器在提交时复制或移动到 Rust；FFI 返回后不得保留 Python 内存指针。
- `InitialWorld` 由 `Arc` 共享只读数据。Python `BuildResult`、Encoder 和 Engine 可以持有同一个 Arc；Engine 的可变运行状态另行分配，不得写回初始世界。
- 构建失败只返回诊断，不返回部分 `InitialWorld`。Python 的 `BuildResult` 是 NativeBuildResult 的只读包装。
- 禁止以 JSON/dict 字段猜测替代上述类型化入口，禁止在展开循环中回调 Python。

## 3. 核心数据契约

### 3.1 对象字段

| 对象 | 输入及约束 |
|---|---|
| 商品 | `delivery` 为非负 `u32`；`labels` 为商品标签序列 |
| 配方 | `inputs`、`outputs` 为商品引用到正数量的映射，输出非空；`workers` 为非负整数；`duration` 为非负 `u32` |
| 家庭 | `people_per_household` 为每户非负整数人数；`money` 为整户非负存款 |
| 企业 | `products` 为可生产商品集合。`industry` 是批量生成企业时[复用这份商品清单](#41-按产业生成)的便捷写法。`wage` 为非负工资。`stock_per_product` 不得与同一商品的显式 `stock` 重复赋值 |
| 企业、机构持有量 | `money` 为非负现金；`stock` 为一般商品引用到非负数量的映射；零值不写稀疏账格 |

补充约束：

- 银行和政府各唯一。主体标签与商品标签分别编号，同名不建立产业关系。
- 每种企业可生产商品必须存在对应产出配方。配方人数在开工时占用劳动力，不作为库存消耗。
- `wage` 是每名员工每 `tick` 的工资；Loader 不按 `pay_period` 折算。计薪、入债和实付由内核执行。
- `initial_mi` 将每种一般商品映射到初始单价，由用户或模板提供。缺价、重复引用同一商品或引用保留 ID 均拒绝生成。世界文件仅保存解析后的 `PriceDef` 序列，不保存运行期的行情、全局信息、窗口或噪声配置。[首次启动检查](../kernel/kernel-world.md#13-启动校验)据此填入各商品的 `price_avg`，其他行情字段留空，并从世界状态测算 `gi`。
- `tax_ratio=(分子, 分母)` 的分母必须为正，分子位于零与分母之间；零税率也必须显式提供。
- 金额、商品数量、单价、工资使用世界精度 `p`；每轮借贷利率使用 `r`。人数、产线倍数和期限不缩放。

### 3.2 ID 与引用

保留 `entity_id=0` 给世界汇点，`good_id=0` 给现金，`good_id=1` 给劳动力。一般商品从 2 开始。

| 对象 | 新建世界 | 离线追加 |
|---|---|---|
| 主体 | 汇点 0、银行 1、政府 2。家庭占 `[3, 3+H)`，企业占 `[3+H, 3+H+E)`。类内按批次声明顺序和批内序号排列 | 仅可追加家庭和企业。保留原 ID，从原 `n_entities` 起按新增声明顺序追加，同类 ID 可分段 |
| 一般商品 | 按声明顺序从 2 起 | 从既有最大商品 ID 与 1 的较大值之后追加 |
| 配方、主体标签、商品标签 | 各自从 0 起按首次声明顺序编号 | 在各自编号空间末尾追加 |

Planner 在展开前完成 ID 规划，Expander 不得改变顺序。所有计数、加法和水位必须检查 `u32` 容量。

新建世界修改户数可以移动企业最终 ID，内部引用必须在编号后统一解析。加载后按主体登记表判断类别，禁止用连续 ID 区间反推类型。批量追加必须同步扩展账本、户数、主体登记和索引。

### 3.3 名称与名册

Loader 分别维护主体标签和商品标签的文本与 `label_id` 双向映射，编号沿用 §3.2。重新加载世界后，可从配套名册的对应类别恢复映射。仅有 `.bin` 时不推断标签文本。

Loader 不自动命名。模板别名和企业声明中的 `industry` 都不自动成为主体名称。名称只在 Loader 侧解析，禁止进入内核对象、世界文件或运行存档。

名册是可选 UTF-8 CSV，固定列为 `kind,id,name`，按类别和 ID 排序，只输出当前会话已知且非空的名称。`kind` 区分主体、一般商品、配方、主体标签和商品标签。名册缺失不得阻止加载，名册内容不得参与随机流和世界指纹。

### 3.4 数值表示与写入

声明及不含连续超越函数的表达式使用任意精度整数和有理数：

```text
字面量       十进制系数 × 10^指数，转为最简有理数
+ - × ÷      精确求值；除零报错
min / max    精确比较
存储整数     round_even(x × 10^d)
实际值       存储整数 / 10^d
```

- 接受 Python 整数、有限浮点数和精确十进制字符串。浮点数在 Python 边界取 `repr(value)` 的十进制文本；拒绝布尔值、NaN 和无穷值。
- 字面量及中间有理数的十进制位数上限为 4096；超过限制报 `NUMERIC`，不得以浮点或截断规避资源限制。
- 含 `normal` 或 `lognormal` 的表达式按 [loader-numerics.md §4.4](loader-numerics.md#44-确定性的采样算法) 求值。binary64 最终也按其二进制精确值转换为有理数，再执行一次居中取偶。
- 写入金额、利率和其他定点字段时检查 `i64` 范围；精度和中间乘法同时满足内核 `i128` 约束。人数、计数和期限必须是非负整数。
- 手工配置非法值始终报错。只有随机表达式结果允许按 [loader-numerics.md §4.5](loader-numerics.md#45-边界截取) 截取。

## 4. 模板、产业与预览

### 4.1 按产业生成

批量生成企业时，可以把多批企业共用的可生产商品清单写一次。例如先声明 `w.industry("mills", products=[steel])`，以后各批写 `industry="mills"`，就能复用 `products=[steel]`。其中 `steel` 是已登记的商品引用。Loader 还可按 `"mills"` 分配和统计企业数量。

候选商品须已登记且存在对应产出配方。显式引用非法商品属于结构错误。生成后，[企业定义](#23-worlddefinitionexpander--kernel)用 `products` 记录生产范围，内核不保存 `industry`。主体标签由 `labels` 单独声明。复用清单不会指定配方或建立上下游关系。[开工时](../kernel/kernel-business.md#47-裁员生产与完工)配方的每项产出都须在企业的 `products` 中。[出售商品](../kernel/kernel-market.md#42-逐笔执行拟成交--p33)不受这份清单限制。

同一组产业只能使用显式数量或“总数 + 权重”之一。权重模式使用最大余数法：

```text
base[i] = floor(N × w[i] / W)
rem[i]  = N × w[i] − base[i] × W
left    = N − Σ base[i]
```

按 `rem` 降序为前 `left` 个产业各补 1 家，同余按产业声明顺序。权重使用精确有理数，零权重产业不得分得企业，分配不消耗随机数。例如 10 家按 1∶1∶1 分配为 4、3、3。

### 4.2 产业检查

结构校验始终执行；产业检查由模板或脚本启用。引用未登记商品是错误，已登记原料供给不足是允许保留的经济缺口。

| 检查 | 必要输入 | 输出 |
|---|---|---|
| 产业构成 | 目标数量或占比、实际批次数量 | 数量、占比和偏差 |
| 上下游依赖 | 配方投入产出、企业生产范围 | 候选供应企业、无来源投入 |
| 产能 | 统一统计期、目标产量、生产路径、单企产能和开工假设 | 需求量、可供量和缺口 |
| 用工 | 开工时序、并发产线、每倍人数、家庭人口 | 各时点需求及峰值缺口 |
| 初始库存 | 原料库存、开工批次、首批到货时间 | 可开工批数和短缺量 |

```text
原料需求[g]  = Σ(配方 r) 期间开工倍数[r] × 每倍投入[r,g]
原料缺口[g]  = max(0, 原料需求[g] − 同期可用于该用途的库存及到货[g])
并发用工[t]  = Σ(时点 t 占用人员的任务 j) 计划倍数[j] × 每倍所需人数[j]
用工峰值缺口 = max(0, max_t(并发用工[t] − 同期可供劳动力[t]))
```

零耗时任务在开工时点占用并立即释放人员。跨期重复使用的劳动力不得重复累计为人口需求，同一批货物不得重复计入可供量。检查只评估声明的排程，不替代内核按实际资源确定开工倍数。

所有量必须具有相同商品单位和统计期。缺少输入时报告缺失项和不可推算指标，禁止将未知量当作 0。检查不得自动增删企业、修改配方或补充资产，也不得把预期产出提前计作可用库存。

### 4.3 模板解析与发布

模板由稳定键和版本唯一定位。中英文名映射到同一模板；未指定版本时使用生成器随附的默认版本。相同键和版本的内容不可原地变更。

- 允许单继承，父模板必须锁版本，禁止循环继承。按父模板、子模板、用户覆盖的顺序解析。
- 映射按键合并；标量、序列、配方和分布按项整体替换。独立追加对象与覆盖已有声明必须区分，重复批次键报错。
- 模板内每批必须有稳定键。两项精度始终由新建世界的调用方提供。
- `validate()` 报告模板键、实际版本、父模板版本、生成器版本和种子。
- 完整社会模板必须附基准规模、统计期、最终需求、生产路径、产能、开工假设、到货安排、用工和初始资产规则；只有目录或配方的模板不得标为完整社会模板。

完整模板发布前，在声明的基准规模和种子下核对：

```text
期初库存 + 期间产出 = 中间消耗 + 最终使用 + 期末库存
```

同时检查所有投入的生产来源、排程时点库存非负、目标产能、并发用工和首批到货前库存。基准验收不保证用户修改规模后仍无缺口，也不替代运行时策略和内核行为。

### 4.4 经济数据预览

预览输入为已解析的 `Expansion Plan`，输出规模结构、资产分布、已启用的产业检查及资源估算。

- 确定值给出值和单位；抽样值标注估算、样本量、预览种子和区间；缺失输入留空；未启用检查标为未执行。
- 预览使用自己的 `seed`，默认 0，与正式生成随机流完全分离。`sample_size` 必须为正整数。
- 预览不得展开全部主体、发布世界、改变 revision、占用正式批次 ID 或推进正式抽样序号。
- 正式生成后的产业检查使用实际记录；跳过预览不得跳过资源检查。

### 4.5 主动求解产业结构

用户可从人口与人均需求推算各商品的最终需求，也可直接给出同一统计期的最终需求。求解模块依据用户或模板给出的假设，分步推导候选世界。

| 推导目标 | 所需条件 | 需核对的结果 |
|---|---|---|
| 各商品总产出 | 最终需求、生产路径、单位投入和期初期末库存目标 | 分商品核对中间消耗、最终使用与库存变化 |
| 企业和用工配置 | 单企产能、开工率、企业数量取整规则、配方用工与生产时长 | 取整后的实际产能、各时点用工与可供劳动力 |
| 初始库存与资金 | 开工、到货、收付款和发薪时点，价格、工资与周转假设 | 首批到货前的备料和各时点的资金缺口 |

固定投入系数、生产路径确定且各商品期初期末库存相等时，求满足 `x = A x + d` 的非负总产出 `x`。其中 `A[i,j]` 为每生产一单位商品 `j` 所需的商品 `i` 数量，`d` 为最终需求。库存有变化时，按 [§4.3](#43-模板解析与发布) 逐项计入库存增减。总产出本身不能唯一确定企业数、排程或资产分布。

求解结果沿用现有声明和[产业检查](#42-产业检查)。区分输入缺失、给定条件下无可行解和具体排程的资源缺口，说明受影响的商品、时点或约束。不得静默更改需求或补充资源。固定单产出路径的现行接口、精确求解、候选声明和手算对照见[模型契约](model.md)。更一般的替代配方、联产、求解算法、无可行解及资源不足时的处置策略均为 [待确认]。

### 4.6 官方社会模板体系

四个模板都按 [§4.3](#43-模板解析与发布) 的完整社会模板契约组织。M3 交付小型社会，M6 交付农业社会、工业社会和现代工业社会。规模、配方、初始资产、基准排程和核算预期由[官方社会模板施工规格](loader-templates.md)统一规定。

| 资料 | 保存内容 | 用途 |
|---|---|---|
| 模板声明 | 商品、配方、产业批次、家庭、企业、银行、政府及初始资产规则 | 供 `World.preset` 加载和用户修改，作为生成参数的唯一来源 |
| 参数依据 | 随模板记录关键参数的含义、单位、时间口径和选择理由，区分建模假设、推导值与有来源的数据 | 解释经济假设，保留推导关系或数据出处，便于追溯 |
| 基准场景 | 模板键与版本、规模、种子、两项精度、统计期、最终需求、开工与到货排程 | 复现发布时的检查条件，区分原始基准与用户覆盖后的场景 |
| 验收预期 | 独立核算的分商品平衡表、分时库存、产能和并发用工等预期结果 | 与正式生成记录对照，避免用待验程序的输出直接充当预期值 |

参数依据从首个模板开始保存。说明文字和验收预期留在 Loader 侧，不写入 `WorldDefinition`。正式发布时须能从随附模板复现基准。

#### 4.6.1 小型社会

用一个农场、一个面包坊和两户家庭组成可手算的短链。按[小型社会基准](loader-templates.md#3-小型社会)检查小麦补货、面包交付和并发用工，供教学、理论验证与策略调试使用。M3 不依赖主动求解或运行时策略。

#### 4.6.2 农业社会

[农业社会](loader-templates.md#4-农业社会)以粮食生产、加工和家庭需求为主，说明可用资源如何限制产能，用于研究人口变化、粮食供给和短缺。

#### 4.6.3 工业社会

[工业社会](loader-templates.md#5-工业社会)以能源、原材料、中间品和最终消费品组成多级产业链。机械备件回到上游生产，用于研究上游供给变化如何影响下游开工。

#### 4.6.4 现代工业社会

[现代工业社会](loader-templates.md#6-现代工业社会)以细分行业、多级供应网络和多种生产路径为重点。基准须说明实际采用的路径，便于比较产业关联、政策干预和风险传播。

### 4.7 经济分析与报告

通用分析功能面向官方模板和用户自建世界。依据声明、基准排程与正式生成记录计算指标，生成投入产出表、产业关系图和统计图表。明确区分计划量、实际生成量和预览估计值。资料不足时列出缺项，沿用 [§4.4](#44-经济数据预览) 的标注规则。

四套模板共用一份总报告[《Loader 经济学原理与社会模板分析》](../../../../research/loader/README.md)。数值和图表由程序生成，经济学解释由作者撰写。

- 说明理论基础、数学模型、产业推导方法和适用条件。
- 分别解释四个模板的人口与劳动力、产业结构、初始价格、工资、资产和库存参数，结合投入产出表与产业网络说明选择依据。
- 比较基准可行性、关键参数的敏感性、适用研究场景和模型局限。明确哪些结论仅适用于给定排程，哪些另有运行实验或现实数据支持。
