# ESE 设计与验收

这里定义模拟行为、数据交换和验证方法。面向重新实现的读者，先确定输入、执行次序和可观察的输出，再选择内部数据结构。要运行现有程序，见[使用文档](../README.md)。要修改仓库，见[开发入口](../../../AISTART.md)。

## 从输入到可复算的结果

| 先解决的问题 | 规则与接口 | 最小验收 |
|---|---|---|
| 一个数代表多少钱或多少人 | [保留 ID、精度和舍入](kernel/kernel.md#01-技术约束) · [守恒与断言](kernel/kernel-invariants.md) | [世界与数值](ACCEPTANCE.md#1-世界与数值) |
| 怎样按实际单位读写，保留原整数接口 | [实际值与存储整数](units.md) | [U1 实际值访问](ACCEPTANCE.md#u1-实际值访问) |
| 怎样生成同一个初始世界 | [Loader 生命周期](loader/loader.md) · [声明、IR、FFI 和名册](loader/loader-schema.md) · [生成器与黄金向量](loader/loader-numerics.md) · [内核启动](kernel/kernel-world.md) | [Loader M0–M3](loader/loader-acceptance.md#72-验证矩阵) · [v9 编码](kernel/encoding.md#1-初始世界-v9) |
| 给定需求和技术能否按时开工 | [固定路径求解、企业配置和分析](loader/model.md) · [官方模板的独立核算表](loader/loader-templates.md) | [Loader M4–M8](loader/loader-acceptance.md#74-建模模板与分析) |
| 谁能读写哪些状态 | [八个策略入口](kernel/kernel-policy.md) · [订单与五队列](kernel/kernel-state.md) · [定价与定息](python-policy.md) | [作用域与排程](ACCEPTANCE.md#2-决策作用域与跨轮排程) · [配对与准入](ACCEPTANCE.md#3-挂单配对与准入) |
| 每轮何时做什么 | [轮前控制、并行依赖与切换](kernel/kernel-tick.md) · [`market`](kernel/kernel-market.md) · [业务、生产和清算](kernel/kernel-business.md) | [调度](ACCEPTANCE.md#4-调度与内核模式切换) · [业务与守恒](ACCEPTANCE.md#5-业务与守恒) |
| 策略可见的读数为何不同于账本 | [信息窗口和全局查询](kernel/kernel-information.md) · [运行随机流](kernel/determinism.md) | [信息发布](ACCEPTANCE.md#7-公开行情与全局信息) |
| 如何跨轮、跨运行方式续跑 | [存档与恢复](kernel/kernel-snapshot.md) · [文件、流水与摘要](kernel/encoding.md) · [`allocate` 参考档](vectors/small-v9-t1.json) · [`market` 参考档](vectors/market-v9-t1.json) | [续跑、回放与实验](ACCEPTANCE.md#6-续跑回放与实验) |
| 哪些代码可编译 | [翻译子集、数值映射和扩展 ABI](compiler/compiler.md) · [调用与结果契约](interfaces.md) | [编译专项](compiler/compiler-acceptance.md) · [四种组合](ACCEPTANCE.md#8-策略运行方式与构建) |

规则按分篇维护，跨模块交接细节见[接口契约](interfaces.md)。[内核设计理由](kernel/kernel-rationale.md)解释业务取舍，[Loader 设计决策](loader/loader.md#0-目标与决策)解释分层与可复现性。编译层的取舍是提前检查静态子集和依赖，保留运行时的真实名单与权限。无法翻译时提供位置和原因，避免同一实验在两条路径上静默采用不同算法。

## 重实现时怎样核对

1. **先做小世界。** 从 [v9 两轮算例](kernel/encoding.md#4-两轮互操作算例)的原始定义和账格独立编码，比较初始文件、单笔交易、两轮余额、统计读数、存档和指纹。将本版首轮档与 `allocate` 参考档逐字节比较，从两者分别续跑一轮，核对末态摘要。用[`market` 十轮算例](kernel/encoding.md#5-市场排程与欠薪算例)补测非空排程、雇佣、计薪、在制和债务。这个测试可以区分存储、业务、发布和序列化差异。
2. **再测失败路径。** 用[跨模块反例](interfaces.md#4-从历史差异中保留的验收算例)和三份验收表核对部分成交、并发、非法返回、旧档和模型缺口。运行失败后核对报错阶段及存档完整性，从有效档新建实例重放。
3. **扩到多主体与长运行。** 同一输入重复运行，比较连续 100 轮与 30 轮后存档再跑 70 轮。两种内核模式分别在热替换和原生路径上复测，核对逐轮报告、流水和完整末态。Loader 的产业可行性按计划另验，不能用它推断策略运行结果。
4. **明确兼容边界。** 文件和运行档分别按各自版本处理。公共调用、错误类别、确定性、结果及可续跑状态必须可复现。内部容器、缓存和诊断文案可以不同。保留各篇的 `[待确认]` 和 `[TODO]`，未决定的扩展不能推导成默认经济规则。

## 历史依据

[历次审计](history/PLAN-AUDIT.md) · [四组合联调证据](history/PLAN-C4.md) · [14–15、编译与 Loader](history/PLAN-14-M8.md) · [第 13 批](history/PLAN-13.md) · [更早记录](history/PLAN-history.md)

归档中的路径、行号、计划和结果仅针对当时版本。早期的四态账本、内核自动撮合和旧策略签名已经被后续规格取代。当前工作见[任务单](../PLAN.md)。
