"""向编译策略提供随机输入块。输入只含到达顺序与候选价，不含任何决策。"""

import os
import random
from contextlib import contextmanager
from threading import Lock


BLOCK = 8192
_environment = Lock()


def write_block(path, rng, traders, first):
    """ID 按升序排列。每轮先打乱副本，再按固定 ID 给所有人抽价。"""
    data = bytearray(first.to_bytes(4, "little"))
    for _ in range(BLOCK):
        arrival = list(traders)
        rng.shuffle(arrival)
        prices = {trader: rng.randint(1, 200) for trader in traders}
        for trader in arrival:
            data.extend((trader, prices[trader]))
    path.write_bytes(data)


@contextmanager
def inputs(folder, case, seed, traders):
    """每个子进程独立启动一场。原生程序只从本场目录读取当前输入块。"""
    rng = random.Random(seed)
    path = folder / "quotes.bin"

    def supply(first):
        write_block(path, rng, traders, first)

    supply(1)
    (folder / "case.txt").write_text(str(case), encoding="ascii")
    (folder / "proposals.csv").touch(exist_ok=False)
    with _environment:
        previous = os.environ.get("ESEY_ZI_RUN")
        os.environ["ESEY_ZI_RUN"] = str(folder.resolve())
        try:
            yield supply
        finally:
            if previous is None:
                del os.environ["ESEY_ZI_RUN"]
            else:
                os.environ["ESEY_ZI_RUN"] = previous


def case_number():
    raise RuntimeError("仅原生策略可读取场次")


def quotation(tick, position):
    raise RuntimeError("仅原生策略可读取随机输入")


def observe(tick, bid_id, ask_id, bid, ask, buyer, seller, price):
    raise RuntimeError("仅原生策略可记录撮合")


def record_failed():
    raise RuntimeError("仅原生策略可查询记录状态")


def extension(fn, args):
    return dict(symbol=fn.__name__, abi="rust", args=args, returns="u32",
                dependency=dict(name="zi_input", path="native"))


EXTENSIONS = {
    f"{fn.__module__}.{fn.__name__}": extension(fn, args)
    for fn, args in (
        (case_number, []), (quotation, ["u32", "u32"]), (record_failed, []),
        (observe, ["u32", "u64", "u64", "u32", "u32", "u32", "u32", "u32"]),
    )
}
