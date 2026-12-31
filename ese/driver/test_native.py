"""C1. Compile once per program, then execute the binary directly without Python on PATH."""
import json
import os
import subprocess
from functools import partial

import pytest

from ese.compiler.adapter import build_native
from ese_driver import decide, kernel
from market_fixture import sample_market
from test_scopes import world
from tick_runner import TickRunner, build_world

# 逐轮对照需要原生程序默认返回明细和摘要。同一测试工程的策略重建共用 Debug 产物。
build_debug_native = partial(build_native, debug=True)


BASE = """
from ese import decide, kernel, interrupt, terminate, Fill, RegulateDecl
priority = {1: 1, 2: 2}

@decide(labels=[1, 2], mode="once")
def group(subjects, plan):
    if kernel.mode == "allocate":
        return plan, 30
    for e in kernel.subjects:
        plan.production[kernel.tick].add(entity_id=subjects[e]["entity_id"], recipe=8, batches=2)
        if kernel.tick == 1:
            plan.production[3].add(entity_id=e, recipe=8, batches=5)
        if kernel.tick == 2:
            batch = plan.production[3]
            if len(batch.find(entity_id=e)) == 1:
                batch.update({"batches": 3}, entity_id=e)
    return plan, 1

def declare_bankruptcy(cases):
    if kernel.tick == 2:
        return [6]
    return []

def market():
    return [], [], []
"""


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return tmp_path_factory.mktemp("native")


@pytest.fixture
def binary_world(tmp_path):
    path = tmp_path / "world.bin"
    build_world(world({6: [1, 2], 7: [1]})).write(str(path))
    return path


def execute(binary, *args, fail=False):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    env["PATH"] = os.environ["SystemRoot"] + r"\System32" if os.name == "nt" else ""
    p = subprocess.run([binary, *map(str, args)], env=env, capture_output=True, encoding="utf8",
                       errors="replace", timeout=40)
    if fail:
        assert p.returncode != 0, p.stdout
        return p.stderr
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def test_exit_rebinds_runtime_subjects_and_hot_snapshot_round_trip(project, binary_world, tmp_path):
    binary = build_debug_native(BASE, project)
    assert "pyo3" not in (project / "Cargo.lock").read_text(encoding="utf8")
    checkpoint, end, back = (tmp_path / s for s in ("checkpoint", "end", "back"))
    build = ["--world", binary_world, "--mode", "market", "--seed", 7]
    execute(binary, *build, "--ticks", 4, "--save", end)
    execute(binary, *build, "--ticks", 1, "--save", checkpoint)
    result = execute(binary, "--load", checkpoint, "--ticks", 3, "--save", back)
    assert [[row[3][0] for row in tick["moves"]] for tick in result["reports"]] == [[7], [7, 7], [7]]
    assert read(end)["business"]["outputs"] == {"71": 13}
    assert read(end)["business"]["bankrupt"] == [6]
    assert end.read_bytes() == back.read_bytes()

    @decide(labels=[1, 2], mode="once")
    def hot(subjects, plan):
        assert tuple(kernel.subjects) == (7,)
        plan.production[kernel.tick].add(entity_id=7, recipe=8, batches=2)
        if kernel.tick == 2:
            assert plan.production[3].update({"batches": 3}, entity_id=7) == 1
        return plan, 1

    policy = dict(market=sample_market, decide=hot, priority={1: 1, 2: 2},
                  declare_bankruptcy=lambda cases: [6] if kernel.tick == 2 else [])
    runner = TickRunner.load(checkpoint, policy, runtime="hot")
    runner.step()
    day2 = runner.save(2, tmp_path / "hot")
    execute(binary, "--load", day2, "--ticks", 2, "--save", back)
    runner.run(2)
    assert runner.engine.snapshot().encode() == back.read_bytes() == end.read_bytes()


MACROS = """
@interrupt(when=lambda: kernel.tick == 2)
def pause():
    kernel.state["gov"]["trace"] = 1

@interrupt(when=lambda: kernel.tick == 2)
def resume():
    kernel.state["gov"]["trace"] = kernel.state["gov"]["trace"] * 10 + 2
    kernel.run()

@terminate(when=lambda: kernel.tick == 4)
def finish():
    kernel.state["gov"]["trace"] = kernel.state["gov"]["trace"] * 10 + 3
"""


