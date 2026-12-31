# 同一世界的五种策略

[使用文档](README.md) · [API](api.md) · [运行与续跑](SPEC.md) · [原生编译](compiler.md)

先运行共用设置，再任选一个例子。前四例用 `simulate` 从相同初始世界启动，返回运行器和轮末存档。第五例在同一世界中途存档并续跑。用 `uv run --locked python tools/check_docs.py --examples ese/docs/examples.md` 可一次验证全篇。

## 共用设置

企业 6 和 7 带有工业标签。6 号有 4 件现货，7 号有 60 现金。企业 8 未挂载决策。配方 8 每批生产一件 71 号商品，投入、用工和耗时均为零。商品即刻交付，税率为零。这里用手工字典固定编号，批量生成世界见 [Loader 手册](loader.md)。

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from driver.ese_driver import decide, kernel
from driver.tick_runner import Fill, TickRunner

world = dict(
    n_entities=9, bank_id=1, government_id=2,
    entity_kinds=["Sink", "Bank", "Government"] + ["Household"] * 3 + ["Enterprise"] * 3,
    household_count=3, households={3: (1, 30), 4: (1, 40), 5: (1, 50)},
    enterprises={e: ([71], 5) for e in (6, 7, 8)}, labels={6: [1], 7: [1]},
    goods=[(71, [1, 9], 0)], holdings=[(6, 71, 4), (7, 0, 60)],
    recipes={8: ({}, {71: 1}, 0, 0)}, initial_mi={71: 10},
    precision=0, rate_precision=6, pay_period=10, tax_ratio=(0, 1),
)
priority = {"工业": 10, "汽车": 20}

def idle_market():
    return [], [], []

def simulate(ticks, **policies):
    with TemporaryDirectory() as folder:
        roster = Path(folder) / "names.csv"
        roster.write_text("kind,id,name\nentity_label,1,工业\nentity_label,2,汽车\n",
                          encoding="utf-8")
        mode = "allocate" if "allocate" in policies else "market"
        policies.update(roster=roster, priority=priority, admit=lambda fill: True)
        sim = TickRunner(world, policies, mode=mode, runtime="hot", seed=42,
                         reports=False, hashes=False)
        sim.run(ticks)
        assert sim.completed == ticks
        path = sim.save(ticks, Path(folder) / "end.json")
        return sim, json.loads(path.read_bytes())
```

## 1. 工业企业各自决策

选用 `each` 后，两个企业分别收到自己的视图。第 1 轮各自为第 2 轮安排两批生产，第 2 轮末库存分别为 6 和 2。返回的 30 是调用间隔，队列下标 `t` 是绝对轮次。

```python
@decide(labels=["工业"], mode="each")
def industrial(self, plan):
    t = kernel.tick + 1
    if t not in plan.production.ticks():
        plan.production[t].add(entity_id=self["entity_id"], recipe=8, batches=2)
    return plan, 30

sim, state = simulate(2, market=idle_market, decide=industrial)
assert [sim.ledger_of(e)[71]["hold"] for e in (6, 7)] == [6, 2]
assert state["business"]["outputs"] == {"71": 4}
```

## 2. 市场配对与撤单

先删除一张尚未登记的预约。两张当轮挂单的报价交集为 9 到 11。市场把原始订单视图传给[定价函数](design/python-policy.md)，取默认中点 10，成交一件。第 2 轮，卖方用已经分配的订单号撤销订单剩余量。

```python
@decide(labels=["工业"], mode="once")
def submit(subjects, plan):
    if kernel.tick == 1:
        future = plan.goods_orders[2]
        future.add(seller_id=6, good_id=71, qty=2, price_min=8, price_max=12, deleted_at=5)
        future.delete(seller_id=6, good_id=71)
        queue = plan.goods_orders[1]
        queue.add(seller_id=6, good_id=71, qty=2, price_min=8, price_max=12, deleted_at=5)
        queue.add(buyer_id=7, good_id=71, qty=1, price_min=9, price_max=11, deleted_at=5)
        return plan, 1
    if kernel.tick == 2 and len(subjects[6]["orders"]) > 0:
        order_id = subjects[6]["orders"][0]["order_id"]
        plan.cancels[kernel.tick].add(entity_id=6, order_id=order_id)
    return plan, 30

def market():
    orders = kernel.orders.goods
    if len(orders) != 2:
        return [], [], []
    sell, buy = orders[0], orders[1]
    if buy["seller_id"] == 6:
        sell, buy = buy, sell
    price = kernel.pricing(buy, sell)
    if price is None:
        return [], [], []
    trade = Fill(seller_id=6, buyer_id=7, good_id=71, qty=1, price=price,
                 ask_order=sell["order_id"], bid_order=buy["order_id"])
    return [trade], [], []

