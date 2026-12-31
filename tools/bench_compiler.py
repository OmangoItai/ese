"""C6 小世界对照。只在新建的源码副本中插入相同的计时和计数探针。"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys
import time

TICKS = 12
SOURCE = """from driver.ese_driver import decide, kernel
from driver.tick_runner import Fill

def stock(me):
    return me["ledger"][2]["hold"]

@decide(labels=[7], mode="each")
def submit(me, plan):
    e = me["entity_id"]
    t = kernel.tick
    if e == 3 and stock(me) >= 1:
        plan.goods_orders[t].add(seller_id=e, good_id=2, qty=1, price_min=2, price_max=3, deleted_at=t+1)
    if e == 4:
        plan.goods_orders[t].add(buyer_id=e, good_id=2, qty=1, price_min=2.5, price_max=2.5, deleted_at=t+1)
    return plan, 1

def market():
    a, b = kernel.orders.goods
    return [Fill(3, 4, 2, 1, 2.5, ask_order=a["order_id"], bid_order=b["order_id"])], [], []

def admit(fill):
    return fill["price"] == 2.5

def kind(template):
    return template
"""


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def instrument(src):
    # 锚点变化须重审计量口径，不能默默漏计。
    def inject(file, marker, before="", after=""):
        path = src / file
        text = path.read_text(encoding="utf8")
        if text.count(marker) != 1:
            raise ValueError(f"{file}: {marker!r}")
        path.write_text(text.replace(marker, before + marker + after), encoding="utf8")

    inject("control.rs", "options.validate_outputs()?;", after="""
        let _ = LOAD.set(std::time::Instant::now());""")
    inject("control.rs", "pub fn run(program:", before="""
static LOAD: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
pub(crate) static FIELDS: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
pub(crate) static ENCODE: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
""")
    inject("control.rs", "for i in 0..options.ticks {", before="""
        let load = LOAD.get().unwrap().elapsed().as_nanos();
        let mut times = Vec::new();
""", after="let start = std::time::Instant::now();")
    inject("control.rs", "frame.state = state;", after="times.push(start.elapsed().as_nanos());")
    inject("control.rs", "let finish = |stopped: bool|", before="""
        eprintln!("{}", json!({"load_ns":load, "ticks_ns":times,
            "fields":FIELDS.load(Ordering::Relaxed), "encodes":ENCODE.load(Ordering::Relaxed)}));
""")
    inject("views.rs", "Ok(Value::View(fields.into()))", before="""
        crate::control::FIELDS.fetch_add(fields.len(), std::sync::atomic::Ordering::Relaxed);
""")
    inject("actual.rs", "return Ok(Value::Int(scale.encode(&x)?));", before="""
        crate::control::ENCODE.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
