# AISTART.md — 接手本项目的唯一入口

新对话只需要这一句：**「读 D:/Mywork/ese/v2/docs/AISTART.md」**，然后按本文开工。

---

## 0 开工顺序（读完再写一行代码）

```
1 v2/docs/AISTART.md     本文：入口、铁律、当前状态
2 v2/docs/design.md      设计权威。冲突一律以它为准
3 v2/docs/PLAN.md        施工任务单。进度只在这里记，做完打 [x]
4 v2/docs/CONTRACT.md    实现契约
5 v2/docs/contract.yaml  机器可读常量
6 v2/docs/SPEC.md        用户可见面
7 v2/docs/ACCEPTANCE.md  验收判据
```

冲突时次序：`design.md` > `CONTRACT.md` + `contract.yaml` > 其余。

---

## 1 这是什么

经济模拟引擎。内核 Rust，PyO3 绑定，用户策略写 Python 子集。
v2 是按新设计重做的版本，v1 只当设计资产读，不改。

```
v2/kernel/         Rust 内核（施工中）
v2/driver/         Python 侧：验收测试 test_batch*.py / test_step*.py
v2/tools/          世界生成、门禁脚本
v2/worlds/         世界文件（v2 格式，由 Rust 定义）
v2/archive/        旧件存档，只移不删，不要当参考
v1/                上一版，只读作设计资产
```

---

## 2 当前状态

```
已完成  第 0~7 批：清场 / 商品目录 / 账本四态 / 订单表+清算表+状态机 /
         撮合候选集+三硬条件 / 两段排序 / 价格钩子 / 银行准入+成交记账
下一步  第 8 批：违约代偿与回收（详见 PLAN.md）

已定口径（写代码前先对一遍）：
  挂出单只有一方（另一方 0）；成交单两边都有值，只能由撮合产出
  成交只有一条路：match_good 配对 -> fill_pair 开票 -> bank_phase 记账
  跨度不是数据：交付 tick = 成交 tick + 跨度，直接写进成交单 deleted_at
  排序是数组进数组出，内核核对集合
```

测试基线（动代码前先跑一遍确认起点）：

```bash
uv run pytest v2/driver/ -q        # 125 passed
cd v2/kernel && cargo test         # 73 passed
```

环境与构建（全部走 uv + maturin，**不要再手工拷 dll**）：

```bash
uv sync                            # 装依赖 + 编译内核扩展进 venv（首次或改了依赖时）
uv sync --reinstall-package ese-kernel   # 改了 Rust 代码后重新编译装扩展
uv run pytest v2/driver/ -q        # Python 验收测试
cd v2/kernel && cargo test         # Rust 单元测试（不走 Python 环境）
```

工具链分工：

```
uv        管 Python 侧：解释器、venv、依赖、命令执行（uv.lock 锁版本）
maturin   管 Rust→Python 扩展的构建与安装（uv 自动调用，不单独跑）
cargo     被 maturin 调用
```

`v2/kernel` 以可编辑依赖形式装进 venv（见根 `pyproject.toml` 的 `[tool.uv.sources]`），
所以改完 Rust 代码只需 `uv sync --reinstall-package ese-kernel`，不必手拷产物。

---

## 3 铁律

```
1 用户举的例子不是规格。build-in 类型 / 枚举 / 字段集 / 阶段边界一律不预设。
2 记账、命名字段、守恒断言、技术栈都已定死，直接用文档里已有的名字。
3 没被明确要求改的文档不要动。要改哪份、改哪段，先说明再改。
4 回答短，中文，字符图（ASCII），不用图片，不堆术语。
5 v1/ 只读作设计资产，不改。
6 不为过门禁调参、改世界数据、造指标。出错先读代码推理，不靠反复跑诊断猜。
7 每批做完就停，报告：改了哪些文件 / 怎么验证的 / 下一步是什么。
```

---

## 4 不要犯的两个错（本项目已犯过）

### 4.1 不要把文档里的一句话演绎成机制

文档已经说清的事，不要再加参数、加分支去「实现」它。

```
design 说「跨度 = deleted_at - created_at」
  对的：成交时把 deleted_at 挪到交付 tick，跨度自然算出
  错的：另加一个 span 参数，再写 fill(..., span) —— 同一个量存了两处，会打架

design 说「零跨度成交即到期」
  对的：清算表索引键永远是 deleted_at，零跨度自然落 清算[成交 tick]
  错的：写 if span == 0 { 特殊处理 } —— 这就是多余的机制
```

判别标准：**如果实现里出现了文档没提过的参数或分支，先怀疑自己读多了。**

### 4.2 不要写第三份抄写

同一件事只在一份文件里存在。

```
design.md     写设计正文
CONTRACT.md   写实现契约
PLAN.md       写任务与进度
README.md     已删除 —— 它的内容全部进了本文
```

历史上出过的错：PLAN 里抄了一份「已定项」清单，与 design 不同步，
照抄旧句写出了一个月的返工。**凡是定下来的都在 design.md，不确定的写 `[TODO]`，不需要第三份记录。**

### 4.3 不要为了「让代码跑通」自己补机制

这是 4.1 的具体形态，本项目真的犯过，一次连着补了四层。

```
发生过程（第 4~7 批）：
  design 1.3 字段是 seller_id / buyer_id 两个必填，没说挂出时另一个填什么
    -> 我加了个 other_id 把第二个字段硬凑上        （设计里没有）
  other_id 看不出谁卖谁买
    -> 又加了 OrderBook.parties 记相位             （设计里没有）
  准入要看「这笔钱够不够」
    -> 又加了账本副本 + 预扣                       （设计里没有）
  第 3 批测试想造「两方已定」的记录
    -> 又加了 insert_record                        （设计里没有）

用户一句话就推完了：
  挂出单只有一方（design 1.3）
    -> 所有入口都只能填一方，没有例外
    -> 凡需要两方的只能是成交单，只能由撮合产出
```

判别标准：

- **设计没说的地方，先问「是不是根本不需要」，而不是「怎么补上」。**
- 补出来的东西一定会在后面某处对立：删除时要连带改一片测试，那就是当时补错了。
- 拿自己补的机制去解释问题，会讲出一堆设计里不存在的场景（例如「两张同向单被当成撮合」）。**一旦解释里出现设计没有的名词，先停下来查。**
- 用户指出某一处错，要顺着那条线推到底，不是改完表面就停。

---

## 5 开工前必读：什么叫「不能读的东西」

```
不要读、不要恢复：
  v2/docs/CONTEXT.md, ARCHITECTURE.md, spec.schema.yaml,
  M1_KERNEL_NOTES.md, M2_CHECKLIST.md, specs/2x2/*, tools/check_contract.py
  这些已删除。它们是上一轮失败的旧口径（两种策略、三槽、单商品标量、
  写死撮合器、派生存款、7 类事件枚举、9 列日志）。

archive/kernel_m1_old/   旧内核，只存档，不要当参考、不要去修它的 bug
archive/worlds_m1_old/   旧世界文件，新内核读不了，格式不兼容
```

---

## 6 一批活怎么收尾

```
1 跑测试：cargo test + pytest v2/driver/
2 全绿才往下
3 PLAN.md 里把这一批的 [ ] 改成 [x]
4 报告：改了哪些文件 / 怎么验证的 / 下一步是什么
5 停下，等下一批指令
```

一批没过完，整批不打钩。任何一条失败就停，不靠调参救命。
