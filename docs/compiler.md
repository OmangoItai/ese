# 编译策略与原生运行

[使用文档](README.md) · [运行模拟](SPEC.md) · [API 速查](api.md) · [编译范围](design/compiler/compiler.md)

本页四节可分别运行。示例将编译产物放在 `build/`。C2 另需 Clang 和 `llvm-ar`，把 C 代码保存为工作目录的 `scale.c`。用 `uv run python tools/check_docs.py --examples docs/compiler.md` 可在临时目录自动准备该文件，编译并执行全部示例。

## C0 运行方式与策略构建

新建模拟时分别指定策略运行方式 `runtime` 和经济模式 `mode`。用 `validate_config` 可在准备世界之前检查选择。热替换使用 `hot`，原生程序使用 `compiled`。两者都可以选择 `market` 或 `central`。

用 `compile_program` 检查纯策略函数，返回原生可执行文件路径。默认调用无参函数 `main`，也可以用命令行第一个参数选择其他无参函数。结果写到标准输出，采用 JSON。示例需要已安装 Cargo 和 rustc。

```python
import json
import subprocess
from ese.compiler import compile_program, validate_config

validate_config(runtime="compiled", mode="market")
source = """
def scale(x, factor=2):
    return x * factor

def main():
    out = []
    for i in range(4):
        if i != 1:
            out.append(scale(i, factor=3))
    return out, sum(out)
"""
exe = compile_program(source, "build/scale", filename="scale.py")
assert json.loads(subprocess.check_output([exe])) == [[0, 6, 9], 15]
```

只生成工程时用 `generate_project(source, directory, filename=...)`，再用 `build_project(directory)` 构建。使用独立的工程目录，同一目录重新构建会更新生成文件。Cargo 优先使用离线缓存，缺包时按本机 Cargo 配置重试。编译期间无需导入用户策略。文件名、行号、列号和原因随错误一起报告。

