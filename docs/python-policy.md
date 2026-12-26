# Python 策略接口

目标接口的无参 `market()` 通过 [`kernel.orders`](kernel/kernel-policy.md#52-决策通道) 读取本轮有效挂单。只有本次市场分配中的挂单可以试算。主体 `plan` 中尚未登记的挂单请求没有试算资格。

## 商品定价与借贷定息

`pricing`、`lending` 是 Python 策略可选用的辅助函数。调用时机、次数和拒绝报价后的配对由用户策略决定。Rust 内核不调度这两个函数。

### 调用与输入

在 `market` 中，商品试算调用 `kernel.pricing(buy_order, sell_order)`，借贷试算调用 `kernel.lending(buy_order, sell_order)`。传入本次分配中同一标的买单和卖单原始视图。复制的字典、订单 ID、其他世界或其他轮次的挂单均不能用于试算。策略层为比例函数绑定本次配对的只读输入。市场策略取得最终报价或 `None`，不直接取得双方的 `self`。

| 函数 | 只读输入（买方在前） | 未挂载时 | `price` |
|---|---|---|---|
| `pricing(self_b, self_s)` | 当前商品买卖双方的完整 `self` | `pricing_default` 返回 1/2 | `R(x)` |
| `lending(self_b, self_s, buy_order, sell_order)` | 当前借款人（买方）和出借人（卖方）的完整 `self`，以及各自的现金挂单条款（[§4.3](kernel/kernel-business.md)） | `lending_default` 返回 1/2 | `R_rate(x)` |

### 返回值

- 比例函数返回 `ratio ∈ [0, 1]`。可用整数、`Fraction`、有限 `Decimal` 或整数分子与正分母组成的二元组或列表。布尔值和浮点数无效。Python 侧按[报价交集](kernel/kernel-market.md)计算 `x = lo + (hi − lo) × ratio`，按[定点规则](kernel/kernel.md)舍入一次，返回上表的 `price`。
- 返回 `None` 表示拒绝本次报价。调用策略自行处理，不占用挂单余量，不触发回滚。
- 比例越界或类型非法时，Python 策略层报错，按策略执行失败处理。

策略也可直接确定报价。最终提交的拟成交须满足[内核 §5.3](kernel/kernel-policy.md)。Python 可用的返回类型及校验见上文，原生构建可转译的类型范围见[编译层](compiler/compiler.md)。
