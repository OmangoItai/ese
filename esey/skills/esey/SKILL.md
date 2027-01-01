---
name: esey
description: 用 esey 和 ESE Loader 编写、修改或核对 Python 经济实验。适用于产业平衡、生产交易、政策与分配对照、暂停和存档分支，以及逐轮核对成交、交货和违约。
---

# esey 实验

## 选择入口

[静态求解](#1-期间平衡与缺项) · [市场](#2-市场对照调税与交货) · [中央分配与分支](#3-中央分配暂停与存档分支) · [运行](#运行与交付)

| 问题 | 调用 | 验收依据 |
|---|---|---|
| [期间实物平衡](../../docs/syntax.md#静态产业求解) | `solve_industry(w, ...)`，商品 ID 作键，含零项 | `solved` → `.actual.output`、`.actual.consumption`，`missing` → `.missing`，`infeasible` → `.conflicts`。[两部门](../../examples/industry.py) |
| 逐轮缺料 / 成交 / 收货 | [声明](../../../ese/docs/loader.md#手工声明和文件往返)或[批量生成](../../../ese/docs/loader.md#批量生成与抽样) `w = World(...)`，`x = Experiment(w, mode=...)` | 现货企业 `products=[], stock={...}`。主体 ID → 名称 `w.roster().name("entity", i)` |
| 改一条策略 | 固定初态、其余参数、抽样顺序和停止条件。每组独立[挂载](../../docs/syntax.md#实验与策略挂载)并记录 | 分别设 `World(seed=...)` 与 `x.run(n, seed=...)`。逐种子配对 `Δ = 干预 − 基准`，再汇总差值与波动 |
| 从中途分叉 | [同一运行档](../../docs/syntax.md#运行档分支) → 每组 `Experiment.from_snapshot(path, roster=w.roster())` | 同序重挂策略和控制函数。`run(n)` 续跑至多 n 轮，禁传 `seed, mi_period, mi_noise, gi_noise`。原档只读，自管状态另存 |

**先定预期**　给定条件 + 补充假设 → 改动项 → 指标、单位、轮次 → 独立计算或守恒式。未运行仅报预期。

## 动态实验

[轮内顺序](../../../ese/docs/design/kernel/kernel-tick.md#31-market-调度)　轮前控制 → 过期与完工 → 清算 → 主体与政府决策 → 撤挂单 → 分配 → 执行 → 发布。按当前模式挂载分配函数。

| 阶段 | 入口 | 约束与时点 |
|---|---|---|
| 业务前 | [`@x.ese`](../../docs/syntax.md#实验控制) `(ese, ctx)` | `ese.save(path)`、`ese.pause()`、`ese.stop()`。轮前档从下一条控制函数继续 |
| [银行](../../docs/syntax.md#银行策略) | [`@x.order_deliveries`](../../docs/syntax.md#交付排序) `(orders, ctx)` | 返回本批原单的全排列。旧单交付 → 结薪 → 偿债 → 违约 → [破产裁决](../../docs/syntax.md#破产裁决与清算) |
| 偿债 | [`@x.order_debts`](../../docs/syntax.md#偿债顺序和金额) `(debts, ctx)` | [偿债前](../../../ese/docs/design/kernel/kernel-business.md#46-统一偿债与借款违约--p12) `cash = {d.debtor_id: d.cash for d in debts}`，逐笔更新双方收支。`0 ≤ paid ≤ min(d.outstanding, cash[d.debtor_id])`。每笔一次，返回 `[(d.id, paid), ...]`，含零，空批 `[]` |
| 主体决策 | [`@x.decide(entity=...)`](../../docs/syntax.md#主体策略与动作) `(self, ctx)` | 可读本域 `self.stock[g]`、`ctx.mi[g]`。禁读 `ctx.gi`，禁改库存，句柄限本次回调。[发布值](../../../ese/docs/design/kernel/kernel-information.md#滚动窗口与发布)取上轮末，首轮取初值 |
| [标签决策](../../docs/syntax.md#指定主体与共同决策) | `@x.decide(label=..., together=True)` `(group, ctx)` | 专属优先 → 竞争标签取唯一最高优先级 → 组内 ID 升序。默认 `together=False` |
| 政策决策 | [`@x.regulate`](../../docs/syntax.md#政府策略) `(gov, ctx)` | t 写 `gov.tax = 0.10` → t+1 热替换用 `ctx.gov["tax_ratio"]` 读 `(1, 10)`。补贴参数不触发划款 |
| 撤单、登记 | [`every=k`](../../docs/syntax.md#调用间隔) 控制调用间隔，`.at(t)` 指定绝对执行轮 | [有效期](../../docs/syntax.md#挂单过期与指定交易对手) `登记轮 ≤ t < expires_at`，默认仅登记轮。先撤后挂。[计划](../../docs/syntax.md#删除计划与撤单)用 `delete()`，有效单用 `cancel()` |
| `market` | [`@x.market`](../../docs/syntax.md#市场分配) `(orders, ctx)` | 分别调用 `orders.loans.match()`、`orders.goods.match()`、`orders.labor.match()`。[求职](../../docs/syntax.md#动作速查)报工资，招聘用企业登记工资 |
| 自定义撮合 | [`@x.market.goods`](../../docs/syntax.md#自定义撮合) `def pick(goods, ctx)` → 市场内 `orders.goods.pick()` | 返回 `[(buy, sell, qty, price), ...]`。[每单](../../docs/syntax.md#提交拟成交) `本次累计 ≤ remaining = quantity − 本轮前几次已拟配量`。同次不刷新，分步观测回调返回 `[]` |
| [审批](../../docs/syntax.md#交易审批) | `@x.admit` `(fill, ctx) → bool` | 记 `(ctx.tick, fill.buyer_id, fill.seller_id, 放行)`。拒绝或资源不足不重配，只有成交才扣订单。`skipped` 不能表示拒绝数 |
| `central` | [`@x.allocate`](../../docs/syntax.md#读取和处理主体申报) `(orders, plan, ctx)` | 主体仅申报、撤单。[直接分配](../../docs/syntax.md#指定交易双方与安排生产)不扣申报量。`orders.clear()` 提交时清三类申报和预约撤单，保留当次读数、未来新单、既有履约 |
| [生产计划](../../docs/syntax.md#生产计划的增删改查) | 借贷 → 商品 → 零运输交付。[生产](../../examples/steel.py)还须等待雇佣 | [开工](../../../ese/docs/design/kernel/kernel-business.md#47-裁员生产与完工) `min(计划批数, ⌊可用资源 / 单批用量⌋…)`，只计用量为正的原料与人力。`完工轮 = 开工轮 + 工期` |

## 查证据

[记录](../../docs/syntax.md#运行结果与流水)　`r = x.run(n, reports=True, log=path)`，长实验 `reports=另一文件`。默认关闭，不能补录。并发或暂停用独立文件，顺序追加按各自 `r` 读取。读完再清理。

[单位](../../../ese/docs/design/units.md#1-单位与精度来源)　结果接口用实际值，文件用存储整数。跨市场按 `(轮次, 类别, 条款)` 计数，保留重复笔。`accepted` 顺序不能从 `match()` 的调用顺序推断。

| 目标 | 过滤条件 | 字段或断言 |
|---|---|---|
| [报价](../../examples/auction.py)与[预算](../../examples/budget.py) | 撮合前 `orders.goods(g).buys` | 记录候选价和弃单。按户合计 `Σ(quantity × max_price) ≤ 可花现金` |
| [面包店定价](../../examples/bakery.py) | `trial(price, cost)` 分别汇总面包与面粉的实际交货 | 这家店无期初库存，只有面粉成本。利润 = 售价 × 售出面包量 − 单位成本 × 买入面粉量 |
| 商品成交 | `report in r.reports`，`f in report.accepted`，`"due_at" in f` | `report.tick, f.quantity, f.price, f.tax, f.due_at`。无商品和双方 ID |
| 借贷 / 雇佣 | `"due_at" not in f` 后按 `f.good_id` 分组 | `(f.quantity, f.price)` 按单位分别核对。`0` → (本金, 每轮利率)，另读 `f.duration`。`1` → (人数, 工资) |
| 违约 | `d in report.defaults` | `d.debt_id, d.debtor_id, d.creditor_id, d.default_amount`。仅到期轮判定，补付不撤销。[`self.debts`](../../docs/syntax.md#主体状态查询) 在清算后、本轮新放贷前读取 |
| [分厂扣货](../../examples/suppliers.py) / [收货](../../examples/expiry.py) | `r.moves(good=g, kind="t2_fill")` / `r.deliveries(g)` | 普通商品 `g`。卖方 `m["src"][0]` / 收方 `m["dst"][0]`。单轮加 `tick=t`，多轮一次遍历，按 `m["tick"]` 汇总 `m["qty"]` |
| [生产](../../examples/cobweb.py) | `r.moves(good=g, kind="production")` | `m["dst"] is None` → 耗料，`m["src"] is None` → 完工。零投入查 `ctx.gi.production[i]` 的 `batches, due_tick` |
| [现金流水](../../../ese/docs/design/kernel/encoding.md#3-资产流水与结果) | `r.moves(good=0)`，按 `m["kind"]` 与双方分组 | `t2_fill` 扣货款，`t4_tax` 缴税，`t3_settle` 卖方净收（按 `m["dst"][0]` 筛卖方），`cash` 放款、偿债或实发工资。零额无记录 |
| [暂停](../../docs/quickstart.md#暂停时能看到哪些记录) | `r.status == "paused"` → [`x.world`](../../docs/syntax.md#暂停时访问主体) → `x.resume()` | `r.tick` 下一绝对轮，`r.ticks` 已完成轮数。恢复返回本场累计值，勿重复相加。旧编辑句柄失效 |
| 过期 | 轮前暂停查 `x.world[name].orders` → 恢复后查 `report.expired` | 先留 `(o.order_id, o.quantity, o.deleted_at)`（商品），再核全轮过期笔数，含买卖双方 |

## 可执行示例

各段可独立运行。选装环境，默认 `hot`，保留 `assert`。

### 1 期间平衡与缺项

```python
from esey import World, solve_industry

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"粮": 5})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("粮", delivery=0)  # 第一个普通商品，ID 2
w.recipe({}, {"粮": 2}, workers=0, duration=1)

inputs = dict(period=(1, 2), opening={2: 3}, closing_on_hand={2: 1})
missing = solve_industry(w, **inputs)
assert missing.status == "missing" and "final_demand" in missing.missing
for demand in (6, 10):
    s = solve_industry(w, **inputs, final_demand={2: demand})
    assert s.status == "solved"
    output = s.actual.output[2]
    assert 3 + output == demand + 1
    assert s.multiples[0] * 2 == output
    print(demand, output)
```

### 2 市场对照、调税与交货

```python
from collections import Counter
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from esey import Experiment, World

w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
          tax_ratio=(0, 1), initial_mi={"茶": 10})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("茶", delivery=1)
w.household("家", people_per_household=2, money=0)
w.enterprise("厂", products=[], stock={"茶": 6}, money=50, wage=2)
w.enterprise("店", products=[], stock={}, money=100, wage=0)

def trial(demand):
    x = Experiment(w)
    rates = {}

    @x.regulate
    def tax(gov, ctx):
        if ctx.tick == 1:
            gov.tax = (1, 10)

    @x.decide(entity="家")
    def work(self, ctx):
        if ctx.tick == 2:
            self.offer_labor(2, wage=2)

    @x.decide(entity="厂")
    def sell(self, ctx):
        if ctx.tick == 2:
            self.hire(2)
            self.lend(20, rate=0, duration=5)
            self.sell("茶", self.stock["茶"], price=10)

    @x.decide(entity="店")
    def buy(self, ctx):
        if ctx.tick == 2:
            self.borrow(20, rate=0, duration=5)
            if demand > 0:
                self.buy("茶", demand, price=10)

    @x.market
    def match(orders, ctx):
        rates[ctx.tick] = ctx.gov["tax_ratio"]
        orders.loans.match()
        orders.goods.match()
        orders.labor.match()

    with TemporaryDirectory() as tmp:
        r = x.run(3, seed=42, reports=True, log=Path(tmp) / "moves.jsonl")
        assert (r.status, r.ticks) == ("completed", 3)
        assert rates == {1: (0, 1), 2: (1, 10), 3: (1, 10)}
        actual = Counter()
        for report in r.reports:
            for f in report.accepted:
                if "due_at" in f:
                    row = ("商品", f.quantity, f.price, f.tax, f.due_at)
                elif f.good_id == 0:
                    row = ("借贷", f.quantity, f.price, f.duration)
                else:
                    assert f.good_id == 1
                    row = ("雇佣", f.quantity, f.price)
                actual[(report.tick, *row)] += 1

        q = min(demand, 6)
        tax_due = q * 10 * Fraction(1, 10)
        expected = Counter([(2, "借贷", 20, 0, 5), (2, "雇佣", 2, 2)])
        if q:
            expected[(2, "商品", q, 10, tax_due, 3)] += 1
        assert actual == expected

        names = w.roster()
        received = [(m["tick"], m["qty"]) for m in r.deliveries("茶")
                    if names.name("entity", m["dst"][0]) == "店"]
        net = sum(m["qty"] for m in r.moves(good=0, kind="t3_settle", tick=3)
                  if names.name("entity", m["dst"][0]) == "厂")
        assert received == ([(3, q)] if q else [])
        assert net == q * 10 - tax_due
        return sum(qty for _, qty in received)

base, changed = trial(3), trial(8)
assert (base, changed, changed - base) == (3, 6, 3)
assert trial(0) == 0  # 仍有借贷和雇佣，无商品成交
print(base, changed, changed - base)
```

### 3 中央分配、暂停与存档分支

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from esey import Experiment, World

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"布": 2})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("布", delivery=1)
w.enterprise("厂", products=[], stock={"布": 8}, money=0, wage=0)
w.enterprise("店", products=[], stock={}, money=50, wage=0)

def attach(x, path, extra):
    @x.decide(entity="店")
    def request(self, ctx):
        if ctx.tick == 1:
            self.buy("布", 8, expires_at=3)

    @x.allocate
    def allocate(orders, plan, ctx):
        declared = sum(o.quantity for o in orders.goods("布").buys)
        assert declared == (8 if ctx.tick <= 2 else 0)
        if ctx.tick <= 2:
            qty = 3 if ctx.tick == 1 else extra
            plan["厂", "店"].goods("布", qty, price=2)
            if ctx.tick == 2:
                orders.clear()

    @x.ese
    def checkpoint(ese, ctx):
        if ctx.tick == 2:
            ese.save(path)
            ese.pause()

def receipts(r):
    return [(m["tick"], m["qty"]) for m in r.deliveries("布")]

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    path = root / "start.bin"
    x = Experiment(w, mode="central")
    attach(x, path, 1)
    before = x.run(3, seed=42, log=root / "base.jsonl")
    assert (before.status, before.ticks, before.tick) == ("paused", 1, 2)
    assert x.world["店"].stock["布"] == 0
    original = path.read_bytes()
    after = x.resume()
    assert (after.status, after.ticks) == ("completed", 3)
    assert receipts(before) == [] and receipts(after) == [(2, 3), (3, 1)]

    y = Experiment.from_snapshot(path, roster=w.roster())
    attach(y, path, 4)
    branch = y.run(2, log=root / "branch.jsonl")
    assert (branch.status, branch.ticks, branch.tick) == ("completed", 2, 4)
    assert receipts(branch) == [(2, 3), (3, 4)]
    assert path.read_bytes() == original
    print(receipts(after), receipts(branch))
```

## 运行与交付

| 条件 | 执行 |
|---|---|
| [仓库根目录](../../docs/quickstart.md#选装与运行) | 已选装用工作区 Python。需要时 `uv sync --locked --extra esey`，运行 `uv run --locked --extra esey python trial.py`。仓库构建、测试和验证命令前加 `python tools/limited_run.py`。Linux 和 macOS 的监护待实机验证 |
| [运行方式](../../docs/syntax.md#启动与运行配置) | 默认 `runtime="hot"`。[原生](../../docs/syntax.md#编译与诊断)用可读源码文件、`runtime="compiled"`，默认 Release。测性能单列 `r.build_seconds` |
| [出错](../../docs/quickstart.md#定位失败与当前边界) | 保留原诊断。构建报文件、函数和行列，运行报轮次和阶段。编译失败不自动回退 |
| 交付 | 结论与适用边界 + 分组数据及来源 + 可改位置 + 代码、种子、运行方式与命令。隔离临时目录，读完清理，保留原件 |