def test_control_cursor_log_and_rebuild_with_different_strategy(project, binary_world, tmp_path):
    binary = build_debug_native(BASE + MACROS, project)
    paused, stop, log, branch = (tmp_path / s for s in ("paused", "stop", "log", "branch"))
    assert "kind" in execute(binary, "--world", binary_world, "--mode", "market",
                             "--moves", tmp_path / "moves", fail=True)
    report = execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 6,
                     "--save", paused, "--log", log)
    assert (report["status"], report["tick"]) == ("paused", 2)
    assert read(paused)["next_macro"] == 1 and read(paused)["state"]["gov"]["trace"] == 1
    raw = paused.read_bytes()
    report = execute(binary, "--load", paused, "--ticks", 5, "--save", stop, "--log", log)
    assert (report["status"], report["tick"]) == ("terminated", 4)
    assert [json.loads(s)["tick"] for s in log.read_text().splitlines()] == [1, 2, 3]
    assert read(stop)["state"]["gov"]["trace"] == 123
    assert read(stop)["next_macro"] == 3
    assert execute(binary, "--load", stop, "--ticks", 1)["tick"] == 5

    # The cursor refers to a position, not a macro name or the old list's hash.
    reordered = BASE + """
@terminate(when=lambda: kernel.tick == 2)
def earlier():
    return None

@interrupt(when=lambda: kernel.tick == 2)
def later():
    kernel.state["gov"]["trace"] = 8
    kernel.run()
"""
    binary = build_debug_native(reordered, project)
    result = execute(binary, "--load", paused, "--version", "v2", "--ticks", 1, "--save", branch)
    assert result["tick"] == 3 and read(branch)["gov"]["trace"] == 8

    # A rebuilt strategy starts at the stored index. A shorter list has no remaining macros.
    binary = build_debug_native(BASE.replace("batches=2", "batches=4"), project)
    execute(binary, "--load", paused, "--version", "new", "--ticks", 2, "--save", branch)
    assert paused.read_bytes() == raw
    assert read(branch)["gov"]["trace"] == 1
    assert read(branch)["strategy_version"] == "new"
    assert read(branch)["business"]["outputs"] == {"71": 15}


SWITCH = """
from ese import decide, kernel, RegulateDecl

@decide(entity_id=7)
def make(me, plan):
    if kernel.mode == "allocate":
        return plan, 30
    if kernel.tick == 1:
        plan.production[3].add(entity_id=7, recipe=8, batches=2)
    else:
        plan.production[kernel.tick].add(entity_id=7, recipe=8, batches=1)
    return plan, 30

def market():
    return [], [], []

def regulate():
    if kernel.tick == 2:
        kernel.switch("allocate", pending="keep")
    return RegulateDecl()

def allocate():
    if kernel.mode == "allocate":
        kernel.plan.production[kernel.tick].add(entity_id=7, recipe=8, batches=5)
        kernel.switch("market", pending="cancel")
    return 30
"""


def test_both_modes_share_one_binary_and_switch_exactly_once(project, binary_world, tmp_path):
    binary = build_debug_native(SWITCH, project)
    pending, end, replay = (tmp_path / s for s in ("pending", "end", "replay"))
    new = ["--world", binary_world, "--mode", "market"]
    execute(binary, *new, "--ticks", 2, "--save", pending)
    assert read(pending)["pending_switch"] == [True, False]
    result = execute(binary, "--load", pending, "--ticks", 2, "--save", replay)
    assert result["mode"] == "market"
    assert [[m[-1] for m in t["moves"]] for t in result["reports"]] == [[2, 5], [1]]
    execute(binary, *new, "--ticks", 4, "--save", end)
    assert replay.read_bytes() == end.read_bytes()
    allocate_result = execute(binary, "--world", binary_world, "--mode", "allocate", "--ticks", 1)
    assert allocate_result["reports"][0]["moves"][0][-1] == 5


