"""C6.5. One executable, multiple precision contexts and a live P0 change."""
import json

from ese.compiler.translate import Translator
from ese_fixtures.interactive import command, event, finish, initial, receive, wire
from tools.fixtures.interchange import market_world
from ese_fixtures.native import build_debug_native, execute
from driver.tick_runner import build_world


SOURCE = """
from ese import kernel
PRICE = 2.5

def allocate():
    queue = kernel.plan.goods[5]
    if kernel.gi.entities[6].cash == 6000:
        row = {"seller_id": 6, "buyer_id": 4, "good_id": 2, "qty": 100, "price": 250}
        if kernel.tick == 2:
            row["extra"] = 1
        queue.add(row)
    else:
        if kernel.tick == 4:
            queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price="invalid")
        queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=PRICE)
        queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=2.675)
        queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price="2.675")
        queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=kernel.fixed(2.5, precision="p"))
        p = queue.find(price=PRICE)[-1]["price"]
        if not (2.4999 < p < 2.5001):
            return 0
        key = 5 / 2
        prices = {key: 1}
        if p not in prices or prices[p] != 1:
            return 0
        prices[p] = 2
        if len(prices) != 1 or prices[key] != 2:
            return 0
        queue.add(seller_id=6, buyer_id=4, good_id=2, qty=1, price=p / 3 * 3)
        kernel.plan.loans[5].add(seller_id=3, buyer_id=5, good_id=0, qty=1, price=0.125, duration=1)
        kernel.plan.employment[5].add(seller_id=3, buyer_id=5, good_id=1, qty=3, price=PRICE)
    return 1

def admit(fill):
    return True
"""


def test_literal_slots_follow_mode_world_restore_and_pause(tmp_path):
    code = Translator(SOURCE, "units.py", native=True).generate()
    assert "host.constant(" in code
    assert code.count("Value::Float(2.5f64)") == 1
    assert code.count('Value::str("2.675")') == 1
    binary = build_debug_native(SOURCE, tmp_path / "program", filename="units.py")
    saved = tmp_path / "end"

    def check(prices, rates=()):
        queues = json.loads(saved.read_bytes())["schedule"]["queues"]["5"]
        assert [item["price"] for item in queues["goods"]] == prices
        if rates:
            assert [item["price"] for item in queues["loans"]] == list(rates)
            assert [item["qty"] for item in queues["employment"]] == [3] * len(rates)

    for precision in (3, 2):
        world = tmp_path / str(precision)
        build_world(dict(market_world(), precision=precision)).write(str(world))
        options = initial(world, 1, "allocate")
        execute(binary, *options, "--units", "storage", "--save", saved)
        check([250])
        error = execute(binary, *initial(world, 2, "allocate"), "--units", "storage", fail=True)
        assert "tick=2" in error and "extra" in error
        execute(binary, *options, "--units", "actual", "--save", saved)
        two = [250, 267, 268, 250, 250]
        three = [2500, 2675, 2675, 2500, 2500]
        check(two if precision == 2 else three, [125000])
    branch = tmp_path / "branch"
    with wire(binary, *initial(world, 2, "allocate"), "--units", "actual", "--interrupt", "--save", saved) as p:
        assert receive(p) == event()
        command(p, 1, "step")
        assert receive(p) == event(1)
        for i, field in enumerate(("precision", "rate_precision"), 2):
            command(p, i, "set", path=["business", "definition", field], value=3)
        command(p, 4, "save", path=str(branch))
        command(p, 5, "resume")
        assert finish(p)["ticks"] == 2
    check(two + three, [125000, 125])
    end = saved.read_bytes()
    execute(binary, "--load", branch, "--units", "actual", "--ticks", 1, "--save", saved)
    assert saved.read_bytes() == end
    failed = tmp_path / "failed"
    error = execute(binary, *initial(world, 4, "allocate"), "--units", "actual", "--save", failed, fail=True)
    assert "tick=4" in error and "units.py:" in error and "十进制" in error
    assert not failed.exists()
