"""场景 2 的决策作用域、挂载校验与当轮声明权限。"""
import json

import pytest

from ese_driver import decide, kernel
from tick_runner import DecideDecl, Listing, TickRunner, build_world


def world(labels=None):
    return dict(n_entities=9, bank_id=1, government_id=2,
                labels={3: [1, 2], 4: [1], 5: [1]} if labels is None else labels,
                goods=[(71, [1, 9], 0)], holdings=[(6, 71, 4)],
                household_count=3, households={3: (1, 30), 4: (1, 40), 5: (1, 50)},
                enterprises={e: ([71], 5) for e in (6, 7, 8)},
                recipes={8: ({}, {71: 1}, 0, 0)}, initial_mi={}, precision=0,
                rate_precision=6, pay_period=10, tax_ratio=(0, 1))


def buy(e):
    return DecideDecl([Listing(71, 1, 10, 10, 9, buyer_id=e)])


def test_each_once_and_entity_override():
    calls = []

    @decide(labels=[1], mode="each")
    def each(me):
        calls.append(me["entity_id"])
        assert me["ledger"][0]["hold"] == 10 * me["entity_id"]
        assert "subjects" not in me
        return {}

    @decide(labels=[1], mode="once")
    def once(subjects):
        calls.append(tuple(subjects))
        return {}

    @decide(entity_id=4)
    def special(me):
        calls.append(("self", me["entity_id"]))
        return {}

    runner = TickRunner(world(), dict(decide=each))
    runner.step()
    assert calls == [3, 4, 5]
    calls.clear()
    runner.mount(dict(decide=once), "2")
    runner.step()
    assert calls == [(3, 4, 5)]
    calls.clear()
    runner.mount(dict(decide=[special, once]), "3")
    runner.step()
    assert calls == [(3, 5), ("self", 4)]


def test_only_matched_labels_count_and_one_mount_cannot_tie_itself():
    calls = []

    @decide(labels=[1, 2, 2, 9], mode="once")
    def group(subjects):
        calls.append(tuple(subjects))
        return {}

    @decide(labels=[3])
    def other(me):
        calls.append(me["entity_id"])
        return {}

    w = world({3: [1, 1, 3], 4: [1, 2], 5: [1, 2, 3, 9]})
    for strategies in ([group, other], [other, group]):
        calls.clear()
        TickRunner(w, dict(decide=strategies, priority={1: -2, 2: -2, 3: 0, 9: 10})).step()
        assert calls == [3, (4, 5)]


def test_tie_is_a_mount_error_before_any_call_and_replacement_is_atomic(tmp_path):
    calls = []

    def fn(me):
        calls.append(me["entity_id"])
        return {}

    rules = [decide(labels=[1])(fn), decide(labels=[2])(fn)]
    tied = dict(decide=rules, priority={1: 10, 2: 10})
    with pytest.raises(ValueError, match="并列"):
        TickRunner(world(), tied)
    with pytest.raises(ValueError, match="priority"):
        TickRunner(world(), dict(decide=rules, priority={1: 10}))
    assert not calls
    runner = TickRunner(world(), dict(tied, decide=[*rules, decide(entity_id=3)(fn)]))
    runner.step()
    assert calls == [3, 4, 5]
    before = runner.engine.snapshot()
    with pytest.raises(ValueError, match="并列"):
        runner.mount(tied, "new")
    assert runner.engine.snapshot() == before
    with pytest.raises(ValueError, match="并列"):
        TickRunner.load(runner.save(1, tmp_path / "save"), tied)
    runner.step()
    assert calls == [3, 4, 5] * 2


def test_lower_tie_does_not_compete_with_a_single_winning_mount():
    calls = []

    @decide(labels=[0, 1], mode="once")
    def group(subjects):
        calls.append(tuple(subjects))
        return {}

    @decide(labels=[2])
    def lower(me):
        pytest.fail("低优先级不应胜出")

    @decide(labels=[3])
    def also_lower(me):
        pytest.fail("低优先级不应胜出")

    @decide(labels=[4], mode="once")
    def absent(subjects):
        pytest.fail("空作用域不应调用")

    strategies = dict(decide=[lower, group, also_lower, absent], priority={0: 5, 1: 5, 2: 1, 3: 1})
    TickRunner(world({3: [0, 1, 2, 3], 4: [0, 3]}), strategies).step()
    assert calls == [(3, 4)]


@pytest.mark.parametrize("bad", [
    dict(priority={1: True}), dict(priority={1: float("nan")}), dict(priority=[]),
    dict(decide={"entities": {None: dict}}), dict(decide={"entities": {9: dict}}),
    dict(decide={"labels": {True: dict}}), dict(decide={"labels": {-1: dict}}),
    dict(decide=[decide(entity_id=4)(dict), decide(entity_id=4)(dict)]),
])
def test_invalid_configuration_rejected_during_mount(bad):
    with pytest.raises(ValueError):
        TickRunner(world(), bad)


