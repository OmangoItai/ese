import os
from typing import Callable, Dict, List, Optional

from ese.core._registry import DEFAULT_REGISTRY, _StrategyRegistry
from ese.core.entities import AgentOrders
from ese.core.simulator import Simulator


class _Slot:
    def __init__(
        self,
        registry: _StrategyRegistry,
        slot_name: str,
        get_entities_fn: Callable,
        get_simulator: Callable,
    ):
        self._reg = registry
        self._name = slot_name
        self._get_entities = get_entities_fn
        self._get_simulator = get_simulator

    def __call__(self, func):
        self._reg.set_primary(self._name, func)
        return func

    def apply(self, label: str, behavior_fn, **params):
        sim = self._get_simulator()
        state = sim.state
        results = []
        for entity in self._get_entities():
            if hasattr(entity, "is_active") and not entity.is_active:
                continue
            if label not in entity.labels:
                continue
            my_orders = entity.outstanding_orders(state.all_orders)
            orders = AgentOrders(
                my_orders, sim.order_factory, entity_id=entity.id
            )
            result = behavior_fn(entity, orders, sim.mi, state.market, **params)
            results.append(result)
            sim._dispatch_agent_result(state, orders._consume())
        return results


class _AllocationSlot(_Slot):
    def __init__(
        self,
        registry: _StrategyRegistry,
        get_entities_fn: Callable,
        get_simulator: Callable,
    ):
        super().__init__(registry, "allocation", get_entities_fn, get_simulator)

    @property
    def pricing(self):
        def decorator(func):
            self._reg.set_pricing(func)
            return func

        return decorator


class Engine:
    def __init__(
        self, config_path: str, world_db_path: str, output_dir: str = "./output"
    ):
        self._simulator = Simulator(config_path, world_db_path, DEFAULT_REGISTRY)
        self.output_dir = output_dir
        global _DEFAULT_ENGINE
        _DEFAULT_ENGINE = self

    def run(self, n_ticks: int) -> List[Dict]:
        return self._simulator.run(n_ticks)

    def save(self, snapshots: List[Dict], prefix: str = "ese") -> str:
        os.makedirs(self.output_dir, exist_ok=True)

        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import pandas as pd

        df = pd.DataFrame(snapshots)

        csv_path = os.path.join(self.output_dir, f"{prefix}_results.csv")
        df.to_csv(csv_path, index=False)

        plot_fields = [
            ("gini", "Gini"),
            ("unemployment", "Unemployment"),
            ("engel", "Engel"),
            ("active_firms", "Active Firms"),
        ]
        visible = [(col, title) for col, title in plot_fields if col in df.columns]

        if visible:
            n = len(visible)
            cols = min(2, n)
            rows = (n + cols - 1) // cols
            fig, axes = plt.subplots(rows, cols, figsize=(6 * cols, 5 * rows))
            if rows * cols == 1:
                axes = [axes]
            else:
                axes = axes.flatten()

            for i, (col, title) in enumerate(visible):
                axes[i].plot(df["tick"], df[col])
                axes[i].set_title(title)

            for j in range(len(visible), len(axes)):
                axes[j].axis("off")

            fig.tight_layout()
            png_path = os.path.join(self.output_dir, f"{prefix}_results.png")
            fig.savefig(png_path)
            plt.close(fig)

        print(f"Saved {csv_path}" + (f" and {png_path}" if visible else ""))
        return self.output_dir


_DEFAULT_ENGINE: Optional[Engine] = None


def _default_engine() -> Engine:
    if _DEFAULT_ENGINE is None:
        raise RuntimeError("未创建 Engine，请先实例化 Engine 后再运行")
    return _DEFAULT_ENGINE


def reset_default_engine() -> None:
    global _DEFAULT_ENGINE
    _DEFAULT_ENGINE = None


_firm = _Slot(
    DEFAULT_REGISTRY,
    "firm",
    get_entities_fn=lambda: list(_default_engine()._simulator.state.firms.values()),
    get_simulator=lambda: _default_engine()._simulator,
)
_household = _Slot(
    DEFAULT_REGISTRY,
    "household",
    get_entities_fn=lambda: list(
        _default_engine()._simulator.state.households.values()
    ),
    get_simulator=lambda: _default_engine()._simulator,
)
_government = _Slot(
    DEFAULT_REGISTRY,
    "government",
    get_entities_fn=lambda: list(
        _default_engine()._simulator.state.governments.values()
    ),
    get_simulator=lambda: _default_engine()._simulator,
)
_allocation = _AllocationSlot(
    DEFAULT_REGISTRY,
    get_entities_fn=lambda: None,
    get_simulator=lambda: _default_engine()._simulator,
)
