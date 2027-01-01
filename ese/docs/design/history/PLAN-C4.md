# C4 全量联调记录

本页保留首次完成 C4 时的版本和测量值。审计发现的静态诊断与开工记录差异已修复，最新门禁为 Rust 121、Python 1256 项通过，见[复审记录](PLAN-AUDIT.md#复验命令与实测)和[修复后的双平台实测](PLAN-AUDIT.md#修复后双平台实测)。

[施工任务单](../../PLAN.md#当前待办)记录结论。这里按本版验收表的行号索引实测证据。以 8851318 为底，加入 M3 和 C4 的文件。共享工作区另有 Loader 后续开发，固定副本不引入 M4–M8。版本为 ese_kernel 0.2.0、世界 v9、生成器 v1，Windows 11 与 Debian 12 x86_64、Python 3.12.11、rustc 1.87.0。

固定副本为 `build/c4-platform-8851318`。对 8851318 在 driver、ese、kernel、tools 下的源文件、pyproject.toml 和 uv.lock 加本批新增文件共 190 份，按相对路径排序，CRLF 统一为 LF，逐文件记录 SHA-256、两个空格、路径和换行。清单 SHA-256 为 `8866031b48a0de9f44e3c0e8b6b56408cc84d46c31b7cec253f4acc3e90425bf`。工作区的 `bridge.rs` 此后仅用 rustfmt 调整换行和缩进，去除空白比对相同。重新编译原生并行用例，指纹未变。

## 四种组合与复跑

| 验证 | hot × `market` | compiled × `market` | hot × `allocate` | compiled × `allocate` |
|---|---|---|---|---|
| 主体域、挂撤单、定价和定息 | Python 策略 | 原生策略 | 跳过主体和撮合 | 跳过主体和撮合 |
| 全局计划写入 | 禁止 | 禁止 | Python allocate | 原生 allocate |
| 五队列、银行和政府、行情与全局信息、守恒、回滚 | 热替换 | 原生 | 热替换 | 原生 |
| 内核模式切换和恢复 | 切至 `allocate` 再切回 | 切至 `allocate` 再切回 | 切至 `market` 再切回 | 切至 `market` 再切回 |
| 策略代码变化 | 轮界挂载 | 重新构建再加载 | 轮界挂载 | 重新构建再加载 |
| 资产流水、违约、破产、实验 | Python 驱动 | 原生报告 | Python 驱动 | 原生报告 |

- [四组合测试](../../../tests/native/test_c4.py)以同一份策略源码和同一世界启动两种运行方式。按同一内核模式逐轮比较。种子 42，窗口 7，两个通道各加 5% 噪声。第 30 轮有四笔在途、生产任务、欠款、已破产主体和未来指令。比较连续 100 轮与第 2、4、7、9、30 轮存档恢复后的全部快照摘要、逐轮报告和终态字节。交叉读档，并核对未执行一轮时重新存档的字节。另验第 31 轮修改计划后交付排序失败，两次重试均不污染原档和日志。
- [并行同步点](../../../kernel/src/runtime/tests.rs)在共享内核中用受控等待验证直接前驱，比较串行和两种强制完成顺序。包含逐轮完整存档和 TickReport、业务随机序号、ID、流水及第 31 轮失败。执行方式无关的分支由扩展内核与原生内核分别运行。主体并发另见 [Python 并发测试](../../../tests/driver/test_parallel.py)。
- [业务](../../../tests/native/test_c4_business.py)检查拆借、发薪、税率、生产、裁员与持续清算。[交付](../../../tests/native/test_c4_delivery.py)核对同轮两批多笔的顺序和回滚。[原生流水](../../../tests/native/test_native_logs.py)与 Python 交叉检查七列、用户 kind、已有前缀、两次回放、独立违约事件、文件别名与暂停。固定两个种子 42、91 并只换 admit 函数，核对两端摘要和准入分歧。
- 首次业务专项收集时 Fill 导入位置错误。原生破产报告测试初版尝试在破产后提交新销售，被正确拒绝。改为破产前预约，复核退出时取消。手册的首节、小型社会和两种实验示例均已执行。
- [原生并行同步](../../../../tools/checks/check_c4_parallel.py)以临时 Rust 依赖在 P2 等待两个决策域和政府均到达，分别让主体 3 或 5 所在域先通过。第 2 轮旧交付为 0、1，新交付为 4–8，旧计划、直接指令、市场撮合的执行价格依次为 1、3、2、4、6。两次报告和存档相同，指纹为 `8ad180bbd3f76e97ad71e38be193d11c0e76195b094531f35a4eb1eb8ac800d9`。计时仅用于防止测试死锁。
- 对照反例时，复制买单全部字段后仍能在原生端试算并成交。原因是序列化抹去了对象类型，已在 `bridge.rs` 序列化前检查原始视图。另修复原生 `Fill` 收到辅助函数传入的动态 `None` 时误传可选字段的问题，三种挂单均可按同一策略成交和撤销订单剩余量。商品目录的列表差异见 §1 补验。
- 测试首稿将目标为当前内核模式的切换请求误判为提交后当轮即可丢弃。按内核 §3.2，该请求需保留至下轮 P0 检查冲突。改为核对当轮信号、下轮不清排程且调用轮次不变。编译用例的列表推导改用受支持的逐项比较。实验初稿因函数源码选错被拒绝，修正测试使每个对照组只改变 `admit`。
- 原生 `--control-stdin` 另用运行中的进程连续写入两次 `interrupt`，核对同一轮只暂停一次，加载存档后可继续。
- 第 131、132、139 行补验。用 `test_scopes.world()` 在原生程序中按两种内核模式各跑 10 轮。第 11 轮第二个宏中把家庭 3、4 的现金从 30、40 改成 29、41，企业 6 的开工倍数从 1 改成 3，修改公告、已发布的现金和成交额。暂停档位置为 (10, 11, 2)。恢复从第三个宏继续，核对现金读数 202、成交额 99 和产出 3。第 12 轮终止档位置 (11, 12, 4)，恢复后完成第 12 轮。另重建第三个宏，令生产写回溢出，轮末原档和中断档均不变，无失败输出。
- 第 117 行补验。运输期按商品固定。除同轮两种交付外，仅将同一商品 2 的运输期分别设为 0 和 2，在两个固定世界各跑四组合。第 1、2 轮均为 3 件、单价 25，税率从 1/10 改为 1/5，税额为 8 和 15。两次分别在第 1、2 轮或第 3、4 轮交付。政府、卖家、买家期末现金均为 23、127、0，在途清空。两端逐轮存档字节相同。

```powershell
uv run python -B tools/check_c4_parallel.py
uv run python tools/run_gates.py
cargo test --locked --offline --manifest-path ese/native/Cargo.toml --target-dir build/native-test
cargo test --locked --offline --release --manifest-path kernel/Cargo.toml --target-dir build/verify-release --lib
cargo test --locked --offline --release --manifest-path kernel/Cargo.toml --target-dir build/verify-release --lib runtime::schedule::tests::benchmark_schedule -- --ignored --exact --nocapture
uv run python tools/bench_loader.py --case fixed
uv run python tools/bench_loader.py --case small
uv run python tools/bench_loader.py --case generated --chunk 1
uv run python tools/bench_loader.py --case generated --chunk 7
uv run python tools/bench_loader.py --case generated --chunk 10000
uv run python tools/bench_loader.py --case sparse
uv run --no-project --with gmpy2==2.3.2 python tools/check_loader_math.py
uv run python -B tools/check_compiler_numeric.py --linux docker
```

## Loader

[验收 §7.1–7.3](../loader/loader-acceptance.md)。所有模板和加载测试均在运行策略前完成，复用同一初始世界格式。表中测试文件省去 `driver/test_loader` 前缀。Python 实现在 `ese/loader`，Rust 实现在 `kernel/src/loader`。

| 行 | 批次与条款 | 实现 | 验证入口 |
|---|---|---|---|
| 11、32、54 | M0 复用、失效、旧结果与原子修改 | `__init__.py`、plan.py | .py manual_direct_file_snapshot_equivalence、_plan.py override_replaces_entire_stock_and_failed_change_is_atomic、_rules.py failed_override_keeps_bounds_cache_and_revision |
| 33 | M0 三层表示、DTO、失败无发布 | plan.py、plan/validate.rs、plan/expand.rs | .py native_schema_and_preflight_limits、_plan.py snapshot_input_and_foreign_references、_generation.py typed_native_rules_invalid_candidates_and_workspace |
| 34–35 | M0 机构、ID、价格 | plan.py、plan.rs、kernel/src/world.rs | _plan.py symbol_resolution_and_stable_id_order、_offline.py sparse_catalogue_and_labels_keep_id_high_water_marks、test_world.py、test_information.py |
| 36 | M0 显式数值 | rules.py、plan/decimal.rs、plan/arithmetic.rs | _plan.py invalid_static_values、decimal_input_representation、Rust decimal_rounds_once_and_preserves_population |
| 37 | M0 百户人口与存款 | plan/expand.rs | .py empty_and_manual_hundred_households |
| 38–39 | M0 资源阈值、预检、覆盖与文件故障 | resource.rs、files.rs、kernel/src/world.rs | .py thresholds_per_operation、overwrite_and_source_aliases、Rust failed_write_never_replaces_or_leaks、locked_destination_preserves_old_bytes_until_atomic_replace |
| 12、40、55 | M1 批次、变量、切片、截取、连续数值 | rules.py、plan/program.rs、plan/rule.rs、continuous/ | _rules.py、_generation.py、Rust plan::tests、continuous::tests、reference::mpfr |
| 41 | M1 流隔离、块长与向量 | random.rs、continuous.rs | _generation.py wage_stream_matches_golden_vectors、chunk_bytes_independent_of_preview_and_validation、Rust philox_and_encoding_vectors、rejection_and_shuffle_vectors |
| 42 | M1 稀疏规模 | plan/dimensions.rs、plan/expand.rs | bench_loader.py sparse、_generation.py interval_estimate_changes_with_selected_products_not_candidate_count |
| 13、43、56 | M2 版本、继承、名册和随机别名 | templates.py、roster.py | _templates.py、_roster.py、_template_streams.py |
| 44 | M2 加载后编辑与追加 | offline.py、edit.rs | _offline.py append_edit_and_resave_do_not_touch_original_world、failed_changes_are_atomic_and_aliases_protected |
| 14、45、57 | M3 产业分配、来源与缺失 | industry.py、industry_checks.py、statistics.rs | _industry.py、_industry_checks.py、_rules.py replacing_industry_rebinds_inherited_sample_without_changing_k |
| 46 | M3 正式小型社会及延迟对照 | small.py、industry_checks.py | _small.py initial_records_and_cycle_accounts、six_cycles_balance_sources_capacity_inventory_and_labor、delayed_wheat_blocks_second_start_without_changing_period_totals |
| 47 | M3 预览隔离与上界 | preview.py、plan/preview.rs | _preview.py、_small.py preview_paths_and_aliases_preserve_formal_results、skipping_preview_still_checks_resources |
| 48 | 共用资源、跨平台确定性 | tools/bench_loader.py | 下列双平台记录 |

### 双平台实测

Windows 与 Linux 各通过 162 项 Loader Python 验收。Rust `loader::` 各 22、21 项，差额是 Windows 独有的文件占用测试。MPFR 4.2.2 独立对照 7,168 项。各用相同版本的 release 扩展，旧版与新版交替比对时共用同一份内核。下表列构建、导出、加载、启动并执行一轮的毫秒数，fixed 和 small 为各 7 次中位数，generated 为块长 1。峰值为进程启动后相对测量起点的累计增量，0 表示未刷新进程峰值。

| 场景 | Windows | Linux | Windows 加载后 / 运行后最大增量 B | Linux 加载后 / 运行后最大增量 B |
|---|---|---|---|---|
| fixed | 14.127 / 9.242 / 30.969 / 25.792 | 10.955 / 32.685 / 17.536 / 26.210 | 7,770,112 / 13,721,600 | 7,753,728 / 14,606,336 |
| small | 0.875 / 5.306 / 3.712 / 0.940 | 0.903 / 15.271 / 1.087 / 0.807 | 462,848 / 929,792 | 0 / 0 |
| generated | 58.084 / 4.279 / 16.586 / 11.047 | 43.133 / 40.027 / 5.863 / 19.039 | 1,826,816 / 5,349,376 | 2,568,192 / 5,910,528 |

- 三组加载与运行的上界依次为 32,663,264 / 76,942,176、16,814,382 / 50,357,216、24,613,600 / 57,144,096 B。文件大小与上界分别为 774,285 / 2,359,784、671 / 4,472、197,260 / 799,792 B。fixed、small 各 14 份、generated 两平台三种块长共 6 份，同组文件逐字节一致。另验初始世界、离线编辑追加、CSV 名册、随机规则及工资库存预览五份输出跨平台相同。
- sparse 用 100 万家企业、4,096 种商品、每家 3 种库存。两平台 K=3,000,000，指纹均为 `fnv1a64:d6ac16b8dbe57c03`。Windows 3.523 s、548,433,920 B，Linux 6.236 s、418,869,248 B，内存上界 4,012,665,343 B，编码 138,216,226 / 652,920,160 B。
- 多个阶段相对 M0 单次基线慢逾 15%，当时有 8 个 rustc 并发。固定场景不变，Windows 用 8851318 和本版各 20 个进程交替，对应中位数为 9.916 / 9.575 / 28.415 / 24.759 与 10.349 / 9.737 / 28.449 / 24.185 ms，全部文件 SHA-256 一致。各次启动前有 5–26 个 rustc，差异在 −2.3% 至 +4.4%。结合 M3 的 Linux 同核交替对照与文件刷新耗时，未观察到由模板引入的稳定回归。绝对耗时受并行负载影响，不能作为空闲机器的吞吐承诺。

## 编译验收

[编译验收全表](../compiler/compiler-acceptance.md)。编译器实现在 `ese/compiler`，原生宿主实现在 `ese/native`，测试列的文件名省去 `driver/test_` 和 `.py`。

| 行 | 批次和条款 | 实现 | 测试用例 |
|---|---|---|---|
| 9–10 | C0 四种配置、构建 | `__init__.py` validate_config、generate_project、build_project | compiler config_independent、config_required、ordinary_rust_program |
| 11 | C0 单域热替换 | driver/tick_runner.py mount、kernel/src/runtime/snapshot.rs | public_switch、switching、intervals |
| 12–13 | C0 语法、推断、定位 | translate.py | compiler build_rejects_before_cargo、error_location_matches_original_source、ordinary_rust_program |
| 14–15 | C1 原生执行、动态名单 | adapter.py、bridge.rs、src/policy.rs | native execute 关闭 Python 路径、exit_rebinds_runtime_subjects_and_hot_snapshot_round_trip |
| 16 | C4 选择与入口 | 共用 runtime 和两条策略通道 | c4、c4_business、native_information、native_liquidation |
| 22–23 | C2 Rust 和 C/C++ 映射 | extensions.py、extensions.rs | extensions native_build_and_execute、real_signature_mismatch、link_prebuilt_archive_and_check_header、status_error_rolls_back_scheduled_edits |
| 24–25 | C3 数值库、异常、位置 | numeric.py、numeric.rs | numeric shapes_types_indexing_and_products、runtime_failure_reports_source、unsupported_signatures_fail_at_build、numeric_strategy_commit_and_rollback |
| 26–27 | C3 求解与广播 | numeric.rs | numeric io_broadcast_and_reductions、exact_fixed_against_binary_fraction |
| 28 | C3 主元与奇异矩阵 | numeric.rs、tools/check_compiler_numeric.py | numeric scipy_numpy_pivot_and_matrix_rhs、四组逐位对照 |
| 34 | 14c 挂载与卸载宏 | driver/control.py、driver/tick_runner.py | control macros_hot_replacement_is_atomic_and_next_tick_only |
| 35 | C1 暂停、恢复、终止 | src/control.rs、bridge.rs | native control_cursor_log_and_rebuild_with_different_strategy、native_logs 空账格零轮、Rust switch_then_manual_pause_then_conditional_breakpoint |
| 36 | C1 内核模式切换与冲突 | src/control.rs、src/policy.rs | native both_modes_share_one_binary_and_switch_exactly_once、failed_switch_missing_entry_and_corrupt_snapshot |
| 37–38 | C1 宏序号、重建、跨方式恢复 | src/control.rs、kernel/src/runtime/snapshot.rs | native control_cursor_log_and_rebuild_with_different_strategy、rebuild_reschedules_only_changed_domains_and_keeps_unconsumed_rows、exit_rebinds_runtime_subjects_and_hot_snapshot_round_trip |
| 39 | C4 固定种子连续运行与续跑 | src/report.rs、driver/ese_driver.py、experiment.py | c4 hundred_ticks_and_cross_runtime_restore、switch_both_ways_without_consuming_future_work_twice、admission_experiment |

Windows 和 Debian 12 分别按优化级别 0 和 3 运行数值对照，四组各 44 行、109 个 f64、22 个 i64，SHA-256 均为 `9e2f078377aeab01c9d6be17b76f0379fcd75bafa608fe16ec8555cf7570342c`。

## 全局验收 §1–4

按[全局验收表](../ACCEPTANCE.md)的行号列出 57 个场景。范围取所列用例的并集。构建前校验和共享内核测试单独列出。

用例名按 `world.required_field` 对应 `driver/test_world.py::test_required_field` 缩写，省略参数化后缀。仅作证据索引，门禁结果另见 PLAN。

| 行 | 证据范围 | 用例 | 备注 |
|---|---|---|---|
| 13 | 共用构建入口 | `world.required_field`、`world.explicit_enterprise_wage_required`、`world.recipe_requires_explicit_workers` | 必填字段逐项删除，零税率由常规样例覆盖。 |
| 14 | 共用构建入口 | `world.invalid_world`、`goods.money_id_rejected_in_catalogue`、`goods.old_world_file_rejected` | 保留 ID、机构、未登记原料、无配方、发薪周期及旧格式。 |
| 15 | 共用构建入口 | `world.entity_registry_required_in_direct_and_file_worlds`、`world.invalid_world` | 直接构造和篡改编码后加载均拒绝。 |
| 16 | 四组合 | `loader.manual_direct_file_snapshot_equivalence`、`business.household_capacity_and_deposits_survive_resume`、`world.invalid_world`、`c4_world.catalogue_initial_publications_and_defaults` | 精度 2。人口、存款、四组合重载核对见本节补验。 |
| 17 | 四组合 | `goods.labels_sorted_unique`、`goods.reverse_lookup_sorted_and_complete`、`goods.query_is_pure_read`、`channels.public_channels_across_ticks_and_restore`、`c4_world.catalogue_initial_publications_and_defaults` | 稀疏目录双向查询，保留 ID、同名标签隔离及修改副本重读。 |
| 18 | 四组合 | `business.cash_seller_splits_across_buyers`、`business.loan_overflow_is_atomic`、`world.round_gross_and_tax_independently`、`world.fixed_point_wide_product_and_audit`、`world.counter_overflow_rolls_back`、`c4_world.interest_half_even_workers_and_batches`、`c4_world.overflow_preserves_start_and_logs` | 本息 10010，两种精度的取偶、四类溢出和回滚。 |
| 19 | 四组合 | `information.startup_prices_nulls_empty_market_and_default_period`、`native_information.native_window_and_restore`、`c4_world.catalogue_initial_publications_and_defaults` | 直接与文件启动、首报价及其余字段全部核空。 |
| 20 | 四组合 | `information.startup_prices_nulls_empty_market_and_default_period`、`native_information.native_window_and_restore`、`c4_world.catalogue_initial_publications_and_defaults`、`c4_world.invalid_options_never_start` | 默认与显式 1，0 拒绝。 |
| 21 | 四组合 | `information_noise.zero_noise_is_default`、`information_noise.invalid_noise_keeps_world_unchanged`、`information_noise.noise_isolation_window_reuse_and_recovery`、`native_information.native_noise_options_and_replay`、`c4_world.invalid_options_never_start` | 两个通道分别检查负数、超 1 和超精度。 |
| 22 | 四组合 | `global_information.initial_state_and_capacity`、`native_information.native_window_and_restore`、`c4.hundred_ticks_and_cross_runtime_restore`、`c4_world.catalogue_initial_publications_and_defaults` | 首轮 gi 的人口、余额、库存、资格及产能。 |
| 23 | 四组合 | `global_information.details_aggregates_noisy_incremental_reuse_and_checkpoints`、`native_information.native_noise_options_and_replay`、`native_information.native_window_and_restore`、`c4.hundred_ticks_and_cross_runtime_restore`、`c4_world.independent_windows_noise_and_restore` | 同文件多种窗口与噪声。源文件不变，原档另存及续跑等价。 |
| 31 | hot、compiled 均用 `market` | `scopes.each_once_and_entity_override`、`native.rebuild_reschedules_only_changed_domains_and_keeps_unconsumed_rows`、`c4_plans.effective_label_priority_and_explicit_override` | 双路径核对三户各调、三户合调、指定一户后其余两户合调及独立下次轮次。 |
| 32 | hot、compiled 均用 `market`，另验编译静态检查 | `scopes.only_matched_labels_count_and_one_mount_cannot_tie_itself`、`scopes.tie_is_a_mount_error_before_any_call_and_replacement_is_atomic`、`subject_plan.subjects_follow_live_scope_after_clearing`、`compiler.priorities_preserve_integer_order_and_ties`、`c4_plans.effective_label_priority_and_explicit_override`、`c4_plans.tied_mount_and_unresolved_label` | 双路径验证不同优先级命中、同一挂载重复命中和并列启动失败，hot `market` 与编译静态检查拒绝无法解析的文本名。 |
| 33 | hot、compiled 均用 `market` | `subject_plan.subjects_follow_live_scope_after_clearing`、`native.exit_rebinds_runtime_subjects_and_hot_snapshot_round_trip`、`c4.hundred_ticks_and_cross_runtime_restore`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery` | 双路径核对 each、once、专属、排序和成员隔离。compiled `market` 另按退出后的 once 名单执行。 |
| 34 | hot、compiled 均用 `market` | `subject_plan.nested_decisions_restore_subjects_and_isolate_drafts`、`channels.overlapping_worlds_do_not_share_channels`、`parallel.parallel_decisions_isolate_plans_and_merge_after_clearing`、`native_information.native_decision_cannot_read_global`、`c4_plans.final_edit_fails_before_admission` | 双路径拒绝跨域读写和账格写入，hot `market` 另验证并行、跨世界与未提交修改隔离。 |
| 35 | hot 两种内核模式、四组合 | `intervals.day_one_schedules_two_and_three_next_call_at_31`、`intervals.invalid_interval_rolls_back_and_retries_at_same_tick`、`intervals.empty_submission_reschedules_from_current_tick_and_rejects_past`、`c4.hundred_ticks_and_cross_runtime_restore` | hot 下按两种内核模式核对逐轮入口和非法间隔，四组合覆盖 31 轮编辑。 |
| 36 | hot、compiled 均用 `market` | `subject_plan.production_filters_preserve_order_and_delete_only_this_queue_tick_and_scope`、`plan.plan_cannot_touch_in_progress_or_completed_tasks`、`native.exit_rebinds_runtime_subjects_and_hot_snapshot_round_trip`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery`、`c4_plans.final_edit_fails_before_admission` | 双路径核对精确筛选、追加与更新顺序、删除和空操作计数、查询只读及在制排除。 |
| 37 | hot、compiled 均用 `market` | `subject_plan.production_filters_preserve_order_and_delete_only_this_queue_tick_and_scope`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery` | 双路径核对无条件 delete()、ticks()、当前轮次、同轮另一域和裁员队列不变。 |
| 38 | hot、compiled 均用 `market`，另验编译静态检查 | `subject_plan.invalid_final_edit_rolls_back_before_admission`、`intervals.empty_submission_reschedules_from_current_tick_and_rejects_past`、`compiler.validate_static_plan_contract`、`c4_plans.final_edit_fails_before_admission` | 双路径动态越域与缺现金期限均在银行回调前失败，连续两次快照、日志无变化，另覆盖编译静态校验。 |
| 39 | hot、compiled 均用 `market` | `subject_plan.delete_requests_before_registration_then_cancel_only_unfilled_quantity`、`subject_plan.invalid_final_edit_rolls_back_before_admission`、`scopes.cancel_does_not_disclose_whether_another_scope_has_an_order`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery`、`c4_plans.final_edit_fails_before_admission` | 双路径三类预约删除且不分配 ID，部分成交仅撤销订单剩余量，非法字段、错户及跨域分别回滚。 |
| 40 | hot、compiled 均用 `market`，另验共用 Rust | `subject_plan.old_then_scope_then_market_fifo_ignores_completion_and_mount_order`、`parallel.parallel_decisions_isolate_plans_and_merge_after_clearing`、`execution.sources_and_fifo_with_old_schedule_direct_and_market`、`tools/check_c4_parallel.py` | 同一轮用同步点交换两个决策分支的顺序。直接计划、旧单与撮合的 FIFO 顺序不变。 |
| 41 | 四组合 | `macros_view.seven_entries_use_stage_snapshots_and_call_local_handles`、`native.market_views_and_bank_execute_user_fills`、`native_liquidation.native_liquidation_and_restore` | 两种内核模式下，hot 逐项检查七入口权限，compiled 分散校验 market、admit、allocate。 |
| 42 | 四组合 | `global_information.all_callbacks_see_prior_publication_across_switch_and_late_rollback`、`native_information.native_window_and_restore`、`native_information.native_decision_cannot_read_global` | 两种内核模式下，hot 查七入口同版本，compiled 查已发布值和 gi 越权。 |
| 43 | hot、compiled 均用 `allocate` | `liquidation.allocate_cannot_modify_bank_auction`、`native_liquidation.native_liquidation_and_restore` | `allocate` 模式下，hot 检查 update、delete、捕获异常仍回滚，compiled 检查 delete。 |
| 51 | hot、compiled 均用 `market` | `market.required_market_at_start_restore_and_failed_replacement`、`market.binding_rejects_missing_entry_even_without_driver`、`quotes.quote_exception_is_not_replaced_by_default`、`native.failed_switch_missing_entry_and_corrupt_snapshot` | hot `market` 包含启动、恢复、热替换及异常。原生有缺入口恢复。 |
| 52 | hot、compiled 均用 `market`，另验编译静态检查 | `tick.invalid_market_request_is_atomic`、`business.cash_duration_required`、`business.goods_duration_is_kernel_owned`、`business.labor_listing_uses_wage_and_ignores_duration`、`business.business_order_views`、`compiler.validate_static_plan_contract`、`c4_business.lending_splits_term_limits_and_expiry` | 非法提交和挂单视图细节以 hot `market` 为主，两条路径核对贷款期限与过期。 |
| 53 | hot、compiled 均用 `market` | `market.expired_cancelled_new_and_live_orders_only`、`tick.expiry_before_decision`、`tick.all_cancellations_before_new_listings`、`plan.three_listing_types_remain_separate_and_keep_submission_order`、`native.market_views_and_bank_execute_user_fills` | `market` 模式下，hot 连同空组和顺序一起查，compiled 查商品视图与撮合。 |
| 54 | hot、compiled 均用 `market` | `subject_plan.delete_requests_before_registration_then_cancel_only_unfilled_quantity`、`market.direct_trade_keeps_priority_and_does_not_enter_market`、`macros_view.seven_entries_use_stage_snapshots_and_call_local_handles`、`c4_business.lending_splits_term_limits_and_expiry`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery` | 双路径查预约无 ID、登记后主体和宏观可见、部分成交后仅撤销订单剩余量。直接安排与越权另见 hot `market`。 |
| 55 | hot、compiled 均用 `market` | `market.invalid_last_fill_never_reaches_admission_and_retry_reuses_ids`、`market.source_and_running_totals`、`market.cash_requires_entire_principal_term_and_rate_intersection`、`market.only_requested_fills_in_user_order_no_repricing_or_reservations`、`c4_market.atomic_rejection`、`c4_market.equal_quantities_rejected_middle_price` | 双路径核对非法末项、总量、标的、方向、价格、来源、用户定价和顺序，现金期限边界另见 hot `market`。 |
| 56 | hot、compiled 均用 `market` | `quotes.quote_uses_only_current_pair_and_rounds_once`、`quotes.none_leaves_full_quantity_and_only_user_initiates_quotes`、`quotes.invalid_ratio_reverts_whole_tick`、`quotes.identity_direction_scope_and_nested_world`、`market.only_requested_fills_in_user_order_no_repricing_or_reservations`、`native.market_views_and_bank_execute_user_fills`、`native.trial_quotes_require_original_views` | `market` 模式下，hot 核对端点、默认中点、None、越权及错误，compiled 补原始挂单与内容相同的字典副本校验。 |
| 57 | hot、compiled 均用 `market` | `market.labor_fixed_wage_and_household_range`、`business.labor_listing_uses_wage_and_ignores_duration`、`c4_market.wage_and_household_range`、`c4_market.atomic_rejection` | 双路径核对工资 6 与 9 及家庭区间，仅 6 可成交。 |
| 58 | 四组合 | `execution.sources_and_fifo_with_old_schedule_direct_and_market`、`allocation.allocate_fills_use_queues_and_preserve_same_kind_order`、`allocation.allocate_plan_next_tick_and_three_kinds`、`c4_business.old_receipt_payroll_default_auction_and_new_tax`、`c4_business.lending_splits_term_limits_and_expiry`、`c4_information.book_samplings`、`c4_market.wage_and_household_range` | hot 下按两种内核模式核对各类审查顺序。四组合复核商品，`market` 模式下的两条路径复核借贷、雇佣。 |
| 59 | `market` 的两条路径及四组合 | `resource_checks.unfunded_or_rejected_keeps_both_orders`、`resource_checks.exact_resources`、`delivery.wait_then_cancel_preserves_invoice`、`c4_business.old_receipt_payroll_default_auction_and_new_tax`、`c4.admission_experiment`、`c4_market.only_success_consumes_remainders_and_publishes` | 双路径核对拒绝、货差 1、钱差 1 与足额对余量的影响，四组合另有成功与拒绝。 |
| 60 | 四组合 | `c4_delivery.default_and_reverse_both_batches_leave_no_sort_key`、`c4_delivery.invalid_permutation_rolls_back_both_batches` | 两批各含多个 ID，默认、逆序、漏项、重复、多余、回滚及存档。14 项通过。 |
| 61 | `market` 的两条路径及四组合 | `delivery.wait_then_cancel_preserves_invoice`、`delivery.both_sides_settle_once`、`admission.multiple_fills_have_separate_tickets`、`subject_plan.delete_requests_before_registration_then_cancel_only_unfilled_quantity`、`c4_delivery.default_and_reverse_both_batches_leave_no_sort_key`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery` | 双路径查部分成交、跨轮撤销订单剩余量、原票第 5 轮到期及入账，四组合查两批独立 ID 和交付。 |
| 62 | hot、compiled 各从 `allocate` 切到 `market` | `public_switch.missing_market_rolls_back_the_request_and_keeps_the_plan`、`market.failed_switch_back_keeps_allocate_schedule`、`c4_switch.missing_market_then_rebuild` | 缺少 market 时切回失败，补入口后从原档重试，原有计划执行一次。 |
| 63 | hot 两种内核模式、compiled `market` | `information.only_successes_enter_flow`、`information.window_boundary_market_and_direct`、`c4_market.only_success_consumes_remainders_and_publishes` | `market` 模式下，按四组用例对照两条路径的成交量、笔数和金额，hot `allocate` 另查次轮可见。 |
| 64 | hot 两种内核模式、compiled `market` | `global_information.all_callbacks_see_prior_publication_across_switch_and_late_rollback`、`native.trial_quotes_require_original_views`、`native_information.native_window_and_restore`、`c4_plans.delete_per_scope_cancel_remainder_and_finish_delivery` | 双路径同一 market 回调逐项断言第 2 轮新单 ID 为 0、1，gi.tick 仍为 1。 |
| 72 | hot、compiled 均用 `allocate` | `allocation.allocate_plan_next_tick_and_three_kinds`、`intervals.day_one_schedules_two_and_three_next_call_at_31`、`allocation.invalid_final_cash_precedes_admit`、`macros_view.invalid_global_submission_does_not_commit`、`c4.hundred_ticks_and_cross_runtime_restore`、`c4.late_failure_after_edit_rolls_back_all_queues`、`c4_switch.allocate_rejects_invalid_interval_after_edit` | 两条路径核对五队列、第 31 轮与失败回滚，另验布尔值与旧式二元组。 |
| 73 | 四组合 | `public_switch.mode_is_explicit_even_with_both_entries`、`compiler.config_required`、`compiler.config_independent`、`native.both_modes_share_one_binary_and_switch_exactly_once`、`native.failed_switch_missing_entry_and_corrupt_snapshot` | hot 核对两种内核模式的启动校验，编译检查配置，compiled 验两种内核模式共用策略。 |
| 74 | 四组合 | `public_switch.p0_switch_is_visible_immediately_and_executes_only_the_new_mode`、`public_switch.only_macro_entries_switch_and_both_arguments_are_required`、`native.p0_save_after_edits_and_switch_precedes_business`、`c4.switch_both_ways_without_consuming_future_work_twice` | P0、轮末切换两条路径，越权与缺参数主要在 hot 下验证两种内核模式。 |
| 75 | hot、compiled 均用 `market` | `public_switch.conflict_between_regulate_and_admit_cannot_publish_state_or_logs`、`native.failed_switch_missing_entry_and_corrupt_snapshot`、`c4_market.atomic_rejection` | 双路径核对 regulate 和 admit 同轮请求 keep 与 cancel 冲突，存档、日志不能部分提交。 |
| 76 | 四组合 | `public_switch.current_mode_cancel_is_a_noop_but_conflicts_with_another_request`、`public_switch.p0_failure_reinstates_last_rounds_pending_switch_and_retry_consumes_once`、`c4_switch.missing_market_then_rebuild`、`c4_switch.pending_switch_is_applied_once_after_conflict_or_overflow` | 以当前内核模式为目标请求 cancel 时，保留原排程和调用轮次。冲突和生产溢出不损坏待生效请求，同档重试等价。 |
| 77 | 四组合 | `public_switch.round_end_signal_and_after_activation_snapshots`、`public_switch.market_remainder_and_requests_do_not_return_but_existing_business_survives`、`c4.switch_both_ways_without_consuming_future_work_twice`、`native.both_modes_share_one_binary_and_switch_exactly_once` | 四组合均验双向 keep。两种内核模式下，compiled 另验 cancel，hot 核对全部既有在途业务。 |
| 78 | hot `market` | `public_switch.public_mount_only_restarts_the_changed_scope`、`switching.hot_replacement_is_local_and_reordering_slots_does_not_reset_others` | 本行专指热替换与主体作用域。 |
| 79 | hot、compiled 均用 `market` | `public_switch.inherited_cross_domain_cancellation_never_cancels_an_executed_trade`、`switching.inherited_cross_scope_cancel_is_idempotent_and_does_not_shift_rows`、`native.rebuild_reschedules_only_changed_domains_and_keeps_unconsumed_rows` | `market` 模式下，hot 核对双方同轮撤销、越权与已成交不可撤，compiled 复核继承和重排。 |
| 80 | hot 两种内核模式、compiled `market` | `information.round_each_gross_but_average_only_once`、`information_noise.noise_isolation_window_reuse_and_recovery`、`information.window_boundary_market_and_direct`、`c4_market.equal_quantities_rejected_middle_price` | `market` 模式下的两条路径均核对 8、12 成交及中间 10 被拒后的均价，hot `allocate` 另核对重复读取不消耗随机数。 |
| 81 | 四组合 | `global_information.all_callbacks_see_prior_publication_across_switch_and_late_rollback`、`native_information.native_window_and_restore`、`c4.switch_both_ways_without_consuming_future_work_twice` | 两种内核模式下的 gi 与切换，hot 用同一用例验证，compiled 分例验证。 |
| 82 | hot、compiled 均用 `market`，另验共用 Rust | `parallel.parallel_decisions_isolate_plans_and_merge_after_clearing`、`parallel.failed_parallel_decision_retries_all_domains_before_listing`、`tools/check_c4_parallel.py` | 内核同步点检查 P1.1。热替换与原生分别阻塞 P2 两个决策和政府，读取清算后账格，等待汇齐后再撮合。 |
| 83 | hot `market`、共用 Rust | `parallel.market_employment_overlaps_goods_and_can_fail_after_delivery` | 同一 Rust 测试查裁员、借贷、雇佣、交付、生产各依赖，hot `market` 再查延迟失败。 |
| 84 | 四组合 | `c4_business.old_receipt_payroll_default_auction_and_new_tax` | 旧单、发薪、到期债务、违约破产、新单和调税混合时序。 |
| 90 | hot、compiled 均用 `market`，另验编译静态检查 | `control.pause_resume_multiple_breakpoints_intervals_and_state`、`native.control_cursor_log_and_rebuild_with_different_strategy`、`compiler.strategy_and_macro_generation` | `market` 模式下，hot 核对条件类型和顺序，compiled 核对恢复位置。 |
| 91 | hot、compiled 均用 `market` | `control.pause_resume_multiple_breakpoints_intervals_and_state`、`native.control_cursor_log_and_rebuild_with_different_strategy` | 暂停、自动或手动恢复与宏游标。 |
| 92 | hot `market`、compiled 从 `market` 切到 `allocate` | `control.manual_interrupt_before_macros_and_edit_all_state`、`native.p0_save_after_edits_and_switch_precedes_business` | hot `market` 核账格、排程与政策，编译核 P0 修改后存档及业务。 |
| 93 | hot `market`、compiled 的 Rust 测试覆盖两种内核模式 | `control.manual_interrupt_before_macros_and_edit_all_state` | ese/native/src/control.rs 的 switch_then_manual_pause_then_conditional_breakpoint 以两次请求核对先手动后条件暂停。 |
| 94 | hot、compiled 均用 `market` | `control.termination_has_no_business_for_current_tick`、`control_save.first_tick_pause_and_terminate_resume_after_macro`、`native.control_cursor_log_and_rebuild_with_different_strategy` | `market` 模式下，hot 核对收尾和恢复位置，compiled 覆盖启用日志及存档。 |
| 95 | hot 从 `market` 切到 `allocate`、compiled 的 Rust 测试覆盖两种内核模式 | `public_switch.pending_switch_precedes_manual_pause_then_macro_then_first_decision` | 同一 control.rs 测试核对 P0 切换、手动中断、条件中断。 |

### 全局 §1 补验

Windows 11 x86_64，Python 3.12.11、rustc 1.87.0、ese_kernel 0.2.0、世界 v9。新增 `driver/test_c4_world.py`，同一策略源码编译一次并用于两种内核模式，分别与热替换路径核对。每行均覆盖四种组合。

| 行 | 用例 | 本版实测 |
|---|---|---|
| 16–17 | `c4_world.catalogue_initial_publications_and_defaults` | 两户 1、3 人，存款 50000、80000，总额 130000 存储单位。稀疏商品 2、71，重复乱序标签正反查询升序去重，未命中、保留 ID 和仅主体使用的标签返回空。两种结果均可在本地追加，重新查询与源文件不变，seq=0。 |
| 18 | `c4_world.interest_half_even_workers_and_batches`、`c4_world.overflow_preserves_start_and_logs` | p=2、r=6，首轮借 10000，利率 100，期限 10，第 11 轮到期 10010。另核对 1.5、4.5 写回 2、4，金额 12.5、37.5 写回 12、38，利率 7812.5、23437.5 写回 7812、23438。2 人开工 2 倍。到期日、本息写回、中间乘积、固定精度转换四类溢出各重试两次，热端回到轮初，原生不改来源存档和日志、不产生目标存档。 |
| 19–20 | `c4_world.catalogue_initial_publications_and_defaults`、`c4_world.invalid_options_never_start` | 直接声明与世界文件启动一致，原生直接声明经适配器写临时世界。首轮两商品均价 10，其余三市场字段全空，空市次轮不沿用报价。默认配置与显式 1、0、0 报告和快照一致，窗口 0 拒绝。 |
| 21–23 | 上述两例和 `c4_world.independent_windows_noise_and_restore` | 两通道分别拒绝负数、超 1 和超精度值。首轮 gi.tick=0，核对人口、可用人数、余额、存货、生产资格及产能。同文件 seed 42，窗口 2、5，行情和全局误差分别为 0/10%、0/20%，交叉核对隔离。存档恢复零轮重新保存逐字节一致，1+2 轮与连续 3 轮、热端终态逐字节一致。 |

先跑相关原用例 12 项通过。首稿比较空列表时编译器无法推断元素类型，按编译子集改为判空。首次原生运行 6 通过、10 失败，发现编译器将商品目录查询的独立列表冻结为元组。修正 `ese/compiler/translate.py` 的返回类型及 `ese/compiler/runtime.rs` 的冻结范围，保留其他视图只读。运行 `.venv/Scripts/python.exe -B -m pytest driver/test_c4_world.py -q -p no:cacheprovider --tb=short`，16 项全部通过。另跑 `driver/test_compiler.py driver/test_channels.py driver/test_goods.py`，56 项通过。Rust 格式与改动空白检查通过。

## 全局验收 §5–7

用 [全局验收表](../ACCEPTANCE.md) 的原版行号定位。实现栏省略 `kernel/src/runtime/`，内核外文件给出路径。测试栏的 `名:行` 表示 `driver/test_名.py` 中的用例定义或其辅助函数。四组合指 `hot`、`compiled` 各自搭配 `market` 和 `allocate`。当时挂撤单、市场撮合和主体域决策仅用于 `market`，只有 `allocate` 入口可写全局计划。共享内核项目通过两种二进制的 Rust 测试验证。列出的接口专项与共享校验分别计证。

| 行 | 批次和条款 | 实现 | 用例与范围 |
|---|---|---|---|
| 103 | 15d 多户破产、分批完工和报表 | business/finance.rs process_bankruptcy、business/labor.rs release_surplus、business/production.rs complete、driver/snapshot_reader.py、ese/native/src/report.rs | liquidation:229、business:349、394、603、execution:112 验热替换下的 `market`，native_logs:116 验原生报告，c4 的百轮用例交叉核对四组合 |
| 104 | 15d 新旧破产持续处理、退出决策 | business/liquidation.rs bankruptcy_cases、decision.rs | liquidation:229、315、business:394、subject_plan:32，native_liquidation:87、110 两种内核模式交叉恢复 |
| 105 | 15d 100−40−35−25，末项 26 回滚 | business/finance.rs service、business/liquidation.rs reduce_debt | liquidation:31、c4_rejections:174 四组合核对现金 40、违约 60、抵债、核销和非法末项回滚，native_liquidation:87 验结案 |
| 106 | 15d 拍卖、税款、拒绝和重复预留 | business/liquidation.rs liquidate、execution.rs transactions、delivery.rs trade | liquidation:78、154 两种内核模式验税额 2、净款 18 和拒绝，native_liquidation:87 在两种内核模式下验原生拍卖，c4_business 的跨轮税率用例覆盖四组合 |
| 107 | 15d 资产转移和整笔债权变更 | business/liquidation.rs recipient、move_asset、liquidate | liquidation:176、218、395，c4_rejections:193、211 四组合验部分偿还后转让、6 类非法债权接收方、4 类非法库存接收方及回滚，native_liquidation:87、110 验跨运行方式续跑 |
| 108 | 15d 终止条件与永久退出 | business/liquidation.rs disposed_enterprises、close_liquidations、business/validation.rs | liquidation:229、315、406 分别验条件，native_liquidation:87、110 两种内核模式验完成及恢复 |
| 109 | 15d A1、A3、A2 顺序与税 | kernel/src/ledger.rs check_move_sum、checks.rs verify、tick.rs advance、delivery.rs trade | Rust a1_detects_partial_credit_and_restores_both_cells、corrupt_in_transit_net_precedes_production_total_mismatch、current_ticket_and_production_are_checked_before_publication，liquidation:344、admission:29 |
| 110 | 15d 两种构建下的拒绝与开关 | kernel/src/ledger.rs apply、checks.rs check_tick、snapshot.rs validate | Rust debug/release 的 t2_overdraw_is_rejected_by_a4、gone_only_grows_and_stays_non_negative、overflow_never_debits_source、world_with_negative_hold_rejected、automatic_checks_follow_profile_and_explicit_checks_always_run、corrupt_in_transit_net_precedes_production_total_mismatch |
| 111 | C4 跨轮分借、不能拼单 | kernel/src/market.rs、execution.rs transactions、business/finance.rs lend | c4_business 的 lending_splits_term_limits_and_expiry 在 `market` 模式下覆盖两种运行方式，business:734、840、market:148 及 Rust cash_requires_one_seller_and_buyer_term 验非法配对 |
| 112 | C4 第 7 轮成交，第 17 轮还 105 | business/finance.rs loan_amount、lend、kernel/src/orders.rs | c4_business 的 lending_splits_term_limits_and_expiry 在 `market` 模式下覆盖两种运行方式，business:156、751、914 验等待、原子提交和续跑 |
| 113 | C4 当轮借款、拒绝和独立雇佣 | execution.rs approved、transactions、employ | c4_business 的 lending_splits_term_limits_and_expiry 在 `market` 模式下按两种运行方式验拒绝，old_receipt_payroll_default_auction_and_new_tax 四组合验直接借款。business:124、453、470 |
| 114 | C4 三人跨企雇佣与释放 | business/labor.rs hire、layoff | c4_business 的 cross_firm_capacity_segmented_wages_and_arrears 四组合，business:784 复核人口与存款 |
| 115 | C4 100/60、7/0 与在制 | business/labor.rs execute_layoffs、random.rs | c4_business 的 excess_layoffs_preserve_work_in_progress 四组合，execution:57、88 和 business:716 验随机回滚 |
| 116 | C4 原料、人员、交付与权限 | business/production.rs planned_recipe、produce、inventory_change、execution.rs | business:434、669、686、707，c4_rejections:217、228 四组合验多输出授权及越权、现货与在途原料、人员、零倍、零用工和即时产出不可回售，native_logs:78 验零用工入库 |
| 117 | C4 税率和净款 | kernel/src/fixed.rs tax、delivery.rs trade、clear | Rust exact_tax_rounds_only_once、admission:29、c4_business 的 old_receipt_payroll_default_auction_and_new_tax 四组合。运输期按商品固定，同一轮用两个商品分别覆盖零时长与远期，跨轮对同一商品按两次生效税率验税 |
| 118 | C4 分段工资与跨期欠薪 | business/labor.rs settle_segment、post_payroll、business/finance.rs pay_debt | c4_business 的 cross_firm_capacity_segmented_wages_and_arrears 四组合，business:549、625、656、763 验分段和各支付期 |
| 119 | C4 银行顺序、零支付与错误回滚 | business/finance.rs repay、pay_debt、driver/policies.py、ese/native/src/policy.rs | business:195、284、308，c4_business:207、c4_rejections:250 四组合验跨期、按序更新余额、零付、漏项、重复、错误 ID、负数、两种超付和两种类型错误 |
| 120 | C4 违约只提交一次 | business/finance.rs service、driver/tick_runner.py、ese/native/src/report.rs record | native_logs:78、116 与 c4_business 的混合交易覆盖四组合，business:231、information:154 验欠薪、全付及失败 |
| 128 | 14a 主体续排和回滚 | snapshot.rs restore_snapshot、decision.rs、schedule/plan.rs | subject_plan:158、intervals:34、153 和 c4 的 late_failure、hundred_ticks 在 `market` 模式下覆盖两种运行方式 |
| 129 | 14b 全局排程续跑 | allocation.rs、snapshot.rs、schedule/plan.rs | intervals:34、153、macros_view:10 和 c4 的 late_failure、hundred_ticks 在 `allocate` 模式下覆盖两种运行方式 |
| 130 | 14d 切换生效前后恢复 | snapshot.rs mount、driver/control.py、ese/native/src/control.rs | public_switch:137 两方向 keep/cancel，native:184 和 c4 的 switch_both_ways 四组合验信号只处理一次 |
| 131 | 14e 分支编辑与原档保护 | driver/control.py、snapshot.rs、ese/native/src/control.rs dispatch、write | control_save:16 在热替换与 `market` 模式下验手动和宏两路径，native:199 在原生程序中修改排程、政策与内核模式，并跨内核模式恢复 |
| 132 | 14e 宏游标、终止与失败还原 | 同上，另有 driver/tick_runner.py load | control_save:16、97 覆盖第 11 轮及首轮，native:116、199、236 覆盖原生暂停、终止和切换失败 |
| 133 | 14e 单入口多种子 | driver/ese_driver.py experiment、ese/compiler/experiment.py、ese/native/src/report.rs hash | experiment:30、46，c4 的 admission_experiment 和 compiled_experiment 四组合验摘要、替换限制及种子 |
| 134 | 15a 三市场滚动与续跑 | information.rs publish_market、snapshot.rs | information:255 精确 4/7/9 三断点，native_information:86 原生程序下的两种内核模式，c4 的 hundred_ticks 四组合逐轮对照 |
| 135 | 15b 零噪声与查询次序 | noise.rs、information.rs sample_mi、snapshot.rs | information_noise:21、77、118、139，native_information:105，c4 的 hundred_ticks 四组合 |
| 136 | 15c 薪前存档、部分就业与税 | business/labor.rs、business/global.rs、snapshot.rs | global_information:246、snapshot:211、business:156、784，c4 的百轮及 c4_business 逐轮存取，挂单期限仅验 `market` |
| 137 | 15c 两通道同版本恢复 | business/global.rs publish_global、information.rs publish_market、snapshot.rs | global_information:246 精确 4/7/9，c4 的 hundred_ticks 四组合 |
| 138 | 15c 明细、聚合和随机流 | business/global.rs total、publish_global、noise.rs | global_information:246、information_noise:77、native_information:86、105，c4 的 hundred_ticks 交叉核对 |
| 139 | 15c 中断另存统计 | snapshot.rs restore_control、driver/control.py、ese/native/src/control.rs | global_information:274 在热替换下验 `allocate` 的统计值，native:199 验原生 P0 通用存取，Rust first_control_allows_edited_publication_but_checks_ledger_and_tax |
| 140 | 15d 持续清算和结案恢复 | business/liquidation.rs、snapshot.rs | liquidation:229、315，native_liquidation:87、110 两种内核模式下均验原生恢复及热替换转原生 |
| 141 | C1 宏缩短后重建 | ese/native/src/control.rs Frame::load、step | native:116、199，重建只适用于 compiled |
| 142 | C4 百轮、30+70、并行与回滚 | tick.rs、snapshot.rs、schedule.rs、execution.rs | c4 的 hundred_ticks、late_failure 四组合，snapshot:211、move_log:25，Rust hundred_ticks_match_across_execution_orders_and_restore 两种内核模式验串行和两种并行顺序 |
| 143 | C4 流水开关和追加偏移 | driver/move_log.py、driver/ese_driver.py、ese/native/src/report.rs | native_logs:78、116、138、153，experiment:46、snapshot:211。四组合验相同指纹、双次重放、无流水恢复 |
| 151 | 15a 第 2 或 3 轮与第 9 轮成交 | information.rs record_fill、publish_market | information:117、c4_information:249 在 `market` 模式下按两种运行方式逐轮验窗口 |
| 152 | 15a 贷款加权、最简期限 | information.rs average、term、record_fill | information:141、c4_information:258 四组合，native_information:86 两种内核模式读期限 |
| 153 | 15a 到期 105、违约 45 | business/finance.rs service、information.rs record_due、record_default | information:154、c4_information:266 四组合，native_logs:78 验另组违约 |
| 154 | 15a 工资权重与实际释放 | business/labor.rs、information.rs record_fill、record_release | information:175、c4_information:274 四组合，c4_business:224 验裁员 |
| 155 | 15a 三类挂单和两次采样 | information.rs sample_book、tick.rs、ese/compiler/translate.py Fill | information:194、c4_information:291 在 `market` 模式下按两种运行方式核对三类挂单和动态可选期限，native_information:86 在两种内核模式下验空值 |
| 156 | 15a 切换与成交历史 | information.rs publish_market、snapshot.rs mount | information:227、c4_information:300 两种调度均执行 `market`→`allocate`→`market`，c4:111 双向交叉 |
| 157 | 15a 收尾失败不滑出 | tick.rs advance、information.rs publish_market | information:293、340，c4_information:310 四组合失败，同档热替换重试与原生正常续跑字节对照 |
| 158 | 15b 5% 窗口复用 | noise.rs、information.rs sample_mi | information_noise:77、118、139，native_information:105、c4_information:325 四组合，Rust sample_uses_closed_range_and_ties_to_even |
| 159 | 15c 交付、破产、生产同轮发布 | tick.rs、business/global.rs publish_global | global_information:71、c4_information:315 两种调度均执行 `market`→`allocate`→`market`，失败后同档热替换重试 |
| 160 | 15c 七入口与明细合计 | business/global.rs total、kernel/src/bindings/channels.rs、ese/native/src/information.rs | global_information:71、246、macros_view:10，native_information:86、126 核对两种内核模式下的读数及主体越权，c4_information:315、325 两种调度验现金、库存合计与贷款 |
| 161 | 15c 通道独立和增量复用 | noise.rs、business/global.rs publish_global、information.rs sample_mi | global_information:246、information_noise:77、c4_information:325 四组合交换参数与保持余额，native_information:105 续跑及 c4 的百轮逐轮对照 |
