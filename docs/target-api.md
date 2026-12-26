# ESE 目标接口速查

本文与[四个策略示例](examples.md)描述目标用法。规则以[设计分篇](kernel/kernel.md)为准，实现进度见 [PLAN](PLAN.md#当前待办)。

## 启动

世界按[主体登记表](kernel/kernel-world.md#11-启动前必备数据用户提供)区分家庭、企业、银行、政府。银行和政府各一个，0 号只作世界汇点。

新建运行时分别指定 `runtime` 和 `mode`。例如 `runtime="hot", mode="market", mi_period=7, mi_noise=0, gi_noise=0`。统计窗口与两种噪声在启动时设置，随运行存档保存。行情初始化只从世界文件读取商品初始单价，首轮 `mi` 和 `gi` 在启动检查时建立。

| 选择 | 用法 |
|---|---|
| [策略运行方式](compiler/compiler.md) | `runtime="hot"` 在轮界更换策略。`runtime="compiled"` 将策略和宏编译为原生程序，修改后重建。可读取且能恢复的旧档可继续使用，用户承担变更后的兼容责任 |
| [经济模式](kernel/kernel-tick.md) | `mode="market"` 使用默认市场，`mode="central"` 使用中央计划。运行中通过 `kernel.mode` 查看。更换策略本身不切换经济模式 |

## 策略与运行控制

| 想做什么 | 使用哪一层 |
|---|---|
| 逐户或共同决策 | 按[主体决策作用域](kernel/kernel-policy.md)挂载 `decide`，选择 `each` 或 `once`。`kernel.subjects` 按升序给出当前域内的有效主体 ID，集中调用用 `subjects[id]` 读取私有视图 |
| 修改未来安排 | `plan` 用 `add`、`find`、`update`、`delete` 操作域内计划。`plan.production.ticks()` 列出有生产安排的轮次。`decide` 返回 `(plan, next_tick)`，间隔从当前轮次算起 |
| 预约挂撤单 | 使用 `plan.goods_orders[t]`、`plan.loan_orders[t]`、`plan.labor_orders[t]`。登记前删除请求，登记后用 `plan.cancels[t].add(entity_id=e, order_id=o)` 撤余量。见[字段表](kernel/kernel-policy.md#python-队列与字段) |
| 组织交易 | 无参 `market()` 从 `kernel.orders.goods`、`kernel.orders.loans`、`kernel.orders.labor` 读取有效挂单，按此顺序返回三组拟成交。可复用 [Python 定价与定息函数](python-policy.md) |
| 制定全社会计划 | 无参 `allocate()` 通过 `kernel.plan` 查改五队列，只返回正整数间隔。例如 `return 30` 提交本次修改，并在 30 轮后再次调用 |
| 读取统计信息 | 七个宏观入口均可读 `kernel` 信息。第 10 轮、窗口 7 轮时，`kernel.mi` 反映第 3–9 轮行情，`kernel.gi` 反映第 9 轮末状态。主体策略可读 `mi`，不能读 `gi`。见[经济信息](kernel/kernel-information.md) |
| 制定政策与银行规则 | `regulate` 发布下一轮政策。银行用 `admit`、`order_due`、`order_debts` 分别控制准入、交付顺序和偿债，用 `declare_bankruptcy(cases)` 返回 `(new_ids, actions)`。清算拍卖由银行选买家并定价，走商品准入、计税和交付 |
| 切换经济模式 | 例如 `kernel.switch("central", pending="keep")` 保留五队列待执行指令，`kernel.switch("market", pending="cancel")` 取消待执行指令。切入中央计划时两种选择均清除市场余单与预约挂撤单 |
| 干预实验 | 在[每轮业务开始前（P0）](kernel/kernel-tick.md#p0-运行控制)处理宏和手动中断。可经 `kernel.state` 修改全部模拟状态，自负一致性责任。用 `kernel.save_as(path)` 另存，`kernel.run()` 继续。宏和中断提出的切换当轮生效，宏观策略提出的切换次轮生效。主体策略无切换权限 |

策略按[入口权限](kernel/kernel-policy.md)使用 `kernel`。送审范围见[市场与准入](kernel/kernel-market.md)，旧档重建及中断续接见[存档与续跑](kernel/kernel-snapshot.md)。
