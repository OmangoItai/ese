# 用 esey 做第一个对照实验

茶馆把需求从 3 件提高到 10 件，次轮能多收到多少茶？先跑两场只改需求的实验，再从成交报告和交货流水解释差值。

## 选装与运行

按 [ESE 准备环境](../../ese/docs/quickstart.md#准备环境)安装 Python 3.12+、uv 和 Rust 工具链。在仓库根目录运行。Windows、Linux 和 macOS 的开发命令统一用 [limited_run.py](../../tools/README.md#进程树限额) 监护构建和验证，macOS 尚待实机验证。自己运行实验时可以直接调用 uv。

```powershell
python tools/limited_run.py uv sync --locked --extra esey
python tools/limited_run.py uv run --locked --extra esey python -c "import ese, esey"
```

只用引擎时执行 `uv sync --locked`。运行选装脚本时保留 `--extra esey`，也可直接使用同步后的工作区 Python。

## 改一条规则

茶厂有 8 件现货，单价 2.5，运输 1 轮。只卖现货的企业填 `products=[]`，库存写入 `stock`。同一个世界声明可反复使用，每场实验单独挂载策略。世界生成和实验运行分别指定种子 42。

把下面的代码保存为仓库根目录的 `trial.py`。

```python esey
from pathlib import Path
from tempfile import TemporaryDirectory

from ese.loader import World
from esey import Experiment

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"茶": 2.5})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("茶", delivery=1)
w.enterprise("茶厂", products=[], stock={"茶": 8}, money=0, wage=0)
w.enterprise("茶馆", products=[], stock={}, money=100, wage=0)


def trial(demand):
    x = Experiment(w)

    @x.decide(entity="茶厂")
    def supply(self, ctx):
        if ctx.tick == 1:
            self.sell("茶", self.stock["茶"], price=2.5)

    @x.decide(entity="茶馆")
    def buy(self, ctx):
        if ctx.tick == 1:
            self.buy("茶", demand, price=2.5)

    @x.market
    def clear(orders, ctx):
        orders.goods.match()

    return x


def totals(result):
    first, second = result.reports
    assert all(f.price == 2.5 and f.due_at == 2 for f in first.accepted)
    sold = sum(f.quantity for f in first.accepted)
    assert not second.accepted
    assert not list(result.deliveries("茶", tick=1))
    received = sum(m["qty"] for m in result.deliveries("茶", tick=2))
    return sold, received


demand = 10  # 只改这里，比较茶馆不同的需求量
with TemporaryDirectory() as folder:
    log = Path(folder) / "tea.jsonl"
    base = trial(3).run(2, seed=42, reports=True, log=log)
    changed = trial(demand).run(2, seed=42, reports=True, log=log)
    a, b = totals(base), totals(changed)
    print("第 1 轮成交", a[0], "→", b[0])
    print("第 2 轮收货", a[1], "→", b[1], "差值", b[1] - a[1])
    expected = min(demand, 8)
    assert a == (3, 3) and b == (expected, expected)
```

```powershell
python tools/limited_run.py uv run --locked --extra esey python trial.py
```

两次都从 8 件起步。需求增加 7 件，茶厂最多卖 8 件，所以第 1 轮成交从 3 件增至 8 件，第 2 轮**多收 5 件**。试着把 `demand = 10` 改成 `demand = 6`，再跑一次，差值应为 3。两场依次追加同一文件，第二场结束后仍能读出第一场的 3 件。临时目录退出后文件会删除，所以要在 `with` 内读完结果。

## 暂停时能看到哪些记录

把这段接在 `trial.py` 末尾，仍用上面的命令运行。这次把报告也写到文件。第 2 轮业务前暂停，此时已有成交，货还在路上。

```python esey
x = trial(3)

@x.ese
def inspect(ese, ctx):
    if ctx.tick == 2:
        ese.pause()


with TemporaryDirectory() as folder:
    root = Path(folder)
    before = x.run(2, seed=42, reports=root / "reports.jsonl", log=root / "moves.jsonl")
    assert (before.status, before.ticks, before.tick) == ("paused", 1, 2)
    assert x.world["茶馆"].stock["茶"] == 0
    after = x.resume()
    assert (after.status, after.ticks, after.tick) == ("completed", 2, 3)
    assert totals(after) == (3, 3)
    # 继续后重读暂停结果，仍只能看到第 1 轮。
    assert [r.tick for r in before.reports] == [1]
    assert sum(f.quantity for r in before.reports for f in r.accepted) == 3
    assert not list(before.deliveries("茶"))
```

`ticks` 是本场已完成轮数，`tick` 是停在或即将执行的轮次。`resume()` 继续原实验，返回本场累计结果。不要把两次返回的成交量相加。并发或暂停中的实验各用独立文件，恢复前不要改写。长实验用 `reports=路径` 逐行读取，一次遍历按轮汇总，避免每次暂停都重扫全部历史。见[结果与读取区间](syntax.md#运行结果与流水)。

## 选择规则和核对证据

| 想改什么 | 从哪里入手 | 怎么验 |
|---|---|---|
| 面粉成本与面包定价 | [面包店](../examples/bakery.py) 的 `FLOUR_COST` 从 3 改为 1，可加 `--en` 看英文结果 | 比较 5、7、9 三档售价。最佳售价从 7 降到 5，利润从 24 增至 40 |
| 矿石晚到一天 | [钢厂](../examples/steel.py) 的 `trial(2)` 与 `trial(3)`，参数为运输天数 | 矿石第 3 天到货时，5 名工人能在第 4 天完成 5 件。第 4 天才到货时错过第 3 天开工，当天产量为 0 |
| 生产对价格的反应 | [蛛网](../examples/cobweb.py) 的 `trial` 参数 `a/b`，首价干预用 `bump` | 见下方两组对照 |
| 哪家工厂先卖 | [两厂供货](../examples/suppliers.py) 的 `priority` 从库存多者优先改为少者优先 | 甲、乙销量从 1、7 变为 4、4，面包店第 2 轮都收到 8 件 |
| 卖单多留一轮 | [茶杯订单](../examples/expiry.py) 的 `expires_at` 从 2 改为 3 | 第 2 轮多成交 4 只，第 3 轮多收 4 只。第 3 轮前暂停时，店内都只有 2 只 |
| 是否允许亏本报价 | [零智能拍卖](../examples/auction.py) 的 `quotes` | 先到买方出价 12，禁止亏本后无成交 |
| 两种商品共用现金 | [共同预算](../examples/budget.py) 的 `quantities` | 预算 50 降到 25，每种挂单从 1 降到 1/2 |
| 产业投入与最终需求 | [两部门](../examples/industry.py) 调用 [`esey.solve_industry`](syntax.md#静态产业求解) | 需求 55、30 对应产量 100、50。需求翻倍后产量为 200、100 |

先用茶杯样例核对卖单过期和延迟收货，再用蛛网脚本对比热替换与原生两端。

```powershell
python tools/limited_run.py uv run --locked --extra esey python esey/examples/expiry.py
python tools/limited_run.py uv run --locked --extra esey python esey/examples/cobweb.py
python tools/limited_run.py uv run --locked --extra esey python esey/examples/cobweb.py compiled
```

### 自己改一次农场的反应

只运行上面的 `cobweb.py` 就能试改 Python 策略。带 `compiled` 的命令另做原生编译对照。

两次蛛网运行都应得到下列结果。

1. 在 `compare` 中固定 `bump=0`，把 `(a, b)` 从 `(1, 1)` 换成 `(1, 2)`。奇数轮卖粮，偶数轮按上次成交均价开工。第十期是第 19 轮，价格从 33,280 变为 32,769，偏离均衡价 32,768 的幅度从 512 降到 1。
2. 每个系数各跑两场 3 轮实验，仅把 `bump` 从 0 改为 2。第 1 轮成交价从 32,256 升到 32,258，成交量仍为 33,280。系数为 1/2、1、3/2 时，第 3 轮分别多交 1、2、3 件。

![首笔粮价提高 2 后，三种生产规则让下一期交货分别增加 1、2、3 件](../../research/cobweb/figures/intervention.svg)

把 [cobweb.py](../examples/cobweb.py) 复制到仓库根目录，命名为 `farm.py`。在 `compare` 末尾将 `[(1, 2), (1, 1), (3, 2)]` 换成 `[(2, 1)]`，表示单价每涨 1 就多生产 2 件。在已选装 esey 的环境中运行 `python farm.py`。

看「第三轮交货」，交货量从 **31,744 变成 31,748**。首行「第十期价格」来自另一组固定对照，保持不变。[逐笔核对开工与交货](../../research/cobweb/SUMMARY.md#生产者真的看了成交价吗)

这个配方开工不耗料，流水里查不到开工扣料。第 3 轮业务前先查 `ctx.gi.production[3]` 的批数和到期轮，再查 `production` 中 `src` 为空的完工入库，最后用 `deliveries` 核对交货。三者数量应相同，详见[蛛网对照](PLAN.md#蛛网对照)。

同类主体可用 `@x.decide(label="工厂", together=True)` 按 ID 升序共同决策。主体只能查看本决策域的状态和公开信息，行情用 `ctx.mi["茶"].price_avg`。每项实验都要挂载当前分配函数。市场可分多次撮合，自定义函数读取只读 `order.remaining`，本次返回前自行累计。自定义分配使用 `Experiment(w, mode="central")` 和 `@x.allocate`，申报清空由策略显式决定。查 [动作与时序](syntax.md#动作速查)、[撮合与剩余量](syntax.md#提交拟成交)、[政策与银行](syntax.md#政府策略) 和 [运行档](syntax.md#运行档分支)。

## 定位失败与当前边界

**有成交，查交货却报错。** 把下面这段接在 `trial.py` 末尾。第一次只开报告，捕获缺少流水的报错。第二次保留需求和种子，另开流水重跑。

```python esey
result = trial(3).run(2, seed=42, reports=True)
try:
    list(result.deliveries("茶"))
except ValueError as error:
    print(error)
    assert "log" in str(error)
else:
    raise AssertionError("关闭流水时应提示指定 log")

with TemporaryDirectory() as folder:
    result = trial(3).run(2, seed=42, reports=True, log=Path(folder) / "tea.jsonl")
    assert totals(result) == (3, 3)
```

提示为 `请在 run() 中指定 log 路径`。报告和流水默认都关闭，运行结束后不能补生成。`reports=True` 在内存保留报告，文件报告和流水须用不同路径。通过结果读取的数量和价格是实际值，原始文件保留存储整数。

- 名称找不到或重复，检查 `list(w.roster().rows())`，也可按 ID 挂载。多个标签同时命中时，给 `Experiment` 传入 `label={"工厂": 10, "茶厂": 20}`。
- 没有成交，检查买卖报价是否相交、挂单在撮合时是否仍有效。省略 `expires_at` 时只在登记轮有效，详见[挂单过期](syntax.md#挂单过期与指定交易对手)。
- 有成交却没有收货，先查商品运输轮数、运行长度和 `log` 开关。v9 商品成交报告有 `order_id`、`due_at`、`tax`、`price` 和 `quantity`，不含商品和双方 ID。按厂统计时用 `result.moves(good="茶", kind="t2_fill")` 的 `src[0]` 确认卖方，用 `result.deliveries("茶")` 的 `dst[0]` 确认收货方。见[两厂供货对照](../examples/suppliers.py)。
- 默认 `runtime="hot"`。原生方式把策略放到可读的 Python 文件，`x.run(100, runtime="compiled")` 默认构建 Release，需要 Debug 时写 `x.run(100, runtime="compiled", debug=True)`。按报错文件、函数、行列和原因修复。运行错误再查轮次和阶段。两端的 Python 写法覆盖范围有差异，构建失败直接报错。可从 [ESE 编译范围](../../ese/docs/design/compiler/compiler.md#首版自动转译范围) 和已验证的蛛网写法开始。
- 原生策略需要精确的家庭人口或可用人数时，请用 `@x.decide(entity=…)` 指定家庭。当前原生主体视图未提供人口，按标签分组读取这些字段请用热替换。原生税率赋值支持常量或常量整数对，每个程序各支持一个定价函数和一个定息函数。
- 两端都可在 `@x.ese` 内用 `ese.pause()` 暂停，查看 `x.world` 后用 `x.resume()` 原地继续。恢复前校验失败可在原处修正。控制函数还可用 `ese.save(path)` 另存或 `ese.stop()` 终止，见[控制时点和权限](syntax.md#暂停检查与继续)。
- 两端可用 `Experiment.from_snapshot(path, roster=w.roster())` 另开分支，按相同顺序重新挂载策略，`run(n)` 中沿用档内种子与噪声。详见[逐项验证记录](history/PLAN-P1-P7.md#验收记录)。

在选装环境复跑框架测试可用 `python tools/limited_run.py uv run --locked --extra esey python -m pytest -q esey/tests`。
