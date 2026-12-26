# ESE 接手指南

## 1 按任务选读

施工先看 [PLAN 当前待办](PLAN.md#当前待办)，再读该批设计和验收表对应行。本轮按批次编号选行，例如在仓库根目录用 `rg '^\| 14b \|' docs/ACCEPTANCE.md` 筛出 14b 的用例。只在核对现行用法时读 `SPEC.md`，追溯旧结果时读 `archive/`。进度和实测结果只记在 PLAN。

| 问题 | 入口 |
|---|---|
| 新接口怎么写 | [目标接口速查](target-api.md)和[策略示例](examples.md) |
| 现行驱动怎么用 | [Python 驱动手册](SPEC.md) |
| 内核应当做什么 | [设计总纲与分篇索引](kernel/kernel.md)。仅在追问理由时读[设计理由](kernel/kernel-rationale.md) |
| 五队列何时执行、哪些阶段可并行 | [队列与来源 §2.5](kernel/kernel-state.md#25-内核固定的五个队列) 和 [tick 依赖图与模式切换 §3](kernel/kernel-tick.md) |
| 谁决策、能操作谁、如何提交 | [策略入口、作用域与主体计划 §5](kernel/kernel-policy.md) |
| 谁撮合、谁批准 | [市场与准入 §4.1–4.2](kernel/kernel-market.md) 和 [Python 定价与定息](python-policy.md) |
| 公开行情、全局查询与加噪 | [信息通道 §5.2](kernel/kernel-information.md) |
| 运行控制、中断、切换和存档实验 | [每轮业务前的控制（P0）与模式切换](kernel/kernel-tick.md)、[续跑与分支](kernel/kernel-snapshot.md) |
| 如何选择热替换或编译、如何接入原生依赖 | [编译层](compiler/compiler.md) 和 [编译验收](compiler/compiler-acceptance.md) |
| 如何生成和加载世界 | [Loader 设计与分篇索引](loader/loader.md)和[本轮 M0–M3 验收](loader/loader-acceptance.md#71-实施阶段) |
| 如何安排 Loader 后续工作 | 先查 [M4–M8 任务与依赖](PLAN.md#loader-后续任务)，再按交付名称查 [Loader §7.4](loader/loader-acceptance.md#74-后续验收范围) |
| 如何求解产出和配置资源（M4、M5） | [产业结构求解](loader/loader-schema.md#45-后续扩展主动求解产业结构)和[产业检查](loader/loader-schema.md#42-产业检查) |
| 如何交付官方模板（M3、M6） | 先读[模板发布与基准](loader/loader-schema.md#43-模板解析与发布)及[施工规格 §1–2](loader/loader-templates.md#1-通用设计原则)。M3 做[小型社会](loader/loader-templates.md#3-小型社会)，M6 按[§4–6](loader/loader-templates.md#4-农业社会)分别交付农业、工业和现代工业社会 |
| 如何做经济分析和总报告（M7、M8） | [经济分析与报告](loader/loader-schema.md#47-经济分析与报告)。从首个模板开始保存参数依据，M7 生成图表，M8 最后统一撰写一份报告 |

**撮合由用户决定。** 目标接口中，默认市场的 `market()` 读取挂单并返回已配对、已定价的有序拟成交。中央计划由 `allocate()` 经 `kernel.plan` 安排五类指令。内核校验并按队列执行，需要准入时调用用户的银行策略 `admit`。七个宏观入口均可读 `kernel` 信息，`mi` 与 `gi` 在每轮结束时发布，下一轮可见。当前实现与目标的差距查 PLAN。

## 2 协作约定

- 设计讨论以正式规格和用户确认为准。示例、旧测试和现有代码不能改写设计。先查相关分篇，保留 `[待确认]` 和 `[TODO]`，不自行补规则。
- 只做获准的批次。讨论设计时未经授权不查改源码。改文档前说明文件与范围，沿用既定术语，用规格描述规则。按影响核对接口、验收、待办和引用。仅改文档不更新代码验收结果。
- 中文简答，必要时用 ASCII 图。批次结束报告改动、验证和下一步，等下一批指令。

## 3 构建与验证

使用 uv 和 maturin，不用 pip 或手工复制扩展。动代码前实测基线，改后跑整批门禁。失败时先定位原因，不调参、换世界或伪造指标。全部通过才勾选任务。

```bash
uv sync                                      # 首次安装或依赖变化
uv run python tools/run_gates.py             # Rust 单测、重建扩展、Python 验收

# 分开验证时
cargo test --manifest-path kernel/Cargo.toml
uv sync --reinstall-package ese-kernel       # Rust 改动后重建扩展
uv run pytest driver/ -q
```
