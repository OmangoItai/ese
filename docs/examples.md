# ESE 最小策略示例

以下是目标接口的用户侧伪代码，`...` 省略业务细节。挂载语法和字段名仅作示意。`kernel.tick` 为当前轮次，`plan` 的下标是执行轮次，返回值中的 30 是决策间隔。规则见[策略接口](design/design-policy.md)和[市场分配](design/design-market.md)。

## 1. 工业企业各自决策

假设最终选中该函数的 n 家企业同轮到期，函数调用 n 次，每次只读本企业的私有状态。

```python
priority = {"工业": 10, "汽车": 20}  # 两种挂载方式共用此表

@decide(labels=["工业"], mode="each")
def industrial(self, plan):
    t = kernel.tick + 1
    cash, stock, workers = self.money, self.goods, self.employees
    ...
    plan.goods_orders[t].append(...)
    plan.loan_orders[t].append(...)
    plan.labor_orders[t].append(...)
    if not plan.production[t]:
        plan.production[t].append(...)
    return plan, 30
```

## 2. 市场策略配对

默认市场每轮调用一次市场函数，传入三组挂单序列，行情从 `kernel.mi` 读取。下例展开商品配对，省略借贷和雇佣配对。

```python
def market(goods_orders, loan_orders, labor_orders):
    goods = []
    for group in group_by_good_id(goods_orders):
        ranked = sort_by_profit(group, kernel.mi)
        for buy, sell, qty in pair_by_price_and_qty(ranked):
            price = pricing(buy, sell)
            if price is None:
                continue
            goods.append(matched(buy, sell, qty, price))
    loans = ...
    employment = ...
    return goods, loans, employment
```

报价调用见 [Python 策略接口](python-policy.md)。排序和配对算法由用户编写。配对时检查报价交集并跟踪余量。内核先校验整份结果，再按各队列顺序逐笔调用用户银行策略 `admit`，不重新配对。

## 3. 工业企业共同决策

与示例 1 二选一。最终选中该函数的 n 家企业共用一个作用域，到期只调用一次。域内商品交易直接提交拟成交，仍须银行审批。对外交易提交挂单。

```python
@decide(labels=["工业"], mode="once")
def industrial_group(subjects, plan):
    t = kernel.tick + 1
    ...
    plan.goods[t].append(...)         # 域内拟成交
    plan.goods_orders[t].append(...)  # 对外挂单
    plan.production[t].replace(...)
    return plan, 30
```

## 4. 中央计划

`allocate` 一次安排五队列。下例在第 1 轮提交，按指定轮次执行，第 31 轮再次决策。

```python
def allocate(plan):
    t = kernel.tick
    plan.loans[t].append(...)
    plan.employment[t].append(...)
    plan.goods[t + 1].append(...)
    plan.production[t + 1].append(...)
    plan.production[t + 2].append(...)
    plan.layoffs[t + 3].append(...)
    return plan, 30
```
