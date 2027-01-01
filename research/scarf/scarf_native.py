"""esey 的原生扩展声明。策略仅在 Release 程序中执行。"""


def begin_tick(tick):
    raise RuntimeError("Scarf 需要编译策略")


def scale():
    raise RuntimeError("Scarf 需要编译策略")


def household(inputs):
    raise RuntimeError("Scarf 需要编译策略")


def clear_books(inputs):
    raise RuntimeError("Scarf 需要编译策略")


EXTENSIONS = {
    f"{fn.__module__}.{fn.__name__}": dict(
        symbol=fn.__name__, abi="rust", args=[] if fn is scale else [kind], returns=kind,
        dependency=dict(name="scarf_policy", path="native"),
    )
    for fn, kind in ((begin_tick, "i64"), (scale, "i64"), (household, "i64[]"), (clear_books, "i64[]"))
}