def test_p0_save_after_edits_and_switch_precedes_business(project, binary_world, tmp_path):
    pause, branch, end, replay = (tmp_path / s for s in ("manual", "branch", "end", "replay"))
    source = BASE + """
def allocate():
    kernel.plan.production[kernel.tick].add(entity_id=7, recipe=8, batches=1)
    return 30

@interrupt(when=lambda: kernel.tick == 2)
def intervene():
    kernel.save_as(BRANCH)
    kernel.state["schedule"]["queues"]["3"]["production"][1][2] = 7
    kernel.state["gov"]["trace"] = 42
    kernel.switch("allocate", pending="keep")
    if kernel.mode == "allocate" and kernel.state["mode"] == "allocate" and kernel.gov["trace"] == 42:
        kernel.run()
"""
    binary = build_debug_native(source.replace("BRANCH", repr(str(branch))), project)
    report = execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 3,
                     "--interrupt", "--save", pause)
    assert report["status"] == "paused" and read(pause)["completed_tick"] == 0
    assert read(pause)["next_macro"] == 0
    result = execute(binary, "--load", pause, "--ticks", 3, "--save", end)
    assert result["status"] == "completed" and result["mode"] == "allocate"
    saved = read(branch)
    assert (saved["control_tick"], saved["next_macro"]) == (2, 1)
    assert "before" not in saved and saved["state"]["mode"] == "allocate"
    assert saved["applied_switch"] == [True, False]
    assert saved["state"]["gov"]["trace"] == 42
    assert saved["state"]["schedule"]["queues"]["3"]["production"][1][2] == 7
    execute(binary, "--load", branch, "--ticks", 2, "--save", replay)
    assert read(end)["business"]["outputs"] == {"71": 12}
    assert end.read_bytes() == replay.read_bytes()
    # 已处理的切换不需要再次调用旧入口。
    updated = build_debug_native("def allocate(): return 30", project)
    assert execute(updated, "--load", branch, "--ticks", 1)["mode"] == "allocate"


def test_failed_switch_missing_entry_and_corrupt_snapshot(project, binary_world, tmp_path):
    conflict = SWITCH.replace("    return [], [], []", """
    if kernel.tick == 2:
        kernel.switch("market", pending="cancel")
    return [], [], []
""")
    binary = build_debug_native(conflict, project)
    original, output = tmp_path / "original", tmp_path / "output"
    execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 1, "--save", original)
    raw = original.read_bytes()
    message = execute(binary, "--load", original, "--ticks", 1, "--save", output, fail=True)
    assert "冲突" in message and not output.exists() and original.read_bytes() == raw
    output.write_text("{", encoding="utf8")
    assert "解码" in execute(binary, "--load", output, "--ticks", 1, fail=True)
    data = read(original)
    assert data["mode"] == "market"
    del data["mode"]
    for fields in ({}, {"mode": False}, {"mode": "other"}, {"mode": {"market": None}}):
        output.write_text(json.dumps(data | fields), encoding="utf8")
        assert "mode" in execute(binary, "--load", output, "--ticks", 0, fail=True)
    data["mode"] = "market"
    data["tick"] = 0
    output.write_text(json.dumps(data), encoding="utf8")
    assert "轮次" in execute(binary, "--load", output, "--ticks", 1, fail=True)
    binary = build_debug_native("def allocate():\n    return 1\n", project)
    assert "market" in execute(binary, "--load", original, "--ticks", 1, fail=True)


def test_market_views_and_bank_execute_user_fills(project, binary_world):
    source = """
from ese import decide, kernel, Fill

@decide(entity_id=6)
def sell(me, plan):
    plan.goods_orders[1].add(good_id=71, seller_id=6, qty=1, price_min=3, price_max=7, deleted_at=2)
    return plan, 30

@decide(entity_id=3)
def buy(me, plan):
    plan.goods_orders[1].add(good_id=71, buyer_id=3, qty=1, price_min=3, price_max=7, deleted_at=2)
    return plan, 30

def market():
    bids = kernel.orders.goods
    buy, sell = bids
    price = kernel.pricing(buy, sell)
    return [Fill(6, 3, 71, 1, price, ask_order=sell["order_id"], bid_order=buy["order_id"])], [], []

def admit(fill):
    due = kernel.plan.goods[kernel.tick].find()
    return (len(kernel.orders.goods) == 2 and len(due) == 1
            and due[0]["price"] == fill["price"] == 5 and fill["qty"] == 1)
"""
    binary = build_debug_native(source, project)
    result = execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 1)
    accepted, = result["reports"][0]["accepted"]
    assert accepted["order_id"] == 2 and accepted["price"] == 5
    from ese_driver import run
    assert run(world={"path": binary_world}, strategies=binary, seed=0, ticks=1,
               runtime="compiled", mode="market") == result
    refusing = source.replace("    price = kernel.pricing(buy, sell)", """    price = kernel.pricing(buy, sell)
    if price is None:
        return [], [], []""")
    refusing += "\ndef pricing(buyer, seller): return None\n"
    binary = build_debug_native(refusing, project)
    result = execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 1)
    assert result["reports"][0]["accepted"] == []
    restricted = source + "\ndef pricing(buyer, seller): return kernel.gov['tax_ratio']\n"
    binary = build_debug_native(restricted, project)
    assert "kernel.gov" in execute(binary, "--world", binary_world, "--mode", "market",
                                   "--ticks", 1, fail=True)


