# ESE · Economic Simulation Engine

**English** · [简体中文](README.zh-CN.md)

## Can a factory run out of steel when the accounts balance?

Two production plans start with the same inventories and end with 750 units of steel. Both cover six production cycles. The only change is the arrival time of the first shipment. Can the factories start their second batch on time?

## What the experiment shows

**A one-tick delay leaves a shortfall of 750 units.** In the industrial model, deliveries scheduled for tick 6 arrive before the factories draw their inputs. Moving that shipment to tick 7 leaves the machinery and household goods factories short on tick 6. The later delivery restores the planned balance, so the closing inventory alone hides the shortage.

| First arrival | Steel shortfall on tick 6 | Closing stock | Deviation from target |
|---|---:|---:|---:|
| Tick 6 | 0 | 750 | 0 |
| Tick 7 | 750 | 750 | 0 |

A second comparison holds final use at 30 per household per five-tick cycle. Gross output includes intermediate goods at each production stage. That explains the difference between the four totals below.

| Model and production network | Households | Firms | Intermediate inputs | Final use | Gross output |
|---|---:|---:|---:|---:|---:|
| [Small](research/loader/figures/small.svg) | 2 | 2 | 15 | 30 | 45 |
| [Agrarian](research/loader/figures/agrarian.svg) | 100 | 20 | 24.60 | 30 | 54.60 |
| [Industrial](research/loader/figures/industrial.svg) | 1,000 | 100 | 25.55 | 30 | 55.55 |
| [Modern industrial](research/loader/figures/modern-industrial.svg) | 10,000 | 1,000 | 53.50 | 30 | 83.50 |

The three monetary columns use each model’s initial prices per household per cycle. These synthetic economies have different consumption baskets. The [study](research/loader/README.md) checks resources against a fixed schedule over ticks 1–30. It makes no predictions about actual trades, welfare or how firms would respond to shortages.

## What you can model

- [Build a world](docs/loader.md) with households, firms, a bank and a government. Set production recipes, wages, initial stocks and delivery times.
- [Write policies](docs/examples.md) for individual agents, groups, a market or a central planner. Follow a [payment through tax and delivery](docs/quickstart.md).
- [Compare strategies](docs/SPEC.md#4-对照实验) across seeds, branch from a saved state and reconcile transactions with the ledger. Change Python policies between ticks or [compile supported strategies](docs/compiler.md) into a native executable.

## Run the steel experiment

From the repository root, use Python 3.12+, uv, Rust with Cargo and a platform linker. The first command builds the Rust extension. The second runs the example below in a temporary directory.

```bash
uv sync --locked
uv run --locked python tools/check_docs.py --examples README.md
```

To change the experiment, save this block as `steel.py` in the repository root and run `uv run --locked python steel.py`. The template uses `钢材` for steel. Inventory events use scaled integers, while the closing balance is already in physical units.

```python
from fractions import Fraction
from ese.loader import World

def steel(arrival):
    draft = World.preset("industrial", version=1, seed=42, precision=2,
                         rate_precision=6, first_steel_arrival=arrival)
    world = draft.build()
    a = draft.analyze()
    assert a.source == "generated" and a.fingerprint == world.fingerprint
    good = next(i for i, row in a.input_output.items() if row.name == "钢材")
    low = min(q for t, i, q in a.industry.inventory if t == 6 and i == good)
    gap = Fraction(max(0, -low), 10**a.precision)
    row = a.input_output[good]
    assert row.balance_error == 0
    return gap, row.on_hand

for arrival in (6, 7):
    gap, closing = steel(arrival)
    print(arrival, gap, closing)
    assert (gap, closing) == ((0, 750) if arrival == 6 else (750, 750))
```

Each row gives the arrival tick, the shortage on tick 6 and the closing stock.

```text
6 0 750
7 750 750
```

Run `uv run --locked python research/loader/reproduce.py` to verify [all ten tables and five figures](research/loader/README.md#6-数据来源与复算) from the four templates.

## Architecture

The [Loader](design/loader/loader.md) creates the initial world. The Python driver and the [native runtime](design/compiler/compiler.md) feed policies into the same [Rust kernel](design/kernel/kernel.md). The kernel checks instructions, schedules work, updates accounts and publishes the information available for the next tick.

![A simulation connects world declarations and policies to the Rust kernel through the loader and runtime](docs/images/en/architecture.svg)

[World generation](docs/images/en/loader.svg) · [Transaction](docs/images/en/economy.svg) · [Compiler](docs/images/en/compiler.svg) · [Kernel](docs/images/en/kernel.svg) · [Tick sequence](docs/images/en/tick.svg) · [Queue dependencies](docs/images/en/queues.svg)

## Explore the project

| Goal | Entry points |
|---|---|
| Reproduce the study | [Research](research/README.md) · [Code](research/loader/reproduce.py) |
| Run a simulation | [Quick start](docs/quickstart.md) · [Manual](docs/README.md) · [API](docs/api.md) |
| Understand the rules | [Design specifications](design/README.md) · [Acceptance scenarios](design/ACCEPTANCE.md) |
| Develop and test | [Developer guide](docs/AISTART.md) · [Roadmap](docs/PLAN.md) · [Verification tools](tools/README.md) |

The detailed guides and research report are in Chinese.
