import allocation  # noqa: F401
import matplotlib.pyplot as plt
import strategies  # noqa: F401 —— import 即注册

from ese import Engine, plot

engine = Engine(
    "config/default.yaml",
    "examples/town/town_world.db",
    output_dir="./examples/town/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=50), prefix="town")
    plot(plt, output_dir="./examples/town/results", prefix="town")
