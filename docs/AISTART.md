# AISTART.md — 接手本项目的唯一入口

新对话：**读 docs/AISTART.md**。本文只管入口、工作路径与纪律，不重抄设计或进度。

## 0 阅读顺序与权威

| 顺序 | 文件（均在 `docs/`） | 职责 |
|---|---|---|
| 1 | `AISTART.md` | 入口与纪律 |
| 2 | `design.md` | 对象、字段、流程、接口、断言的唯一设计权威 |
| 3 | `PLAN.md` | 施工任务与进度，唯一进度记录 |
| 4 | `CONTRACT.md` + `contract.yaml` | 实现契约与机器可读常量 |
| 5 | `SPEC.md` | 用户可见面 |
| 6 | `ACCEPTANCE.md` | 验收判据 |
| 按需 | `design-rationale.md` | 仅追问设计理由时读 |

冲突次序：`design.md` > `CONTRACT.md` + `contract.yaml` > 其余；已定规则直接查设计正文。
正式文档只有以上 8 份；设计规则在 `design.md` 中独立完整，不依赖历史版本或论证文件补全。
未被要求时不新建、恢复或读取其他设计文档；其他契约尚未同步时，不用它们反向修改设计。

## 1 项目位置

ESE 是经济模拟引擎；v2 按新设计重做，技术约束见 design Part 0。

```
kernel/   Rust 内核          driver/   Python 验收 test_batch*.py / test_step*.py
tools/    世界生成、门禁     worlds/   Rust 定义的 v2 世界文件
headup.png 项目梗图
archive/  旧件，只移不删；不作参考、不修 bug
```

历史内核、旧世界、旧文档、早期复用代码、日志和报告集中保存在 `archive/`。旧世界格式与新内核不兼容。

## 2 施工起点

- 当前批次、完成情况与实现范围只查 PLAN，不拿历史摘要代替进度，不把设计接口当成已实现能力。
- 设计讨论只依据设计与用户确认，不用代码现状反推设计；未获授权不看、不改代码。
- 获准施工后再核对实现与设计，动代码前实测起点；测试基线不在本文件重复保存。

## 3 构建与验证

全部走 **uv + maturin**，不用 pip、不手拷 dll。uv 管 Python 环境与依赖；maturin 经 uv 调用 cargo 构建扩展。
`kernel` 是根 `pyproject.toml` 的可编辑依赖；改 Rust 后须重装该扩展。

```bash
uv sync                                      # 首次或依赖变化
uv sync --reinstall-package ese-kernel        # Rust 改动后
uv run pytest driver/ -q                   # Python 验收
cargo test --manifest-path kernel/Cargo.toml  # Rust 单测
```

## 4 协作纪律

1. 举例不是规格；未定的内置类型、枚举、字段集、阶段边界不预设，`[开放]` / `[待确认]` / `[TODO]` 不擅自填。
2. 已定名称、记账、断言、技术栈照 design 使用；公式与索引键照用，不为巧合情形加参数、加分支或换算法。
3. 设计未说的地方先判断是否根本不需要；不为跑通而补机制。解释中出现 design 没有的名词，先停下来查。
4. 用户指出错误，沿问题追到底，不只改表面；不拿自造机制解释问题，不靠反复运行诊断猜原因。
5. 不为过门禁调参、改世界数据、造指标；先读代码推理。
6. 未被要求改的文档不动；改哪份、哪段先说明。design 写设计，CONTRACT 写契约，PLAN 写进度，不写第三份抄本。
7. 回答短、中文、不堆术语；需要图时用 ASCII，不用图片。

## 5 每批收尾

1. 跑 Rust 单测与 Python 验收；有失败就停，不靠调参救指标。
2. 整批全部通过，才在 PLAN 对应项打 `[x]`；未完成不打钩。
3. 汇报改动文件、验证结果、下一步，然后停下等下一批指令。
