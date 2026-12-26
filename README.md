# ESE — Economic Simulation Engine

**English** · [简体中文](README.zh-CN.md)

Write Python strategies for households, firms, banks, and governments. Run [controlled experiments](docs/SPEC.md#4-对照实验) from the same starting conditions.

[Quick start](#quick-start) · [User guide](docs/SPEC.md) · [Architecture](#architecture) · *Linked documentation is in Chinese.*

A household buys two items for ¥10 each. With a 10% tax, the government collects ¥2 at the time of sale and the firm receives ¥18 on delivery.

![The bank approves the purchase. Blue arrows show payments and green arrows show the goods delivered to the household.](docs/images/en/economy.svg)

What if the bank declines the purchase? [Branch from a saved state](docs/SPEC.md#中断另存与分支续跑) and compare inventories and cash balances.

## Quick start

Install Python 3.12+, uv, and Rust. From the repository root, run `uv sync`, then `uv run python`. Run the [trade example](docs/SPEC.md#1-运行一次) in that session, then compare what the seller earns at two tax rates.

```python
# TODO Untested. Continue from the trade example above.
for tax in [(0, 1), (1, 10)]:
    sim = TickRunner(dict(world, tax_ratio=tax), strategies,
                     mode="market", runtime="hot", seed=42)
    sim.run(2)
    print(sim.ledger_of(3)[0]["hold"])  # Expect 20, then 18
```

## Build a world

Use the [loader](docs/SPEC.md#用-loader-声明世界) to create households and firms in batches. [Assign strategies](docs/SPEC.md#按主体标签挂载决策) by label.

```python
# TODO Untested. Start with a new World instance named draft.
draft.households(100, people_per_household=3, money=500)
```

![Each of 100 households has three people and ¥500, for a total of 300 people and ¥50,000.](docs/images/en/loader.svg)

## Architecture

The [loader](docs/loader/loader.md) builds the world. You can swap Python strategies between ticks or use the [compiler](docs/compiler/compiler.md) to build a native executable from supported Python code. The [Rust kernel](docs/kernel/kernel.md) schedules, validates, and executes instructions and maintains the ledgers.

![Applications run experiments and analyze results. Users define the world and strategies. Both execution paths share one kernel.](docs/images/en/architecture.svg)

[Market and custom allocation](docs/kernel/kernel-tick.md) share [five execution queues](docs/kernel/kernel-tick.md#31-默认市场调度). Independent tasks run in parallel. Their completion order does not affect the result. [Design rationale](docs/kernel/kernel-rationale.md)

<details>
<summary>Kernel modules</summary>

![Three queues hold order requests and five hold execution instructions. The kernel tracks cancellation requests and open orders separately.](docs/images/en/kernel.svg)

</details>

<details>
<summary>Strategy compilation</summary>

![The Python driver can swap strategies between ticks. The compiler translates supported Python code to Rust, and Cargo builds a native executable.](docs/images/en/compiler.svg)

</details>

<details>
<summary>One simulation tick</summary>

![After bank clearing, either the market or a custom strategy matches supply and demand. The kernel then executes instructions, handles deliveries, publishes policy, checks ledgers, and releases statistics.](docs/images/en/tick.svg)

</details>

<details>
<summary>Dependencies between the five queues</summary>

![Goods trades follow loans. Hiring waits for loans and layoffs. Production waits for both hiring and delivery.](docs/images/en/queues.svg)

</details>

## Contributing

[Build and test](docs/AISTART.md#3-构建与验证) · [Acceptance scenarios](docs/ACCEPTANCE.md) · [Development status](docs/PLAN.md)
