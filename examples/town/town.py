import allocation  # noqa: F401
import strategies  # noqa: F401 —— import 即注册

from ese import Engine

engine = Engine(
    "config/default.yaml",
    "examples/town/town_world.db",
    output_dir="./examples/town/results",
)

if __name__ == "__main__":
    engine.save(engine.run(n_ticks=50), prefix="town")
