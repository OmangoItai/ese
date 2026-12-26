# ESE 经济模拟引擎

[English](README.md) · **简体中文**

用 Python 定义家庭、企业、银行和政府的行为，在同一世界做[对照实验](docs/SPEC.md#4-对照实验)。

[快速开始](#快速开始) · [使用手册](docs/SPEC.md) · [架构设计](#架构设计)

家庭花 20 买两件商品。按 10% 计税，政府在成交时收 2，企业在交货时收 18。

![银行放行后，家庭付款，政府收税，企业交货并收款](docs/images/zh-CN/economy.svg)

银行拒绝交易会怎样？[从存档另开分支](docs/SPEC.md#中断另存与分支续跑)，比较双方的库存和余额。

## 快速开始

需要 Python 3.12+、uv 和 Rust。在仓库根目录执行 `uv sync`，用 `uv run python` 运行[交易示例](docs/SPEC.md#1-运行一次)，再比较两种税率下的卖方收入。

```python
# TODO 示例未测试，接上面的交易示例
for tax in [(0, 1), (1, 10)]:
    sim = TickRunner(dict(world, tax_ratio=tax), strategies,
                     mode="market", runtime="hot", seed=42)
    sim.run(2)
    print(sim.ledger_of(3)[0]["hold"])  # 预期 20、18
```

## 构建自己的世界

用 [Loader](docs/SPEC.md#用-loader-声明世界) 批量生成家庭和企业，按标签[指定策略](docs/SPEC.md#按主体标签挂载决策)。

```python
# TODO 示例未测试，draft 是新建的 World
draft.households(100, people_per_household=3, money=500)
```

![100 户家庭，每户 3 人、存款 500，共 300 人、存款 5 万](docs/images/zh-CN/loader.svg)

## 架构设计

[Loader](docs/loader/loader.md) 构建世界。Python 策略可在轮间热替换，支持的子集可由 [Compiler](docs/compiler/compiler.md) 编译为原生程序。[Rust 内核](docs/kernel/kernel.md) 负责调度、校验、执行和记账。

![应用层组织实验，用户声明世界与策略，经装载或编译后交给内核执行](docs/images/zh-CN/architecture.svg)

[市场分配与自定义分配](docs/kernel/kernel-tick.md) 共用[五个执行队列](docs/kernel/kernel-tick.md#31-默认市场调度)。独立任务并行执行，完成顺序不影响结果。[设计理由](docs/kernel/kernel-rationale.md)

<details>
<summary>Kernel 模块架构</summary>

![三类挂单请求与五类执行指令分别排队，撤单请求和有效挂单单独管理](docs/images/zh-CN/kernel.svg)

</details>

<details>
<summary>Compiler 策略编译</summary>

![Python 驱动支持热替换，也可将策略转译为 Rust，再由 Cargo 构建原生程序](docs/images/zh-CN/compiler.svg)

</details>

<details>
<summary>单轮调度</summary>

![银行清算后按市场或自定义规则分配，再执行、交付、发布政策、核账和发布信息](docs/images/zh-CN/tick.svg)

</details>

<details>
<summary>五队列依赖</summary>

![借贷后执行商品交易，随后处理当轮交付。雇佣等待借贷与裁员，生产等待交付与雇佣](docs/images/zh-CN/queues.svg)

</details>

## 开发与贡献

[构建与测试](docs/AISTART.md#3-构建与验证) · [验收场景](docs/ACCEPTANCE.md) · [开发进度](docs/PLAN.md)
