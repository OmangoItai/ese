"""C6.4. Inspect static projections before building the executable."""
from textwrap import indent

import pytest

from ese.compiler.translate import Translator


def generated(source):
    return Translator("from ese import decide, kernel\n" + source, "demand.py", native=True).generate()


def test_project_group_through_helpers_unpacking_and_iteration():
    rust = generated("""
def members(rows):
    group = []
    for e in kernel.subjects:
        group.append(rows[e])
    return group

def hold(row, good):
    ledger = row.ledger
    return ledger[good].hold if good in ledger else 0

def owner(row):
    return row.id if "id" in row else row.entity_id

@decide(labels=[1], mode="once")
def submit(group, plan):
    group = members(group)
    seller, buyer = group
    for row in group:
        if owner(row) == owner(seller) and hold(good=71, row=row) > 0:
            return plan, 2
    return plan, 1
""")
    assert '("submit",0)=>Some(&["entity_id","ledger"])' in rust


def test_project_independent_quote_arguments_and_reads_on_assignment_target():
    rust = generated("""
def read(row):
    return row["orders"]

def pricing(buyer, seller):
    alias = buyer
    indices = {}
    indices[alias.wage_per_tick] = 1
    return (1, 1) if read(seller) else (0, 1)

def lending(buyer, seller, bid, ask):
    return (0, 1) if "income" in seller else (1, 1)
""")
    assert '("pricing",0)=>Some(&["wage_per_tick"])' in rust
    assert '("pricing",1)=>Some(&["orders"])' in rust
    assert '("lending",0)=>Some(&[])' in rust
    assert '("lending",1)=>Some(&["income"])' in rust


def test_project_helper_return_and_loop_carried_alias():
    rust = generated("""
def pick(subjects, key):
    return subjects[key]

@decide(labels=[1], mode="once")
def choose(group, plan):
    item = pick(group, 3)
    for e in kernel.subjects:
        if item.orders:
            return plan, 2
        item = group[e]
    return plan, 1
""")
    assert '("choose",0)=>Some(&["orders"])' in rust


def test_project_parallel_unpack_and_enumerated_members():
    rust = generated("""
@decide(labels=[1], mode="once")
def choose(group, plan):
    first, second = group[3], group[4]
    members = []
    members.append(first)
    members.append(second)
    for i, member in enumerate(members, start=1):
        if len(member.orders) == i and first.entity_id != second.entity_id:
            return plan, 2
    return plan, 1
""")
    assert '("choose",0)=>Some(&["entity_id","orders"])' in rust


@pytest.mark.parametrize("alias", ["rows", "link(rows)"])
def test_alias_created_before_append_carries_later_reads(alias):
    rust = generated(f"""
def link(rows):
    return rows

@decide(entity_id=3)
def choose(me, plan):
    rows = []
    alias = {alias}
    rows.append(me)
    return plan, 1 + len(alias[0].orders)
""")
    assert '("choose",0)=>Some(&["orders"])' in rust


@pytest.mark.parametrize("mutation", ["alias.append(me)", "store(rows, me)"])
def test_append_through_alias_or_helper_keeps_all_fields(mutation):
    rust = generated(f"""
def link(rows):
    return rows

def store(rows, member):
    rows.append(member)

@decide(entity_id=3)
def choose(me, plan):
    rows = []
    alias = link(rows)
    {mutation}
    return plan, 1 + len(rows[0].orders)
""")
    assert '("choose",0)=>' not in rust


@pytest.mark.parametrize("body", [
    "key = 'orders' if kernel.tick == 1 else 'debts'\ncount = len(view(me, key))",
    "count = len(me)",
    "row = me\nkey = 'debts'\nexists = key in row",
    "store = {}\nstore[1] = me\ncount = len(store[1].orders)",
    "row = recurse(me)\ncount = len(row.debts)",
    "alias = me\nfor i in range(2):\n    count = len(alias)\n    alias = me",
])
def test_dynamic_keys_whole_records_and_escapes_keep_full_view(body):
    rust = generated("""
def view(row, key):
    return row[key]

def recurse(row):
    return row if kernel.tick else recurse(row)

@decide(entity_id=3)
def choose(me, plan):
""" + indent(body, "    ") + "\n    return plan, 1\n")
    assert '("choose",0)=>' not in rust
