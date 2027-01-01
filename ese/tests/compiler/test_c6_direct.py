"""C6.3. Inspect the native bindings the C4 and U1 paired runs exercise."""
from inspect import getsource

from ese.compiler.translate import Translator
from tools.fixtures.interchange import actual_schedule


def native(source):
    return Translator("from ese import decide, kernel, Fill\n" + source, "direct.py", native=True).generate()


def test_bind_plan_slots_and_market_declarations_without_named_maps():
    code = native(getsource(actual_schedule) + """
def market():
    ask, bid = kernel.orders.goods
    return [Fill(6, 4, 2, 1, 2.5, bid_order=bid.order_id, ask_order=ask.order_id)], [], []
""")
    assert code.count("host.add(") == 9
    assert code.count("DirectInstruction::Trade") == 4
    assert code.count("DirectInstruction::Order") == 2
    assert code.count("DirectInstruction::Production") == 2
    assert code.count("DirectInstruction::Layoff") == 1
    assert code.count("Value::fill(") == 1
    assert "Value::map(" not in code
    for field in ("entity_id", "seller_id", "buyer_id", "good_id", "qty", "price", "duration"):
        assert f'"{field}".to_owned()' not in code


def test_only_specialize_helpers_when_queue_and_fields_are_known():
    code = native("""
def same(p):
    return p

def schedule(plan):
    batch = plan.cancels[3]
    batch.add(order_id=42, entity_id=6)
    if kernel.tick == 5:
        plan.loans[7].add(seller_id=6, buyer_id=3, good_id=0, price=1, qty=2)
    if kernel.tick == 6:
        plan.goods_orders[7].find(order_id=7)

@decide(entity_id=6)
def person(subject, plan):
    schedule(plan)
    if kernel.tick == 99:
        same(plan).loans[100].add(seller_id=6, buyer_id=3, good_id=0, qty=1, price=0)
    if kernel.tick == 1:
        batch = plan.loans[7]
    else:
        batch = plan.goods[7]
    batch.add(seller_id=6, buyer_id=3, good_id=2, price=1, qty=2)
    return plan, 1
""")
    assert code.count("DirectInstruction::Cancel") == 1
    assert code.count("host.add(") == 1
    assert code.count(',"add",vec![') == 3
    assert code.count(',"find",vec![') == 1


def test_conditional_and_loop_aliases_keep_only_a_common_queue():
    code = native("""
@decide(entity_id=6)
def person(subject, plan):
    batch = plan.production[8] if kernel.tick == 1 else plan.production[9]
    batch.add(entity_id=6, recipe=1, batches=2)
    queue = plan.goods if kernel.tick == 1 else plan.employment
    queue[7].add(seller_id=6, buyer_id=3, good_id=2, price=1, qty=2)
    batch = plan.goods[7]
    for t in range(2):
        batch.add(seller_id=6, buyer_id=3, good_id=2, price=1, qty=2)
        batch = plan.loans[7]
    return plan, 1
""")
    assert code.count("DirectInstruction::Production") == 1
    assert code.count("host.add(") == 1
    assert code.count(',"add",vec![') == 2
