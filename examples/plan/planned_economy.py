import allocation  # noqa: F401
import matplotlib.pyplot as plt
import strategies  # noqa: F401 —— import 即注册

from ese import Engine, plot

engine = Engine(
    "config/default.yaml",
    "examples/plan/planned_world.db",
    output_dir="./examples/plan/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=24), prefix="planned_economy")
    plot(plt, output_dir="./examples/plan/results", prefix="planned_economy")
