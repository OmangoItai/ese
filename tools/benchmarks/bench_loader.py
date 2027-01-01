"""Run with uv run python tools/benchmarks/bench_loader.py in a fresh release process."""
import argparse
import ctypes
from hashlib import sha256
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ese"))
import ese_kernel
from ese.loader import World, choice, lognormal, normal, ref, sample, uniform
from driver.tick_runner import TickRunner


def peak_bytes():
    if sys.platform == "win32":
        from ctypes import wintypes as w

        class Counters(ctypes.Structure):
            _fields_ = [("cb", w.DWORD), ("faults", w.DWORD),
                        ("peak", ctypes.c_size_t), ("rest", ctypes.c_size_t * 7)]

        values = Counters()
        handle = ctypes.windll.kernel32.GetCurrentProcess
        handle.restype = w.HANDLE
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
                w.HANDLE(handle()), ctypes.byref(values), ctypes.sizeof(values)):
            raise ctypes.WinError()
        return values.peak
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def fixed():
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(1, 10), initial_mi={"油": 5, "钢": 10, "车": 100})
    w.bank("央行", money=0, stock={})
    w.government("政府", money=0, stock={})
    for name, duration in zip(("油", "钢", "车"), (1, 2, 5)):
        w.good(name, delivery=duration, labels=["商品"])
    w.recipe({"油": 1, "钢": 1}, {"车": 1}, workers=1, duration=10)
    w.households(10_000, money=500, people_per_household=3)
    w.enterprises(1_000, products=["车"], wage=100, money=50000, stock={"油": 20, "钢": 20})
    return w


def generated(chunk):
    w = World(seed=42, precision=6, rate_precision=6, pay_period=30,
              tax_ratio=(1, 10), batch_size=chunk,
              initial_mi={f"g{i}": uniform(1, 10) for i in range(32)})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for i in range(32):
        g = w.good(f"g{i}", delivery=i % 4)
        w.recipe({}, {g: 1}, workers=0, duration=1)
    w.households(500, money=lognormal(6, 1), people_per_household=uniform(0, 5))
    firms = w.enterprises(1_000, key="企业", products=sample(3),
                          variables={"size": choice([1, 10], [9, 1]), "cost": normal(100, 4)},
                          wage=ref("cost") * ref("size") + "0.01",
                          money=10000 * ref("size"), stock_per_product=uniform(1, 10),
                          bounds={"cost": (97, 103)})
    firms[7:42].set(wage=uniform(80, 120))
    return w


def sparse():
    count = 1_000_000
    names = [f"g{i}" for i in range(4096)]
    w = World(seed=42, precision=2, rate_precision=6, pay_period=30,
              tax_ratio=(0, 1), initial_mi=dict.fromkeys(names, 1))
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for name in names:
        w.good(name, delivery=1)
    w.recipe({}, dict.fromkeys(names, 1), workers=0, duration=1)
    w.enterprises(count, products=sample(3), wage=100, money=0, stock_per_product=1)
    before = peak_bytes()
    start = perf_counter()
    result = w.build(confirm_large=True)
    peak = peak_bytes() - before
    print(f"sparse {perf_counter()-start:.3f} s, K={result.stats.nonzero_holdings}, "
          f"peak growth {peak}/{result.estimate.generation_memory} B, "
          f"encoded {result.stats.encoded_bytes}/{result.estimate.disk} B, {result.fingerprint}")
    assert peak <= result.estimate.generation_memory
    assert result.stats.encoded_bytes <= result.estimate.disk
    assert result.stats.nonzero_holdings == 3 * count
    assert result.world.n_entities == 3 + count
    for i in (3, 10002, 10003, count + 2):
        ids, _ = result.world.enterprise(i)
        assert len(set(ids)) == 3
        assert result.world.holdings(i) == [(g, 100) for g in ids]


def benchmark(w, path):
    start = peak_bytes()

    def measure(label, fn, bound):
        t = perf_counter()
        result = fn()
        elapsed = (perf_counter() - t) * 1000
        peak = peak_bytes() - start
        print(f"{label} {elapsed:.3f} ms, cumulative peak growth {peak}/{bound} B", flush=True)
        assert peak <= bound
        return result

    estimate = w.estimate()
    result = measure("build", lambda: w.build(confirm_large=True), estimate.generation_memory)
    measure("export", lambda: w.export(path, confirm_large=True), estimate.generation_memory)
    assert path.stat().st_size == result.stats.encoded_bytes <= estimate.disk
    loaded = measure("load", lambda: World.load(path, confirm_large=True).build(),
                     estimate.generation_memory)
    assert result.fingerprint == loaded.fingerprint

    def simulate():
        runner = TickRunner(loaded.world, {"market": lambda *args: ([], [], [])},
                            seed=42, confirm_large=True, runtime="hot", mode="market")
        runner.step()
        runner.engine.verify()
        assert runner.tick == 2

    measure("start+tick", simulate, estimate.runtime_memory)
    with path.open("rb") as stream:
        digest = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    print(f"file {result.stats.encoded_bytes}/{estimate.disk} B, K={result.stats.nonzero_holdings}, "
          f"sha256={digest.hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    presets = ("small", "agrarian", "industrial", "modern-industrial")
    parser.add_argument("--case", choices=["fixed", "generated", "sparse", *presets], default="fixed")
    parser.add_argument("--chunk", type=int, default=10_000)
    args = parser.parse_args()
    print(platform.platform(), platform.python_version(), "v", ese_kernel.WORLD_VERSION)
    if args.case == "sparse":
        sparse()
    else:
        if args.case in presets:
            world = World.preset(args.case, version=1, seed=42, precision=2,
                                 rate_precision=6, batch_size=args.chunk)
        else:
            world = fixed() if args.case == "fixed" else generated(args.chunk)
        with TemporaryDirectory() as folder:
            benchmark(world, args.out or Path(folder) / "initial.bin")
