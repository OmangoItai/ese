# 四个实验的体验检查与用户代码原型

[设计总纲](esey.md) · [接口规格](syntax.md) · [验收用例](PLAN.md#验收用例)

## P1 从问题找到证据

按[研究入口](../../research/README.md#在本地运行)只读走查。四项正式研究均从仓库根目录用 `uv run --locked --extra esey python -m 模块名` 运行，零智能拍卖按实测配置加 `--workers 2`。Windows 加[进程树限额](../../tools/README.md#进程树限额)前缀。下表区分正式研究的复算步骤与本次要改的最小条件。随附表只核对原始输入。

| 入口与改动 | 运行对照 | 读结果与体验障碍 |
|---|---|---|
| [蛛网 §2、§4](../../research/cobweb/SPEC.md) · Y16。改生产反应系数，再单独改首期定价 | `research.cobweb.cobweb`，固定初态，先比十期系数 1 和 1/2，再按同一系数配对首价加 2 的两期场次 | [逐笔表](../../research/cobweb/data/trades.csv)按场次和期数读价量。**接口**需将第 2 轮在制、第 3 轮完工与交货分开取证。**文档**需指出第十期对应第 19 轮，零投入开工没有耗料流水 |
| [零智能 §3–4](../../research/zi/SPEC.md) · Y17。只切换估值和成本约束 | `research.zi.zi`，同市场同种子比较 ZI-U、ZI-C。原实验先打乱顺序再按 ID 抽候选价。两人试题直接固定先后与报价 | [逐笔表](../../research/zi/data/trades.csv)按组别和种子查成交，[分场表](../../research/zi/data/efficiency.csv)查效率。**样例组织**中 48 场汇总看不出一次弃单，须另查候选价。**模型复杂性**在于禁止补抽和按先到单定价 |
| [Scarf §5.2](../../research/scarf/SPEC.md) · Y18。固定净买量和限价，只改可花现金 | `research.scarf.scarf`，先区分试探价和拍卖。拍卖中锁定同户、同轮的两种商品，对照预算 50 和 25 | 查本次输出 `quotes.csv` 的申报量与限价，[期均价](../../research/scarf/data/periods.csv)不能证明单户预算。**模型复杂性**在于先合计两单、再同比缩量和向下取整。**接口**需在成交前读两张原单 |
| [列昂惕夫 §2–4](../../research/leontief/SPEC.md) · Y19。保持两条配方，填家庭需求 55、30 | `research.leontief.leontief`，同一声明重求两次，用独立方程核对。修改需求时重新计算预期值 | [对照表](../../research/leontief/data/summary.csv)对比家庭需求、中间消耗和总产出。**文档**需区分实物量与百分之一单位。**样例组织**可把年度求解从排放制表和逐轮模拟中独立出来 |

## P2 读法

每节从自己的初态开始。标为 Python 的代码只用 [Loader](../../ese/docs/loader.md) 或标准库，可独立核算。随后同节的文本块保留 P2 纸面原型。运行框架样例见[快速入门](quickstart.md#选择规则和核对证据)。所有对照都独立启动，世界和运行种子各为 42，无噪声。仅在验收侧读取并汇总记录。两人拍卖和单户预算的输入固定，无随机取样。

### Y16 蛛网

```python
from ese.loader import World

w = World(seed=42, precision=0, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"粮": 32768})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("粮", delivery=0)
w.recipe({}, {"粮": 1}, workers=0, duration=1)
w.enterprise("农场", products=["粮"], money=0, wage=0,
             stock={"粮": 33280}, labels=["交易方"])
w.enterprise("买家", products=[], money=12000000000, wage=0,
             stock={}, labels=["交易方"])
assert w.build().actual.holding(3, 2) == 33280
```

把系数写成正整数比 `a/b`，`bump` 只改第一笔价格。两家共同决策，按 ID 排列。奇数轮先卖后买，偶数轮只用已发布的实际成交行情决定开工。下例为热替换原型，控制函数中的断言是观察点。P4 须用两端支持的方式核对相同观察值，编译可用性由 [ESE C5](../../ese/docs/PLAN.md#c5-编译范围与诊断)判定。

```text
import esey

def trial(a, b, bump, rounds):
    x = esey.Experiment(w)

    @x.decide(label="交易方", together=True)
    def trade(group, ctx):
        farm, buyer = group
        if ctx.tick % 2 == 1:
            q = farm.stock[2]
            assert 1 <= q <= 65535
            farm.sell(2, q, price=(1, 65535))
            buyer.buy(2, q, price=(1, 65535))
        else:
            mi = ctx.mi[2]
            assert mi.trades == 1 and mi.price_avg is not None
            change = a * (mi.price_avg - 32768)
            assert b > 0 and change % b == 0
            batches = 32768 + change // b
            assert 1 <= batches <= 65535
            farm.produce(0, batches)

    @x.market.goods
    def clear_grain(goods, ctx):
        if ctx.tick % 2 == 0:
            return []
        book = goods(2)
        buy, sell = book.buys[0], book.sells[0]
        price = 65536 - sell.quantity
        if ctx.tick == 1:
            price += bump
        assert 1 <= price <= 65535
        return [(buy, sell, sell.quantity, price)]

    @x.market
    def market(orders, ctx):
        orders.goods.clear_grain()

    @x.ese
    def check_start(ese, ctx):
        if ctx.tick == 3:
            jobs = ctx.gi.production[3]
            assert len(jobs) == 1 and jobs[0].due_tick == 3
            assert jobs[0].batches == 32768 + a * (32256 + bump - 32768) // b

    r = x.run(rounds, seed=42, reports=True, log="grain.jsonl")
    fills = [f for report in r.reports for f in report.accepted]
    assert len(fills) == (rounds + 1) // 2
    assert (fills[0].price, fills[0].quantity) == (32256 + bump, 33280)
    made = sum(m["qty"] for m in r.moves(good=2, tick=3, kind="production")
               if m["src"] is None)
    sent = sum(m["qty"] for m in r.deliveries(2, tick=3))
    assert made == sent == fills[1].quantity
    return fills[-1].price, sent

for a, b in [(1, 1), (1, 2)]:
    print(trial(a, b, 0, 19)[0])
for a, b in [(1, 2), (1, 1), (3, 2)]:
    print(trial(a, b, 2, 3)[1] - trial(a, b, 0, 3)[1])
```

第十期价格依次为 33,280、32,769。第 3 轮交货差依次为 +1、+2、+3。独立核算用闭式解，实际记录按[蛛网对照](PLAN.md#蛛网对照)逐项核对。首价只加 1 且系数 1/2 时需 32,512.5 批，第 2 轮不得取整开工。

```python
from fractions import Fraction

for r, price in [(1, 33280), (Fraction(1, 2), 32769)]:
    assert 32768 - 512 * (-r)**9 == price
for r, baseline, changed in [(Fraction(1, 2), 32512, 32513),
                             (1, 32256, 32258), (Fraction(3, 2), 32000, 32003)]:
    assert (32768 - 512*r, 32768 - 510*r) == (baseline, changed)
```

### Y17 零智能拍卖

```python
from ese.loader import World

w = World(seed=42, precision=0, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"货": 10})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("货", delivery=0)
w.enterprise("买方", products=[], money=200, wage=0, stock={}, labels=["交易者"])
w.enterprise("卖方", products=[], money=0, wage=0, stock={"货": 1}, labels=["交易者"])
assert w.build().actual.holding(4, 2) == 1

def quotes(constrained, bid, ask, value, cost):
    buy = (1, bid) if not constrained or bid <= value else None
    sell = (ask, 200) if not constrained or ask >= cost else None
    return buy, sell

assert quotes(False, 12, 8, 10, 10) == ((1, 12), (8, 200))
assert quotes(True, 12, 8, 10, 10) == (None, None)
assert quotes(True, 10, 10, 10, 10) == ((1, 10), (10, 200))
```

```text
import esey

def auction(constrained):
    x = esey.Experiment(w)

    @x.decide(label="交易者", together=True)
    def quote(group, ctx):
        buyer, seller = group
        bid, ask = quotes(constrained, 12, 8, 10, 10)
        if bid is not None:
            buyer.buy(2, 1, price=bid)
        if ask is not None:
            seller.sell(2, 1, price=ask)

    @x.market.goods
    def first_cross(goods, ctx):
        book = goods(2)
        if not book.buys or not book.sells:
            return []
        buy, sell = book.buys[0], book.sells[0]
        if buy.max_price < sell.min_price:
            return []
        price = buy.max_price if buy.order_id < sell.order_id else sell.min_price
        return [(buy, sell, 1, price)]

    @x.market
    def market(orders, ctx):
        assert len(orders.goods) == (0 if constrained else 2)
        orders.goods.first_cross()

    r = x.run(1, seed=42, reports=True)
    return [(f.quantity, f.price) for row in r.reports for f in row.accepted]

assert auction(False) == [(1, 12)]
assert auction(True) == []
```

本例只有一对且买方先到，故用买方限价 12。放开约束时买方亏 2、卖方赚 2。开启约束时两人各弃单一次。改变到达顺序时须随之改变先到价，不能把取买价推广到多单拍卖。

### Y18 Scarf 共同预算

```python
from fractions import Fraction
from ese.loader import World

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"A": 30, "B": 20})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("A", delivery=0)
w.good("B", delivery=0)
w.household(people_per_household=1, money=50)
assert w.build().actual.deposit(3) == 50

def quantities(cash, target_cash, a=1, b=1):
    available = max(0, cash - target_cash)
    demand = a * 30 + b * 20
    if demand == 0:
        return 0, 0
    scale = min(1, Fraction(available) / demand)
    return Fraction(100*a*scale // 1, 100), Fraction(100*b*scale // 1, 100)

assert quantities(50, 0) == (1, 1)
assert quantities(50, 25) == (Fraction(1, 2), Fraction(1, 2))
assert quantities(50, 25, 0, 0) == (0, 0)
assert quantities(50, 25, 2, 1) == (Fraction(62, 100), Fraction(31, 100))
```

```text
import esey

def budget(target_cash):
    x = esey.Experiment(w)

    @x.decide(entity=3)
    def buy(self, ctx):
        a, b = quantities(self.money, target_cash)
        if a > 0:
            self.buy("A", a, price=(0.01, 30))
        if b > 0:
            self.buy("B", b, price=(0.01, 20))

    @x.market
    def inspect(orders, ctx):
        a = orders.goods("A").buys[0]
        b = orders.goods("B").buys[0]
        assert a.quantity == b.quantity == (50 - target_cash) / 50
        assert a.quantity * a.max_price + b.quantity * b.max_price == 50 - target_cash

    x.run(1, seed=42)

budget(0)
budget(25)
```

只验下单，市场不提交拟成交。可花 50 时各挂 1，可花 25 时各挂 0.5，分别承诺 15、10。按[共同预算公式](../../research/scarf/SPEC.md#52-家庭如何下单)先缩量再向下取至 0.01。另将需求改为 2、1，可花 25 时分别挂 0.62、0.31，共承诺 24.80，余下 0.20 不再分配。

### Y19 列昂惕夫两部门

直接用已有的 [Loader 实际单位接口](../../ese/docs/loader.md#从需求求产出并配置企业)。投入按列写成配方，家庭只买最终产品。无需策略、逐轮运行或新增求解接口。

```python
from ese.loader import World, industry_inputs, solve_industry

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"麦": 1, "布": 1})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("麦", delivery=0)
w.good("布", delivery=0)
w.recipe({"麦": "0.25", "布": "0.14"}, {"麦": 1}, workers=1, duration=1)
w.recipe({"麦": "0.40", "布": "0.12"}, {"布": 1}, workers=1, duration=1)
for _ in range(2):
    data = industry_inputs(w, period=(1, 2), opening={2: 0, 3: 0},
                           closing_on_hand={2: 0, 3: 0}, units="actual")
    s = solve_industry(data, final_demand={2: 55, 3: 30}, units="actual")
    assert s.status == "solved" and not s.missing and not s.conflicts
    assert s.actual.output == {2: 100, 3: 50}
    assert s.actual.consumption == {2: 45, 3: 20}
    assert s.multiples == {0: 100, 1: 50}
```

小麦中间用量为 `0.25 × 100 + 0.40 × 50 = 45`，布为 `0.14 × 100 + 0.12 × 50 = 20`。加回需求即为 100、50。只把家庭需求加倍，两条方程的解也加倍为 200、100。

### Y11 暂停看库存

```python
from ese.loader import World

w = World(seed=42, precision=0, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"铁矿石": 1})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("铁矿石", delivery=0)
w.enterprise("钢厂", products=[], money=0, wage=0, stock={"铁矿石": 60})
assert w.build().actual.holding(3, 2) == 60
```

```text
import esey

x = esey.Experiment(w)

@x.market
def empty(orders, ctx):
    pass

@x.ese
def inspect(ese, ctx):
    if ctx.tick == 101:
        ese.pause()

before = x.run(120, seed=42)
assert (before.status, before.ticks, before.tick) == ("paused", 100, 101)
assert x.world["钢厂"].stock["铁矿石"] == 60
after = x.resume()
assert (after.status, after.ticks, after.tick) == ("completed", 120, 121)
assert (before.status, before.ticks, before.tick) == ("paused", 100, 101)
```

第 101 轮从剩余控制函数继续，库存未改，尚有 20 轮。见[热替换暂停测试](../tests/test_paused.py)和[原生控制测试](../tests/test_native_control.py)。[快速入门](quickstart.md#暂停时能看到哪些记录)另演示如何在继续后重读暂停结果。
