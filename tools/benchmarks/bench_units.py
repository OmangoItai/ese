"""U1g. Run one case per process, using the market v9 interchange fixture."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ese.units import snapshot
from tools.benchmarks.bench_loader import peak_bytes
from tools.fixtures.interchange import (
    MARKET_CHECKPOINT, MARKET_END, actual_schedule, admit, hot, market, market_world, schedule,
)


def lookup(case):
    raw = json.loads(MARKET_CHECKPOINT.read_bytes())
    state = raw if case == "integer" else snapshot(raw)
    count = 10000
    qty = None
    start = perf_counter_ns()
    for _ in range(count):
        balance = state["business"]["debts"]["0"]["outstanding"]
        if case == "both":
            qty = state["book"]["orders"][0]["qty"]
    elapsed = perf_counter_ns() - start
    assert balance == (515 if case == "integer" else Fraction(103, 20))
    assert qty == (1 if case == "both" else None)
    return dict(reads=count, total_ns=elapsed, ns_per_read=elapsed / count)


def simulation(case):
    mode, output = case.split("-")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "reports.jsonl"
        stream = output == "stream"
        policies = dict(decide=actual_schedule if mode == "actual" else schedule,
                        market=market, admit=admit)
        runner = hot(market_world(), policies, units=mode,
                     reports=stream, report_log=path if stream else None, hashes=False)
        start = perf_counter_ns()
        reports = runner.run(10)
        elapsed = perf_counter_ns() - start
        assert runner.completed == 10 and reports == runner.defaults == runner.state_hash == []
        assert path.exists() == stream
        lines = 0
        if stream:
            with path.open(encoding="utf-8") as rows:
                for lines, row in enumerate(rows, 1):
                    assert json.loads(row)["tick"] == lines
            assert lines == 10
        digest = sha256(runner.engine.snapshot().encode()).hexdigest()
        assert digest == MARKET_END
        return dict(ticks=10, total_ns=elapsed, lines=lines, sha256=digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["integer", "debt", "both", "storage-quiet",
                                         "storage-stream", "actual-quiet", "actual-stream"])
    case = parser.parse_args().case
    result = simulation(case) if "-" in case else lookup(case)
    print(json.dumps(dict(case=case, peak_rss_bytes=peak_bytes(), **result)))
