"""R6.1 同档对照。合成正常轮、强停和不同口径，不启动引擎。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from . import r6_compare as rc
    from .r6_report import summarize
else:
    import r6_compare as rc
    from r6_report import summarize


def write(path, data):
    path.write_text(json.dumps(data) + "\n", encoding="utf-8")


def fixture(folder, n, count, reason, **changes):
    rust = folder.name == "rust"
    folder.mkdir(exist_ok=True)
    f, h = n // 6, n - n // 6
    fp = "fnv1a64:96ca6ddb6b3c5630" if n == 500_000 else f"world-{n}"
    sources = {"ese/kernel/Cargo.toml": "manifest", "ese/kernel/Cargo.lock": "lock",
               "ese/kernel/src/runtime/tick.rs": "kernel"}
    start = dict(runtime=folder.name, smoke=n < 50_000, N=n, H=h, F=f, seed=42,
                 build=dict(profile="release", sources=sources))
    if rust:
        sources.update(rc.LEGACY)
    else:
        start["timing_boundary"] = rc.BOUNDARY
        sources["esey/runner.py"] = "adapter"
    write(folder / "start.json", start)
    write(folder / "stages.jsonl", dict(stage="ready", seed=42, private_bytes=100, fingerprint=fp))
    write(folder / "watch.json", dict(reason="memory" if reason == "memory" else "exited",
                                      exit_code=1 if reason == "memory" else 0,
                                      elapsed_ns=50000, peak_private_bytes=500, peak_working_set_bytes=450,
                                      min_available_bytes=300 if reason == "memory" else 4000))
    if reason != "memory":
        write(folder / "end.json", dict(reason=reason, last_tick=count, verified=True))
    ns = 1000 if rust else 2500
    with (folder / "ticks.jsonl").open("wb") as stream:
        for t in range(1, count + 1):
            values = rc._expected(n, t)
            row = dict(tick=t, full_load=True, elapsed_ns=ns, cumulative_ns=ns*t,
                       goods_per_s=n*1e9/ns, loans_per_s=n*1e9/ns, labor_per_s=h*1e9/ns,
                       private_bytes=100+t, delta_bytes=1, growth_bytes=t, working_set_bytes=80,
                       available_bytes=4000, **values)
            if t == count:
                row.update(changes)
            stream.write((json.dumps(row) + "\n").encode())
        if reason == "memory":
            stream.write(b'{"tick":')
    summary = summarize(folder)
    if not rust:
        write(folder / "summary.json", summary | dict(startup_ns=177))


class CompareTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rust, self.esey = Path(tmp.name) / "rust", Path(tmp.name) / "esey"

    def compare(self, valid):
        before = {p.name: p.read_bytes() for p in self.rust.iterdir()}
        result = rc.compare(self.rust, self.esey)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.rust.iterdir()})
        self.assertEqual(result, json.loads((self.esey / "compare.json").read_bytes()))
        self.assertEqual(result["comparable"], valid, result)
        self.assertEqual("esey_over_rust_elapsed" in result, valid)
        self.assertEqual(bool(result["reasons"]), not valid)
        return result

    def test_smoke(self):
        self.assertEqual(len(rc._expected(200, 1)), 35)
        for n in (200, 5000):
            with self.subTest(n=n):
                for folder in (self.rust, self.esey):
                    fixture(folder, n, 3, "smoke")
                result = self.compare(True)
                self.assertEqual(result["common_ticks"], 3)
                self.assertEqual(result["totals"]["goods_trades"], n*3)
                self.assertEqual(result["esey_over_rust_elapsed"], 2.5)
                self.assertEqual(result["esey"]["common"]["mean_per_s"]["labor_trades"],
                                 (n - n//6)*1e9/2500)
                self.assertIsNone(result["rust"]["startup_ns"])
                self.assertEqual(result["esey"]["startup_ns"], 177)
                self.assertEqual(result["esey"]["outside_ticks_ns"], 42500)

    def test_strong_stop_before_or_after_commit(self):
        fixture(self.rust, 500_000, 5, "manual")
        for count in (0, 2):
            fixture(self.esey, 500_000, count, "memory")
            result = self.compare(bool(count))
            self.assertEqual(result["common_ticks"], count)
            self.assertEqual(result["esey"]["reason"], "memory")
            self.assertEqual(result["esey"]["tick_error"], "truncated")
            self.assertFalse(result["esey"]["verified"])
            self.assertEqual(result["rust"]["last_timed_tick"], 5)
            self.assertEqual(result["rust"]["peak_private_bytes"], 500)
            if count:
                self.assertEqual(result["rust"]["common"]["cumulative_ns"], 2000)
                self.assertEqual(result["esey"]["common"]["cumulative_ns"], 5000)

    def test_no_reference_limit_on_esey(self):
        fixture(self.rust, 500_000, 2, "manual")
        fixture(self.esey, 500_000, 9, "manual")
        result = self.compare(True)
        self.assertEqual(result["common_ticks"], 2)
        self.assertEqual(result["esey"]["last_timed_tick"], 9)
        self.assertEqual(result["esey"]["common"]["last_private_bytes"], 102)

    def test_reference_must_match_all_recorded_ticks(self):
        fixture(self.rust, 500_000, 4, "manual")
        self.assertEqual(rc.check_reference(self.rust), 4)
        fixture(self.rust, 500_000, 4, "manual", repaid=0)
        with self.assertRaisesRegex(ValueError, "repaid"):
            rc.check_reference(self.rust)

    def test_mismatched_or_missing_inputs(self):
        fixture(self.rust, 500_000, 3, "manual")
        fixture(self.esey, 200, 3, "smoke")
        self.compare(False)
        fixture(self.esey, 500_000, 3, "manual")
        path = self.esey / "start.json"
        start = json.loads(path.read_bytes())
        for key, value in [("timing_boundary", None), ("seed", 1), ("runtime", "python")]:
            write(path, start | {key: value})
            self.compare(False)
        write(path, start | {"build": start["build"] | {"profile": "debug"}})
        self.compare(False)
        start["build"]["sources"]["ese/kernel/src/runtime/tick.rs"] = "different"
        write(path, start)
        self.assertIn("mismatch: kernel_sha256", self.compare(False)["reasons"])
        fixture(self.esey, 500_000, 3, "manual")
        write(self.esey / "stages.jsonl", dict(stage="ready", seed=42, private_bytes=100,
                                                fingerprint="other"))
        self.compare(False)
        fixture(self.esey, 500_000, 3, "manual")
        (self.rust / "summary.json").unlink()
        self.compare(False)
        with self.assertRaises(ValueError):
            rc.compare(self.rust, self.rust)

    def test_invalid_business_or_measurement(self):
        fixture(self.rust, 200, 3, "smoke")
        for key, bad in [("repaid", 0), ("rejected", False), ("laid_off", None), ("moves", 600),
                         ("delta_bytes", -10), ("goods_per_s", 0), ("growth_bytes", 1)]:
            with self.subTest(key=key):
                fixture(self.esey, 200, 3, "smoke", **{key: bad})
                result = self.compare(False)
                self.assertEqual(result["common_ticks"], 2)
                self.assertIn(f"esey: tick 3: {key}", result["reasons"])
        for changes in ({"tick": 4}, {"cumulative_ns": 100}, {"full_load": False}):
            fixture(self.esey, 200, 3, "smoke", **changes)
            self.compare(False)


if __name__ == "__main__":
    unittest.main()
