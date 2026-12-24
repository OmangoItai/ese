# ESE 经济模拟引擎

[接手指南](docs/AISTART.md) · [内核设计](docs/design/design.md) · [施工与验收记录](docs/PLAN.md)

在项目根目录执行以下命令。需要 Python 3.12 或更高版本、uv 和 Rust 工具链。

```bash
uv sync
uv run python tools/gen_world.py
uv run python tools/run_gates.py
```

生成器默认写入 `worlds/dev_world.bin`。验收脚本运行 Rust 单测、重建扩展并执行 Python 验收。

单独运行测试时，修改 Rust 后先重建扩展。

```bash
cargo test --manifest-path kernel/Cargo.toml
uv sync --reinstall-package ese-kernel
uv run pytest driver/ -q
```
