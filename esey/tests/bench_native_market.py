"""Y07 原生专项。只在临时生成的测量工程加入观察点。

核对同一队列的余量容器、存储区与登记数。测量的是跨调用新增的容器和
容量，不包括首次撮合本身的工作空间、价格树、拟成交和读取实际值的临时量。
"""
import ast
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from ese.compiler import build_project
from ese.compiler.adapter import generate_native
from ese.loader import World
from ese_kernel import loader
from esey import Experiment
from esey.compiled import _Program


def experiment(case, count):
    w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), initial_mi={"钢": 10})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("钢", delivery=0)
    for name in ("厂", "甲", "乙"):
        w.enterprise(name, products=[], stock={"钢": 2000} if name == "厂" else {},
                     wage=0, money=20000, labels=["企业"])
    x = Experiment(w)

    @x.decide(label="企业", together=True)
    def quote(firms, ctx):
        factory, a, b = firms
        if case == "sparse" or case == "custom":
            factory.sell(2, 100, price=10)
            a.buy(2, 60, price=10)
            if case == "custom":
                b.buy(2, 41, price=10)
            else:
                for i in range(998):
                    factory.sell(2, 1, price=11)
        else:
            for i in range(count):
                factory.sell(2, 1, price=10)
                a.buy(2, 1, price=10 if case == "dense" else 9)

    @x.market.goods
    def inspect_book(goods, ctx, step):
        book = goods(2)
        buy, sell = book.buys[0], book.sells[0]
        failed = sell.quantity != 100
        if case == "custom":
            second = book.buys[1]
            expected = (100, 40, 0)
            if sell.remaining != expected[step]:
                failed = True
            if step == 2 and (buy.remaining != 0 or second.remaining != 1):
                failed = True
            if not failed and step < 2:
                trades = [(buy if step == 0 else second, sell, 60 if step == 0 else 40, 10)]
                if sell.remaining == expected[step]:
                    return trades
                failed = True
        else:
            if buy.remaining != 0 or sell.remaining != 40:
                failed = True
            for row in book.sells:
                if row.order_id != sell.order_id and row.remaining != 1:
                    failed = True
        if failed:
            return [(buy, sell, 99999, 10)]
        return []

    if case == "custom":
        @x.market
        def clear(orders, ctx):
            orders.goods.inspect_book(0)
            orders.goods.inspect_book(1)
            orders.goods.inspect_book(2)
    elif case == "sparse":
        @x.market
        def clear(orders, ctx):
            orders.goods.match()
            orders.goods.inspect_book(1)
            orders.goods.inspect_book(2)
    else:
        @x.market
        def clear(orders, ctx):
            orders.goods.match()
    return x


# 在生成的程序中观察现有映射，不克隆登记项，不替换撮合或校验代码。
_OBSERVE = """
if let Value::Map(Mapping::Entries(table)) = &ARGUMENT {
    let rows = table.borrow();
    let count = rows.iter().filter(|(k,_)| matches!(k, Value::Int(0..=15))).count();
    eprintln!("balance {} {} {} {}", std::rc::Rc::as_ptr(table) as usize,
              rows.as_ptr() as usize, count, rows.capacity()*std::mem::size_of::<(Value, Value)>());
} else { panic!("unexpected amount table"); }
"""


def instrument(x, folder):
    program = _Program(x._custom, x._names)
    source, _ = program.source(x._groups, x._policies, x._controls, x._priority)
    tree = ast.parse(source)
    body = next(fn.body for fn in tree.body if isinstance(fn, ast.FunctionDef) and fn.name == "market")
    for i in reversed(range(len(body))):
        if isinstance(body[i], ast.Expr) and isinstance(body[i].value, ast.Call):
            body.insert(i + 1, ast.parse("_measure(_ey_goods_amounts)").body[0])
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name == "_ey_match":
            for node in ast.walk(fn):
                if isinstance(node, ast.If) and "skipped >= threshold" in ast.unparse(node.test):
                    node.body.insert(0, ast.parse("_built(i)").body[0])
    source = "def _measure(table): pass\ndef _built(i): pass\n" + ast.unparse(tree)
    project = generate_native(source, folder, filename="bench_market_policy.py")
    target = project / "src/program.rs"
    rust = target.read_text(encoding="utf8")
    for name, probe in (("_measure", _OBSERVE), ("_built", 'eprintln!("tree {:?}", ARGUMENT);')):
        symbol = re.search(rf'(?m)^"{name}"=>.*\b(f\d+)\(host,', rust)[1]
        # 观察实际形参。整数游标可能已经直接使用 i128，映射必须保持原句柄。
        header = re.search(rf"(?m)^fn {symbol}\(host:&mut dyn Host,mut (\w+):(Value|i128)\)->V \{{", rust)
        start, arg, kind = header[0], header[1], header[2]
        assert rust.count(start) == 1
        assert name != "_measure" or kind == "Value"
        probe = probe.replace("ARGUMENT", arg if kind == "Value" else f"Value::Int({arg})")
        rust = rust.replace(start, start + "\n" + probe + "\n")
    target.write_text(rust, encoding="utf8")
    return project


def run(folder, case, count):
    x = experiment(case, count)
    binary = build_project(instrument(x, folder))
    path = folder / f"world-{case}-{count}.bin"
    loader.export(x._names.initial, path, False)
    process = subprocess.run([binary, "--world", path, "--mode", "market", "--units", "actual",
                              "--seed", "42", "--ticks", "1", "--reports", "on", "--hashes", "off"],
                             capture_output=True, encoding="utf8")
    assert process.returncode == 0, process.stderr
    data = json.loads(process.stdout)
    assert data["ticks"] == 1 and data["status"] == "completed"
    rows = data["reports"][0]["accepted"]
    observations, trees = [], []
    for line in process.stderr.splitlines():
        if line.startswith("balance "):
            observations.append(tuple(map(int, line.split()[1:])))
        elif line.startswith("tree "):
            trees.append(line)
    assert trees == (["tree Int(63)"] if case == "disjoint" and count == 512 else [])
    assert len(observations) == (3 if case in ("custom", "sparse") else 1)
    registered = [r[2] for r in observations]
    if case in ("sparse", "custom"):
        # 这两组只成交 ID 小于 16 的订单。余量表只有根节点。
        assert registered == ([2, 2, 2] if case == "sparse" else [2, 3, 3])
        assert len({(r[0], r[1], r[3]) for r in observations}) == 1
        assert [r["qty"] for r in rows] == ([6000] if case == "sparse" else [6000, 4000])
    else:
        assert len(rows) == (count if case == "dense" else 0)
        registered = None  # 大订单号分支未在这个观察点展开。
    print(json.dumps(dict(case=case, count=count, trees=trees, registered=registered,
                          extra_table_capacity_bytes=max(r[3] for r in observations)
                          - observations[0][3])), flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="esey-match-") as root:
        for kind, n in (("custom", 3), ("sparse", 1000), ("disjoint", 511),
                        ("disjoint", 512), ("dense", 512)):
            run(Path(root), kind, n)