def test_trial_quotes_require_original_views(project, tmp_path):
    source = """
from ese import decide, kernel, Fill

@decide(labels=[2], mode="once")
def group(subjects, plan):
    plan.goods_orders[1].add(buyer_id=3, good_id=71, qty=1, price_min=3, price_max=7, deleted_at=2)
    plan.goods_orders[1].add(seller_id=6, good_id=71, qty=1, price_min=3, price_max=7, deleted_at=2)
    plan.loan_orders[1].add(seller_id=4, good_id=0, qty=10, price_min=1, price_max=3,
                            duration=5, deleted_at=2)
    plan.loan_orders[1].add(buyer_id=6, good_id=0, qty=10, price_min=1, price_max=3,
                            duration=3, deleted_at=2)
    return plan, 30

def copy_row(row):
    copied = {}
    for key in row:
        copied[key] = row[key]
    return copied

def market():
    buy, sell = kernel.orders.goods
    lender, borrower = kernel.orders.loans
    case = kernel.gi.households[3].population
    price = kernel.pricing(copy_row(buy) if case == 2 else buy, sell)
    rate = kernel.lending(buy=borrower, sell=copy_row(lender) if case == 3 else lender)
    return ([Fill(6, 3, 71, 1, price, ask_order=sell["order_id"], bid_order=buy["order_id"])],
            [Fill(4, 6, 0, 10, rate, 3, ask_order=lender["order_id"], bid_order=borrower["order_id"])], [])

def admit(fill):
    return True
"""
    binary = build_debug_native(source, project)
    definition = world({3: [2], 4: [2], 6: [2]})
    for case in (1, 2, 3):
        definition["households"][3] = (case, 30)
        path = tmp_path / f"quotes-{case}"
        build_world(definition).write(str(path))
        result = execute(binary, "--world", path, "--mode", "market", "--ticks", 1, fail=case != 1)
        if case == 1:
            assert [f["price"] for f in result["reports"][0]["accepted"]] == [2, 5]
        else:
            assert "原始挂单" in result


def test_rebuild_reschedules_only_changed_domains_and_keeps_unconsumed_rows(project, binary_world, tmp_path):
    original = """
from ese import decide, kernel

@decide(entity_id=8)
def stable(me, plan):
    plan.production[3].add(entity_id=8, recipe=8, batches=4)
    return plan, 30

@decide(labels=[1], mode="once")
def old(subjects, plan):
    plan.production[2].add(entity_id=6, recipe=8, batches=3)
    return plan, 30

def market():
    return [], [], []
"""
    replacement = """
from ese import decide, kernel

@decide(labels=[1], mode="each")
def new(me, plan):
    plan.production[2].add(entity_id=me["entity_id"], recipe=8, batches=1)
    return plan, 5

@decide(entity_id=8)
def unchanged_members(me, plan):
    plan.production[kernel.tick].add(entity_id=8, recipe=8, batches=100)
    return plan, 1

def market():
    return [], [], []
"""
    old, rebuilt = tmp_path / "old", tmp_path / "rebuilt"
    binary = build_debug_native(original, project)
    execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 1, "--save", old)
    initial = old.read_bytes()
    binary = build_debug_native(replacement, project)
    report = execute(binary, "--load", old, "--version", "v2", "--ticks", 2, "--save", rebuilt)
    assert old.read_bytes() == initial
    assert [[m[-1] for m in tick["moves"]] for tick in report["reports"]] == [[3, 1, 1], [4]]
    assert read(rebuilt)["scopes"] == [[6], [7], [8]]
    assert read(rebuilt)["next_decision"] == [7, 7, 31]