sim, state = simulate(3, market=market, decide=submit)
assert not state["book"]["orders"]
assert [sim.ledger_of(e)[71]["hold"] for e in (6, 7)] == [3, 1]
assert [sim.ledger_of(e)[0]["hold"] for e in (6, 7)] == [10, 50]
```

此处的 `market` 专为这两张订单编写。试算只能传入本次 `market` 取得的原始挂单视图。多笔配对时要按标的分组，跟踪各单的匹配剩余量，检查报价。内核校验完整的拟成交队列后逐笔执行。银行 `admit` 拒绝时跳过该笔，双方订单剩余量不变，市场不会自动重配。

## 3. 工业企业共同决策

这次用 `once`，同一作用域只调用一次。先添加两批，再查找并改成三批。同域的 6 和 7 可以直接交易两件。两家最后各持有五件。

```python
@decide(labels=["工业"], mode="once")
def industrial_group(subjects, plan):
    t = kernel.tick + 1
    batch = plan.production[t]
    for e in kernel.subjects:
        batch.add(entity_id=e, recipe=8, batches=2)
        if batch.find(entity_id=e, recipe=8):
            batch.update({"batches": 3}, entity_id=e, recipe=8)
    if 6 in subjects and 7 in subjects:
        plan.goods[t].add(seller_id=6, buyer_id=7, good_id=71, qty=2, price=10)
    return plan, 30

sim, state = simulate(2, market=idle_market, decide=industrial_group)
assert [sim.ledger_of(e)[71]["hold"] for e in (6, 7)] == [5, 5]
assert [sim.ledger_of(e)[0]["hold"] for e in (6, 7)] == [20, 40]
```

## 4. `allocate`

改用 `mode="allocate"`。`allocate()` 读取上一轮末发布的 `gi`，确认企业有资格生产。在第 1、31 轮分别为下一轮预排两批。第 32 轮结束时，6 号库存从 4 增至 8。

```python
def allocate():
    firm = kernel.gi.enterprises[6]
    if firm.bankrupt:
        return 30
    for good_id in kernel.gi.recipes[8].outputs:
        if good_id not in firm.products:
            return 30
    queue = kernel.plan.production[kernel.tick + 1]
    if not queue.find(entity_id=6, recipe=8):
        queue.add(entity_id=6, recipe=8, batches=2)
    return 30

sim, state = simulate(32, allocate=allocate)
assert sim.ledger_of(6)[71]["hold"] == 8
assert sim.tick == 33
```

## 5. 申报、分配与续跑

7 号企业每 3 轮申报一次，每次希望购买 2 件，单价 10。`allocate()` 每 5 轮查看一次申报，只安排 1 件。第 1 轮先保留申报。第 4 轮末存档时两张申报各有 2 件。第 6 轮统一清空，第 7 轮只看到新申报。

```python
@decide(entity_id=7)
def request_goods(self, plan):
    if kernel.mode == "allocate":
        plan.goods_orders[kernel.tick].add(
            buyer_id=7, good_id=71, qty=2, price_min=10, price_max=10, deleted_at=20)
    return plan, 3

def distribute():
    orders = kernel.orders.goods
    if orders:
        kernel.plan.goods[kernel.tick].add(
            seller_id=6, buyer_id=orders[0]["buyer_id"], good_id=71, qty=1, price=10)
    if kernel.tick == 6:
        kernel.orders.clear()
        assert len(kernel.orders.goods) == 2  # 本次回调仍读清空前的快照
    return 5

policies = dict(decide=request_goods, allocate=distribute, admit=lambda fill: True)
with TemporaryDirectory() as folder:
    root = Path(folder)
    sim = TickRunner(world, policies, mode="allocate", runtime="hot", seed=42)
    sim.run(4)
    first = sim.save(4, root / "t4.json")
    saved = json.loads(first.read_bytes())
    assert [o["qty"] for o in saved["book"]["orders"]] == [2, 2]
    assert saved["next_decision"] == [7] and saved["next_allocation"] == 6
    sim = TickRunner.resume(first, 6, policies)
    cleared = sim.save(6, root / "t6.json")
    assert json.loads(cleared.read_bytes())["book"]["orders"] == []
    sim = TickRunner.resume(cleared, 7, policies)
    last = json.loads(sim.save(7, root / "t7.json").read_bytes())
    assert [o["created_at"] for o in last["book"]["orders"]] == [7]
    assert sim.ledger_of(7)[71]["hold"] == 2