""")


def build(root, out):
    out.mkdir(parents=True)
    copy = out / "source"
    for sub in ("kernel/src", "ese/native", "ese/compiler"):
        shutil.copytree(root / "ese" / sub, copy / sub,
                        ignore=shutil.ignore_patterns("target", "__pycache__"))
    shutil.copyfile(root / "ese/ese/__init__.py", copy / "ese/__init__.py")
    instrument(copy / "ese/native/src")
    sys.path.insert(0, str(copy))
    from ese.compiler.adapter import build_native

    project = out / "program"
    (out / "strategy.py").write_text(SOURCE, encoding="utf8")
    start = time.perf_counter_ns()
    binary = build_native(SOURCE, project, filename="strategy.py", debug=False)
    elapsed = time.perf_counter_ns() - start
    meta = dict(binary=str(binary), build_ns=elapsed, profile="release", python=platform.python_version(),
                rust=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                flags=os.environ.get("RUSTFLAGS"), sha256={str(p.relative_to(out)): digest(p) for p in
                    (binary, project / "Cargo.lock", project / "src/program.rs", out / "strategy.py")})
    (out / "build.json").write_text(json.dumps(meta, indent=2), encoding="utf8")
    print(meta, flush=True)


def peak(process):
    if os.name != "nt":
        return None
    import ctypes as ct
    from ctypes import wintypes as wt

    class Counters(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("faults", wt.DWORD), ("peak", ct.c_size_t),
                    ("rest", ct.c_size_t * 7)]

    counters = Counters()
    if not ct.windll.psapi.GetProcessMemoryInfo(wt.HANDLE(int(process._handle)),
                                                ct.byref(counters), ct.sizeof(counters)):
        raise ct.WinError()
    return counters.peak


def compare(folders, out):
    from driver.ese_driver import run
    from driver.tick_runner import build_world

    out.mkdir(parents=True)
    initial = out / "world.bin"
    build_world(dict(n_entities=5, bank_id=1, government_id=2, household_count=0, households={},
                     entity_kinds=["Sink", "Bank", "Government", "Enterprise", "Enterprise"],
                     enterprises={3: ([2], 0), 4: ([], 0)}, labels={3: [7], 4: [7]},
                     goods=[(2, [], 1)], holdings=[(3, 2, 2000), (4, 0, 10000)],
                     recipes={0: ({}, {2: 100}, 0, 1)}, initial_mi={2: 250}, precision=2,
                     rate_precision=6, pay_period=1, tax_ratio=(0, 1))).write(str(initial))
    ns = {}
    exec(SOURCE, ns)
    hot = out / "hot"
    result = run(world={"path": initial}, strategies=dict(decide=ns["submit"], market=ns["market"],
                 admit=ns["admit"], kind=ns["kind"]), ticks=TICKS, runtime="hot", mode="market",
                 seed=42, units="actual", log=out / "hot.jsonl", hashes=True, reports=True,
                 checkpoint=hot, checkpoint_every=TICKS)
    assert len(result["reports"]) == TICKS
    for tick, report in enumerate(result["reports"], 1):
        fill, = report["accepted"]
        assert report["tick"] == tick and (fill["price"], fill["qty"]) == (250, 100)
    assert result["replay_match"] and len(result["state_hash"]) == TICKS + 1
    (out / "hot.json").write_text(json.dumps(result), encoding="utf8")
    print("world", digest(initial), "final", digest(hot), flush=True)
    programs, profiles = [], set()
    for folder in folders:
        meta = json.loads((folder / "build.json").read_bytes())
        assert all(digest(folder / name) == h for name, h in meta["sha256"].items())
        assert (folder / "strategy.py").read_text(encoding="utf8") == SOURCE
        assert meta["profile"] == "release"
        profiles.add((meta["rust"], meta["flags"], meta["python"], digest(folder / "program/Cargo.lock")))
        programs.append(Path(meta["binary"]))
    assert len(profiles) == 1
    samples = [[] for program in programs]
    for rep in range(6):
        detail = rep == 0
        flag = "on" if detail else "off"
        for i, binary in enumerate(programs):
            name = f"{rep}-{i}"
            saved, log = out / name, out / (name + ".jsonl")
            args = [binary, "--world", initial, "--seed", "42", "--mode", "market", "--units",
                    "actual", "--ticks", str(TICKS), "--hashes", flag, "--reports", flag, "--save", saved]
            if detail:
                args.extend(["--moves", log])
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
                stdout, stderr = p.communicate(timeout=30)
                if p.returncode:
                    raise ValueError(stderr.decode())
                metrics = dict(json.loads(stderr), peak_bytes=peak(p), args=list(map(str, args)))
                assert len(metrics["ticks_ns"]) == TICKS
            report = json.loads(stdout)
            assert saved.read_bytes() == hot.read_bytes()
            if detail:
                for key in ("state_hash", "reports", "ticks", "defaults", "fingerprint", "replay_match"):
                    assert report[key] == result[key], key
                rows = lambda path: [json.loads(row) for row in path.read_bytes().splitlines()]
                assert rows(log) == rows(out / "hot.jsonl")
            else:
                assert not report["reports"] and not report["state_hash"] and not log.exists()
                samples[i].append(metrics)
            (out / (name + ".json")).write_text(json.dumps(metrics), encoding="utf8")
            print(name, metrics["fields"], metrics["encodes"], metrics["ticks_ns"], flush=True)
    summary = []
    for binary, runs in zip(programs, samples):
        (fields, encodes), = {(r["fields"], r["encodes"]) for r in runs}
        summary.append(dict(binary=str(binary), fields=fields, encodes=encodes,
                            load_ns=median(r["load_ns"] for r in runs),
                            first_ns=median(r["ticks_ns"][0] for r in runs),
                            later_ns=median(t for r in runs for t in r["ticks_ns"][1:]),
                            peak_bytes=max((r["peak_bytes"] for r in runs if r["peak_bytes"] is not None),
                                           default=None)))
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(summary, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "compare"))
    parser.add_argument("out", type=Path)
    parser.add_argument("inputs", type=Path, nargs="+")
    args = parser.parse_args()
    if args.action == "build":
        root, = args.inputs
        build(root.resolve(), args.out.resolve())
    else:
        compare(args.inputs, args.out.resolve())
