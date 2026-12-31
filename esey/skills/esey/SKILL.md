---
name: esey
description: 用 esey 和 ESE Loader 建立经济模拟实验、修改策略、运行对照，并从成交报告与资产流水核对结果。适用于蛛网、拍卖、预算、政策及分配实验。
---

# esey 实验

从[快速入门](../../docs/quickstart.md)确认支持范围。在仓库根目录执行 `uv sync --locked --extra esey`，已装好时直接用工作区 Python。用 uv 运行脚本须带 `uv run --locked --extra esey`。Windows 逐条用 `python tools/limited_run.py` 包装安装、运行和验证命令。

## 做可复算的对照

- 用 `ese.loader.World` 声明共同初态。只卖库存的企业用 `products=[]` 和 `stock`。世界种子与运行种子分开指定。每组建独立的 `esey.Experiment`，按[挂载规则](../../docs/syntax.md#实验与策略挂载)复用策略，只改目标假设。
- 主体用 `@x.decide`，共同决策按主体 ID 升序。区分[调用间隔](../../docs/syntax.md#调用间隔)、预约执行轮和[挂单有效期](../../docs/syntax.md#挂单过期与指定交易对手)。把经济规则放在策略里，用 `run` 完成调度。
- 市场用 `@x.market` 和 `orders.goods.match()`。自定义撮合返回两张原单及成交条款，跨调用读取 `remaining`。自定义分配用 `mode="central"` 和 `@x.allocate`，由策略决定何时清空申报。

## 核对实际结果

- 用 `reports=True` 或报告路径记录每轮明细，交货另开 `log`。按 `report.tick` 查 `report.accepted` 的量价和 `due_at`。查单轮用 `result.deliveries(商品, tick=轮次)`，统计多轮时只遍历一次 `result.deliveries(商品)`，按 `tick` 汇总 `qty`，见[茶杯订单](../../examples/expiry.py)。
- 按厂拆分时从 `moves(good=..., kind="t2_fill")` 的 `src[0]` 取卖方，从交货的 `dst[0]` 取收货方，见[两厂供货](../../examples/suppliers.py)。
- [暂停检查](../../docs/quickstart.md#暂停时能看到哪些记录)用 `@x.ese` 在业务前请求，`x.resume()` 返回本场累计结果。保留旧结果再读，避免重复累计。文件报告与流水分开写，读取时保留原文件。
- 给出输入、运行命令、唯一改动、两组结果和差值，注明实测的运行方式。失败时保留原始诊断，按[定位示例](../../docs/quickstart.md#定位失败与当前边界)检查。原生构建失败时向用户报告位置和原因，不自动改用热替换。