def test_subject_roster_for_rules_and_priority_across_file_and_resume(tmp_path):
    path = tmp_path / "world.bin"
    build_world(world()).write(str(path))
    roster = tmp_path / "names.csv"
    roster.write_text("kind,id,name\nentity_label,1,工业\nentity_label,2,汽车\n"
                      "good_label,9,工业\ngood_label,1,电力\n", encoding="utf8")
    calls = []

    @decide(labels=["工业"], mode="once")
    def group(subjects):
        calls.append((kernel.tick, tuple(subjects)))
        return {}

    @decide(labels=["汽车"])
    def car(me):
        calls.append((kernel.tick, me["entity_id"]))
        return {}

    strategies = dict(decide=[group, car], priority={"工业": 1, "汽车": 2}, roster=roster)
    with pytest.raises(ValueError, match="主体标签"):
        TickRunner(dict(path=path), dict(strategies, roster=None))
    runner = TickRunner(dict(path=path), strategies)
    runner.step()
    checkpoint = runner.save(1, tmp_path / "checkpoint")
    assert "工业" not in checkpoint.read_text(encoding="utf8")
    copy = TickRunner.load(checkpoint, strategies)
    copy.step()
    assert calls == [(1, 3), (1, (4, 5)), (2, 3), (2, (4, 5))]
    ref = TickRunner(world(), {})
    ref.run(2)
    assert copy.engine.snapshot() == ref.engine.snapshot()
    with pytest.raises(ValueError, match="电力"):
        runner.mount(dict(strategies, priority={"电力": 10}), "2")
    roster.write_text("kind,id,name\nentity_label,1,工业\nentity_label,2,工业\n", encoding="utf8")
    with pytest.raises(ValueError, match="工业"):
        runner.mount(dict(decide=group, roster=roster), "3")


def test_group_view_is_complete_read_only_and_only_includes_selected_subjects():
    @decide(entity_id=4)
    def excluded(me):
        return {}

    @decide(labels=[1], mode="once")
    def group(subjects):
        assert tuple(subjects) == (3, 5, 6)
        with pytest.raises(KeyError):
            _ = subjects[4]
        with pytest.raises(TypeError):
            subjects[4] = {}
        with pytest.raises(TypeError):
            subjects[3]["ledger"][0]["hold"] = 0
        assert subjects[3]["labels"] == (1,)
        company = subjects[6]
        assert company["wage_per_tick"] == 5 and company["production_goods"] == (71,)
        assert {"employment", "debts", "orders", "production", "payroll"} <= company.keys()
        if kernel.tick == 1:
            return {6: DecideDecl(production=[(8, 2)]), 3: buy(3), 5: buy(5)}
        assert company["ledger"][71]["hold"] == 6
        assert [subjects[e]["orders"][0]["order_id"] for e in (3, 5)] == [0, 1]
        return {e: DecideDecl(cancels=[subjects[e]["orders"][0]["order_id"]]) for e in (3, 5)}

    r = TickRunner(world({e: [1] for e in (3, 4, 5, 6)}), dict(decide=[group, excluded]))
    r.run(2)
    assert not json.loads(r.engine.snapshot())["book"]["orders"]


@pytest.mark.parametrize("bad", [
    {4: buy(4)}, {4: DecideDecl(layoffs=1)}, {6: DecideDecl(production=[(8, 1)])},
    {5: buy(4)}, {5: DecideDecl(cancels=[0])}, {True: {}}, {0: {}}, {"4": {}},
])
def test_invalid_last_instruction_rejects_entire_scope_before_matching(bad):
    @decide(entity_id=4)
    def special(me):
        return buy(4) if kernel.tick == 1 else {}

    @decide(labels=[1], mode="once")
    def group(subjects):
        assert 4 not in subjects
        return {} if kernel.tick == 1 else {3: buy(3), **bad}

    r = TickRunner(world(), dict(decide=[group, special]))
    r.step()
    before = r.engine.snapshot()
    with pytest.raises(ValueError):
        r.step()
    assert r.engine.snapshot() == before


def test_each_cannot_act_for_another_member_of_the_same_label():
    @decide(labels=[1])
    def each(me):
        return buy(4) if me["entity_id"] == 3 else {}

    r = TickRunner(world(), dict(decide=each))
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="自己"):
        r.step()
    assert r.engine.snapshot() == before


def test_cancel_does_not_disclose_whether_another_scope_has_an_order():
    @decide(entity_id=3)
    def seller(me):
        return buy(3) if kernel.tick == 1 else {}

    @decide(entity_id=4)
    def other(me):
        assert not me["orders"]
        return {} if kernel.tick == 1 else DecideDecl(cancels=[order_id])

    runner = TickRunner(world(), dict(decide=[seller, other]))
    runner.step()
    errors = []
    for order_id in (0, 999):
        with pytest.raises(ValueError) as error:
            runner.step()
        errors.append(str(error.value))
    assert errors[0] == errors[1] and runner.tick == 2


def test_queue_merge_by_minimum_member_then_submission_order():
    @decide(labels=[1], mode="once")
    def group(subjects):
        return {5: buy(5), 3: buy(3)}

    @decide(labels=[2])
    def other(me):
        assert not me["orders"]
        return buy(4)

    w = world({3: [1], 4: [2], 5: [1]})
    for rules in ([other, group], [group, other]):
        r = TickRunner(w, dict(decide=rules, priority={1: 1, 2: 100}))
        r.step()
        assert [o["buyer_id"] for o in json.loads(r.engine.snapshot())["book"]["orders"]] == [5, 3, 4]


def test_bankrupt_members_removed_before_decision_and_authorization():
    calls = []

    @decide(labels=[1], mode="once")
    def group(subjects):
        calls.append(tuple(subjects))
        return {} if kernel.tick == 1 else {6: DecideDecl(production=[(8, 1)])}

    @decide(labels=[2])
    def other(me):
        calls.append(me["entity_id"])
        return {}

    r = TickRunner(world({6: [1], 7: [2], 8: [1]}),
                   dict(decide=[group, other], declare_bankruptcy=lambda states: [6] if 6 in states else []))
    r.step()
    assert calls == [7, (8,)]
    before = r.engine.snapshot()
    with pytest.raises(ValueError, match="作用域"):
        r.step()
    assert r.engine.snapshot() == before
