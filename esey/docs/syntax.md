# esey 核心语法

[设计总纲](esey.md) · [实验与策略挂载](#实验与策略挂载) · [重复挂载](#重复挂载) · [调用间隔](#调用间隔) · [主体策略](#主体策略与动作) · [主体状态](#主体状态查询) · [计划](#生产计划的增删改查) · [撤单](#删除计划与撤单) · [市场分配](#市场分配) · [自定义撮合](#自定义撮合) · [定价与定息](#定价与定息) · [自定义分配](#自定义分配) · [政府策略](#政府策略) · [银行策略](#银行策略) · [实验控制](#实验控制) · [暂停时访问主体](#暂停时访问主体) · [内部优化](#同一商品的顺序撮合)

> 本文汇总已确认的接口规格。示例假设已准备好世界 `world` 和相应名称。安装和可运行示例见[快速入门](quickstart.md)，两端实测范围及限制见[验收记录](history/PLAN-P1-P7.md#p7-独立验收)。

## 静态产业求解

给定配方和最终需求，按[固定生产路径](../../ese/docs/design/loader/model.md#1-固定生产路径)求一个统计期的实物平衡。见[两部门样例](../examples/industry.py)和 [Y22](history/PLAN-P8-P12.md#p9-静态产业求解)。

```text
esey.solve_industry(world, *, period=None, opening=None, closing_on_hand=None,
                    final_demand=None, paths=None, units="actual") -> IndustrySolution
```

| 输入 | 含义 |
|---|---|
| `world` | `esey.World` 即 [Loader 的 World](../../ese/docs/loader.md#手工声明和文件往返)。只读当前声明，沿用其精度和配方 |
| `period` | 两个整数构成的元组，左闭右开 |
| `opening`、`closing_on_hand`、`final_demand` | 期初库存、期末在手目标和期间最终需求。均以商品 ID 为键，每种商品显式给出非负数量，包括零 |
| `paths` | 可选的商品 ID 到配方 ID 的映射。只有一条单产出路径时可省略 |
| `units` | 库存和需求共用 `"actual"` 实际值或 `"storage"` 存储量。纯期间求解保留精确分数 |

每次先用 [`industry_inputs`](../../ese/docs/loader.md#从需求求产出并配置企业) 提取期间、库存和配方，再把需求与路径交给 Loader 求解。这两步使用同一 `units`。原样返回只读的 `IndustrySolution`，按商品 ID 读 `output`、`consumption` 的存储量或 `.actual` 的实际量，按配方 ID 读无需缩放的 `multiples`。再次求解不改变之前的结果。全程不构建运行世界、不挂载策略、不启动交易。

核对 `status`。成功为 `solved`，条件缺失为 `missing`，无非负解为 `infeasible`，分别查 [`missing`、`conflicts` 与带符号诊断](../../ese/docs/design/loader/model.md#无非负解时的带符号诊断)。无效的单位、商品、配方或数值保留 Loader 的[原始错误](../../ese/docs/design/loader/loader-schema.md#15-诊断与失败)，不改写或自动补值。

## 实验与策略挂载

`world` 直接使用 [Loader](../../ese/docs/loader.md#手工声明和文件往返) 的 `ese.loader.World`。可以从已有的世界声明脚本导入这个对象，无须先保存文件。已有初始世界文件时，使用 `World.load("initial.bin", roster="roster.csv")` 取得同类对象。

```text
import esey

baseline = esey.Experiment(world)
reform = esey.Experiment(world)
```

创建实验时，esey 调用 `world.build()` 取得不可变初始世界，用同一版声明的 `world.roster()` 解析名称，沿用世界的精度。两个实验可共用初始世界，运行状态各自独立。[名册](../../ese/docs/design/loader/loader-schema.md#33-名称与名册)可省略。只有 `.bin` 时保留原 ID，不推断名称。

`esey.Experiment(world, *, mode="market", label=…)` 返回就绪的实验。用户侧的 `mode` 只接受 `"market"`、`"central"`，依次对应 ESE 的 `"market"`、`"allocate"`。启动前须有当前模式的分配函数，允许预挂另一种。运行方式由 [run](#启动与运行配置) 单独指定。省略 `label` 时没有预设优先级。

**标签优先级。** 例如 `label={"工业": 10, "钢厂": 30, "矿场": 30}`。键为主体标签名或 ID，值为用户指定的数值。拒绝列表，不按声明顺序推断。名称须经同版名册唯一解析。决策装饰器的 `label` 只选择标签，商品权重只参与排序。

装饰器以实验对象的变量名开头。这里用 `baseline` 和 `reform` 对比两种市场分配策略，名称由模型作者自取。两个实验共用下文的钢厂策略，各自挂载不同的 `market` 函数。

**挂载关系属于各自的实验。** 装饰器记录挂载位置和参数，原样返回传入的函数。挂载时不执行策略。同一函数可以叠加多个实验的装饰器，也可以从其他模块导入后直接挂载。

### 重复挂载

除最后一行外，下表均指同一实验。挂载冲突时报错，保留原有挂载。

| 挂载情况 | 处理 |
|---|---|
| 给 `market` 挂两个策略，或给 `allocate` 挂两个策略 | 报错 |
| 同时挂载 `market` 和 `allocate` | 允许。市场分配每轮调用 `market`。自定义分配只在到期时调用 `allocate`，未到期时两者都不调用 |
| 重复挂载政府或银行的同一策略入口 | 报错 |
| 同一主体命中多个决策策略 | 沿用 [ESE 的优先级规则](#指定主体与共同决策) |
| 同一队列的自定义撮合函数重名 | 报错 |
| 自定义撮合函数与内置的 `match` 重名 | 报错 |
| 不同队列的自定义撮合函数重名 | 允许 |
| 挂载多个 `@reform.ese` 控制函数 | 允许，按挂载顺序执行 |
| 同一函数挂到不同实验 | 允许，各实验独立记录挂载参数 |

### 调用间隔

`@reform.decide(label="钢厂", every=3)` 和 `@reform.allocate(every=5)` 中的 `every` 是两次调用之间的正整数轮数（拒绝布尔值），省略时取 1。esey 将它交给 ESE 的[到期调度](../../ese/docs/design/kernel/kernel-policy.md#到期调度)，用户无需返回调用间隔。主体决策与 `allocate` 各自计时。以[自定义分配实验](#自定义分配)为例，若从第 1 轮启动，两个间隔分别为 3 和 5，则主体在第 1、4、7、10、13、16 轮调用，`allocate` 在第 1、6、11、16 轮调用。

`every` 决定何时再调用策略，`.at(t)` 指定动作的绝对执行轮次。第 1 轮预约的第 2 轮挂单照常登记，即使第 2 轮主体决策和 `allocate` 都没有到期。若要让第 6 轮的 `allocate` 读到这张申报，可在挂单时指定 `expires_at=7`。`every` 不延长[挂单有效期](#挂单过期与指定交易对手)。

## 主体策略与动作

```text
@baseline.decide(label="钢厂")
@reform.decide(label="钢厂")
def enterprise(self, ctx):
    if ctx.tick == 1:
        self.buy("铁矿石", 100, price=20).at(3)
        self.produce("炼钢", 10).at(8)
```

两个实验都给带有“钢厂”标签的企业逐家挂载 `enterprise`。每家企业第 1 轮各自安排第 3 轮挂买、第 8 轮开工。esey 将动作写入本次计划并处理返回格式，用户可以直接结束函数。

若已把同一个函数单独写在 `strategies.py`，上面的定义和挂载可以换成以下写法。

```text
from strategies import enterprise

baseline.decide(label="钢厂")(enterprise)
reform.decide(label="钢厂")(enterprise)
```

| 入口 | 可用信息 |
|---|---|
| `self` | 本次决策的主体。用 `self.id`、`self.labels` 读身份和标签，用 `self.money`、`self.stock["铁矿石"]`、`self.orders` 读自己的现金、在手库存和有效挂单。通过 `self.plan` 管理尚未执行的安排 |
| `ctx` | 只读，随挂载位置提供[本次调用获准访问的信息](../../ese/docs/design/kernel/kernel-policy.md#52-决策通道)。主体可读 `ctx.tick`、`ctx.mode`、`ctx.mi["铁矿石"].price_avg`、`ctx.gov` 和商品目录 `ctx.goods`。市场分配、自定义分配、政府和银行策略还可读 `ctx.gi`。主体决策不能读取全局计划、全市场挂单或 `gi` |

**只读属性。** 热替换时，给只读属性赋值或删除它会抛出 `FrozenInstanceError`（可用 `AttributeError` 捕获），提示具体属性名。例如 `ctx.tick = 100` 会提示“ctx.tick 是只读属性”。轮次由引擎推进，想在第 100 轮执行操作可用 `if ctx.tick == 100:` 判断。策略内不能直接改库存，写入或删除 `self.stock[商品]` 会抛出 `TypeError`。可通过策略提交动作，或在[暂停](#实验控制)后用 `实验名.world[主体].stock[商品]` 编辑库存。政府策略仍可设置 `gov.tax`。

**自定义数据与观测。** 用户自行决定记录哪些值、如何统计、保留多久。需要按主体和轮次区分时，可用 `self.id` 和 `ctx.tick` 标识记录。esey 不提供通用观测器或内置的 `self.data`，也不自动保存和恢复用户自管的数据。

### 指定主体与共同决策

| 挂载写法 | 每次到期时的调用方式 |
|---|---|
| `@reform.decide(entity="第一钢厂")` 或 `@reform.decide(entity=6)` | 按名称或 ID 指定一家，传入 `self, ctx` |
| `@reform.decide(label="钢厂")` | 每家独立决策，各调用一次，传入 `self, ctx` |
| `@reform.decide(label="钢厂", together=True)` | 所有选中该策略的有效主体共同决策，整组调用一次，传入主体序列和 `ctx` |

使用 `decide(*, entity=…, label=…, together=False, every=1)` 时，`entity` 与 `label` 二选一。按 [ESE 主体决策作用域](../../ese/docs/design/kernel/kernel-policy.md#主体决策作用域)先选专属挂载。其余主体只比较自己命中的标签，同一挂载只计一次。仅在不同挂载竞争时要求填全竞争标签的优先级。数值最大者胜出，不同挂载并列最高或竞争标签缺值时拒绝本次挂载，原配置仍可用。每个主体只归入一组。`together=True` 的标签组映射到 ESE 的 `once`，逐主体映射到 `each`。

**提交边界。** `decide` 仅改本域计划，正常返回后提交本次计划和间隔。`allocate` 提交全局计划变更和间隔。动作、原单、试算资料及计划视图只在所属世界、阶段和本次授权调用内有效，越域引用报错。回调失败不提交部分动作。访问 `k` 个定点字段只做 `O(k)` 次[实际值换算](../../ese/docs/design/units.md#4-按需转换与验收)，不预建第二份世界。

下面两项挂载一起使用，替换上例中 `reform` 的钢厂策略。第一钢厂独立安排生产，其余钢厂合计挂卖至多 100 份钢材。

```text
@reform.decide(entity="第一钢厂")
def first_mill(self, ctx):
    self.produce("炼钢", 100)


@reform.decide(label="钢厂", together=True)
def sell_steel(enterprises, ctx):
    remaining = 100
    for enterprise in enterprises:
        qty = min(remaining, enterprise.stock["钢材"])
        if qty > 0:
            enterprise.sell("钢材", qty, price=50)
            remaining -= qty
        if remaining == 0:
            break
```

`enterprises` 按主体 ID 升序提供本次有效成员。每个成员沿用单主体 `self` 的读写权限，组外主体不可访问。清算后退出的主体不参加决策，空组不调用。若第一钢厂也有“钢厂”标签，其余两家按 ID 升序分别有 60、80 份库存，则第一钢厂只执行专属策略，后两家分别挂卖 60、40 份。

### 主体状态查询

下表用 `self` 表示当前主体。共同决策里的成员和[暂停时取得的主体](#暂停时访问主体)沿用相同字段名。策略只能读取本次决策范围内的主体状态，通过动作和计划提交决定。暂停时读取当前工作状态，可直接编辑。两种场景都按需读取[主体与业务记录](../../ese/docs/design/kernel/kernel-state.md#24-主体与业务记录)。

| 适用主体 | 写法 | 含义 |
|---|---|---|
| 债务人、债权人 | `self.debts`、`self.claims` | 分别遍历自己所欠和别人欠自己的未结清债务。每笔可读 `id`、`debtor_id`、`creditor_id`、`outstanding`、`due_tick`、`is_wage`，依次为债务 ID、双方 ID、未偿余额、到期轮次和工资标志 |
| 企业 | `self.employed`、`self.occupied`、`self.available`、`self.wage` | 在职人数、在制占用人数、可用人数、每人每轮工资。可用人数等于在职人数减占用人数 |
| 企业 | `self.employees` | 按家庭遍历雇佣关系。每条的 `household_id`、`count`、`earned` 分别为家庭 ID、在职人数和累计未结工资。已离职但待发工资的记录不计入在职人数 |
| 家庭 | `self.population`、`self.employed`、`self.available`、`self.employers` | 总人口、已就业人数、可用人数和雇主关系。可用人数等于人口减已就业人数 |
| 企业 | `self.production`、`self.production("炼钢")` | 遍历全部或指定配方的在制任务。每项可读 `recipe`、`batches`、`workers`、`due_tick`，分别为配方、实际开工倍数、占用人数和完工轮次。尚未执行的开工指令另查 [`self.plan`](#生产计划的增删改查) |

### 动作速查

每行独立示范市场分配下的一种写法。挂单表达交易意愿，实际成交还须经过市场配对、准入和资源检查。[自定义分配](#自定义分配)沿用挂单和撤单的写法，商品买卖双方均可[选择是否报价](#商品申报价格)。

| 意图 | 写法 | 数值含义 |
|---|---|---|
| 挂买 | `self.buy("铁矿石", 100, price=20)` | 100 份，给定单价 20 |
| 挂卖 | `self.sell("钢材", 50, price=(8, 12))` | 50 份，可接受单价闭区间 8 至 12 |
| 借入 | `self.borrow(1000, rate=0.01, duration=30)` | 本金 1000，每轮利率 1%，借 30 轮 |
| 出借 | `self.lend(1000, rate=0.02, duration=30)` | 本金 1000，每轮利率 2%，最长 30 轮 |
| 招聘 | `self.hire(5)` | 招 5 人，使用企业已登记的工资 |
| 家庭求职 | `self.offer_labor(3, wage=(5, 8), expires_at=10).at(6)` | 仅家庭，人数为正整数，工资为每人每轮实际值，单值等同于两端相等的闭区间。两种模式都须报价，过期规则同下 |
| 裁员 | `self.fire(2)` | 请求裁减 2 人 |
| 开工 | `self.produce("炼钢", 10)` | 按“炼钢”配方开工，计划倍数 `batches` 为 10 |
| 撤单 | `order.cancel()` | 撤去本人有效挂单的未成交余量 |

名称由 [Loader](../../ese/docs/design/loader/loader-schema.md#33-名称与名册) 解析。主体、商品、配方和两类标签都可以没有名称。主体标签和商品标签分别解析。esey 默认通过 [ESE 的实际值接口](../../ese/docs/design/units.md)换算金额、一般商品数量、价格、工资和每轮利率。人数、倍数、轮次不缩放。

### 挂单过期与指定交易对手

单一报价如 `price=quote()` 在每次执行挂单时只调用一次，结果同时作为上下限。区间报价如 `price=(low(), high())` 先求下限，再求上限。两种运行方式都按实参的书写顺序求值，由 ESE 按当前世界精度换算。

**省略 `expires_at` 时，挂单只在登记当天有效。** 商品、借贷和雇佣挂单在两种分配方式下都遵守这条规则。登记轮次为 `t` 时，esey 填入 `deleted_at = t + 1`。例如第 1 轮写 `self.buy("钢材", 100, price=20).at(3)`，挂单只在第 3 轮有效，第 4 轮开始时撤去余量。

显式填写的 `expires_at` 必须晚于登记轮次。例如 `self.buy("钢材", 100, price=20, expires_at=8).at(3)` 在第 3 轮登记，最晚可在第 7 轮撮合。借贷挂单的 `duration` 仍表示借款期限。见 [ESE 挂单字段](../../ese/docs/design/kernel/kernel-state.md#21-统一订单-order)。

采用市场分配时，主体策略可以在[同一决策作用域](#指定主体与共同决策)内直接安排交易。以下三行各自独立，提供方写在最前面，`.to()` 指定接受方。每行只安排一笔指令，无须双方各写一次。自定义分配沿用 [`plan[提供方, 接受方]`](#指定交易双方与安排生产)。

```text
seller.goods("钢材", 100, price=20).to(buyer).at(8)
lender.loan(1000, rate=0.01, duration=30).to(borrower)
household.labor(5).to(enterprise)
```

`.to()` 放在交易内容前后，双方和交易方向都相同。示例统一后置。`.at()` 的含义取决于它接在哪个对象上。上例的 `.at(8)` 把交易安排在第 8 轮执行。`seller.plan.at(8).goods` 则是现在查询卖方第 8 轮的商品交易计划，查询本身不新增交易。

## 生产计划的增删改查

**时间统一用 `at(t)`。** `t` 是不早于当前轮的绝对轮次，与下次调用策略的间隔分开。

| 位置 | 示例 | 含义 |
|---|---|---|
| 动作后接 `.at(t)` | `self.produce("炼钢", 10).at(8)` | 指定第 8 轮执行。省略 `.at(8)` 则在当前轮执行 |
| `self.plan.at(t)` | `self.plan.at(8)` | 选中第 8 轮的计划，现在就能查询和编辑 |

市场分配下，假设钢厂有资格使用“炼钢”配方，第 1 至 3 轮都调用该厂的策略，起初计划为空。

| 决策轮次 | 策略中的操作 | 结果 |
|---|---|---|
| 1 · 新增 | `self.produce("炼钢", 10).at(8)` | 仅在第 8 轮安排一条炼钢指令，计划开工倍数为 10 |
| 2 · 查询 | `self.plan.at(8).production("炼钢")` | 返回本厂计划在第 8 轮执行的炼钢指令序列。此时只有一条，首条的 `batches` 为 10 |
| 2 · 修改 | `self.plan.at(8).production("炼钢").update(batches=20)` | 把匹配指令的计划倍数改为 20，返回修改条数 1。同轮再次查询读到 20 |
| 3 · 删除 | `self.plan.at(8).production("炼钢").delete()` | 现在删除这条计划，返回删除条数 1。再次查询为空，第 8 轮不再执行这次开工 |

`produce` 新增生产指令。`self.plan.at(8)` 选中本主体第 8 轮的计划，`.production` 取其中尚未执行的生产指令，`.production("炼钢")` 再按配方选取。查询按队列顺序包含本次决策已做的修改。已开工的在制任务不在计划内。

沿用 [ESE 主体计划](../../ese/docs/design/kernel/kernel-policy.md#主体计划视图)的权限及提交规则。查询和编辑限本次调用。`update` 按字段名修改，`delete` 删除计划。两者作用于全部匹配项，未命中返回 0。若同时有两条炼钢指令，示例中的修改会把每条都改为 20，返回 2。

### 计划中有哪些指令

[主体计划的九个队列](../../ese/docs/design/kernel/kernel-policy.md#python-队列与字段)分别保存以下内容。采用市场分配时，主体按各自权限操作。自定义分配下，主体只能管理本域的三类预约挂单和预约撤单，五类直接指令由 `allocate` 安排。

| 内容 | ESE 队列 | 查询示例或范围 |
|---|---|---|
| 生产、裁员 | `production`、`layoffs` | `self.plan.at(8).production`、`self.plan.at(8).layoffs` |
| 直接安排的交易 | `goods`、`loans`、`employment` | 已指定双方的商品、借贷、雇佣指令 |
| 预约挂单 | `goods_orders`、`loan_orders`、`labor_orders` | `self.plan.at(8).goods_orders("铁矿石")`、`self.plan.at(8).loan_orders`、`self.plan.at(8).labor_orders` |
| 预约撤单 | `cancels` | `self.plan.at(12).cancels(order)` 选中第 12 轮对该挂单的撤单请求 |

查询结果可以遍历、按下标取只读记录，也可以直接接 `.update(...)` 或 `.delete()`。例如查询结果为 `jobs` 时，`jobs[0].batches` 读取首条生产指令的倍数。改期按 ESE 规则先删除原安排，再追加到新轮次。

## 删除计划与撤单

**[已定]** `delete()` 只放在计划查询结果上，`cancel()` 只放在本主体已登记的有效挂单上。订单没有 `delete()`，计划没有 `cancel()`。挂单登记后，原挂单请求已执行，计划查询不再返回它。

假设第 1 轮执行 `self.buy("铁矿石", 100, price=20, expires_at=13).at(8)`，这笔预约是企业第 8 轮唯一的铁矿石挂单请求。以下两种情况分别核对。

| 情况 | 本次决策可用的操作 | 结果 |
|---|---|---|
| 第 5 轮，尚未挂单 | `self.plan.at(8).goods_orders("铁矿石").delete()` | 返回 1。第 8 轮不会挂出这笔买单 |
| 保留预约。第 9 轮取得该有效挂单 `order`，已成交 40 份 | `order.cancel()` | 提交当轮撤单请求，撤去剩余 60 份，已成交的 40 份不受影响 |

若第 9 轮改用 `order.cancel().at(12)`，只在第 12 轮执行撤单，撤销数量以执行时的未成交余量为准。esey 从挂单取得订单号，按 [ESE 挂撤单请求](../../ese/docs/design/kernel/kernel-policy.md#python-队列与字段)提交。

## 市场分配

`@baseline.market` 将函数挂到 `baseline` 的市场分配阶段。市场分配下每轮先处理撤单和新挂单，再调用一次市场策略。下面的例子对三类挂单都使用内置的 `match()`。

```text
priority = {"粮食": 100, "能源": 80, "钢材": 60, "汽车": 30, "娱乐品": 10}


def pricing(buyer, seller):
    return (1, 2)


def lending(borrower, lender, buy, sell):
    if buy.duration > 30:
        return (3, 4)
    return (1, 2)


@baseline.market
def capitalist_market(orders, ctx):
    orders.goods.match(
        goods=lambda g: priority.get(g.name, 0),
        buys=lambda o: o.quantity,
        sells=lambda o: o.quantity,
        pricing=pricing,
    )

    orders.loans.match(
        buys=lambda o: o.principal,
        sells=lambda o: -o.min_rate,
        lending=lending,
    )

    orders.labor.match(
        buys=lambda o: o.max_wage,
        sells=lambda o: -o.min_wage,
    )
```

这里的商品按 `priority` 排序，未列名称取权重 0。同一商品的买卖双方各自按数量降序排列。借款按本金从大到小，出借按最低接受利率从低到高。企业招聘按工资从高到低，家庭求职按最低接受工资从低到高。

### 直接读取挂单

`orders` 只提供本轮仍然有效的挂单。可以直接遍历、按下标读取或用 `len()` 取数量。各类挂单初始顺序为订单号升序。市场可以读挂单，不能以主体身份撤单。

| 市场 | 全部挂单 | 买方 | 卖方 |
|---|---|---|---|
| 商品 | `orders.goods` | `orders.goods("钢材").buys` | `orders.goods("钢材").sells` |
| 借贷 | `orders.loans` | `orders.loans.buys` 借款人 | `orders.loans.sells` 出借人 |
| 雇佣 | `orders.labor` | `orders.labor.buys` 企业 | `orders.labor.sells` 家庭 |

`orders.goods("钢材")` 同时保留该商品的买卖两侧。三类挂单各自的数量、报价上下限和期限见 [ESE 只读字段表](../../ese/docs/design/kernel/kernel-state.md#三类订单的只读视图)。

### 排序与顺序撮合

**排序。** 调用 `match()` 时，模型作者用 `goods` 指定商品权重函数，用 `buys`、`sells` 分别指定买单、卖单权重函数。权重越高越靠前，同权保留原顺序。省略权重函数时沿用原顺序。默认 `first="buy"`，按买单顺序逐张查找符合条件的卖单。`first="sell"` 交换内外层，例如 `orders.goods.match(first="sell")`。一次撮合只排一次序，余量变化不触发重排。

**配对。** 在同一商品内，按顺序查找报价闭区间相交且有余量的对手单。相交于单个端点也可试算。按下表确定条款后记录一笔拟成交，扣减双方的[匹配剩余量](#提交拟成交)。外层单仍有余量时继续查找，内层单有剩余时可与后续外层单配对。

| 市场 | 拟成交量 | 价格或利率 |
|---|---|---|
| 商品 | 取双方剩余数量的较小值 | 在单价交集内按 `pricing` 试算 |
| 借贷 | 一张出借单须满足一张借款单的全部本金，借款期限不得超过出借期限上限。出借余量可以继续分借 | 在每轮利率交集内按 `lending` 试算 |
| 雇佣 | 取双方剩余人数的较小值，人数为整数 | 企业工资须落在家庭接受区间内，直接按该工资撮合 |

### 自定义撮合

用 `@reform.market.goods` 将撮合函数按函数名挂到 `reform` 的 `orders.goods` 上，与 `match()` 平级。市场策略显式调用自定义撮合函数时，esey 自动传入对应队列和 `ctx`，其余参数由调用者提供。排序、配对和拟成交条款都由函数作者决定。

下例中，`orders.goods.by_rank("钢材")` 把 `"钢材"` 传给 `name`。商品只撮合钢材，买卖两侧分别排序后只配同一名次。任一方[匹配剩余量](#提交拟成交)为零或报价不相交就跳过这对，每张单最多参与一次。借贷和雇佣沿用顺序撮合。

```text
@reform.market.goods
def by_rank(goods, ctx, name):
    book = goods(name)
    buys = sorted(book.buys, key=lambda o: o.max_price, reverse=True)
    sells = sorted(book.sells, key=lambda o: o.min_price)
    trades = []
    for buy, sell in zip(buys, sells):
        qty = min(buy.remaining, sell.remaining)
        price = max(buy.min_price, sell.min_price)
        if qty > 0 and price <= min(buy.max_price, sell.max_price):
            trades.append((buy, sell, qty, price))
    return trades


@reform.market
def rank_market(orders, ctx):
    orders.goods.by_rank("钢材")
    orders.loans.match()
    orders.labor.match()
```

自定义撮合函数按拟成交顺序返回序列，无拟成交时返回 `[]`。每笔直接引用本轮的两张原单。单价和每轮利率填最终数值。`trades.append(...)` 不改变 `order.remaining`。同一张单参与多笔时，函数作者须自行累计，本次总量不得超过进入该次调用时的匹配剩余量。

| 挂载位置 | 对应队列 | 每笔拟成交 |
|---|---|---|
| `@reform.market.goods` | `orders.goods` | `(买单, 卖单, 数量, 单价)` |
| `@reform.market.loans` | `orders.loans` | `(借款单, 出借单, 每轮利率)` |
| `@reform.market.labor` | `orders.labor` | `(招聘单, 求职单, 人数)` |

上例只给 `reform` 挂了 `by_rank`，`baseline` 的商品队列没有这个方法。若从其他模块导入这两个函数，可用 `reform.market.goods(by_rank)` 和 `reform.market(rank_market)` 完成同样的挂载。

### 提交拟成交

同一轮可先 `orders.goods.by_rank("钢材")` 再 `orders.goods.match()`。esey 按 [MQ1](../../ese/docs/PLAN.md#mq1-匹配剩余量与订单剩余量) 区分两种量。

**只读属性 `order.remaining`。** esey 在自定义撮合函数中提供本次调用开始时该单还能匹配的量。设原单 `i` 进入本轮市场时的订单剩余量为 `Qᵢ`，此前各次内置和自定义撮合已通过校验的拟成交中，涉及该单的数量之和为 `Aᵢ`。则 `remaining = Qᵢ − Aᵢ`，范围为 `[0, Qᵢ]`。原单字段保持不变。写入、跨世界或超出所属回调访问均报错。

| 市场 | 原单的订单剩余量 | `remaining` 类型与单位 |
|---|---|---|
| 商品 | `quantity` | 商品实际数量 |
| 借贷 | `principal` | 实际本金 |
| 雇佣 | `headcount` | 整数人数 |

商品数量和本金按[实际值契约](../../ese/docs/design/units.md#21-策略与数值类型)读取，Python 为 `Fraction`，原生为等值有理数。按已编码的数量扣减，读取时按世界精度换算，不重复舍入。

| 时点 | 读写与校验 |
|---|---|
| 进入市场 | 按本轮原单 ID 取其订单剩余量为匹配剩余量初值，可按需取用，不因进入回调扫描全市场，分别用商品数量、本金、人数计量。原单及其身份只读 |
| 生成拟成交 | 内置撮合逐笔检查并扣双方匹配剩余量，跳过耗尽项。试算拒绝不扣量。自定义函数在调用内自行累计，返回后由 esey 依序校验并扣减一次。下一次调用沿用扣减后的值 |
| 提交 | 每组按调用及返回顺序合并，由原单补主体、标的和来源订单号。依次提交商品、借贷、雇佣三组 `Fill`，省略组补空。外层市场函数无需返回。错源或累计超量拒绝整批，不发布部分结果 |
| ESE 执行 | [先复核整批再逐笔执行](../../ese/docs/design/kernel/kernel-market.md)。只在实际成功时扣订单剩余量，审批拒绝或资源不足不重配。匹配剩余量不跨轮、不入档 |

例如卖单 100 先配 60，下一次自定义撮合读到 `sell.quantity == 100`、`sell.remaining == 40`。若再配 40，首笔被拒、次笔成功，订单剩余量为 60。若第二次返回 41，校验失败。

**按需共享。** 在同一轮市场内，商品、借贷、雇佣三个队列分别计算撮合调用次数。一次调用中的排序、试算和[切换查找算法](#同一商品的顺序撮合)均不另计。

| 时点 | esey 的余量记录 |
|---|---|
| 首次撮合 | 内置撮合复用算法本身的余量记录，自定义撮合复用返回值校验所需的记录。均不额外建立跨调用余量表 |
| 同一队列第二次撮合前 | 复用已有扣减结果。若只保留了拟成交序列，可遍历首批拟成交一次建立共享表。两种路径择一，不能重复扣减 |
| 后续撮合 | 按原单 ID 共享同一份记录。只登记已通过校验的拟成交涉及的双方，耗尽的单保留零值。未登记的单直接读原量，仅查询、排序或试算拒绝不新增记录 |
| 本轮市场返回或失败 | 释放余量记录。ESE 独立复核提交的拟成交序列 |

设本队列本轮拟成交共 `F` 笔，涉及 `N` 张不同原单。共享表空间为 `O(N)`，拟成交序列占 `O(F)`。每笔核对两张原单，单次查询或扣减均摊 `O(1)`，建表与更新合计均摊 `O(F)`。禁止按全队列预建余量表或每次调用重扫历史拟成交。排序、查找对手和用户计算另计。

### 定价与定息

`pricing(buyer, seller)` 取得买卖双方的只读主体资料。`lending(borrower, lender, buy, sell)` 还取得借贷双方的原始挂单。私有资料只在对应的试算调用中可见。

两种函数均返回比例或 `None`。设报价交集为 `[lo, hi]`，比例为 `r ∈ [0, 1]`，ESE 对 `lo + (hi − lo) × r` 按相应精度舍入一次。`(1, 2)` 表示中点，`(3, 4)` 表示从下界向上取四分之三。未指定函数时默认取中点。返回 `None` 只拒绝本次配对，双方余量不变，继续查找下一张。超出范围或类型非法时报错。比例的有效类型见 [ESE 试算契约](../../ese/docs/design/python-policy.md#返回值)。

### 省略市场规则

若 `baseline` 全部采用默认顺序和报价，可将前面的 `capitalist_market` 换成以下策略。若只撮合商品，保留函数体第一行即可。三类均不撮合时，函数体写 `pass`，仍需挂载市场策略。

```text
@baseline.market
def market(orders, ctx):
    orders.goods.match()
    orders.loans.match()
    orders.labor.match()
```

## 自定义分配

> 申报权限与清空规则见 [ESE CP1](../../ese/docs/PLAN.md#cp1-allocate-模式下的主体申报)。以下用独立的 `reform` 实验演示，与上文采用市场分配的实验分开运行。

### 商品申报价格

自定义分配下，主体上报采购需求和产品供给都可以带价格。只有省略 `price` 时，esey 才把两个报价端点补为 0，再按 [ESE 挂单字段](../../ese/docs/design/kernel/kernel-state.md#21-统一订单-order)提交。各行独立示范。

| 主体申报 | `allocate` 读到的 `(min_price, max_price)` |
|---|---|
| `self.buy("铁矿石", 100)` | `(0, 0)` |
| `self.buy("铁矿石", 100, price=12)` | `(12, 12)` |
| `self.sell("铁矿石", 60)` | `(0, 0)` |
| `self.sell("铁矿石", 60, price=(8, 11))` | `(8, 11)` |

显式 `price=0` 与省略价格的读数相同。`price=None` 或缺少一个区间端点会报错。`allocate` 可以参考报价，也可以只读数量。`plan[提供方, 接受方].goods(...)` 仍须指定交易单价。市场挂单、借贷利率和工资不套用这条补零规则。

### 读取和处理主体申报

假设“钢厂”和“矿场”标签下各有一家企业，分别叫“第一钢厂”和“第一矿场”。钢厂每次申报需要 100 份铁矿石，矿场申报可提供 60 份。钢厂报单价 12，矿场只报数量。`allocate` 按双方申报量的较小值安排交易，自行指定单价 10。

```text
import esey

reform = esey.Experiment(world, mode="central")


@reform.decide(label="钢厂", every=365)
def enterprise(self, ctx):
    self.buy("铁矿石", 100, price=12)


@reform.decide(label="矿场", every=365)
def mine(self, ctx):
    self.sell("铁矿石", 60)


@reform.allocate(every=365)
def allocate(orders, plan, ctx):
    ore = orders.goods("铁矿石")
    demand = 0
    supply = 0
    for order in ore.buys:
        demand += order.quantity
    for order in ore.sells:
        supply += order.quantity
    qty = min(demand, supply)
    if qty > 0:
        plan["第一矿场", "第一钢厂"].goods("铁矿石", qty, price=10)
    orders.clear()
```

第 1 轮双方先申报，`allocate` 同轮读到 100 和 60，安排 60 份并清空申报。下一次调用在第 366 轮。365 是本例选择的间隔，用户可以分别调整三处 `every`。同轮先处理撤单再登记申报，`allocate` 未到调用轮次也照常登记。

| 参数 | `allocate` 能做什么 |
|---|---|
| `orders` | 读取[三类挂单](#直接读取挂单)中的有效申报，包括本轮新单。可按需调用 `orders.clear()` |
| `plan` | 查询、制定和修改全社会待执行的借贷、商品、雇佣、生产与裁员指令，沿用 ESE 对银行清算拍卖的只读限制 |
| `ctx` | 读取当前轮次、分配方式、公开行情和[全局统计](../../ese/docs/design/kernel/kernel-information.md#全局信息-gi)。`ctx.gi` 来自启动状态或上一轮末发布的统计，可含噪声。自定义分配下的申报量不计入 `ctx.mi` 的公开挂单供需 |

**申报与清空。** 申报表达主体的意愿。模型作者在 `allocate` 中决定如何使用这些数据，直接安排无需配对或引用原单。上例若省去 `orders.clear()`，分配后两张申报仍分别为 100 和 60，未分配的 40 不产生补发义务。两张申报都省略了 `expires_at`，因此第 2 轮开始时过期。申报也可由主体撤销或因破产失效。esey 不按调用间隔自动清空、去重或合并申报。

只有 `allocate` 能调用 `orders.clear()`。它一次清空当前已登记的商品、借贷和雇佣三组申报，即使只读了商品组也一样。按 [ESE 的清空规则](../../ese/docs/design/kernel/kernel-state.md#订单池与索引)，同时移除全部预约撤单，即使三组已经为空。清空请求随计划一起提交，本次调用仍读原快照。未来预约的新申报、已制定的计划和既有履约不受影响。单笔交易未获准入不撤回清空，整轮失败时不发布清空结果。

### 选择分配依据

`@reform.allocate` 挂载的分配函数始终接收 `(orders, plan, ctx)`。用户可把计算写成普通 Python 函数，例如下表的 `distribute`，再将结果写入 `plan`。esey 负责提交，无需手写返回值。

| 实验 | 主体策略 | 用户的分配函数示例 |
|---|---|---|
| 只看统计 | 可以不挂 `decide` | `distribute(ctx.gi)` |
| 只看上报 | 由各主体决定申报量 | `distribute(orders)` |
| 两者结合 | 各主体按本域信息申报 | `distribute(orders, ctx.gi)` 用统计数据核对申报 |

### 指定交易双方与安排生产

用 `plan[提供方, 接受方]` 一次指定双方，按商品、借出本金或劳动力的流向排列。每笔只安排一次，`allocate` 从 `plan[提供方]` 和 `plan[接受方]` 都能查到同一条指令。以下写法可以替换上例的分配策略。

省略 `every` 时每轮调用，例中只在第 1 轮制定计划。

```text
@reform.allocate
def allocate(orders, plan, ctx):
    if ctx.tick == 1:
        plan["第一矿场", "第一钢厂"].goods("铁矿石", 500, price=10).at(3)
        plan["投资公司", "第一钢厂"].loan(10000, rate=0.01, duration=30)
        plan["第一家庭", "第一钢厂"].labor(20).at(2)

        plan["第一钢厂"].produce("炼钢", 100).at(8)
        plan["第一矿场"].fire(5).at(12)
```

生产和裁员只需指定一家企业。用 `for enterprise in plan.label("钢厂")` 可以逐家安排。`plan.at(8).production` 查询第 8 轮全社会的生产计划，`plan["第一钢厂"].at(8).production` 只查该厂。查询、修改和删除沿用[计划的增删改查](#生产计划的增删改查)。

### 共用策略与分配方式切换

两种分配方式都调度已挂载的主体策略。共用同一个函数时，可用 `ctx.mode` 查看当前分配方式。`"market"` 表示市场分配，`"central"` 表示自定义分配。若主体在自定义分配下尝试自主生产、裁员或直接安排交易，esey 应报告越权。

```text
@reform.decide(label="钢厂", every=365)
def enterprise(self, ctx):
    if ctx.mode == "central":
        self.buy("铁矿石", 100)
    else:
        self.buy("铁矿石", 100, price=10)
        self.produce("炼钢", 10)
```

此函数可替换上例的钢厂策略。实际切换分配方式时，两个方向都移除切换前的有效挂单及预定挂撤单请求。`pending="keep"` 或 `"cancel"` 决定五队列中待执行指令的去留。已成交待交付的订单、债务、雇佣和在制任务继续履行。

## 政府策略

`@reform.regulate` 每轮调用一次。`gov` 从当前生效的税率和政策参数开始，用户只写要改的项。esey 在函数结束时按 [ESE 政府接口](../../ese/docs/design/interfaces.md#2-回调输入与缺省行为)提交完整结果，下一轮生效。其他策略通过 `ctx.gov` 只读当前政策。未挂载时沿用现行政策。

```text
@reform.regulate
def government(gov, ctx):
    if ctx.tick == 1:
        gov.tax = 0.10
        gov["产业补贴"] = 500
    if ctx.tick == 10:
        gov.tax = 0.05
```

第 2 轮起税率为 10%，第 11 轮起为 5%，两次调整后的“产业补贴”都为 500。esey 将示例税率分别写为 ESE 的 `(1, 10)` 和 `(1, 20)`。其他参数使用字符串键和整数值，含义由读取它们的策略决定。设置“产业补贴”本身不会划款。

显式写入 `gov.tax` 接受整数、有限浮点数或整数对。浮点按十进制表示转分数，先验分母为正和税率在闭区间 [0, 1]，再约分，结果两项须在 `i64` 范围内。拒绝布尔值、非有限数和越界输入。例 `(2, 10)` 写为 `(1, 5)`，`(1, 0)` 报错。不按利率精度缩放。

## 银行策略

四个入口按需独立挂载，调用时点由 [ESE 调度](../../ese/docs/design/kernel/kernel-policy.md#51-主体策略宏观策略与实验控制)确定。`ctx` 提供本次获准读取的信息。交付和偿债示例分别依赖 [D2 的到期成交单](../../ese/docs/PLAN.md#d2-银行交付排序入参)和 [D1 的待偿债务](../../ese/docs/PLAN.md#d1-银行偿债策略入参)。

| 挂载位置 | 策略职责 | 省略时 |
|---|---|---|
| `@reform.admit` | 逐笔决定是否放行送审的拟成交 | esey 补一个返回 `True` 的审批函数 |
| `@reform.order_deliveries` | 排列本批待交付的成交单 | 按成交单 ID 升序交付 |
| `@reform.order_debts` | 指定本批偿债顺序和每笔实付额 | 按债务 ID 升序逐笔尽付 |
| `@reform.declare_bankruptcy` | 裁决企业破产，安排清算 | 无新增裁决或处置，既有履约继续 |

### 交易审批

`admit(fill, ctx)` 读取一笔拟成交，返回布尔值。`False` 只拒绝这一笔。放行后仍由 ESE 核对资源。市场撮合的三类交易都送审，直接安排的交易仅商品送审，包含清算出售。详见[准入规则](../../ese/docs/design/kernel/kernel-market.md#42-逐笔执行拟成交--p33)。

```text
@reform.admit
def approve(fill, ctx):
    return fill.buyer_id != fill.seller_id
```

### 交付排序

`orders` 是本批待交付的一般商品成交单。下面按运输时长从短到长排列。用户直接返回排好的原单，esey 按顺序取 `order_id` 交给 ESE 的 `order_due`。每张单必须恰好出现一次，不改数量和价格。

```text
@reform.order_deliveries
def delivery(orders, ctx):
    return sorted(orders, key=lambda order: order.duration)
```

同轮到期的旧单与本轮新成交的零运输时长订单分两批排序，后一批不能插到前一批中。见 [ESE 交付时点](../../ese/docs/design/kernel/kernel-business.md#45-一般商品订单的成交与交付)。

### 偿债顺序和金额

`debts` 包含本轮到期债务、逾期未清债务和本轮应付工资。每笔提供 `id`、`debtor_id`、`creditor_id`、`outstanding`、`cash`、`due_tick` 和 `is_wage`。按执行顺序返回 `(debt.id, 实付额)`，每笔恰好一次，实付为零也要列出。

```text
@reform.order_debts
def repayment(debts, ctx):
    cash = {}
    for debt in debts:
        cash[debt.debtor_id] = debt.cash
    payments = []
    for debt in sorted(debts, key=lambda d: d.due_tick):
        amount = min(debt.outstanding, cash[debt.debtor_id])
        payments.append((debt.id, amount))
        cash[debt.debtor_id] -= amount
        if debt.creditor_id in cash:
            cash[debt.creditor_id] += amount
    return payments
```

`debt.cash` 是偿债前的现金快照。同一企业两笔到期债务分别为 80、70，现金为 100。按此顺序尽付，实付分别为 80、20。上例按主体记录预计收支，实际扣款和余额校验由 [ESE 统一偿债](../../ese/docs/design/kernel/kernel-business.md#46-统一偿债与借款违约--p12)执行。

### 破产裁决与清算

`enterprises` 提供本轮偿债后、裁决前的企业资料，包含仍在清算的企业。以下是一个自定义判据。esey 收集动作，先向 ESE 提交新增破产企业 ID，再按用户指定的顺序提交处置指令，用户无需拼装返回值。

```text
@reform.declare_bankruptcy
def bankruptcy(enterprises, ctx):
    for enterprise in enterprises:
        if not enterprise.bankrupt and enterprise.cash == 0 and enterprise.debts:
            enterprise.declare_bankruptcy()
```

清算动作可用于本轮新宣告破产或仍在清算的企业。下表各行独立示范，`debt` 是该企业所欠的债务，`claim` 是该企业持有的债权。

| 写法 | 结果 |
|---|---|
| `enterprise.declare_bankruptcy()` | 停止经营，撤销未执行的经营安排，保留既有履约和债权债务 |
| `enterprise.settle_in_kind(debt, "钢材", 10, amount=600)` | 向债权人转移 10 份钢材，同时冲减该笔债务 600 |
| `enterprise.sell("钢材", 10, buyer="甲厂", price=60)` | 以破产企业为卖方指定买家和价格，按 ESE 的 `Auction` 提交当轮直接交易，仍须审批 |
| `enterprise.write_off(debt, 400)` | 核销 400，不产生回款 |
| `enterprise.transfer("钢材", 10, to="甲厂")` | 将库存中的 10 份钢材直接转给甲厂 |
| `enterprise.assign_claim(claim, to="甲厂")` | 把整笔剩余债权转给甲厂，债务人和余额不变 |

银行通过企业记录指定处置，不能取得主体私有的 `self`。可用库存、受让人资格、处置顺序和结案条件沿用 [ESE 清算规则](../../ese/docs/design/kernel/kernel-business.md#持续清算与终止)。

## 实验控制

`@reform.ese` 把函数挂到本实验的 ESE 上，独立于八个经济策略入口。每轮业务开始前按挂载顺序调用。`ctx` 只读，提供轮次、分配方式和已发布的 `mi`、`gi` 等信息。通过 `ese` 请求暂停、存档、切换分配方式或结束运行。经济行为仍由相应策略决定，按 ESE 的调度和权限执行。函数可在多个实验间复用，条件写在函数里，无需返回布尔值。未请求暂停或终止时自动继续。

### 启动与运行配置

```text
run(n, *, seed=0, runtime="hot", debug=False, mi_period=1, mi_noise=0, gi_noise=0,
    reports=False, log=None, extensions=None, reuse_build=False) -> 只读结果
resume() -> 只读结果
```

每次 `reform.run(n)` 都从指定初态独立启动，至多执行 `n` 轮。若初态从第 1 轮开始，连续两次 `run(1000)` 都运行第 1–1000 轮。只有暂停中的实例可用 `resume()` 原地继续。新实验的运行种子与世界生成种子独立。分支启动只接受 `n`、`runtime`、`debug`、`reports`、`log`、`extensions` 和 `reuse_build`，见[运行档分支](#运行档分支)。

```text
reform.run(
    1000,
    seed=42,
    runtime="compiled",
    mi_period=7,
    mi_noise=0.05,
    gi_noise=0.03,
    log="moves.jsonl",
)
```

| 参数 | 交给 ESE 的值与失败条件 |
|---|---|
| `n`、`seed` | 分别为至多完成的轮数 `u32`、运行种子 `u64`，沿用 [ESE 运行选项](../../ese/docs/design/interfaces.md#11-运行选项) |
| `runtime` | 仅 `"hot"`、`"compiled"`。两端均选 `units="actual"`，沿用初态精度。模式与运行方式独立 |
| `debug` | 布尔值，默认 `False`。原生策略默认构建 Release，显式 `runtime="compiled", debug=True` 构建 Debug。热替换拒绝 `debug=True`。报告和流水仍按本次运行选项控制 |
| `mi_period`、`mi_noise`、`gi_noise` | [行情窗口](../../ese/docs/SPEC.md)为 1 到 4,294,967,295 轮，两项相对误差幅度均为 [0, 1] 内至多六位小数的十进制值。越界或无法精确表示时拒绝启动 |
| `reports`、`log` | 报告与资产流水独立开关。路径为字符串或文件路径对象。输入、报告、流水和存档不得指向同一文件，含硬链接。配置或装载失败不进入业务轮 |

### 运行结果与流水

| 入口 | 结果、单位与有效期 |
|---|---|
| `run(n)`、`resume()` | 同类只读结果。状态 `status` 为 `completed`、`paused`、`terminated`。`ticks` 是从本次启动起累计成功完成的轮数，`tick` 是暂停所在或下一轮绝对编号，`mode` 是当前用户侧分配方式。失败抛出带原始原因的异常，轮内失败附轮次和阶段 |
| `reports=False` | 不留逐轮明细，遍历为空，不因读取而补生成。显式控制输出，不依赖 ESE 的构建缺省值 |
| `reports=True` | 每成功一轮向内存追加该轮记录。`result.reports` 按轮次遍历，`report.accepted` 只列实际成功的成交，按实际单位读 `quantity`、`price` 等字段。按 [ESE 约定](../../ese/docs/SPEC.md#3-流水与报告)保留已记录的违约事件 `defaults` |
| `reports=路径` | 映射到 ESE 的 `report_log`，逐轮追加 JSONL。通过同一 `result.reports` 按需逐行读，不在内存重建全程明细或另攒全程违约列表 |
| `result.moves(*, good=None, tick=None, kind=None)` | 遍历本次资产流水，支持 `good`、`tick`、`kind` 组合筛选。商品按名称或 ID 解析，数量按世界精度读取。未开启流水时明确提示指定 `log` |
| `result.deliveries(good, *, tick=None)` | 从本次流水筛选相应一般商品的 `t3_settle` 交货记录，排除货款、拟成交及在途扣货。返回逐条记录，由用户汇总。无流水时与 `moves()` 同样报错 |

开启 `log=路径` 时，两端由 esey 提供 `kind(template)`，原样返回[模板名](../../ese/docs/design/kernel/encoding.md#3-资产流水与结果)。`log=None` 关闭流水。文件报告传 `report_log=路径`，不得同时传 `reports=False`。原始文件保持存储整数，读时用 [U1](../../ese/docs/design/units.md#22-python-按需读取) 转换。成交的 `quantity` 对应商品成交记录的 `qty`。流水沿用只读映射 `tick, seq, kind, good_id, src, dst, qty`。过滤条件按交集生效，省略时不限，保持原记录顺序。轮次为绝对轮次。交货只选 `good_id ≥ 2` 且标的相符的 `t3_settle`。生产流水中 `src` 为空表示完工入库。

**内存约束。** 设已留存明细量为 `H`，本轮新增量为 `Δ`，最大单轮记录量为 `B`。新增处理量按 `O(Δ)` 计，禁止每轮复制或重新转换 `H`。内存模式存储可随 `H` 增长。文件模式报告缓冲按 `O(B)` 控制，禁止随轮数累积明细。暂停结果固定已提交的记录边界，共享历史记录，继续只追加。文件模式分别记报告和流水本次追加的起止位置，读取限该区间。定点字段按需转换，ID、人数、轮次及倍数不缩放。每次读取只转换实际访问的字段，顺序筛选扫描所选文件区间，开销随该区间记录量增长。

**原生内存报告。** [ESE 停稳通知](../../ese/docs/design/interfaces.md#3-执行结果)只提供控制位置。`runtime="compiled", reports=True` 时，原生进程通过本场临时 `report_log` 逐轮传递记录。首次读取从字节 0 开始，每次停稳或结束时只读上次末尾至本次末尾的新增行。逐行取报告字段并丢弃内嵌流水，累计条数须等于 `ticks`。临时磁盘用量为本场已写出的原始报告字节数，退出或失败后清理，已返回的内存结果可继续读取。`reports=路径` 直接写用户文件，关闭报告时不建报告文件。

**输出边界。** esey 不默认暴露完整 `bankrupt`、`replay_match` 和 `fingerprint`，不复制破产资产负债表。ESE 的流水重放核账和指纹语义保留。单独量测 ESE 生成、传输破产末态的费用。若需新增 ESE 输出开关，附规模和测量证据交 ESE 评估。用户自行负责统计及跨轮数据，框架不隐式记录或恢复这些数据。

**读取与追加。** 两端内存和文件的逐轮报告均提供 `tick, expired, cleared_past, skipped, proposed, layoffs, accepted, cleared_now, defaults`，流水另用 `result.moves()`。原始文件沿用 ESE 格式。每个输出文件同一时刻只供一场实验写入。恢复前若文件长度与暂停时不同，`resume()` 报错并保持暂停。此检查不能发现等长改写。暂停后改变精度时，自当前业务轮起使用新精度读取报告和流水，旧记录沿用原精度。

**文件保护。** 报告、流水、运行档与分支名册按路径和文件身份检查冲突。`World.load` 交给实验的是已加载的世界，原生进程只收到导出副本。esey 还按 `ESEWRLD2` 文件头和 `kind,id,name` 名册表头保护原件。原生控制函数里的 `ese.save` 仅在路径为字面量或已解析的常量时能预查这些文件头。运行中计算的另存路径由 ESE 核对本次输入和日志，请与 Loader 原件分开。

### 编译与诊断

**原生扩展。** `extensions` 接受 [ESE C2](../../ese/docs/compiler.md#c2-原生扩展) 的完整函数名到扩展规格的映射。策略直接调用从模块导入的顶层函数 `fn(...)`，键为 `f"{fn.__module__}.{fn.__name__}"`。esey 把调用交给已注册的原生符号，构建时不执行 Python 函数体。一次构建所用的扩展声明函数放在同一目录，依赖路径相对于该目录。声明目录冲突、签名或依赖错误时构建失败。扩展能执行本机代码，只使用已核对的依赖。

**多场运行。** `reuse_build=True` 时，同一线程可复用上次成功生成的工程。策略源码、扩展配置及目录、构建模式均一致时仍由 Cargo 检查依赖变化。否则重新生成工程。每次 `run` 都启动新进程。热替换拒绝指定扩展或开启构建复用。`result.build_seconds` 是本次启动的策略适配与构建耗时（秒，含 Cargo 检查，不含运行），恢复时保持不变，热替换为零。

`runtime="compiled"` 时，esey 把挂载、动作和控制函数适配为 [ESE 构建输入](../../ese/docs/design/compiler/compiler.md#构建接口)，保留适配位置到用户文件、函数、行列的对应关系。可编译性、类型判断和原因归 [ESE C5](../../ese/docs/PLAN.md#c5-编译范围与诊断)。esey 传回原始原因并定位用户表达式，不维护第二套语法清单、不改算法、不回退热替换。

例如 `sum([1, 2])` 能由 ESE 接受时须原样通过。生成器实参或未映射的 `sorted(..., key=...)` 按 C5b 定位，构建失败不启动业务或发布输出。已构建策略运行时除零须报告失败轮和阶段。文中的 Python 排序示例只演示经济规则。

### 运行档分支

`esey.Experiment.from_snapshot(path, *, roster=None)` 返回就绪的分支。单个 ESE 运行档可按 ID 使用，名称须配同版 Loader 名册。`World.load` 只读初始世界。`save("year10")` 只写指定文件，保持 ESE 原格式，不加后缀或打包。

**分支约定。** 按档恢复精度、随机状态、分配方式、行情配置、排程、挂单和履约。轮末档读 `mode`，轮前档读 `state.mode`，只接受 ESE 的 `market` 或 `allocate`，缺失、错型或非法值报错。重新挂载策略和控制函数，按档内位置续接。允许另选运行方式和本次输出，拒绝覆盖模式、种子、窗口和噪声。每次 `run(n)` 从指定存档独立再跑至多 `n` 轮，禁止覆盖来源档。显式传入与档内相同的种子、窗口或噪声也属覆盖。轮前档从下一条控制函数继续，轮末档从下一轮开始。

分支实验使用已写盘的运行存档。控制函数在运行期间调用 `ese.save(path)`，沿用 [ESE 的轮前存档时点](../../ese/docs/design/kernel/kernel-snapshot.md#73-中断与分支实验)。例如第 501 轮开始前保存时已完成 500 轮。各分支可由 esey 在独立进程中从同一份存档启动，无须接收 `save` 的返回值。运行结束后不能再向已退出的进程请求保存。

### 定时存档

定时存档和暂停的条件都写在 `@reform.ese` 函数里。`run()` 不接收存档周期或路径。下例在第 5、10、15……轮开始前保存，第一次保存时已完成 4 轮。

```text
@reform.ese
def save_progress(ese, ctx):
    if ctx.tick % 5 == 0:
        ese.save("latest.bin")

reform.run(1000)
```

### 暂停、检查与继续

从第 1 轮开始运行 120 轮，在完成第 100 轮后暂停查看库存。

```text
@reform.ese
def inspect_stock(ese, ctx):
    if ctx.tick == 101:
        ese.pause()

reform.run(120)
```

当 `ctx.tick == 101` 时，`run` 暂停并交还控制权。第 101 轮业务尚未开始，统计仍是第 100 轮末发布的版本。用户可以在同一交互环境里查看库存并继续运行。

```text
print(reform.world["第一钢厂"].stock["铁矿石"])
reform.resume()
```

`resume()` 从第 101 轮剩余的控制函数继续，不重复执行 `inspect_stock`，随后完成第 101–120 轮。整个过程无须存档、读档或重启进程。

| 状态或操作 | 约定 |
|---|---|
| 就绪、正常完成或主动终止 | 可从指定初态重新 `run(n)`。运行或暂停中重复启动报错。只有暂停实例可 `resume()` |
| 运行中 | 外部 `pause()` 在下一可停轮界生效，已开始的业务轮先完成。重复暂停不累积。外部 `stop()` 经轮界停稳后结束，期间不进入下一轮业务。运行中的保存和切换通过控制函数申请 |
| 控制函数内 | 成功返回后处理请求。同次暂停与终止冲突报错。允许保存后暂停或终止，成功保存后才交还控制或结束。切换须有目标挂载并指定 `pending`，遵守 [ESE 同轮冲突规则](../../ese/docs/design/kernel/kernel-tick.md#32-allocate-调度) |
| 已停稳 | `world` 开放查询和分步编辑，允许 `save`、`switch`、`resume`、`stop`。恢复校验失败保留位置和修改，成功后原编辑句柄失效，从剩余控制函数继续，只扣实际完成的轮数 |
| 终止与失败 | 终止请求生效时，收尾已提交的输出，释放运行资源，保留宿主。重复终止已终止实例无副作用。执行失败的实例不可原地恢复。其余越序操作报错，不改变有效实例 |

`pause()`、`save(path)`、`switch(mode, pending=…)`、`stop()` 在控制函数里通过 `ese` 请求。实验对象对外提供同名方法，按上表限制状态。`resume()` 只由实验对象发起。切换须显式给出[待执行指令处理方式](#共用策略与分配方式切换)。暂停保存不推进轮次，终止后独立 ESE 进程退出，宿主 Python 继续运行。引擎控制能力见 [RC1 双端验收](../../ese/docs/PLAN.md#rc1-双端验收记录)，框架实测范围见 [esey 验收记录](history/PLAN-P1-P7.md#验收记录)。

**暂停中的编辑权限。** 停稳后，用户可通过 `reform.world` 查询和分步修改整个模拟状态，无字段白名单。下一次查询能看到上一次写入，允许中间状态暂时不一致。恢复前校验失败会指出具体问题，用户可以留在同一暂停点继续修改。用户自行承担修改对数据一致性、实验结果和复现的影响。ESE 不自动配平或刷新统计。原地暂停与恢复依赖 [ESE RC1](../../ese/docs/PLAN.md#rc1-运行暂停与恢复)。控制权限仅属于本实验的控制入口，经济策略的可见范围保持不变。

### 暂停时访问主体

暂停后可直接遍历 `reform.world`，也可按主体标签或类别遍历，或直接取得一个主体。全体遍历包含[登记表](../../ese/docs/design/kernel/kernel-world.md#11-启动前必备数据loader-提供)中的全部企业、家庭、政府和银行，每个主体只出现一次，包括无名、无标签、未挂策略的主体和仍有登记的破产企业。0 号汇点不属于这四类主体。

下例在 `reform.resume()` 之前执行。假设企业 6 名为“第一钢厂”，家庭 3 未命名。

```text
w = reform.world

for entity in w:
    print(entity.id, entity.money)

for enterprise in w.enterprises:
    print(enterprise.id, enterprise.available)

for household in w.households:
    print(household.id, household.population)

for enterprise in w.label("钢厂"):
    print(enterprise.id, enterprise.stock["钢材"])

mill = w.enterprises["第一钢厂"]
home = w.households[3]
government = w.government
bank = w.bank
```

按主体 ID 或唯一名称直接访问时，`w[6]`、`w["第一钢厂"]` 和 `w.enterprises[6]` 指向同一家企业。数字代表全世界的主体 ID。分类查询只在指定类别内查找。政府和银行各有一个，均无须命名。`w.government` 代表政府主体，策略里读政策参数仍用 `ctx.gov`。

遍历按主体 ID 升序逐个提供主体，避免预先为全社会创建对象列表。暂停时各入口读取同一份工作状态，恢复后不能再通过本次暂停取得的对象编辑世界。主体策略仍遵守[决策作用域](#指定主体与共同决策)。

## 暂停另存

按 [ESE 暂停另存](../../ese/docs/design/kernel/kernel-snapshot.md#73-中断与分支实验)，`save(path)` 可以保存尚未改完的工作状态。写入成功后仍暂停。编码或写入失败保留旧档和当前修改。加载、唤醒分别校验，失败后可在原暂停点修正再试。

## 同一商品的顺序撮合

**内部优化。** 商品和两侧挂单的顺序由[市场策略](#排序与顺序撮合)决定。esey 按每种商品当轮的有效挂单量，在内部选择直接扫描或权值线段树。用户无需选择算法。两条路径沿用相同的排序结果，线段树只加速查找报价区间相交的下一张挂单。

**[已定] 初始切换门槛。** 记同一商品的买单数为 `n`、卖单数为 `m`。从直接扫描开始，每处理完一张外层单，在开始下一张前检查下表。交换内外层时仍按已选定的顺序执行，不为性能改变遍历方向。

| 条件 | 处理 |
|---|---|
| 任一侧为空 | 该商品无拟成交 |
| `min(n, m) < 512` | 本轮该商品始终直接扫描，至多比较 `n × m` 对 |
| 两侧各至少 512 单 | 只累计因报价闭区间不相交而跳过的次数 `W`。设 `T = 32 × (n + m)`，尚未处理的外层单数为 `u`，内层仍有匹配剩余量的单数为 `v` |
| `W ≥ T` 且 `u × v > T` | 只为余下的匹配建树，沿用当前匹配剩余量和原排序。每种商品每轮至多建一次。否则继续扫描 |

每种商品从 `W=0` 开始。已耗尽的订单和[价格试算拒绝](../../ese/docs/design/python-policy.md#返回值)不计入 `W`。按优先级查找相交区间时，端点相等算相交。若试算返回 `None`，跳过这一对，内层单仍可与下一张外层单配对。切换不能重复调用试算或改变[拟成交序列](../../ese/docs/design/kernel/kernel-market.md#41-market--p32)的顺序、双方、数量和价格。

**门槛依据。** 本机 Windows x64、Rust 1.87.0 单线程优化原型，输入已按权重排好，每单数量 1–10，买单报价 `[1,b]`、卖单报价 `[a,200]`，`a,b` 在 1–200 中均匀抽取。每对尽量配满，9 组种子取中位数。每侧 1,024、2,048、4,096 单时，直接扫描分别耗时 0.35、1.01、3.03 毫秒，从头建树并匹配分别耗时 0.50、0.98、2.04 毫秒。两侧各约 2,048 单是该样本的耗时交点。报价全相交时无需建树，全不相交时可更早受益。实测含端点压缩、建树、查询、更新及输出配对，未计共同排序、用户回调和 ESE 执行。512 和 32 是待正式实现复测的初值。

**边界核对。** 设每单数量为 1，买单全报 `[1,1]`，卖单全报 `[2,2]`。两侧各 511 单不建树。各 512 单时，处理完第 64 张外层单后 `W=T=32,768`，剩余 `448 × 512` 对，下一张开始用树。改为两侧全报 `[1,1]` 后 `W=0`，全程直接扫描。
