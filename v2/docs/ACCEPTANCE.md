# ACCEPTANCE.md — 验证门禁

门禁是长时间自主执行的前提：agent 每个里程碑后自己跑门禁，并**失败即停**。它们不是给人看的评审步骤。ID 与 `spec.schema.yaml` 一致。

| ID | 门禁 | 自动判定方式 | 适用阶段 |
|---|---|---|---|
| A1 | spec 符合 schema | verifier：ref_resolution + type_check + enum_check；`spec_version` 常量 | 每份 spec |
| A2 | 一个假设 = 一行 | 2×2 样例间的 GNU diff `-/+` 计数：相邻组 = 2（一行被替换），对角组 = 4 | M0 |
| A3 | 单一世界 | 一次实验的所有组引用同一个 `world`；种子世界哈希一致 | M0、M4 |
| A4 | 守恒 | 每个事件后检查 5 条 L0 不变量；违例在造成它的事件上失败 | M1 起 |
| A5 | 重放确定性（日志开启时） | 同 seed 跑两次 → 事件流逐字节一致；do 算子注入可复现 | M1 起 |
| A6 | 2×2 可区分 | 至少一个指标出现显著组间差异，不是四组全等 | M1 |
| A7 | 自定义函数已标注 | 任何 `custom_unverified` 层在报告中如实标注；附多 seed + 重放 | M2 起 |
| A8 | 因果链（日志开启时） | 报告能归因一条槽间耦合路径；trace 可回放任意 tick | M3 |
| A9 | 日志开关与规模档位 | `experiment.logging` 默认 false：关闭时同 seed 的状态快照与指标逐字节一致（日志正交于过程）、不产生日志文件、报告标注"不可重放 / 无因果链"；开启时日志为列式 + 定点整数（禁止对象 / JSON 序列化）；对比档 10 万实体一次 200 tick 在可接受时间内完成，阈值由 M1 定 | M1、M3 |

实现契约清单（账本 schema、日志格式等 8 项）见 `PLAN.md`，由 M1 定后写回 `docs/`。

## A2 测量口径

`diff --old-line-format='-%L' --new-line-format='+%L' --unchanged-line-format=''` 把"替换一行"计为 2（一条 `-`、一条 `+`）。所以"改 1 行"读数为 2。

设计阶段在 `specs/2x2/` 实测：

```
price_selfish -> price_fair      : 2   (ethic_family)
price_selfish -> ration_selfish  : 2   (mechanism_matching)
price_fair    -> ration_fair     : 2   (mechanism_matching)
ration_selfish-> ration_fair     : 2   (ethic_family)
price_selfish -> ration_fair     : 4   (对角，两个字段)
```

## 架构判据

不看代码行数，看两个度量：
1. **diff 行数** —— 换一个伦理 / 机制 / 政策假设要改几行。
2. **概念数** —— 用户跑一次对比必须理解几个概念。

五层方案是类比既有实践得出的合理设计，不是已证明的最优；这两个度量是比较备选方案的方式。

## 指标集（L3 输出）

超出 v1 的 8 字段快照：总产出、成交量、实际消费、价格水平、破产数、违约率、福利/效用、gini，加上金融指标（信贷总量、杠杆率、货币乘数、挤兑次数）。不要 `inventory * delivery_lag` 这类占位估值。
