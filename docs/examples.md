# ESE 目标接口示例

以下示例配合[目标接口速查](target-api.md)阅读，省略导入、世界构造和用户自定义的配对算法。[热替换和编译](compiler/compiler.md)由用户选择，和默认市场、中央计划两种经济模式分开。

`kernel.tick` 是当前轮次，`plan` 下标是绝对执行轮次，`decide` 返回值中的 30 是下次调用间隔。规则见[策略接口](kernel/kernel-policy.md)和[市场分配](kernel/kernel-market.md)。

## 1. 工业企业各自决策

假设最终选中该函数的 n 家企业同轮到期，函数调用 n 次，每次只读本企业的私有状态。下例检查下一轮有无生产安排，没有就为本企业安排配方 8 开工两批。

```python
priority = {"工业": 10, "汽车": 20}  # 两种挂载方式共用此表

@decide(labels=["工业"], mode="each")
def industrial(self, plan):
    t = kernel.tick + 1
    if t not in plan.production.ticks():
        plan.production[t].add(entity_id=self["entity_id"], recipe=8, batches=2)
    return plan, 30
```

## 2. 市场策略配对

默认市场每轮调用一次无参 `market()`。三组挂单取自本轮登记后的 `kernel.orders`，公开行情取自上轮末发布的 `kernel.mi`。配对时跟踪剩余量，商品报价被拒后可以继续寻找其他组合。

```python
def market():
    goods = []
    for group in group_by_good_id(kernel.orders.goods):
        ranked = sort_by_profit(group, kernel.mi)
        for buy, sell, qty in pair_by_price_and_qty(ranked):
            price = kernel.pricing(buy, sell)
            if price is None:
                continue
            goods.append(Fill(
                seller_id=sell["seller_id"], buyer_id=buy["buyer_id"],
                good_id=sell["good_id"], qty=qty, price=price,
                ask_order=sell["order_id"], bid_order=buy["order_id"],
            ))
    loans = match_loans(kernel.orders.loans)
    employment = match_labor(kernel.orders.labor)
    return goods, loans, employment
```

分组、排序、配对及构造拟成交的辅助函数由用户编写。试算见 [Python 策略接口](python-policy.md)。内核先校验整份结果，再按各队列顺序逐笔调用用户银行策略 `admit`，不重新配对。

## 3. 工业企业共同决策

与示例 1 二选一。最终选中该函数的 n 家企业共用一个作用域，到期只调用一次。`kernel.subjects` 遍历域内仍有效的主体，排除已破产企业。下例逐家检查下一轮生产安排，将配方 8 的计划倍数调为 3。

```python
@decide(labels=["工业"], mode="once")
def industrial_group(subjects, plan):
    t = kernel.tick + 1
    batch = plan.production[t]
    for e in kernel.subjects:
        if batch.find(entity_id=e, recipe=8):
            batch.update({"batches": 3}, entity_id=e, recipe=8)
    if 6 in subjects and 7 in subjects:
        plan.goods[t].add(seller_id=6, buyer_id=7, good_id=71, qty=2, price=10)
    return plan, 30
```

若要取消生产安排，可改用 `batch.delete(entity_id=e, recipe=8)`。上例中的 6、7 同域才能直接交易。若企业 6 要向域外出售，可在其 `decide` 中调用下面的函数。`t` 是原定登记轮次，登记前传入 `order_id=None`，登记后用本企业实际挂单的 ID 撤余量。

```python
def schedule_sale(plan, t):
    plan.goods_orders[t].add(seller_id=6, good_id=71, qty=2,
                             price_min=8, price_max=12, deleted_at=t + 4)

def cancel_sale(plan, t, order_id):
    if order_id is None:
        plan.goods_orders[t].delete(seller_id=6, good_id=71)
    else:
        plan.cancels[kernel.tick + 1].add(entity_id=6, order_id=order_id)
```

## 4. 中央计划

计划局通过无参 `allocate()` 读取已发布信息、制定全局安排。假定企业 6 和配方 8 已登记。下例在第 1 轮核对生产资格，若满足条件就预排第 2 轮生产。第 31 轮再次决策。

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
```

计划局可安排借贷、雇佣、商品、生产和裁员。`return 30` 同时提交本次修改并设置调用间隔。`gi` 只反映上一轮末状态，提交和执行时仍由内核核对当前资格及资源。