```

由策略选择让哪些主体上报、按多少分配、何时清空。申报沿用市场挂单的字段。`allocate()` 无须配对，直接交易须给出价格且不能带来源订单号。清空一次移除三类已登记申报和全部预约撤单，保留未来预约新申报。

[决策权限与队列字段](design/kernel/kernel-policy.md)列出各入口可用的操作。[切换内核模式](SPEC.md#切换内核模式)说明如何在一次运行内改用另一种内核模式。


## 暂停编辑和原地继续

沿用[共用设置](#共用设置)。下面让 3 号家庭少持有 1 元，4 号家庭多持有 1 元。直接编辑不会生成交易流水。两个余额之间可以暂时不平，恢复时必须通过核账。两个运行方式共用这段操作。

```python
from driver.ese_driver import ControlError, interrupt, run

a = ["ledger", "rows", 3, 0, "bal", 0]
b = ["ledger", "rows", 4, 0, "bal", 0]

def adjust(control, path):
    position = control.wait()
    assert position["status"] == "paused" and position["completed_tick"] == 0
    assert control.get_many([a, b]) == [30, 40]
    control.set(a, 29)
    assert control.get(a) == 29
    try:
        control.set_many([(a, 28), (b, -1)])
    except ControlError as exc:
        assert (exc.code, exc.index, exc.path) == ("INVALID_VALUE", 1, b)
    assert control.get_many([a, b]) == [29, 40]  # 整批撤销，保留前一次单写
    try:
        control.resume()
    except ControlError as exc:
        assert exc.code == "VALIDATION_FAILED" and control.paused
    control.set_many([(b, 41), (["gov", "limit"], 8)])
    control.save(path)
    control.resume()
    assert control.wait()["control_tick"] == 2
    assert control.get_many([a, b]) == [29, 41]
    control.stop()
    result = control.wait()
    assert result["status"] == "terminated" and result["ticks"] == 1
```

**热替换。** 用 `interrupt()` 预先请求在首轮手动停稳。第 2 轮由宏暂停。运行中也可以调用 `control.pause()`，收到请求后由 `wait()` 确认实际位置。若先耗尽轮数，`wait()` 会直接给出结果。

```python
@interrupt(when=lambda: kernel.tick == 2)
def inspect_again():
    kernel.pause()

with TemporaryDirectory() as folder:
    branch = Path(folder) / "branch.json"
    runner = TickRunner(world, {"market": idle_market}, mode="market", runtime="hot",
                        seed=42, macros=[inspect_again])
    runner.interrupt()
    adjust(runner.run(3, interactive=True), branch)
    # 从有效档另建一个分支，运行至第 3 轮末。此分支不挂载暂停宏。
    other = TickRunner.resume(branch, 3, {"market": idle_market})
    assert other.tick == 4
```

**原生程序。** 把两个暂停位置编入程序。外层 Python 通过同一子进程完成上面的编辑和终止。独立运行时也可以用 `--interactive --interrupt` 在首轮宏之前手动停稳。下面另启一次进程演示该命令和显式停止。

```python
from subprocess import PIPE, Popen
from driver.tick_runner import build_world
from ese.compiler.adapter import build_native

source = """
from ese import kernel, interrupt

def market():
    return [], [], []

@interrupt(when=lambda: kernel.tick <= 2)
def inspect_here():
    kernel.pause()
"""

with TemporaryDirectory() as folder:
    root = Path(folder)
    binary = build_native(source, root / "program")
    control = run(world=world, strategies=binary, seed=42, ticks=3,
                  mode="market", runtime="compiled", interactive=True)
    adjust(control, root / "native.json")

    initial = root / "initial.bin"
    build_world(world).write(str(initial))
    command = [binary, "--world", initial, "--mode", "market", "--ticks", "3",
               "--seed", "42", "--interactive", "--interrupt"]
    with Popen(command, stdin=PIPE, stdout=PIPE, text=True, encoding="utf8") as process:
        position = json.loads(process.stdout.readline())
        assert position["event"] == "paused" and position["next_macro"] == 0
        print(json.dumps({"id": 1, "cmd": "stop"}), file=process.stdin, flush=True)
        assert json.loads(process.stdout.readline()) == {"id": 1, "ok": True}
        assert json.loads(process.stdout.readline())["result"]["status"] == "terminated"
        assert process.wait() == 0
```

只想在首轮另存后退出，可沿用 `--interrupt --save FILE`。加上 `--interactive` 后，停稳时进程保留，显式发送 `save` 才会在等待期间另存。参见[交互控制](api.md#交互控制)和[原生驻留](compiler.md#原生驻留)。
