# ESE 开发入口

## 1 按任务选读

先看 [PLAN 当前待办](PLAN.md#当前待办)，确认获准范围。按[设计索引](../design/README.md)选读对应规则和验收行。[使用文档](README.md)说明现行调用，[历史记录](PLAN.md#历史记录)用于追溯。

| 工作 | 入口和验收 |
|---|---|
| 调度、经济规则、信息与存档 | [内核](../design/kernel/kernel.md) · [驱动契约](../design/interfaces.md) · [全局场景](../design/ACCEPTANCE.md) |
| 声明、采样、模板、产业求解与分析 | [Loader](../design/loader/loader.md) · [分项验收](../design/loader/loader-acceptance.md) |
| 编译策略、原生依赖与运行方式 | [编译层](../design/compiler/compiler.md) · [编译验收](../design/compiler/compiler-acceptance.md) |
| 复核研究 | [成果与复算](../research/README.md) · [M8 数据来源](../research/loader/README.md#6-数据来源与复算) |

`kernel/src` 提供 Rust 内核、Loader 和绑定。`driver` 提供 Python 热替换、实验、夹具和验收。`ese/loader` 管理声明与经济分析，`ese/compiler` 生成工程，`ese/native` 连接同一内核。按影响同步各层、测试、手册和引用。可按批次查表，例如 `rg '^\| 14b \|' design/ACCEPTANCE.md`。

## 2 协作约定

- 设计讨论以正式规格和用户确认为准。示例、旧测试和现有代码不能改写设计。先查相关分篇，保留 `[待确认]` 和 `[TODO]`，不自行补规则。
- 只做获准的批次。讨论设计时未经授权不查改源码。改文档前说明文件与范围，沿用既定术语，用规格描述规则。按影响核对接口、验收、待办和引用。仅改文档不更新代码验收结果。
- 中文简答，必要时用 ASCII 图。批次结束报告改动、验证和下一步，等下一批指令。

## 3 构建与验证

使用 uv 和 maturin，不用 pip 或手工复制扩展。动代码前实测基线，改后跑整批门禁。失败时先定位原因，不调参、换世界或伪造指标。全部通过才勾选任务。

```bash
uv sync --locked
uv run python tools/run_gates.py
uv run python tools/check_docs.py
uv run python research/loader/reproduce.py
```

分项排查用 `cargo test --locked --manifest-path kernel/Cargo.toml`、`uv sync --locked --reinstall-package ese-kernel`、`uv run pytest driver/ -q`。交付前按[干净副本验收](../tools/README.md#从-git-索引独立验收)重建。测试命令、环境、失败原因和实测结果只记入 [PLAN](PLAN.md)。
