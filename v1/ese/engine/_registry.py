from collections.abc import Callable


class _Slot:
    def __init__(self, name: str):
        self.name = name
        self.primary: Callable | None = None

    def set_primary(self, func: Callable) -> None:
        self.primary = func

    def get(self) -> Callable | None:
        return self.primary


class _StrategyRegistry:
    def __init__(self):
        self._slots: dict[str, _Slot] = {
            "firm": _Slot("firm"),
            "household": _Slot("household"),
            "government": _Slot("government"),
            "allocation": _Slot("allocation"),
        }
        self._pricing: Callable | None = None

    def set_primary(self, slot: str, func: Callable) -> None:
        self._slots[slot].set_primary(func)

    def set_pricing(self, func: Callable) -> None:
        self._pricing = func

    def get(self, slot: str) -> Callable | None:
        return self._slots[slot].get()

    def get_pricing(self) -> Callable | None:
        return self._pricing


DEFAULT_REGISTRY = _StrategyRegistry()


def reset_default_registry() -> None:
    DEFAULT_REGISTRY._slots = {
        "firm": _Slot("firm"),
        "household": _Slot("household"),
        "government": _Slot("government"),
        "allocation": _Slot("allocation"),
    }
    DEFAULT_REGISTRY._pricing = None
