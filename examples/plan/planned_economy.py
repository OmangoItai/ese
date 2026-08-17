from ese import Engine

import strategies   # noqa: F401 —— import 即注册
import allocation   # noqa: F401

engine = Engine(
    "config/default.yaml",
    "examples/plan/planned_world.db",
    output_dir="./examples/plan/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=24), prefix="planned_economy")
