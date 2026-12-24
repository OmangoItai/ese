# AISTART.md — 接手本项目的唯一入口

新对话：**读 docs/AISTART.md**。本文只管入口、工作路径与纪律，不重抄设计或进度。

## 0 阅读顺序与权威

| 顺序 | 文件（均在 `docs/`） | 职责 |
|---|---|---|
| 1 | `AISTART.md` | 入口与纪律 |
| 2 | `design.md` | 对象、字段、流程、接口、断言的唯一设计权威 |
| 3 | `PLAN.md` | 施工任务与进度，唯一进度记录 |
| 4 | `CONTRACT.md` + `contract.yaml` | 实现契约与机器可读规则 |
| 5 | `SPEC.md` | 用户可见面 |
| 6 | `ACCEPTANCE.md` | 验收判据 |
| 按需 | [loader.md](loader.md) | Loader 目标架构、构建、导出和加载 |
| 按需 | [loader-schema.md](loader-schema.md) | Python 接口、数据结构、模板和产业契约 |
| 按需 | [loader-numerics.md](loader-numerics.md) | 分布、家庭生成、随机流和定点转换 |
| 按需 | [loader-acceptance.md](loader-acceptance.md) | Loader M0–M3 交付门槛与验证矩阵 |
| 按需 | `design-rationale.md` | 仅追问设计理由时读 |

冲突次序：`design.md` > `CONTRACT.md` + `contract.yaml` > 其余；已定规则直接查设计正文。
上表列出正式文档。内核规则在 `design.md` 中独立完整。涉及 Loader 时从 `loader.md` 进入，按任务选读分篇。
未被要求时不新建、恢复或读取其他设计文档；其他契约尚未同步时，不用它们反向修改设计。

## 1 项目位置

ESE 是经济模拟引擎。技术约束见 [design.md](design.md) Part 0。

```
kernel/   Rust 内核          driver/   Python 验收 test_*.py
tools/    世界生成、门禁     worlds/   Rust 内核定义的世界文件
headup.png 项目梗图
```

## 2 施工起点

- 先查 [PLAN 当前待办](PLAN.md#当前待办)。区分已定任务和待确认规则。原批次及折叠区的勾选和测试数只对应当时版本。
- 设计讨论只依据设计与用户确认，不用代码现状反推设计；未获授权不看、不改代码。
- 获准施工后再核对实现与设计，动代码前实测起点；测试基线不在本文件重复保存。

## 3 构建与验证

全部走 **uv + maturin**，不用 pip、不手拷 dll。uv 管 Python 环境与依赖；maturin 经 uv 调用 cargo 构建扩展。
`kernel` 是根 `pyproject.toml` 的可编辑依赖；改 Rust 后须重装该扩展。

```bash
uv sync                                      # 首次或依赖变化
uv sync --reinstall-package ese-kernel        # Rust 改动后
uv run python tools/run_gates.py              # 每批门禁
uv run pytest driver/ -q                   # Python 验收
cargo test --manifest-path kernel/Cargo.toml  # Rust 单测
```

## 4 协作纪律

1. 举例不是规格；未定的内置类型、枚举、字段集、阶段边界不预设，`[待确认]` / `[TODO]` 不擅自填。
2. 已定名称、记账、断言、技术栈照 design 使用；公式与索引键照用，不为巧合情形加参数、加分支或换算法。
3. 设计未说的地方先判断是否根本不需要；不为跑通而补机制。解释中出现 design 没有的名词，先停下来查。
4. 用户指出错误，沿问题追到底，不只改表面；不拿自造机制解释问题，不靠反复运行诊断猜原因。
5. 不为过门禁调参、改世界数据、造指标；先读代码推理。
6. 未被要求改的文档不动；改哪份、哪段先说明。design 写设计，CONTRACT 写契约，PLAN 写进度，不写第三份抄本。
7. 回答短、中文、不堆术语；需要图时用 ASCII，不用图片。

## 5 文档同步

设计变化后按影响范围核对用户接口、实现契约及 YAML、验收场景和待办。设计理由只解释取舍。检查章节链接、YAML 唯一键、入口集合、tick 顺序和未定项。仅改文档不更新代码验收结果。

## 6 施工批次收尾

1. 跑 Rust 单测与 Python 验收；有失败就停，不靠调参救指标。
2. 整批全部通过，才在 PLAN 对应项打 `[x]`；未完成不打钩。
3. 汇报改动文件、验证结果、下一步，然后停下等下一批指令。
