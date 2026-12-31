# 运行模拟与对照实验

[运行一次](#1-运行一次) · [配置与续跑](#2-配置与续跑) · [流水与报告](#3-流水与报告) · [对照实验](#4-对照实验)

[快速开始](quickstart.md) · [创建世界](loader.md) · [策略 API](api.md) · [策略示例](examples.md) · [编译与原生运行](compiler.md)

本页共用第 1 节的世界和策略。请从仓库根目录按顺序执行，或用 `uv run python tools/check_docs.py --examples ese/docs/SPEC.md` 在临时目录运行全篇。

## 1. 运行一次

先按[安装说明](quickstart.md)准备环境。下面让主体 3 卖出 2 件商品，主体 4 支付 20。运输耗时 1 轮，第 2 轮交付。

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
report = run(mode="market", runtime="hot", world=world, strategies=strategies,
             seed=42, ticks=2, hashes=True)
assert report["ticks"] == 2 and report["replay_match"] is None
assert len(report["state_hash"]) == 3
print(report["fingerprint"], report["replay_match"])
```

本例用 `hashes=True` 计算初态及两次轮末的摘要，打印运行指纹。未开启流水时，第二个输出为 `None`。主体通过 `plan` 提交挂单，`market` 决定配对、数量和价格，`admit` 决定是否放行。

## 2. 配置与续跑

本页沿用存储整数。传 `units="actual"` 时，热替换和原生策略都能直接填实际数量、金额和利率。读档时重新选择。世界字典、报告、流水及存档仍保持原始表示。如何直接写 `price=2.5`、按需读报告或存档，见[按实际单位读写](api.md#按实际单位读写)。

| `run` 参数 | 用法 |
|---|---|
| `mode`、`runtime` | 新建时必填。`mode` 选择内核模式 `market` 或 `allocate`。`runtime` 选择 `hot` 或 `compiled`。`TickRunner` 只支持 `hot` |
| `world` | 传 `built.world`、完整字典，或仅传 `{"path": "worlds/initial.bin"}`。文件加载时不能再覆盖定义 |
| `strategies` | 热替换传策略配置，原生运行传 `build_native` 返回的 `Path`。热替换时 `decide` 可按主体 ID 或主体标签指定 |
| `seed`、`ticks` | 随机种子（`u64`）与最多执行的轮数（`u32`）。0 轮不执行业务，开启摘要时只计算初态 |
| `interactive=False` | 默认同步返回结果。传 `True` 启动[交互运行](api.md#交互控制)，返回本次运行的 `RunControl` 句柄。两种运行方式都可在同一实例中暂停和继续 |
| `hashes=None`、`reports=None` | 分别控制状态摘要和逐轮报告，可独立传 `True` 或 `False`。省略时按实际内核构建取值，Debug 默认开，Release 默认关 |
| `report_log=None` | 传 JSONL 路径后开启报告，每完成一轮追加一行，不在内存中积累明细。不能同时传 `reports=False` |
| `checkpoint_every=0`、`checkpoint=None` | 周期为非负整数（`u32`），0 关闭。正数须指定存档路径，每完成一个能被周期整除的绝对轮次就替换该文件 |
| `log` | 默认 `False`。开启时传资产流水 JSONL 路径，不能用 `True` 代替。热替换须提供 `strategies["kind"]`，编译策略须定义 `kind(template)` |
| `default_log` | 可选的借款违约 JSONL 路径，须与资产流水分开，无需提供 `kind` |
| `version`、`check` | 策略版本默认 `"1"`。`check` 是保留的兼容参数，自动核账由[构建模式](design/kernel/kernel-invariants.md)决定 |

两种运行方式都接受上述输出选项。`TickRunner` 和 `TickRunner.load` 也按本次传入的选项输出，存档不保留这些设置。输入文件、各类日志、周期档与其他存档须分别使用不同文件。原生程序的 `--log` 对应 `report_log`，`--moves` 对应 `log`，详见[运行选项](design/interfaces.md#11-运行选项)。

示例中的 `goods` 按 (商品 ID, 标签 ID 列表, 运输轮数) 填写，`holdings` 按 (主体 ID, 商品 ID, 数量) 填写。商品 ID 0 表示现金，1 表示劳动力，一般商品从 2 起。直接声明时把家庭现金只写在 `households[id] = (人口, 整户存款)`，重复写入 `holdings` 会报错。传入定点存储整数。金额、工资、商品数量和单价使用 `precision`，每轮利率使用 `rate_precision`。人数、倍数和轮次不缩放。

载入文件时沿用文件中的精度、机构 ID、主体登记和全部一般商品的初始单价。世界文件版本为 9，旧文件须用原始声明重新生成。直接构造时 `entity_kinds` 的下标即主体 ID，登记须与两家机构及家庭、企业明细一一对应。

**逐轮运行**。`runner.tick` 是下一轮编号，`runner.completed` 是本实例已完成的轮数。下面手动保存第 1 轮末状态，读档后只执行一轮就到达第 2 轮末，触发周期存档。示例使用临时目录，长期保存时换成自己的新路径。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    runner = TickRunner(world, strategies, mode="market", runtime="hot", seed=42,
                        reports=False, hashes=False)
    first = runner.step()
    assert first == {"tick": 1}
    path = runner.save(1, Path(folder) / "after-1.json")
    latest = Path(folder) / "latest.json"
    resumed = TickRunner.load(path, strategies, version="1", reports=False, hashes=True,
                              checkpoint_every=2, checkpoint=latest)
    details = resumed.run(1)
    assert details == []
    assert resumed.completed == 1 and resumed.tick == 3
    assert len(resumed.state_hash) == 2 and latest.is_file()
    assert resumed.ledger_of(3)[0]["hold"] == 20
    assert resumed.ledger_of(4)[71]["hold"] == 2
```

`runner.step()` 成功时返回含 `tick` 的字典，开启报告时另含本轮明细。`runner.run(n)` 继续执行至多 n 轮，仅在内存中保留报告时返回本次的逐轮明细列表。关闭报告或指定 `report_log` 时返回 `[]`。也可用 `TickRunner.resume(path, T, strategies)` 续跑到目标轮次 T。轮末存档用 `"mode":"market"` 或 `"mode":"allocate"` 保存当前内核模式。恢复时沿用该值，缺少 `mode` 或取值不合法的存档无法续跑。更换策略、版本或运行方式后仍须提供对应的策略入口。

**失败后重放**。轮前切换冲突、宏、策略或业务执行出错时，运行即停止，错误信息给出轮次、阶段和原因。热替换抛出异常，失败实例不能继续运行或保存。原生程序写入标准错误并以非零状态退出。用 `TickRunner.load` 或原生程序的 `--load` 从最近的有效存档另起一次运行。没有存档时，从初始世界用相同种子重跑。已有日志不会自动截断，重放时可另选新路径。暂停期间的[命令和预检错误](api.md#交互控制)可在原处修正。

### 轮界热替换

`runner.mount(strategies, version)` 用完整配置替换策略，保持当前内核模式。在 `market` 模式下可以增删备用的 `allocate()`，在 `allocate` 模式下须保留可调用的 `allocate()`。

更换当前内核模式下的决策函数或改变其作用域时，须向 `mount` 传入 `schedule="clear"` 或 `schedule="inherit"`。前者清空受影响域未执行的计划，后者保留原排程和预定挂撤单。两者均保留已登记挂单。新决策函数在生效轮调用一次，后续按其返回的间隔调度。其他作用域的排程和调用轮次保持不变。

使用 `allocate` 并选择清空时，替换 `decide` 仅移除受影响域的预定挂撤单，替换 `allocate` 仅清空全局五队列。`market` 模式下选择继承时，若直接安排的拟成交跨越新作用域，双方均可在执行前用 `delete` 取消整笔。双方同时取消只删除一次。任一方均不能单独改写这笔交易或读取对方私有状态。

### `market` 与撮合

使用 `market` 模式时，启动、恢复、切换或热替换均要求 `strategies` 提供可调用的 `market()`。挂载失败时保留原内核模式、策略与排程。

- 每轮撤单、登记后调用一次无参 `market()`。通过 `kernel.orders.goods`、`kernel.orders.loans` 和 `kernel.orders.labor` 读三组有效挂单，空组为 `()`。字段见[三类订单的只读视图](design/kernel/kernel-state.md#三类订单的只读视图)。七个宏观入口可读 `kernel.tick`、`kernel.mi`、`kernel.gi`、`kernel.gov`、`kernel.good`、`kernel.orders` 和全局五队列 `kernel.plan`。仅 `allocate()` 可写全局计划。各阶段的读取时点见[决策通道](design/kernel/kernel-policy.md#52-决策通道)。
- 按相同分类返回三组有序 `Fill`，无拟成交的组返回空序列。用 `ask_order` 和 `bid_order` 指定卖单和买单 ID。每笔填写最终 `price`，借贷另填买单的 `duration`，由同一卖单满足整张买单。
- 内核按 [§4.1](design/kernel/kernel-market.md) 校验整份结果，保留各组顺序，商品可跨标的交错。不会补配、重新定价或冻结库存。非法返回或策略异常会终止运行，整批拟成交均不入队。

市场可以直接给价，也可以把本次收到的原始挂单按买方、卖方顺序传给 `kernel.pricing(buy_order, sell_order)` 或 `kernel.lending(buy_order, sell_order)`。结果默认是存储整数，选择 `units="actual"` 时得到实际报价，缺值均为 `None`。比例函数通过 `strategies` 的同名键挂载，未配置时取交集中点，详见 [Python 定价与定息](design/python-policy.md)。

`admit(fill)` 逐笔审批市场拟成交和直接安排的商品交易。参数只读，返回 `True` 放行，`False` 跳过该笔。直接借贷、雇佣免审。内核仍逐笔检查资源，成功时才记账并扣减原单的订单剩余量。

### 公开行情

`TickRunner`、`run`、`experiment` 接受 `mi_period`，默认 1，范围为 1 至 4,294,967,295。三个市场共用窗口。第 1 轮只有商品初始均价，其余字段为 `None`。随后读数覆盖最近已完成的轮次，成交按数量加权，挂单供需仅取最后一轮撮合前及执行后两次采样。`allocate` 模式下的申报不计入公开供需，四项均为 `None`，实际成交照常统计。切换内核模式和存档续跑保留窗口，切换当轮仍读上次发布值。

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

借贷平均期限以约分后的整数对表示。旧写法 `kernel.mi[71]` 仍可读取有报价商品的均价。其余字段见[三类市场字段](design/kernel/kernel-information.md#三类市场字段)。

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

`g.enterprises[e].capacity[r]` 表示该企业仅开工配方 `r` 的上限，不能把多个配方的上限相加。未变化的基础数值沿用原读数，启用噪声后汇总也按同一份已发布明细计算。查询范围见[全局信息](design/kernel/kernel-information.md#全局信息-gi)。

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
def buyer(self, plan):
    assert self["entity_id"] == 4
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
- 标签可用数字 ID。使用文本时，在策略配置中传入 `roster=名册路径`，对应 [UTF-8 CSV 名册](design/loader/loader-schema.md#33-名称与名册) 的 `kind,id,name` 三列。只查 `entity_label`。恢复时仍需提供文本所用的名册。
- `kernel.subjects` 是本次调用的有效主体 ID 元组，按升序去重，排除清算后退出的成员。宏观入口返回空元组。
- `each` 接收一个主体的只读视图，`once` 用 `subjects[id]` 读取作用域内的成员。第 1 节的普通函数首参为 `DecisionCtx`，通过 `c.self_` 读取该主体。三种写法均用第二个参数 `plan` 安排域内指令。

### 轮内并行

两种内核模式下，到期的各作用域 `decide` 与 `regulate` 可同时执行。各域读取清算后的状态，只能查询和修改本次调用的 `plan`。内核汇齐结果后，按各域本轮最小主体 ID 升序合并增量，保留域内提交顺序。

商品与雇佣的 `admit` 可能重叠，当轮交付的 `order_due` 也可能在雇佣结束前调用。策略应避免依赖并行回调的先后次序。同一队列仍按 FIFO 执行，详见[单轮依赖图](design/kernel/kernel-tick.md#31-market-调度)。

### 查询和修改主体计划

`decide` 须返回 `(plan, next_tick)`，没有修改时也一样。`plan` 必须是本次收到的对象，仅在本次调用中有效。`next_tick` 是正整数间隔。各作用域第 1 轮首次决策，下次调用轮次为 `kernel.tick + next_tick`，结果须在 `u32` 范围内。上例第 31 轮才再次决策，期间已排指令照常执行，政府、银行和 `market()` 仍按各自阶段运行。

`allocate` 可以只挂无参 `allocate()`，也可同时挂 `decide`。主体只可写本域三类挂单及撤单请求，本域五类直接指令只读。两种内核模式每轮都处理过期、破产和当轮预约，先撤后挂。商品、借贷和劳动力申报按[原报价与期限规则](design/kernel/kernel-state.md#21-统一订单-order)登记。

`allocate()` 独立计时，首轮和以后到期时在挂撤单处理完毕后调用。经 `kernel.orders` 读取历次仍有效的三组申报，经 `kernel.plan` 查改全社会五队列，返回正整数间隔。直接交易须定价，不填来源订单号，不撮合、试算或扣减申报。申报 100、安排 60，申报仍是 100，没有待补的 40。

仅本次 `allocate()` 可调用 `kernel.orders.clear()`。三组已登记申报和全部预约撤单一起清空，当前回调仍读原快照。清空随计划和间隔提交，保留未来新申报和既有履约。单笔交易被拒不影响清空，整轮失败不发布结果。见[申报、分配与续跑](examples.md#5-申报分配与续跑)。

**迁移两种内核模式共用的策略时**，注意原先只在 `market` 模式下执行的 `decide` 在 `allocate` 模式下也会按期调用。可按 `kernel.mode` 分支，将自主生产、裁员和直接交易放在 `market` 分支。`allocate` 模式下主体写五队列会报错，包括修改或删除切换时继承的指令。

沿用第 1 节的世界和[标签挂载](#按主体标签挂载决策)中的 `decide` 导入。下例增设两家企业。第 1 轮给企业 6 安排第 8 轮生产，第 2 轮把计划倍数从 2 改为 3。下标 `[8]` 始终指第 8 轮。

```python
factory_world = dict(world, n_entities=7, enterprises={**world["enterprises"], 5: ([], 0), 6: ([71], 5)},
                     entity_kinds=world["entity_kinds"] + ["Enterprise", "Enterprise"],
                     recipes={8: ({}, {71: 1}, 0, 0)})

@decide(entity_id=6)
def factory(self, plan):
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
- 两种内核模式下，主体都用 `loan_orders`、`goods_orders`、`labor_orders` 分别追加 `Listing`。登记前用 `delete` 删除请求。登记后用 `plan.cancels[t].add(entity_id=6, order_id=order_id)` 安排在第 `t` 轮撤销该订单的剩余数量。

用 `reports=True` 开启报告后，`runner.step()["layoffs"]` 按指令顺序返回裁员记录。每项含企业 `entity_id`、请求人数 `requested` 和实际人数 `actual`。每次最多裁减当时未被在制任务占用的人数，实际为零也记录。差额不结转，裁员记录不写入资产流水。

破产裁决生效后，涉及该企业的当轮及未来指令、挂单和挂撤单请求失效。已有交付、债权债务、在制任务及工资按[持续履约规则](design/kernel/kernel-business.md#48-破产裁决与持续履约)处理。

**[排程续跑](design/kernel/kernel-snapshot.md#72-接口与等价测试)**　`save` 保存当前内核模式、各决策作用域及下次调用的绝对轮次，以及已提交、尚未执行的五队列和预定挂撤单请求。恢复时，成员名单相同的域沿用原调用轮次，新域在首个可决策轮调用。缺少调度或排程信息的旧存档无法完整续跑，加载时会报错。

延时生产在开工时记录每倍产出、每倍用工和生产耗时。中断期间只改配方表时，已有任务仍按开工记录完工，后续新开工采用新配方。加载没有开工记录的旧任务时，使用存档中对应的配方补齐这三项。旧档若已改过配方，无法从中追溯改动前的数值。

`load` 不触发决策，也不重放已生效的切换。续跑时，指令按原执行轮次、来源和队内顺序处理。决策函数到期后，可按当前作用域查询和修改尚未执行的排程。例如第 1 轮返回间隔 30，安排第 2、3 轮执行。在第 2 轮末存档并恢复后，第 3 轮只执行该轮安排，第 31 轮再次调用决策函数。

### 切换内核模式

`kernel.mode` 与 `runner.mode` 表示当前生效的内核模式。`market()` 和 `allocate()` 可以同时挂载。`mode="market"` 时每轮调用 `market()` 撮合挂单。`mode="allocate"` 时按期调用 `allocate()`，由策略直接安排指令。在宏或手动中断中调用 `kernel.switch("allocate", pending="keep")` 会立即切到 `allocate`。宏观策略请求 `kernel.switch("market", pending="cancel")` 则在下一轮 P0 生效，早于手动中断和宏。主体策略不能切换。

`keep` 保留待执行的五队列，`cancel` 清空。两个方向实际切换均撤销原内核模式下的挂单和预定挂撤单，保留既有履约。切换当轮先调用各有效域的 `decide`，挂撤单处理后调用新内核模式对应的函数，均只调用一次。单独请求当前内核模式不重排或清空。同一生效轮次的相同请求只处理一次，轮内请求冲突或业务失败时终止运行。待生效请求随轮末存档保存。分域热替换也可用 `runner.mount(strategies, "2", pending="keep")`，只改变受影响作用域。

### 轮前中断与终止

每轮业务开始前的控制阶段称为 P0。先应用上轮请求的模式切换，再处理外部停止、手动暂停，最后按顺序判断条件宏。热替换用 `macros=[...]` 挂载，原生程序在构建时编入宏。下例在第 2 轮开始前检查世界，在第 4 轮开始前终止，实际完成 3 轮。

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
controlled.run(10)
assert controlled.completed == 3 and controlled.terminated
```

`@interrupt` 默认暂停。也可以在同一个函数里按条件调用 `kernel.pause()`、`kernel.run()` 或 `kernel.stop()`，分别请求暂停、继续或终止。`@terminate` 固定请求终止。函数成功返回后才处理请求。重复同一动作只生效一次，互斥动作会使本次运行失败，取消本次另存。合法的 `kernel.save_as(path)` 先于暂停或终止执行。继续时从下一条宏开始。

- **同步热替换**　`runner.interrupt()` 请求在下一次 P0 暂停，同轮重复请求合并。暂停或终止时 `runner.step()` 返回 `None`，该轮不计入完成轮数，也不触发周期存档。暂停后用 `runner.step()`、`runner.run(n)` 或 `kernel.run()` 继续。`runner.mount(macros=[...])` 整组替换宏，省略保留，空列表卸载。暂停中更换时，本轮继续原列表，下一轮使用新列表。可用 `on_terminate=路径` 启用终止存档。
- **交互运行**　用 `c = run(..., interactive=True)` 或热替换的 `c = runner.run(n, interactive=True)`。例如第 10 轮业务中调用 `c.pause()`，等 `c.wait()` 返回 `status="paused"` 后可编辑。此时已完成 10 轮，位于第 11 轮 P0。若目标恰为 10 轮，直接返回最终结果。用 `c.resume()` 原地继续剩余轮次，或 `c.step()` 至多完成一轮，再调用 `c.wait()`。用 `c.stop()` 结束本次运行。运行中停止会完成已开始的业务轮，暂停中停止会跳过剩余的宏和业务。

宏内用 `kernel.state`，停稳后用 `c.state` 或热替换的 `runner.state` 编辑[工作状态](design/kernel/kernel-state.md#恢复与编辑)。允许分步调整账格、排程和政策，修改后可立即读回。每次写入仍须保证余额非负、`gone` 不减。编辑不自动配平、不产生资产流水，也不刷新已发布的行情和全局信息。继续或单步前校验最终状态。预检未通过时保留已有编辑和暂停位置，可以修正后重试。参见[两端暂停、编辑和继续示例](examples.md#暂停编辑和原地继续)。

### 中断另存与分支续跑

`kernel.save_as(path)` 在宏成功返回后保存该次编辑。停稳后用 `c.save(path)` 或热替换的 `runner.save_as(path)` 另存，原实例保持暂停。可保存尚未改完的状态，加载时仍会拒绝不一致的存档。另存路径不能指向加载时的原档。下面从第 1 轮末分出一份修改了政策的存档，两份分别续跑。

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

轮前存档包含已完成轮次、控制轮次、下一条宏的位置、已处理的切换和当前工作状态。内核模式保存在 `state.mode`。旧档中的 `before` 字段在加载时忽略。加载时不调用策略或宏，继续运行从保存位置开始。恢复时检查存档结构、内核约束和当前内核模式的必需入口。已提交计划按原顺序执行，成员相同的作用域保留下次调用轮次，新域在首次可决策轮调用。策略版本或宏列表变化本身不阻止续跑。

### 银行交付排序

原 `order_due(ids)` 与新入口都只有一个参数。迁移时从每条[成交单](design/kernel/kernel-business.md#45-一般商品订单的成交与交付)取 `order_id`，只改形参名会把记录当成 ID 返回。下面优先交付商品 3，同组保持 ID 升序。

```python
def order_due(orders):
    first = []
    rest = []
    for order in orders:
        if order.good_id == 3:
            first.append(order.order_id)
        else:
            rest.append(order.order_id)
    for order_id in rest:
        first.append(order_id)
    return first
```

### 银行偿债

将旧的 `order_debts(ids, info)` 改为单参数，遍历[本轮待偿记录](design/kernel/kernel-business.md#46-统一偿债与借款违约--p12)，用 `debt.id` 和 `debt.outstanding` 代替 ID 与 `info[id]["outstanding"]`。下面按升序尽付，并把前面收到的款项计入可用现金。

```python
def order_debts(debts):
    cash = {}
    for debt in debts:
        cash[debt.debtor_id] = debt.cash
    payments = []
    for debt in debts:
        payer = debt.debtor_id
        receiver = debt.creditor_id
        amount = min(cash[payer], debt.outstanding)
        payments.append((debt.id, amount))
        cash[payer] -= amount
        if receiver in cash:
            cash[receiver] += amount
    return payments
```

### 破产裁决与持续清算

挂载 `declare_bankruptcy(cases)` 后，内核每轮在偿债、判定违约后调用该入口。返回 `(new_ids, actions)`，先按顺序裁决新增破产，再按顺序处理处置。旧策略仅返回企业 ID 序列时，处置为空。仍在清算的企业会再次出现在 `cases` 中，新裁决须排除 `bankrupt` 为真的企业。未挂载时跳过裁决与处置，既有履约和结案检查照常进行。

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
liquidation = TickRunner(world, bank, mode="allocate", runtime="hot")
liquidation.run(3)
assert liquidation.ledger_of(2)[0]["hold"] == 20
assert liquidation.ledger_of(4)[71]["hold"] == 2
```

实物抵债用 `SettleInKind(e, debt_id, good_id, qty, amount)`，核销用 `WriteOff(e, debt_id, amount)`，整笔转让债权用 `AssignClaim(e, recipient_id, debt_id)`。现金还款在统一偿债阶段执行。未挂载 `order_debts` 时按债务 ID 升序逐笔尽付。拍卖占用本轮可安排的库存，须经准入、资源检查和计税，跳过后不自动重拍。其余处置不产生市场成交。详见[持续清算与终止](design/kernel/kernel-business.md#持续清算与终止)。

## 3. 流水与报告

**资产流水**默认关闭。传 `log="moves.jsonl"` 后按执行顺序追加，每行一个 JSON 对象，可读取追查，不提供修改接口。开启或关闭流水不改变模拟结果，也不影响存档。

| 字段 | 含义 |
|---|---|
| `tick`、`seq` | 执行轮次与轮内序号，序号从 0 开始 |
| `kind` | 用户的 `kind(template)` 返回值，内核不预设业务事件码 |
| `good_id`、`qty` | 资产 ID 和正整数存储量 |
| `src`、`dst` | 出账与入账位置，各为 `[entity_id, state]`。生产投入的 `dst`、生产入库的 `src` 为 `null` |

从起始快照和本次追加的起始字节偏移重放，逐格比较末态余额。流水只重建账格，完整续跑使用存档。

沿用第 1 节的世界和策略，把税率改成 10%，将资产流水和逐轮报告分别写入文件。该策略用 `kind=str` 原样记录[搬运模板名](design/kernel/encoding.md#3-资产流水与结果)。先把两件商品和 20 货款转为在途，政府当轮收到 2，次轮交货并支付净额 18。

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    log = Path(folder) / "moves.jsonl"
    stream = Path(folder) / "reports.jsonl"
    taxed = run(world=dict(world, tax_ratio=(1, 10)), strategies=strategies,
                runtime="hot", mode="market", seed=42, ticks=2, log=log,
                hashes=False, report_log=stream)
    assert taxed["state_hash"] == [] and taxed["fingerprint"] is None
    assert taxed["reports"] == [] and taxed["defaults"] == []
    lines = stream.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["tick"] for line in lines] == [1, 2]
    moves = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert taxed["replay_match"] is True
    assert [(m["tick"], m["seq"], m["kind"], m["good_id"], m["qty"]) for m in moves] == [
        (1, 0, "t2_fill", 71, 2),
        (1, 1, "t2_fill", 0, 20),
        (1, 2, "t4_tax", 0, 2),
        (2, 0, "t3_settle", 71, 2),
        (2, 1, "t3_settle", 0, 18),
    ]
```

**[借款违约事件](design/kernel/kernel-business.md#借款违约)** 在原到期轮偿债后按笔判定。每笔含 `tick`、`debt_id`、`creditor_id`、`debtor_id`、`default_amount`，金额为该笔未偿余额。欠薪不记，补付不撤销。仅在内存中保留逐轮报告时，整轮提交后才追加到 `runner.defaults`。传 `default_log="defaults.jsonl"` 可单独记录每笔事件，每行一笔，关闭报告时也可使用。事件不进入存档或资产流水，恢复时可指定同一路径继续追加，不读取或补发历史事件。

| `run` 报告字段 | 读取方法 |
|---|---|
| `seed`、`ticks` | 本次种子和实际完成轮数 |
| `state_hash` | 开启摘要时，起始快照和每个完成轮次各有一个 SHA-256 摘要，按原始快照字符串的 UTF-8 字节计算，以十六进制显示。关闭时为 `[]` |
| `fingerprint` | 按轮次拼接上述摘要的原始字节，再取 SHA-256，输出十六进制。关闭摘要时为 `None` |
| `replay_match` | 本次流水两次重放结果均与实际末态账格相同时为 `True`，不一致为 `False`，未开启为 `None` |
| `reports` | 按完成顺序列出逐轮明细。每项含 `step()` 的详细字段以及 `moves` 和 `defaults`。关闭报告或指定 `report_log` 时为 `[]` |
| `defaults` | 本次运行提交的借款违约事件列表。关闭报告或指定 `report_log` 时为 `[]` |
| `bankrupt` | 按破产企业 ID 列出末态现金 `cash`、库存 `inventory` 和未偿债务 `outstanding`，关闭报告时仍返回 |
| `status`、`tick`、`mode` | 仅原生程序返回，分别表示运行状态、下一轮编号和当前内核模式 |

## 4. 对照实验

固定世界和轮数，只替换一个策略入口。每组使用相同的种子序列，至少两个不同种子。`experiment` 在热替换和编译运行中都开启状态摘要和逐轮报告。按组名和种子顺序读取报告。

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

编译对照实验中，`strategies` 传完整策略源码，`entry` 指定其中唯一的顶层函数名。每个对照组提供一个同名函数的源码，沿用原来的装饰器和其他函数。驱动在临时工程中逐组构建，每组的所有种子复用同一个原生程序。下例沿用第 1 节的 `world`，`allocate` 的商品指令也需经过准入。详见[编译与原生运行](compiler.md)。

```python
from driver.ese_driver import experiment

program = """
from ese import kernel

def allocate():
    if kernel.tick == 1:
        kernel.plan.goods[1].add(seller_id=3, buyer_id=4, good_id=71, qty=1, price=10)
    return 30

def admit(fill):
    return True
"""
groups = experiment(
    world=world, strategies=program, mode="allocate", runtime="compiled",
    entry="admit", seeds=[42, 43], ticks=2,
    alternatives={"放行": "def admit(fill): return True",
                  "拒绝": "def admit(fill): return False"},
)
assert groups["放行"][0]["fingerprint"] != groups["拒绝"][0]["fingerprint"]
```
