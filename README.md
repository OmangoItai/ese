# ESE

入口：`v2/docs/AISTART.md`（开工顺序、铁律、当前状态）。
设计权威：`v2/docs/design.md`。
进度：`v2/docs/PLAN.md`。

```bash
uv sync                       # 装依赖并编译内核扩展
uv run pytest v2/driver/ -q   # Python 验收测试
cd v2/kernel && cargo test    # Rust 单元测试
```
