# 快速开始

用两轮模拟回答一个问题。家庭花 20 买两份面包，交易税为 10%，运输耗时一轮。第一轮结束时，政府、面包店和家庭各拿到了什么？

## 准备环境

需要 Python 3.12 或更新版本、uv、Rust 稳定工具链（含 Cargo）和平台链接器。Windows 的 MSVC 目标需要 C++ 生成工具与 Windows SDK。在仓库根目录运行以下命令。uv 按锁文件创建虚拟环境，maturin 构建 Rust 扩展。

```bash
uv sync --locked
uv run --locked python -c "from ese.loader import World; import ese_kernel"
```

首次构建需要取得锁文件列出的依赖。修改 Rust 源码后用 `uv sync --locked --reinstall-package ese-kernel` 重建。只有用到[外部 C 函数](compiler.md#c2-原生扩展)等额外工具时才需另配对应编译器。

## 两轮买卖

把下面的代码保存为仓库根目录的 `bread.py`，运行 `uv run --locked python bread.py`。也可以直接运行 `uv run --locked python tools/check_docs.py --examples ese/docs/quickstart.md`，无需自己保存示例。

```python
from ese.loader import World
from driver.ese_driver import kernel
from driver.tick_runner import TickRunner

draft = World(seed=42, precision=0, rate_precision=6, pay_period=1,
              tax_ratio=(1, 10), initial_mi={"面包": 10})
draft.bank(money=0, stock={})
draft.government(money=0, stock={})
draft.good("面包", delivery=1)
draft.recipe({}, {"面包": 1}, workers=0, duration=0)
draft.household(people_per_household=1, money=20)
draft.enterprise(products=["面包"], money=0, wage=0, stock={"面包": 2})

def allocate():
    if kernel.tick == 1:
        kernel.plan.goods[1].add(seller_id=4, buyer_id=3, good_id=2, qty=2, price=10)
    return 30

sim = TickRunner(draft.build().world, {"allocate": allocate, "admit": lambda fill: True},
                 mode="allocate", runtime="hot", seed=42, hashes=False, reports=False)

def held(entity, good):
    return sim.ledger_of(entity).get(good, {}).get("hold", 0)

for tick in (1, 2):
    result = sim.step()
    assert result["tick"] == tick
    cash = held(3, 0), held(4, 0), held(2, 0)
    transit = sim.ledger_of(0)
    payment = transit.get(0, {}).get("in_transit", 0)
    bread = transit.get(2, {}).get("in_transit", 0)
    print(tick, *cash, payment, bread, held(3, 2))
    assert sum(cash) + payment == 20
    assert bread + held(3, 2) == 2
    assert cash == ((0, 0, 2) if tick == 1 else (0, 18, 2))
    assert held(3, 2) == (0 if tick == 1 else 2)
```

## 读账本

输出依次给出轮次、家庭现金、面包店现金、政府现金、在途货款、在途面包、家庭面包。

```text
1 0 0 2 18 2 0
2 0 18 2 0 0 2
```

- 第 1 轮，家庭付清 20，政府收到 2。净货款 18 和两份面包都记在 0 号汇点的在途栏。
- 第 2 轮，面包店收到 18，家庭收到两份面包。在途清零。两轮的现金与商品总量分别为 20 和 2。

这里直接查询账格，关闭了哈希和逐轮报告。需要查看成交明细时，改用 `reports=True`，在循环内读取 `result["accepted"]`。详见[输出与存档](api.md#输出与存档)。

本例银行、政府、家庭、企业的 ID 依次为 1、2、3、4。商品编号另算，0 表示现金，2 表示面包。精度 0 让声明值与存储整数相同。`allocate` 在第 1 轮安排当轮交易，返回 30 表示第 31 轮才会再次决策。条件 `kernel.tick == 1` 让这笔交易只安排一次。

下一步可以[让买卖双方自主挂单](SPEC.md#1-运行一次)、[更换世界和参数](loader.md)、[比较不同策略](examples.md)或[暂停编辑和原地继续](examples.md#暂停编辑和原地继续)。[返回使用文档](README.md)。
