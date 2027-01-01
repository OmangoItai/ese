"""Observe native P2 callbacks with a test-only Rust dependency. See ese/tests/driver/test_parallel.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from driver.tick_runner import build_world
from ese.compiler.adapter import build_native
from tools.fixtures.business import world


# Each process executes the probe on tick 2 only. A timeout is a test failure.
PROBE = """
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
use std::time::{Duration, Instant};

static ARRIVED: AtomicU32 = AtomicU32::new(0);
static DONE: AtomicU32 = AtomicU32::new(0);

pub fn join(id: u32) -> u32 {
    let all = 1 | (1 << 3) | (1 << 5);
    if id == 9 {
        return DONE.load(SeqCst);
    }
    ARRIVED.fetch_or(1 << id, SeqCst);
    let first: u32 = std::env::var("ESE_C4_FIRST").unwrap().parse().unwrap();
    let start = Instant::now();
    while ARRIVED.load(SeqCst) != all ||
            (id != 0 && id != first && DONE.load(SeqCst) & (1 << first) == 0) {
        if start.elapsed() > Duration::from_secs(10) {
            return 0;
        }
        std::thread::yield_now();
    }
    DONE.fetch_or(1 << id, SeqCst);
    id + 1
}
"""

SOURCE = """
from ese import decide, kernel, RegulateDecl, Fill
from probe import join

priority = {1: 1, 2: 2}

def submit(subjects, plan, key, seller, buyer):
    if kernel.tick == 1:
        plan.goods[1].add(seller_id=seller, buyer_id=buyer, good_id=3, qty=1, price=1)
        if key == 3:
            plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=1)
        return 1
    if subjects[buyer]["ledger"][3]["hold"] != 1 or kernel.gov["round"] != 1:
        return 0
    if key == 3:
        for price in [3, 2]:
            plan.goods[2].add(seller_id=3, buyer_id=4, good_id=2, qty=1, price=price)
        plan.goods_orders[2].add(seller_id=3, good_id=2, qty=1, price_min=6, price_max=6, deleted_at=10)
    else:
        plan.goods[2].add(seller_id=8, buyer_id=5, good_id=2, qty=1, price=4)
        plan.goods_orders[2].add(buyer_id=5, good_id=2, qty=1, price_min=6, price_max=6, deleted_at=10)
    return 30 if join(key) == key + 1 else 0

@decide(labels=[2], mode="once")
def second(subjects, plan):
    return plan, submit(subjects, plan, 5, 8, 5)

@decide(labels=[1], mode="once")
def first(subjects, plan):
    return plan, submit(subjects, plan, 3, 3, 4)

def regulate():
    if kernel.tick == 2:
        return RegulateDecl(gov_next={"round": 1 + join(0)})
    return RegulateDecl(gov_next={"round": 1})

def market():
    if kernel.tick == 1:
        return [], [], []
    ask, bid = kernel.orders.goods
    if join(9) != 41 or ask["seller_id"] != 3 or bid["buyer_id"] != 5:
        return None
    return [Fill(3, 5, 2, 1, 6, ask_order=2, bid_order=3)], [], []

def admit(fill):
    return True
"""


def check(folder):
    crate = folder / "probe"
    (crate / "src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text('[package]\nname="probe"\nversion="1.0.0"\nedition="2021"\n')
    (crate / "src/lib.rs").write_text(PROBE, encoding="utf8")
    mapping = {"probe.join": dict(symbol="join", abi="rust", dependency=dict(name="probe", path="probe"),
                                  args=["u32"], returns="u32")}
    program = build_native(SOURCE, folder / "runner", filename=folder / "strategy.py", extensions=mapping)
    initial = folder / "world"
    definition = world(goods=[(2, [], 0), (3, [], 1)], labels={3: [1], 4: [1], 5: [2], 8: [2]},
                       holdings=[(3, 2, 4), (3, 3, 1), (8, 2, 1), (8, 3, 1), (4, 0, 20), (5, 0, 20)])
    build_world(definition).write(str(initial))
    runs = []
    for first in ("3", "5"):
        saved = folder / first
        result = subprocess.run([program, "--world", initial, "--mode", "market", "--ticks", "2",
                                 "--reports", "on", "--hashes", "on", "--save", saved],
                                env={**os.environ, "ESE_C4_FIRST": first}, timeout=40, capture_output=True)
        assert result.returncode == 0, result.stderr.decode()
        record = json.loads(result.stdout)
        tick = record["reports"][1]
        assert tick["cleared_past"] == [0, 1] and tick["cleared_now"] == [4, 5, 6, 7, 8]
        assert [order["price"] for order in tick["accepted"]] == [1, 3, 2, 4, 6]
        assert json.loads(saved.read_bytes())["gov"] == {"round": 2}
        runs.append((record, saved.read_bytes()))
    assert runs[0] == runs[1]
    print("P2 native callbacks overlapped. Reports and snapshots match.", runs[0][0]["fingerprint"])


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(directory))
