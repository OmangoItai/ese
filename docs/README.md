# 使用 ESE

[项目首页](../README.zh-CN.md) · [English](../README.md) · [研究与复算](../research/README.md) · [规格](../design/README.md) · [开发入口](AISTART.md)

第一次使用，请从[快速开始](quickstart.md)搭建环境。两轮买卖会展示税款、在途货款与商品交付。随后按自己的问题选择手册。

| 我想做什么 | 从哪里开始 |
|---|---|
| 设计一个社会，选择家庭与企业的数量、产业配方和运输时间 | [Loader 手册](loader.md) · [批量生成](loader.md#批量生成与抽样) · [官方模板](loader.md#小型社会) |
| 由最终需求求出产量，检查物料、产能与现金 | [产业求解](loader.md#从需求求产出并配置企业) · [分析与图表](loader.md#通用经济分析) · [模板研究](../research/loader/README.md) |
| 启动模拟，保存轮末状态，改变策略后续跑 | [运行手册](SPEC.md) · [热替换](SPEC.md#轮界热替换) · [分支续跑](SPEC.md#中断另存与分支续跑) |
| 写主体策略、撮合市场或改用中央计划 | [四个策略示例](examples.md) · [接口与权限速查](api.md) |
| 比较多个种子和策略组，检查结果能否重放 | [流水与报告](SPEC.md#3-流水与报告) · [对照实验](SPEC.md#4-对照实验) |
| 生成原生可执行文件，使用 C 扩展或数值函数 | [编译手册](compiler.md) · [外部依赖](compiler.md#c2-原生扩展) · [可编译数值函数](compiler.md#c3-numpyscipy-与定点写入) |

![初始世界经策略与内核生成账本和报告](images/zh-CN/architecture.svg)

手册中的 Python 示例按篇执行，每篇都标明共用设置和文件输出。在仓库根目录运行 `uv run --locked python tools/check_docs.py --examples docs/examples.md` 可单独验证一篇。省略文件名会运行所有示例，包含需要 Clang 和 llvm-ar 的编译例子。临时目录、工具依赖和完整验收方法见[工具说明](../tools/README.md)。
