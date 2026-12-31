"""R6.1 汇总专项，仅使用合成日志。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

if __package__:
    from . import r6_report as report
else:
    import r6_report as report


def tick(t, **changes):
    row = dict(tick=t, elapsed_ns=t * 1000, cumulative_ns=t * (t + 1) * 500,
               goods_trades=14, loan_trades=14, labor_trades=12, full_load=True,
               private_bytes=100 + t, working_set_bytes=80 + t, available_bytes=10000 - t)
    return (json.dumps(row | changes) + "\n").encode()


class ReportTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "ticks.jsonl"
        (self.root / "start.json").write_bytes(b'{"runtime":"rust","N":14}')
        (self.root / "stages.jsonl").write_bytes(
            b'{"stage":"ready","private_bytes":100,"fingerprint":"test"}\n')

    def test_interrupt(self):
        self.path.write_bytes(tick(1) + tick(2, full_load=False) + tick(3) + tick(4)[:-1])
        (self.root / "watch.json").write_bytes(
            b'{"reason":"memory","peak_private_bytes":777,"min_available_bytes":300}')
        result = report.summarize(self.root)
        self.assertEqual((result["last_timed_tick"], result["last_full_load_tick"]), (3, 1))
        self.assertEqual(result["tick_error"], "truncated")
        self.assertEqual(result["mean_elapsed_ns"], 2000)
        self.assertEqual(result["mean_per_s"]["labor_trades"], 6_000_000)
        self.assertEqual(result["reason"], "memory")
        self.assertFalse(result["verified"])
        self.assertEqual(result["initial_private_bytes"], 100)
        self.assertEqual(result["peak_private_bytes"], 777)
        self.assertEqual(result["min_available_bytes"], 300)
        self.assertEqual(json.loads((self.root / "summary.json").read_bytes()), result)
        ElementTree.parse(self.root / "curves.svg")

    def test_read_only_prefix(self):
        for bad in (tick(3), tick(2, elapsed_ns=None), tick(2, cumulative_ns=1), b"{}\n"):
            self.path.write_bytes(tick(1) + bad + tick(2))
            result = report.summarize(self.root, progress=True)
            self.assertEqual(result["last_timed_tick"], 1)
            self.assertTrue(result["tick_error"])
            self.assertFalse((self.root / "summary.json").exists())
            self.assertFalse((self.root / "curves.svg").exists())

    def test_before_first_commit(self):
        self.path.write_bytes(b'{"tick":1')
        (self.root / "watch.json").write_bytes(b'{"reason":"exited"}')
        (self.root / "end.json").write_bytes(b'{"reason":"assertion","verified":false}')
        result = report.summarize(self.root)
        self.assertEqual(result["reason"], "assertion")
        self.assertEqual(result["last_timed_tick"], 0)
        self.assertIsNone(result["mean_per_s"])
        ElementTree.parse(self.root / "curves.svg")

    def test_bin_merging(self):
        with self.path.open("wb") as stream:
            for t in range(1, 2050):
                stream.write(tick(t))
        summary, bins = report.accumulate(self.root, False)
        self.assertLessEqual(len(bins), 512)
        self.assertEqual(sum(b[0] for b in bins), 2049)
        self.assertEqual(sum(b[1] for b in bins), summary["cumulative_ns"])
        self.assertEqual(sum(b[2] for b in bins), 2049 * 14)


if __name__ == "__main__":
    unittest.main()
