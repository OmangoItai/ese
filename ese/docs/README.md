# 使用 ESE

[项目首页](../../README.zh-CN.md) · [English](../../README.md) · [研究与复算](../../research/README.md) · [规格](design/README.md) · [开发入口](../../AISTART.md)

第一次使用，请从[快速开始](quickstart.md)搭建环境。两轮买卖会展示税款、在途货款与商品交付。随后按自己的问题选择手册。

| 我想做什么 | 从哪里开始 |
|---|---|
| 设计一个社会，选择家庭与企业的数量、产业配方和运输时间 | [Loader 手册](loader.md) · [批量生成](loader.md#批量生成与抽样) · [官方模板](loader.md#小型社会) |
| 由最终需求求出产量，检查物料、产能与现金 | [产业求解](loader.md#从需求求产出并配置企业) · [分析与图表](loader.md#通用经济分析) · [模板研究](../../research/loader/README.md) |
| 启动模拟，设置周期存档，失败后从有效存档续跑 | [运行手册](SPEC.md) · [热替换](SPEC.md#轮界热替换) · [分支续跑](SPEC.md#中断另存与分支续跑) |
| 暂停检查状态，批量调整参数，修正后原地继续 | [双端示例](examples.md#暂停编辑和原地继续) · [控制句柄](api.md#交互控制) · [原生驻留](compiler.md#原生驻留) |
| 写主体策略、选择 `market` 或 `allocate` 内核模式 | [五个策略示例](examples.md) · [申报、分配与续跑](examples.md#5-申报分配与续跑) · [接口与权限速查](api.md) |
| 选择流水、逐轮报告和状态哈希，比较不同种子和策略的结果 | [流水与报告](SPEC.md#3-流水与报告) · [对照实验](SPEC.md#4-对照实验) |
| 生成原生可执行文件，使用 C 扩展或数值函数 | [编译手册](compiler.md) · [外部依赖](compiler.md#c2-原生扩展) · [可编译数值函数](compiler.md#c3-numpyscipy-与定点写入) |

![Python 驱动与原生程序共用内核，内核执行策略、更新账本并按需输出报告](images/zh-CN/architecture.svg)

手册中的 Python 示例按篇执行，每篇都标明共用设置和文件输出。在仓库根目录运行 `uv run --locked python tools/check_docs.py --examples ese/docs/examples.md` 可单独验证一篇。省略文件名会运行全部基础示例，包含需要 Clang 和 llvm-ar 的编译例子。选装后用 `uv run --locked --extra esey python tools/check_docs.py --examples-esey` 验证双语首页、书店和 Skill，用 `python -B esey/verify.py` 在独立副本核对入门三段和教学程序。开发复验按[进程树限额](../../tools/README.md#进程树限额)加监护前缀。临时目录、工具依赖和完整验收方法见[工具说明](../../tools/README.md)。
