"""R6.1 监护专项。只用短暂等待的子进程，不启动引擎。"""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from . import r6_watch as guard
else:
    import r6_watch as guard


class GuardTest(unittest.TestCase):
    def test_compare_missing_and_mismatched_worlds(self):
        with TemporaryDirectory() as tmp:
            batch = Path(tmp)
            for n, right, expected in [(14, None, None), (20, "b", False), (26, "a", True)]:
                for mode, fp in [("rust", "a"), ("python", right)]:
                    scene = batch / mode / str(n)
                    scene.mkdir(parents=True)
                    (scene / "summary.json").write_text(json.dumps(dict(fingerprint=fp)))
                self.assertEqual(guard.compare_initial(batch, n, False), expected is True)
                self.assertIs(json.loads((batch / f"compare-{n}.json").read_bytes())["same_initial"],
                              expected)

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_worker_memory_sample(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            end = folder / "end.json"
            program = (f"import pathlib; pathlib.Path({str(end)!r}).write_bytes("
                       "b'{\"reason\":\"memory\",\"trigger_available_bytes\":524287990}')")
            with guard.suspended([sys.executable, "-B", "-c", program], folder) as child:
                result = guard.watch(child, folder, {})
            self.assertEqual(result["reason"], "memory")
            self.assertEqual(result["shortfall_gb"], 1e-8)

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_release_manual_stop(self):
        root = Path(__file__).resolve().parents[1]
        native = root / "ese/kernel/target/release/examples/r6.exe"
        hot = root / "build/r6/venv/Scripts/python.exe"
        if not (native.exists() and hot.exists()):
            self.skipTest("先用 r6_build.py 构建双端工具")
        for command in ([native], [hot, "-B", "-X", "utf8", root / "tools/r6_hot.py"]):
            with self.subTest(command=command), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "STOP").touch()
                args = [*command, "--output", folder, "--subjects", "20", "--confirm-large",
                        "--smoke", "3"]
                with guard.suspended(list(map(str, args)), folder) as child:
                    result = guard.watch(child, folder, {})
                self.assertEqual(result["exit_code"], 0, (folder / "console.log").read_bytes())
                end = json.loads((folder / "end.json").read_bytes())
                self.assertEqual(end["reason"], "manual")
                self.assertTrue(end["verified"])
                self.assertEqual(end["last_tick"], 0)
                self.assertEqual(result["stage"], "verify")
                self.assertEqual((folder / "ticks.jsonl").read_bytes(), b"")

    def test_threshold_and_deadline(self):
        state = dict(samples=0, max_sample_gap_ns=0, min_available_bytes=None)
        self.assertIsNone(guard.sample(state, 524_288_001, 200_000_000))
        self.assertEqual(guard.sample(state, 524_288_001, 200_000_001), "monitor_error")
        self.assertEqual(guard.sample(state, 524_288_000, 0), "memory")
        self.assertEqual(state["shortfall_gb"], 0)
        self.assertEqual(guard.sample(state, 123_456_789, 0), "memory")
        self.assertEqual(state["shortfall_gb"], 0.400831211)
        self.assertEqual(state["min_available_bytes"], 123_456_789)

    def test_last_complete_stage(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(guard.phase(folder), "before_world")
            (folder / "stages.jsonl").write_bytes(b'{"stage":"loading"}\n{"stage":"inter')
            self.assertEqual(guard.phase(folder), "loading")
            (folder / "phase.txt").write_bytes(b"P3.1".ljust(32))
            self.assertEqual(guard.phase(folder), "P3.1")

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_kill_on_low_memory_and_failed_sample(self):
        for fault in ("initial", "running", "sample_error"):
            with self.subTest(fault=fault), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                phase = folder / "phase.txt"
                program = (f"import pathlib,time; pathlib.Path({str(phase)!r}).write_bytes("
                           "b'loading'.ljust(32)); time.sleep(5)")
                with guard.suspended([sys.executable, "-B", "-c", program], folder) as child:
                    physical = child.physical

                    def inject():
                        memory = physical()
                        if fault == "initial":
                            memory.available = 524_288_000
                        elif phase.exists() and phase.stat().st_size == 32:
                            if fault == "sample_error":
                                raise OSError("test error")
                            memory.available = 524_287_999
                        return memory

                    child.physical = inject
                    result = guard.watch(child, folder, {})
                    self.assertTrue(child.exited(0))
                self.assertEqual(result, json.loads((folder / "watch.json").read_bytes()))
                self.assertEqual(result["resumed"], fault != "initial")
                self.assertEqual(result["stage"], "before_world" if fault == "initial" else "loading")
                if fault == "sample_error":
                    self.assertEqual(result["reason"], "monitor_error")
                    self.assertIn("test error", result["error"])
                    self.assertIsNone(result["shortfall_gb"])
                else:
                    self.assertEqual(result["reason"], "memory")
                    self.assertEqual(result["shortfall_gb"], 0 if fault == "initial" else 1e-9)


if __name__ == "__main__":
    unittest.main()
