import os

import pytest

from ese.core._registry import (
    DEFAULT_REGISTRY,
    _StrategyRegistry,
    reset_default_registry,
)
from ese.core.entities import (
    Firm,
    Government,
    Household,
    WorldState,
)
from ese.core.data_layer import OrderFactory, Sequence
from ese.core.engine import (
    Engine,
    _AllocationSlot,
    _Slot,
    _allocation,
    _default_engine,
    _firm,
    reset_default_engine,
)
from ese.core.simulator_test import _make_one_firm_one_hh_db, _make_temp_config


class _MockSimulator:
    def __init__(self, state: WorldState):
        self.state = state
        self.mi = None
        self.order_factory = OrderFactory(Sequence())

    def _dispatch_agent_result(self, state, result):
        pass


def _make_mock_sim(firms=None, households=None, governments=None):
    ws = WorldState(
        tick=0,
        firms=firms or {},
        households=households or {},
        governments=governments or {},
    )
    return _MockSimulator(ws)


class TestSlotRegistration:
    def test_call_registers_primary(self):
        reg = _StrategyRegistry()
        sim = _make_mock_sim()
        slot = _Slot(reg, "firm", lambda: [], lambda: sim)

        @slot
        def my_macro(mi, goods):
            pass

        assert reg.get("firm") is my_macro

    def test_call_returns_function(self):
        reg = _StrategyRegistry()
        sim = _make_mock_sim()
        slot = _Slot(reg, "firm", lambda: [], lambda: sim)

        @slot
        def my_macro(mi, goods):
            pass

        assert my_macro.__name__ == "my_macro"


class TestAllocationSlotPricing:
    def test_pricing_registers_and_retrieves(self):
        reg = _StrategyRegistry()
        sim = _make_mock_sim()
        slot = _AllocationSlot(reg, lambda: None, lambda: sim)

        @slot.pricing
        def mid_price(s, d, cfg, market):
            return (s.price + d.price) / 2.0

        assert reg.get_pricing() is mid_price


class TestSlotApply:
    def test_apply_dispatches_to_matching_entities(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm"]),
            2: Firm(id=2, cash=200.0, labels=["workshop"]),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        results = slot.apply("farm", behavior_fn)

        assert len(called) == 1
        assert called[0] == 1
        assert len(results) == 1

    def test_apply_skips_non_matching_labels(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm"]),
            2: Firm(id=2, cash=200.0, labels=["workshop"]),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        slot.apply("nonexistent", behavior_fn)

        assert len(called) == 0

    def test_apply_skips_inactive_entities(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm"], is_active=False),
            2: Firm(id=2, cash=200.0, labels=["farm"], is_active=True),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        results = slot.apply("farm", behavior_fn)

        assert len(called) == 1
        assert called[0] == 2
        assert len(results) == 1

    def test_apply_hits_multiple_matching_labels(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm", "food"]),
            2: Firm(id=2, cash=200.0, labels=["workshop"]),
            3: Firm(id=3, cash=300.0, labels=["farm", "tech"]),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        results = slot.apply("farm", behavior_fn)

        assert sorted(called) == [1, 3]
        assert len(results) == 2

    def test_apply_returns_behavior_fn_results(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm"]),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        def behavior_fn(entity, orders, mi, market):
            return {"capacity": entity.cash}

        results = slot.apply("farm", behavior_fn)

        assert len(results) == 1
        assert results[0] == {"capacity": 100.0}

    def test_apply_passes_extra_params_to_behavior_fn(self):
        reg = _StrategyRegistry()
        firms = {
            1: Firm(id=1, cash=100.0, labels=["farm"]),
        }
        sim = _make_mock_sim(firms=firms)
        slot = _Slot(reg, "firm", lambda: list(sim.state.firms.values()), lambda: sim)

        received_params = {}

        def behavior_fn(entity, orders, mi, market, **kwargs):
            received_params.update(kwargs)

        slot.apply("farm", behavior_fn, target=500.0, quota={"output": 10})

        assert received_params == {"target": 500.0, "quota": {"output": 10}}

    def test_apply_to_household_slot(self):
        reg = _StrategyRegistry()
        households = {
            101: Household(id=101, cash=200.0, labels=["worker"]),
            102: Household(id=102, cash=50.0, labels=["unemployed"]),
        }
        sim = _make_mock_sim(households=households)
        slot = _Slot(reg, "household", lambda: list(sim.state.households.values()), lambda: sim)

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        results = slot.apply("worker", behavior_fn)

        assert called == [101]
        assert len(results) == 1

    def test_apply_to_government_slot(self):
        reg = _StrategyRegistry()
        govs = {
            1: Government(id=1, cash=50000.0, labels=["default"]),
        }
        sim = _make_mock_sim(governments=govs)
        slot = _Slot(
            reg, "government", lambda: list(sim.state.governments.values()), lambda: sim
        )

        called = []

        def behavior_fn(entity, orders, mi, market):
            called.append(entity.id)

        results = slot.apply("default", behavior_fn)

        assert called == [1]
        assert len(results) == 1


@pytest.fixture
def reset_globals():
    reset_default_registry()
    reset_default_engine()
    yield
    reset_default_registry()
    reset_default_engine()


class TestModuleLevelRegistration:
    def test_module_slot_registers_into_default_registry(self, reset_globals):
        @_firm
        def firm_macro(mi, goods, market):
            pass

        assert DEFAULT_REGISTRY.get("firm") is firm_macro

    def test_allocation_slot_and_pricing_register_into_default_registry(
        self, reset_globals
    ):
        @_allocation
        def town_allocation(mi, supply, demand, goods, market, pricing=None):
            return [], [], []

        @_allocation.pricing
        def mid_pricing(supply, demand, config, market):
            return (supply.price + demand.price) / 2.0

        assert DEFAULT_REGISTRY.get("allocation") is town_allocation
        assert DEFAULT_REGISTRY.get_pricing() is mid_pricing

    def test_default_engine_raises_without_engine(self, reset_globals):
        with pytest.raises(RuntimeError):
            _default_engine()

    def test_engine_sets_default_engine(self, reset_globals):
        db_path = _make_one_firm_one_hh_db()
        config_path = _make_temp_config({"noise_type": "none"})
        try:
            engine = Engine(config_path, db_path)
            assert _default_engine() is engine
        finally:
            os.unlink(db_path)
            os.unlink(config_path)

    def test_module_firm_apply_with_real_simulator(self, reset_globals):
        db_path = _make_one_firm_one_hh_db()
        config_path = _make_temp_config({"noise_type": "none"})
        try:
            Engine(config_path, db_path)
            called = []

            def behavior_fn(entity, orders, mi, market):
                called.append(entity.id)

            results = _firm.apply("default", behavior_fn)

            assert called == [101]
            assert len(results) == 1
        finally:
            os.unlink(db_path)
            os.unlink(config_path)

    def test_reset_registry_rebuilds_in_place(self, reset_globals):
        @_firm
        def firm_macro(mi, goods, market):
            pass

        @_allocation.pricing
        def mid_pricing(supply, demand, config, market):
            return 1.0

        assert DEFAULT_REGISTRY.get("firm") is firm_macro
        assert DEFAULT_REGISTRY.get_pricing() is mid_pricing

        reg_before = DEFAULT_REGISTRY
        reset_default_registry()

        assert DEFAULT_REGISTRY is reg_before
        assert DEFAULT_REGISTRY.get("firm") is None
        assert DEFAULT_REGISTRY.get_pricing() is None
