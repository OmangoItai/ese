# Python 策略接口

无参 `market()` 通过 [`kernel.orders`](kernel/kernel-policy.md#52-决策通道) 读取本轮有效挂单。只有本次 `market` 中的挂单可以试算。主体 `plan` 中尚未登记的挂单请求和 `allocate` 模式下的申报均无试算资格。即使申报含报价，`allocate` 也不能调用 `kernel.pricing` 或 `kernel.lending`。`market` 及其试算函数不得调用[申报清空](interfaces.md#2-回调输入与缺省行为)。

## 商品定价与借贷定息

`pricing`、`lending` 是 Python 策略可选用的辅助函数。调用时机、次数和拒绝报价后的配对由用户策略决定。Rust 内核不调度这两个函数。

### 调用与输入

在 `market` 中，商品试算调用 `kernel.pricing(buy_order, sell_order)`，借贷试算调用 `kernel.lending(buy_order, sell_order)`。传入本次分配中同一标的买单和卖单原始视图。复制的字典、订单 ID、其他世界或其他轮次的挂单均不能用于试算。策略层为比例函数绑定本次配对的只读输入。`market()` 取得最终报价或 `None`，不直接取得双方的 `self`。

| 顺序 | 两端共用的约束 |
|---|---|
| 1. 核验来源 | 仅在当前 `market` 调用中有效。验证原始视图身份与本次调用归属，再用 `order_id` 在 [P3.2 同一版本](kernel/kernel-market.md) 定位。仅 ID 或字段相等不够。反向、跨标的、类别不符、伪造或失效的引用均报错，不调用比例函数 |
| 2. 定位报价 | 取 `lo = max(双方 price_min)`、`hi = min(双方 price_max)`。试算以非空交集为前提。读取与试算均不扣匹配剩余量、不改变分组和次序 |
| 3. 求值 | 未挂载比例函数时直接按交集中点舍入，不构造双方资料。自定义时仅按[主体索引](kernel/kernel-policy.md#52-决策通道)提供本对双方只读资料。权限止于本次比例函数调用，不继承 `market` 的宏观通道 |

| 函数 | 只读输入（买方在前） | 未挂载时 | `price` |
|---|---|---|---|
| `pricing(self_b, self_s)` | 当前商品买卖双方的完整 `self` | `pricing_default` 返回 1/2 | `R(x)` |
| `lending(self_b, self_s, buy_order, sell_order)` | 当前借款人（买方）和出借人（卖方）的完整 `self`，以及各自的现金挂单条款（[§4.3](kernel/kernel-business.md)） | `lending_default` 返回 1/2 | `R_rate(x)` |

### 返回值

- 比例函数返回 `ratio ∈ [0, 1]`。可用整数、`Fraction`、有限 `Decimal` 或整数分子与正分母组成的二元组或列表。布尔值和浮点数无效。两端按[报价交集](kernel/kernel-market.md)精确计算 `x = lo + (hi − lo) × ratio`，按[定点规则](kernel/kernel.md)舍入一次，返回上表的 `price`。例如存储整数交集 `[9,14]` 的中点为 11.5，取偶得 12，`[8,13]` 的中点取偶得 10。
- 返回 `None` 表示拒绝本次报价。调用策略可继续配对，不扣匹配剩余量。
- 比例越界或类型非法时，Python 策略层报错，按策略执行失败处理。

策略也可直接确定报价。最终提交的拟成交须满足[内核 §5.3](kernel/kernel-policy.md)。Python 可用的返回类型及校验见上文，原生构建可转译的类型范围见[编译层](compiler/compiler.md)。
