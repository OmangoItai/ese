# ESE 使用手册

[运行一次](#1-运行一次) · [配置与续跑](#2-配置与续跑) · [流水与报告](#3-流水与报告) · [对照实验](#4-对照实验) · [目标策略接口](#5-目标策略接口)

前四节对应当前 Python 驱动。第 5 节介绍重构后的目标用法。实现进度见 [PLAN](PLAN.md)。

## 1. 运行一次

在仓库根目录执行 `uv sync`。用 `uv run python` 进入 Python，依次运行本节和后续示例。下面让主体 3 卖出 2 件商品，主体 4 支付 20。运输耗时 1 轮，第 2 轮交付。

```python
from driver.ese_driver import run, experiment
from driver.tick_runner import TickRunner, DecideDecl, Listing

world = dict(
    n_entities=5, bank_id=1, government_id=2, labels={},
    goods=[(71, [], 1)], holdings=[(3, 71, 2), (4, 0, 20)],
    household_count=0, households={}, enterprises={}, recipes={},
    precision=0, rate_precision=6, pay_period=1,
    tax_ratio=(0, 1), initial_mi={71: 10},
)

def sell(c):
    return DecideDecl([Listing(71, 2, 10, 10, 3, seller_id=3)]) if c.t == 1 else DecideDecl()

def buy(c):
    return DecideDecl([Listing(71, 2, 10, 10, 3, buyer_id=4)]) if c.t == 1 else DecideDecl()

strategies = {
    "decide": {"entities": {3: sell, 4: buy}},
    "admit": lambda fill: True,
    "kind": str,
}
report = run(world=world, strategies=strategies, seed=42, ticks=2)
print(report["fingerprint"], report["replay_match"])
```

未开启流水时，第二个输出为 `None`。当前驱动使用 `DecisionCtx` 和 `DecideDecl`，仍由内核撮合。升级到第 5 节的接口后，默认市场须提供 `market`。

## 2. 配置与续跑

| `run` 参数 | 用法 |
|---|---|
| `world` | 传完整字典，或仅传 `{"path": "worlds/dev_world.bin"}`。文件加载时不能再覆盖定义 |
| `strategies` | 策略配置。创建运行器时挂载，`decide` 可按主体 ID 或主体标签指定 |
| `seed`、`ticks` | 随机种子与执行轮数。`ticks` 是非负整数，0 轮只生成初始状态摘要 |
| `log` | 默认 `False`。开启时传 JSONL 路径并提供 `strategies["kind"]`，不能用 `True` 代替路径 |
| `version`、`check` | 策略版本默认 `"1"`。`check` 是保留的兼容参数，自动核账由[构建模式](design/design-invariants.md)决定 |

示例中的 `goods` 按 (商品 ID, 标签 ID 列表, 运输轮数) 填写，`holdings` 按 (主体 ID, 商品 ID, 数量) 填写。商品 ID 0 表示现金，1 表示劳动力，一般商品从 2 起。传入定点存储整数。金额、工资、商品数量和单价使用 `precision`，每轮利率使用 `rate_precision`。人数、倍数和轮次不缩放。

完整字段见[世界数据](design/design-world.md)。载入现有文件时沿用文件中的精度、机构 ID 和初始行情。需要模板、名称或分布时查阅 [Loader 目标设计](loader/loader.md)。

**逐轮运行**。`runner.tick` 是下一轮编号。执行第 1 轮后，`save(1, path)` 保存该轮末状态。恢复时提供相同版本和匹配的策略。示例使用临时目录，长期保存时换成自己的新路径。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    runner = TickRunner(world, strategies, seed=42)
    runner.step()
    path = runner.save(1, Path(folder) / "after-1.json")
    resumed = TickRunner.load(path, strategies, version="1")
    resumed.run(1)
    assert resumed.ledger_of(3)[0]["hold"] == 20
    assert resumed.ledger_of(4)[71]["hold"] == 2
```

继续执行用 `run(n)`。当前驱动也支持 `TickRunner.resume(path, T, strategies)`，其中 `T` 为目标轮次。重装策略用 `runner.mount(strategies, version)`。当前驱动通过是否挂载 `allocate` 选择模式，目标接口改为显式切换。

### 按主体标签挂载决策

沿用第 1 节的世界。主体 3、4 都有标签 1，主体 4 另有优先级更高的标签 2，所以 `group` 只收到主体 3。装饰器只描述挂载方式，启用的函数放入 `strategies["decide"]`。

```python
from driver.ese_driver import decide, kernel

@decide(labels=[1], mode="once")
def group(subjects):
    assert tuple(subjects) == (3,)
    return {3: DecideDecl([Listing(71, 2, 10, 10, 3, seller_id=3)])} if kernel.tick == 1 else {}

@decide(labels=[2], mode="each")
def buyer(me):
    assert me["entity_id"] == 4
    return DecideDecl([Listing(71, 2, 10, 10, 3, buyer_id=4)]) if kernel.tick == 1 else {}

tagged = dict(world, labels={3: [1], 4: [1, 2]})
policy = dict(decide=[group, buyer], priority={1: 10, 2: 20}, admit=lambda fill: True)
runner = TickRunner(tagged, policy)
runner.run(2)
assert runner.ledger_of(4)[71]["hold"] == 2
```

- `@decide(entity_id=4)` 优先于标签。多个挂载项竞争时，须给实际命中的标签配置 `priority`，数值最大者优先。同一挂载项只计一次，不同挂载项并列最高时挂载失败。
- 标签可用数字 ID。使用文本时，在策略配置中传入 `roster=名册路径`，对应 [UTF-8 CSV 名册](loader/loader-schema.md#33-名称与名册) 的 `kind,id,name` 三列。只查 `entity_label`。恢复时仍需提供文本所用的名册。
- `each` 每次接收一个主体的只读视图，返回该主体的 `DecideDecl`。`once` 每个非空作用域调用一次，用 `subjects[id]` 读取成员，按提交顺序返回 `{id: DecideDecl}`，无指令可返回 `{}`。只能为本次名单内的主体提交当轮声明。
- 第 1 节的普通函数仍接收 `DecisionCtx`。要安排当轮和未来指令，可增加第二个必填参数 `plan`。

### 查询和修改主体计划

`each` 可写成 `def factory(me, plan)`，`once` 可写成 `def group(subjects, plan)`。函数每轮调用，须返回本次收到的 `plan`，即使没有修改也一样。计划只在本次调用内有效。第 5 节的 `next_tick` 尚未启用。

沿用第 1 节的世界和上面的导入。第 1 轮给企业 6 安排第 8 轮生产，第 2 轮把计划倍数从 2 改为 3。下标 `[8]` 始终指第 8 轮。

```python
factory_world = dict(world, n_entities=7, enterprises={6: ([71], 5)},
                     recipes={8: ({}, {71: 1}, 0, 0)})

@decide(entity_id=6)
def factory(me, plan):
    if kernel.tick == 1:
        plan.production[8].append(entity_id=6, recipe=8, batches=2)
    elif kernel.tick == 2:
        batch = plan.production[8]
        batch.replace({"batches": 3}, entity_id=6, recipe=8)
        assert batch.query(entity_id=6)[0]["batches"] == 3
    return plan

factory_runner = TickRunner(factory_world, dict(decide=factory))
factory_runner.run(8)
assert factory_runner.ledger_of(6)[71]["hold"] == 3
```

- `plan.production.ticks()` 按升序列出本作用域内仍有生产安排的轮次。`query` 返回只读记录，包含本次之前的修改。只能操作当轮及未来尚未执行的安排。
- 查询、覆盖和清零直接填写筛选条件，所有条件须同时满足。例如 `plan.production[8].clear(entity_id=6, recipe=8)` 取消上例的生产安排。省略条件会选中该轮该队列在作用域内的全部指令。`replace` 原位更新指定字段，和 `clear` 一样返回匹配条数。
- 借贷、商品、雇佣分别用 `loans`、`goods`、`employment` 追加 `Fill`。裁员用 `layoffs` 填写 `entity_id`、`count`。生产用 `production`。整份计划校验通过才提交，余额、员工等资源在执行时检查。
- 默认市场用 `loan_orders`、`goods_orders`、`labor_orders` 分别追加 `Listing`。登记前用 `clear` 删除请求。登记后用 `plan.cancels[t].append(entity_id=6, order_id=order_id)` 安排在第 `t` 轮撤销该订单的剩余数量。

**续跑限制**　未执行的排程目前只保留在同一个 `TickRunner` 中。`save` 和 `load` 尚不保存和恢复这些安排。

## 3. 流水与报告

**资产流水**默认关闭。传 `log="moves.jsonl"` 后按执行顺序追加，每行一个 JSON 对象，可读取追查，不提供修改接口。开启或关闭流水不改变模拟结果，也不影响存档。

| 字段 | 含义 |
|---|---|
| `tick`、`seq` | 执行轮次与轮内序号，序号从 0 开始 |
| `kind` | 用户的 `kind(template)` 返回值，内核不预设业务事件码 |
| `good_id`、`qty` | 资产 ID 和正整数存储量 |
| `src`、`dst` | 出账与入账位置，各为 `[entity_id, state]`。生产投入的 `dst`、生产入库的 `src` 为 `null` |

从起始快照和本次追加的起始字节偏移重放，逐格比较末态余额。流水只重建账格，完整续跑使用存档。目标设计将[借款违约事件](design/design-business.md#借款违约)单独记录，不混入资产流水。

| `run` 报告字段 | 读取方法 |
|---|---|
| `seed`、`ticks` | 本次种子和执行轮数 |
| `state_hash` | 从初始快照到第 T 轮共 T+1 个 SHA-256 摘要，按原始快照字符串的 UTF-8 字节计算，以十六进制显示 |
| `fingerprint` | 按轮次拼接上述摘要的原始字节，再取 SHA-256，输出十六进制 |
| `replay_match` | 本次流水两次重放结果均与实际末态账格相同时为 `True`，不一致为 `False`，未开启为 `None` |
| `bankrupt` | 按破产企业 ID 列出现金 `cash`、库存 `inventory` 和未偿债务 `outstanding` |

## 4. 对照实验

固定世界和轮数，只替换一个策略入口。每组使用相同的种子序列，至少两个不同种子。按组名和种子顺序读取报告。

```python
groups = experiment(
    world=world, strategies=strategies, entry="admit",
    alternatives={"放行": lambda f: True, "拒绝": lambda f: False},
    seeds=[42, 43], ticks=2,
)
assert groups["放行"][0]["fingerprint"] != groups["拒绝"][0]["fingerprint"]
```

本例的准入决定会改变实际交易。检查策略接入时先确认用例触发了差异，不要求所有策略或种子都产生不同结果。

## 5. 目标策略接口

本节与[四个策略示例](examples.md)描述目标行为。当前驱动尚未实现全部接口。

| 想做什么 | 使用哪一层 |
|---|---|
| 逐户决策或一次安排多个主体 | 按 [§5.4](design/design-policy.md#54-调用与排序契约) 挂载 `decide`，选择 `each` 或 `once`。标签优先级集中配置 |
| 修改未来指令 | 用 `plan` 查询、追加、覆盖或清零。`kernel.tick` 为当前轮次，`(plan, next_tick)` 中的间隔按当前轮次累加 |
| 组织交易 | 默认市场每轮调用一个 `market`，输入三组挂单，输出三组拟成交。可复用 [Python 定价与定息函数](python-policy.md) |
| 制定全社会计划 | 显式切换到中央计划，用 `allocate(plan)` 安排五队列。切换时选择清空或继承，见 [§3.2](design/design-tick.md#32-中央计划调度) |
| 制定政策与银行规则 | `regulate` 发布下一轮政策。银行通过 `admit`、`order_due`、`order_debts`、`declare_bankruptcy` 分别控制准入、交付顺序、偿债和破产裁决 |

策略按权限读取 [`kernel` 视图](design/design-policy.md#52-决策通道)。市场与直接安排的送审范围见 [§4.2](design/design-market.md#42-逐笔执行拟成交--p33)。多主体挂载语法仍为草案，`kernel.gi` 查询细节待定。