普通函数支持位置和具名实参、常量、分支、循环、解包、短路布尔运算、下标和切片。可调用 `len`、`min`、`max`、`sum`、`range`、`enumerate` 和列表的 `append`。空容器须能从写入或调用上下文推断用途。动态导入、反射、生成器和未映射调用在构建时拒绝。详见[自动转译范围](design/compiler/compiler.md#首版自动转译范围)。

策略入口、装饰器和宏可随普通函数一起构建。主体标签写成文本时传入 `roster` 名册路径。需要世界、`kernel` 通道、排程或宏的模拟请使用下节的内核执行入口。

## C1 原生模拟

下面从空白声明创建一家工厂。3 号企业可用 0 号配方生产 2 号商品。第 1 轮安排下一轮生产，只写周期档。读档后再运行两轮，逐轮写报告，核对产量与中断宏写入的政策。

```python
from pathlib import Path
import json
import subprocess

from ese.compiler.adapter import build_native

source = """
from ese import decide, kernel, interrupt

@decide(entity_id=3)
def produce(me, plan):
    plan.production[kernel.tick + 1].add(entity_id=3, recipe=0, batches=2)
    return plan, 30

def market():
    return [], [], []

@interrupt(when=lambda: kernel.tick == 2)
def inspect():
    kernel.state["gov"]["quota"] = 8
    kernel.run()
"""
from ese.loader import World
from tempfile import TemporaryDirectory

exe = build_native(source, Path("build/factory"), filename="factory.py")
with TemporaryDirectory() as folder:
    root = Path(folder)
    draft = World(seed=7, precision=0, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"metal": 10})
    draft.bank(money=0, stock={})
    draft.government(money=0, stock={})
    draft.good("metal", delivery=0)
    draft.recipe({}, {"metal": 1}, workers=0, duration=0)
    draft.enterprise(products=["metal"], wage=0, money=0)
    initial = draft.export(root / "world.bin")
    first, end = root / "after-1.json", root / "after-3.json"
    reports = root / "reports.jsonl"
    start = json.loads(subprocess.check_output([
        exe, "--world", initial, "--mode", "market", "--ticks", "1", "--seed", "7",
        "--checkpoint-every", "1", "--checkpoint", first, "--hashes", "off", "--reports", "off",
    ]))
    assert start["ticks"] == 1 and start["reports"] == start["state_hash"] == []
    assert start["fingerprint"] is None and json.loads(first.read_bytes())["tick"] == 2
    resumed = json.loads(subprocess.check_output([
        exe, "--load", first, "--ticks", "2", "--save", end, "--hashes", "on", "--log", reports,
    ]))
    assert resumed["ticks"] == 2 and len(resumed["state_hash"]) == 3
    assert resumed["reports"] == resumed["defaults"] == []
    assert [json.loads(row)["tick"] for row in reports.read_bytes().splitlines()] == [2, 3]
    state = json.loads(end.read_bytes())
    assert state["tick"] == 4 and state["business"]["outputs"] == {"2": 2}
    assert state["gov"]["quota"] == 8
```

新建须选择 `--mode market` 或 `--mode central`。读取初始世界的预计资源达到 1,000,000,000 字节时，先核实可用资源，确认继续才加 `--confirm-large`。当前模式分别需要无参 `market()` 或 `allocate()`。续跑使用 `--load`，沿用存档的模式和随机状态。`--ticks` 指定本次最多执行的轮数，省略为 0。`--version` 指定本次策略版本，默认 `1`。修改源码后重新构建即可加载可恢复的旧档。

原生程序新建时可传 `--mi-period 7 --mi-noise 0.05 --gi-noise 0.03`，语义与[公开行情](SPEC.md#公开行情)相同。使用 `--load` 时只沿用存档中的统计配置，不能再传这三个参数。跨运行方式续跑须使用含本版统计和清算数据的运行存档。初始世界文件仍为 v9。完整参数及排斥条件见[原生命令行](design/compiler/compiler.md#5-原生命令行与结果)。

程序在标准输出写一个 JSON 对象。`status` 为 `completed`、`paused` 或 `terminated`，`mode` 为当前模式，`tick` 为控制所在或下一轮编号，`ticks` 为本次完成的轮数。其余字段见[运行报告](SPEC.md#3-流水与报告)。`bankrupt` 中企业和商品 ID 作为 JSON 对象键时是字符串。

`build_native` 构建 Debug 程序。生产构建可用 `ese.compiler.adapter.generate_native` 生成工程，在该目录运行 `cargo build --release`。`--hashes`、`--reports` 各自接受 `on` 或 `off`，默认 Debug 开、Release 关。每次启动可重新选择。

| 选项 | 内容 |
|---|---|
| `--hashes on` | 计算起始和每轮末的 `state_hash` 及运行指纹。关闭时返回 `state_hash=[]`、`fingerprint=null` |
| `--reports on` | 在 `reports` 返回逐轮明细，`defaults` 汇集违约事件。关闭报告或流式写出时两项均为 `[]` |
| `--log FILE` | 开启流式报告，每个已完成轮次追加一行。不能与 `--reports off` 同用 |
| `--moves FILE`、`--default-log FILE` | 分别追加七列资产流水和借款违约事件，独立于报告和哈希。流水须在策略源码中定义 `kind(template)` |
| `--checkpoint-every N --checkpoint FILE` | 周期为非负 `u32`，默认 0 关闭。正数须给路径。每完成一个能被 N 整除的绝对轮次，用该轮末状态替换周期档 |
| `--save FILE` | 完成时保存轮末状态，暂停或终止时保存当前 P0 和下一条宏的位置 |

三种日志均为 UTF-8 JSONL。输入、日志、周期档、末档和 P0 另存须用不同文件，包括硬链接。开启资产流水时，从本次追加位置独立重放两次，核对末态账格。未开启时 `replay_match` 为 `null`。P0 人工修改账格不产生资产流水，此时应使用存档恢复。

`--interrupt` 在首次进入业务前暂停。需要在运行途中手动暂停时，启动原生程序时加 `--control-stdin --save paused.json`。向标准输入写入一行 `interrupt`，程序会在下一个 P0 先应用待生效切换，再暂停并保存。到该轮界前收到的多次请求合并为一次。可用 `--load paused.json --ticks 10` 从尚未处理的宏继续执行至多 10 轮。

`status` 为 `paused` 或 `terminated` 时，可加载对应 P0 存档继续。宏内的 `kernel.save_as(path)` 在宏成功返回并应用编辑后另存，恢复时从下一条宏开始。中断宏调用 `kernel.run()` 后，函数返回时直接检查下一条宏。

轮内失败时，程序向标准错误写入轮次、阶段和原因，以非零状态退出，不写 `--save`。从有效存档重启。例如周期为 10，第 53 轮业务失败，可从第 50 轮末档重放，或加载第 53 轮业务前已完成的 P0 另存档。已有日志不会自动截断。

也可从 Python 调用 `driver.ese_driver.run(world={"path": path}, strategies=exe, runtime="compiled", mode="market", seed=7, ticks=1)`，其中 `exe` 为可执行文件的 `Path`。返回值与原生程序输出一致。宏随程序构建。Python 的 `log`、`default_log` 和 `report_log` 分别对应 `--moves`、`--default-log` 和 `--log`。其余[输出与存档选项](api.md#输出与存档)沿用 Python 参数。原生读档续跑用命令行 `--load`。

## C2 原生扩展

`compile_program`、`generate_project` 和 `build_native` 接受 `extensions`。用完整 Python 函数名注册，允许传入映射或名称与配置的二元组序列。只有源程序实际调用的扩展会进入生成工程。依赖路径相对于 `filename` 所指的策略文件。保留这些依赖，才能在另一台机器重新构建。

以下例子在 `policy.py` 同一目录创建 `scale.c`，再用 Python 构建并执行。需要 C 编译器 Clang、LLVM 归档工具 `llvm-ar` 和对应平台的系统开发库。

```c
#include <stdint.h>

int32_t scale(int64_t x, uint32_t factor, int64_t *out) {
    if (x < 0 || (factor != 0 && x > INT64_MAX / factor)) return 1;
    *out = x * factor;
    return 0;
}
```

```python
import json
import subprocess
from ese.compiler import compile_program
from ese.compiler.extensions import target_platform

extensions = {
    "local_math.scale": dict(
        symbol="scale", abi="c",
        args={"x": "i64", "factor": "u32"}, returns="i64",
        dependency=dict(path="scale.c", link="local_scale", platform=target_platform()),
    )
}
source = """
from local_math import scale

def main():
    return scale(6, factor=7)
"""
exe = compile_program(source, "build/scale_c", filename="policy.py", extensions=extensions)
assert json.loads(subprocess.check_output([exe])) == 42
```

构建前用 `ese.compiler.extensions.target_platform()` 取得当前 Rust 主机三元组。扩展参数可以按名称或位置绑定。以上例子把两个标量传给 C 函数，经末尾的输出指针取得乘积。非零状态码使调用失败。使用数组、Rust crate、C++ 或静态库时，按[完整注册与 ABI 约定](design/compiler/compiler.md#原生扩展)配置。引入者需自行验证原生依赖的安全性和确定性。

## C3 NumPy、SciPy 与定点写入

编译策略可以直接写 `import numpy as np`、`from scipy.linalg import inv`。构建时只注册策略用到的映射。下列调用使用 Rust 标准库实现，SciPy 的 `solve` 和 `inv` 经内置扩展映射到同一求解器。原生程序无需安装 Python、NumPy 或 SciPy。

下面使用小型社会，金额精度为 2 位、利率精度为 6 位。投入系数矩阵为 `A`，最终需求为 `y`，解 `(I - A) @ x = y` 得到总产出 `[5, 4]`。政府将总产出、两行均值和利率按世界精度写入下一轮政策。

```python
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from ese.loader import World
from ese.compiler.adapter import build_native

source = """
from ese import kernel, RegulateDecl
import numpy as np
from scipy.linalg import inv

def regulate():
    A = np.array([[0, 0.5], [0, 0]])
    y = np.array([3, 4])
    B = np.eye(2) - A
    x = np.linalg.solve(B, y)
    check = inv(B) @ y
    table = np.array([[1], [2]]) + np.array([0.5, 1.5])
    means = np.mean(table, axis=1)
    return RegulateDecl((0, 1), {
        "first": kernel.fixed(x[0], precision="p"),
        "second": kernel.fixed(check[1], precision="p"),
        "low": kernel.fixed(means[0], precision="p"),
        "high": kernel.fixed(means[1], precision="p"),
        "rate": kernel.fixed(0.125, precision="r"),
    })

def market():
    return [], [], []
"""
exe = build_native(source, "build/production", filename="production.py")
with TemporaryDirectory() as folder:
    initial = Path(folder) / "world.bin"
    saved = Path(folder) / "after-1.json"
    World.preset("small", version=1, seed=42, precision=2, rate_precision=6).export(initial)
    subprocess.run([exe, "--world", initial, "--mode", "market",
                    "--ticks", "1", "--save", saved], check=True, capture_output=True)
    assert json.loads(saved.read_bytes())["gov"] == {
        "first": 500, "second": 400, "low": 200, "high": 300, "rate": 125000,
    }
```

| 调用 | 参数与结果 |
|---|---|
| `np.array(data)`、`np.zeros(shape)`、`np.ones(shape)`、`np.eye(n)` | 一维向量或矩形二维数组。可传 `dtype=np.int64` 或 `dtype=np.float64`。`array` 默认按元素推断类型，其余默认浮点。 `eye` 创建方形单位阵 |
| `+ - * /`、`@` | 前四种按末轴对齐广播，各轴长度相等或其中一个为 1。混合类型或真除法提升为浮点。`@` 做内维相同的点积或矩阵乘法 |
| 下标、切片、`.shape`、`.T` | 可用负下标、非零步长和双轴切片。向量转置不变，矩阵交换两轴 |
| `np.sum`、`np.min`、`np.max`、`np.mean` | 默认对所有元素归约，`axis` 可指定单个轴。均值返回浮点，其他保留输入类型。空归约仅 `sum` 返回零 |
| `np.linalg.solve(a, b)`、`np.linalg.inv(a)` | `a` 为非空方阵，`b` 为同长度向量或同行数矩阵。解与 `b` 同形，逆矩阵与 `a` 同形，均为浮点 |

`kernel.fixed(x, precision="p")` 对应金额与商品数量，`precision="r"` 对应每轮利率。转换按实际输入的精确值缩放，最终只舍入一次，恰好居中取偶。结果须在 `i64` 范围内。人数、生产倍数、期限直接填整数。指令仍须通过内核的权限和业务校验。

未映射的函数和不支持的参数会在构建时报告源码位置。运行中出现越界、维度不符、除零、整数溢出、非有限值或奇异矩阵时，报告调用位置并终止本次运行。关于求解时的主元选择和累加顺序，见[数值函数契约](design/compiler/compiler.md#数值函数契约)。
