# ESE 最小策略示例

以下是用户侧伪代码，`...` 省略业务细节。挂载语法和字段名仅作示意。`plan` 的下标是执行轮次，返回值中的 30 是决策间隔。规则见 [todo.md](todo.md)。

## 1. 工业企业各自决策

同一标签下有 n 家企业，函数调用 n 次，每次只读本企业的私有状态。

```python
@decide(labels=["工业"], mode="each")
def industrial(self, mi, plan):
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

每轮只调用一次市场函数，传入三组挂单序列和行情 `mi`。下例展开商品配对，省略借贷和雇佣配对。

```python
def market(goods_orders, loan_orders, labor_orders, mi):
    goods = []
    for group in group_by_good_id(goods_orders):
        ranked = sort_by_profit(group, mi)
        for buy, sell, qty in pair_by_price_and_qty(ranked):
            price = pricing(buy, sell)
            goods.append(matched(buy, sell, qty, price))
    loans = ...
    employment = ...
    return goods, loans, employment
```

排序和配对算法由用户编写。配对时检查报价交集并跟踪余量。内核按返回顺序校验、送银行审批，不重新配对。

## 3. 工业企业共同决策

同一标签下的 n 家企业只调用一次。域内商品交易直接提交拟成交，仍须银行审批。对外交易提交挂单。

```python
@decide(labels=["工业"], mode="once")
def industrial_group(subjects, mi, plan):
    ...
    plan.goods[t].append(...)         # 域内拟成交
    plan.goods_orders[t].append(...)  # 对外挂单
    plan.production[t].replace(...)
    return plan, 30
```

## 4. 中央计划

`allocate` 一次安排五队列。下例在第 1 轮提交，按指定轮次执行，第 31 轮再次决策。

```python
def allocate(mi, gi, plan):
    plan.loans[1].append(...)
    plan.employment[1].append(...)
    plan.goods[2].append(...)
    plan.production[2].append(...)
    plan.production[3].append(...)
    plan.layoffs[4].append(...)
    return plan, 30
```
