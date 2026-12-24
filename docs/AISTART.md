# ESE 接手指南

## 1 按任务选读

只读本次任务涉及的章节。施工先看 [PLAN 当前待办](PLAN.md#当前待办)，再按任务链接查设计和[验收场景](ACCEPTANCE.md)。进度和实测结果只记在 PLAN，历史归档仅供追溯。

| 问题 | 入口 |
|---|---|
| 当前驱动怎么用 | [SPEC §1–4](SPEC.md)。§5 和[示例](examples.md)描述目标用法 |
| 内核应当做什么 | [设计总纲与分篇索引](design/design.md)。仅在追问理由时读[设计理由](design/design-rationale.md) |
| 五队列何时执行、哪些阶段可并行 | [队列与来源 §2.5](design/design-state.md#25-内核固定的五个队列) 和 [tick 依赖图与模式切换 §3](design/design-tick.md) |
| 谁决策、能操作谁、如何提交 | [策略入口、作用域与主体计划 §5](design/design-policy.md) |
| 谁撮合、谁批准 | [市场与准入 §4.1–4.2](design/design-market.md) 和 [Python 定价与定息](python-policy.md) |
| 如何生成和加载世界 | [Loader 设计与分篇索引](loader/loader.md) |

**撮合由用户决定。** 默认市场的 `market` 返回已配对、已定价的有序拟成交。中央计划的 `allocate` 直接安排五类指令。内核校验并按队列执行，需要准入时调用用户的银行策略 `admit`。当前实现与目标的差距查 PLAN。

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