def test_periodic_checkpoint_and_p0_replay_after_native_failure(project, binary_world, tmp_path):
    checkpoint, branch, final = (tmp_path / s for s in ("50", "p0", "final"))
    source = """
from ese import kernel, interrupt, decide

@decide(entity_id=6)
def scheduled(me, plan):
    batch = plan.production[53]
    batch.add(entity_id=6, recipe=8, batches=1)
    batch.update({"batches": 9223372036854775807}, entity_id=6)
    return plan, 100

@interrupt(when=lambda: kernel.tick == 53)
def mark():
    kernel.save_as(BRANCH)
    kernel.run()

def market():
    return [], [], []
"""
    binary = build_debug_native(source.replace("BRANCH", repr(str(branch))), project)
    initial = ["--world", binary_world, "--seed", 1, "--mode", "market"]
    first = execute(binary, *initial, "--ticks", 60, "--save", final,
                    "--checkpoint-every", 10, "--checkpoint", checkpoint, fail=True)
    assert "tick=53" in first and "P3.5" in first
    assert not final.exists() and read(checkpoint)["tick"] == 51
    assert read(branch)["control_tick"] == 53 and "before" not in read(branch)
    saved = checkpoint.read_bytes()
    again = execute(binary, "--load", checkpoint, "--ticks", 3, fail=True)
    assert first == again and checkpoint.read_bytes() == saved
    legacy = tmp_path / "legacy"
    legacy.write_text(json.dumps(dict(read(branch), before={"unused": True})), encoding="utf8")
    for path in (branch, legacy):
        assert execute(binary, "--load", path, "--ticks", 1, fail=True) == first
    @decide(entity_id=6)
    def already_scheduled(me, plan):
        raise AssertionError("第 101 轮前不应再次决策")

    policy = dict(market=sample_market, decide=already_scheduled)
    hot = TickRunner.load(checkpoint, policy, runtime="hot", hashes=True)
    hot.run(2)
    native = execute(binary, "--load", checkpoint, "--ticks", 2, "--hashes", "on")
    assert native["state_hash"] == hot.state_hash
    # 反向交接。热端从初始世界独立生成第 50 轮末档，再把第 53 轮 P0 交给原生。
    from ese_driver import interrupt

    hot_checkpoint, hot_branch = tmp_path / "hot50", tmp_path / "hot53"

    @decide(entity_id=6)
    def schedule_hot(me, plan):
        plan.production[53].add(entity_id=6, recipe=8, batches=9223372036854775807)
        return plan, 100

    @interrupt(when=lambda: kernel.tick == 53)
    def mark_hot():
        kernel.save_as(hot_branch)
        kernel.run()

    reverse = TickRunner({"path": binary_world}, dict(policy, decide=schedule_hot), seed=1,
                         mode="market", runtime="hot", macros=[mark_hot], hashes=True,
                         checkpoint_every=10, checkpoint=hot_checkpoint)
    with pytest.raises(ValueError, match=r"tick=53 P3\.5"):
        reverse.run(53)
    assert hot_checkpoint.read_bytes() == saved
    assert reverse.state_hash[50:] == native["state_hash"]
    assert execute(binary, "--load", hot_checkpoint, "--ticks", 3, fail=True) == first
    assert execute(binary, "--load", hot_branch, "--ticks", 1, fail=True) == first
    assert hot_checkpoint.read_bytes() == saved
    hot_p0 = TickRunner.load(branch, policy, runtime="hot")
    for runner in (hot, hot_p0):
        with pytest.raises(ValueError, match=r"tick=53 P3\.5"):
            runner.step()


def test_native_subject_fields_and_dynamic_access(project, binary_world):
    source = """
from ese import kernel, decide

def count_orders(me):
    return len(me["orders"])

@decide(entity_id=6)
def each(me, plan):
    if me["entity_id"] != 6 or me["ledger"][71]["hold"] != 4:
        return plan, 0
    return plan, 1

@decide(labels=[1], mode="once")
def grouped(subjects, plan):
    if subjects[7]["entity_id"] == 7 and subjects[7]["wage_per_tick"] == 5:
        return plan, 1
    return plan, 0

@decide(entity_id=3)
def indirect(me, plan):
    if count_orders(me) or me["entity_id"] != 3:
        return plan, 0
    return plan, 1

@decide(entity_id=4)
def dynamic(me, plan):
    key = "orders" if kernel.tick == 1 else "debts"
    if me[key] or me.entity_id != 4:
        return plan, 0
    return plan, 1

def market():
    return [], [], []
"""
    binary = build_debug_native(source, project)
    generated = (project / "src" / "program.rs").read_text(encoding="utf8")
    assert '("each",0)=>Some(&["entity_id","ledger"])' in generated
    assert '("grouped",0)=>Some(&["entity_id","wage_per_tick"])' in generated
    assert '("indirect",0)=>Some(&["entity_id","orders"])' in generated
    assert '("dynamic",0)=>' not in generated
    result = execute(binary, "--world", binary_world, "--mode", "market", "--ticks", 1)
    assert result["ticks"] == 1
