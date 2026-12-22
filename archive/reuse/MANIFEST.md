# v2/reuse 零件清单

目录：`gates/` `replay/` `constants/` `experiment/`

只拆外围能力，不恢复旧 v2 设计。

| 零件 | 来源 | 保留 | 删除 |
|---|---|---|---|
| gates/gate_lib.py | v2/tools/run_gates.py | 每 tick 快照哈希、总指纹、换序遍历逐字节一致、失败即停 | 旧门禁编号、旧组名、旧指标表、旧世界、逐字段比较 |
| replay/log_lib.py | v2/tools/run_gates.py、v2/kernel/src/lib.rs | JSONL、日志默认关、开关不改结果、重放、改一笔、双放一致 | 9 列日志、事件码、压缩格式、经济口径 |
| constants/ground.json + loader.py | v2/docs/contract.yaml 的地基项 | ID 宽度、sink、i64、counter-based PRNG | money_unit、金额单位、事件码、经济含义 |
| experiment/rule_lib.py | v2/tools/run_gates.py | 同一世界、一次只改一处、多种子 | 旧世界、旧策略组、指标显著差异 |

不搬：排序兜底、旧策略、旧字段集、旧事件类型、旧账表、旧门禁阈值。
