"""R6.1 启动与监护。用原版扩展跑 200 主体，正式分支只检查调度，不启动进程。"""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.benchmarks.r6 import r6_batch as batch, r6_single as single


class EntryTest(unittest.TestCase):
    def test_old_queue_is_disabled(self):
        args = ["r6_watch.py", "--exe", "old.exe", "--python", "python.exe",
                "--script", "old.py", "--output", "unused", "--build-info", "old.json"]
        with patch("sys.argv", args), redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit):
            single.guard.main()
        self.assertIn("--smoke", error.getvalue())

    def test_confirmation_and_size_required(self):
        with TemporaryDirectory() as tmp, patch.object(single, "inputs") as inputs:
            for args in ([], ["--formal"], ["--confirm-large"], ["--smoke", "500000", "--confirm-large"],
                         ["--formal", "--confirm-large"], ["--formal", "--smoke", "200", "--confirm-large"]):
                with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    single.main(["--output", tmp, *args])
            inputs.assert_not_called()
            with self.assertRaises(ValueError):
                single.command(Path(tmp), 500_000, "rust")

    @unittest.skipUnless(os.name == "nt", "Windows Job")
    def test_formal_queue_after_memory_stop(self):
        def simulate(output, n, runtime, info, *, native):
            self.assertEqual(native, batch.bounded.NATIVE if runtime == "rust" else None)
            first = n == 5_000_000
            count = 0 if first else 3650
            return output / runtime / str(n), dict(
                runtime=runtime, N=n, target_ticks=info["target_ticks"], smoke=False,
                reason="memory" if first else "target", last_timed_tick=count, last_full_load_tick=count,
                verified=not first, wall_ns=1000, mean_elapsed_ns=None, stage="P2.1" if first else "verify",
                peak_private_bytes=100, peak_working_set_bytes=100, min_available_bytes=500_000_000,
                max_sample_gap_ns=1, fingerprint=single.WORLDS[n], tick_error=None, peak_error=None,
                error=None, startup_ns=1)

        with TemporaryDirectory() as tmp, patch.object(single, "scene") as scene, \
                patch.object(single, "compare") as compare, \
                patch.object(batch, "inputs", return_value={"rust": {}, "esey": {}}):
            output = Path(tmp).resolve() / "new"
            scene.side_effect = simulate
            compare.return_value = dict(reasons=[], common_ticks=3650, comparable=True)
            args = ["--output", str(output), "--formal", "--confirm-large"]
            self.assertEqual(batch.main(args), 1)
            self.assertEqual([(c.args[2], c.args[1], c.args[3]["target_ticks"]) for c in scene.call_args_list],
                             [("rust", 5_000_000, 365), ("rust", 500_000, 3650), ("esey", 500_000, 3650)])
            compare.assert_called_once_with(output / "rust/500000", output / "esey/500000")
            result = json.loads((output / "result.json").read_bytes())
            self.assertEqual([r["completed"] for r in result["scenes"]], [False, True, True])
            with self.assertRaises(FileExistsError):
                batch.main(args)
            self.assertEqual(scene.call_count, 3)


@unittest.skipUnless(os.name == "nt" and single.PYTHON.exists(), "需第 2 场的 Windows Release 环境")
class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.info = single.inputs(True)

    def stop_during_run(self, forced):
        # 保留实际独立子进程，首轮完整写盘后仅替换监护程序的一次读数或创建 STOP。
        physical = single.guard.Worker.physical
        directory = self.out / "esey/200"
        ticks = directory / "ticks.jsonl"
        triggered = False

        def interrupt(worker):
            nonlocal triggered
            status = physical(worker)
            if not triggered and ticks.exists() and ticks.read_bytes().endswith(b"\n"):
                triggered = True
                if forced:
                    status.available = single.guard.STOP
                else:
                    (directory / "STOP").touch()
            return status

        with patch.object(single.guard.Worker, "physical", interrupt):
            _, summary = single.scene(self.out, 200, "esey", self.info)
        console = (directory / "console.log").read_text(encoding="utf-8")
        self.assertTrue(triggered, console)
        self.assertIn("load资源预警", console)
        self.assertIn("RESOURCE_CONFIRMATION_REQUIRED", console)
        self.assertIn(summary["last_timed_tick"], (1, 2))
        self.assertEqual(summary["last_full_load_tick"], summary["last_timed_tick"])
        self.assertFalse(single.complete(summary))
        self.assertGreater(summary["startup_ns"], 0)
        self.assertLessEqual(summary["max_sample_gap_ns"], single.guard.MAX_GAP_NS)
        ready = json.loads((directory / "ready.json").read_bytes())
        self.assertEqual((ready["target"], ready["units"], ready["confirm_large"]), (3, "actual", True))
        self.assertEqual(ready["pid"], summary["pid"])
        self.assertTrue((directory / "curves.svg").exists())
        return directory, summary

    def test_stop_at_next_boundary(self):
        directory, result = self.stop_during_run(False)
        self.assertEqual(result["reason"], "manual")
        self.assertEqual(result["exit_code"], 0)
        self.assertTrue(result["verified"])
        self.assertEqual(result["stage"], "verify")
        end = json.loads((directory / "end.json").read_bytes())
        self.assertEqual(end["last_tick"], result["last_timed_tick"])

    def test_emergency_stop_preserves_prefix(self):
        directory, result = self.stop_during_run(True)
        self.assertEqual(result["reason"], "memory")
        self.assertEqual(result["trigger_available_bytes"], 524_288_000)
        self.assertEqual(result["shortfall_gb"], 0)
        self.assertNotEqual(result["exit_code"], 0)
        self.assertFalse(result["verified"])
        self.assertFalse((directory / "end.json").exists())

    def test_two_separate_confirmation_gates(self):
        folder, summary = single.scene(self.out, 200, "esey", self.info)
        self.assertTrue(single.complete(summary), summary)
        probe = """
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / sys.argv[3]), str(Path(sys.argv[2]).parent / 'framework.zip/esey/src'), str(root)]
from ese.loader import World, ValidationError
from tools.benchmarks.r6.r6_esey_policy import Strategy
try:
    World.load(sys.argv[2], seed=42, warning_bytes=1)
except ValidationError as exc:
    assert 'RESOURCE' in str(exc), str(exc)
else:
    raise AssertionError('missing load confirmation')
world = World.load(sys.argv[2], seed=42, warning_bytes=1, confirm_large=True)
try:
    Strategy(200).experiment(world).run(0, seed=42)
except ValueError as exc:
    assert 'RESOURCE_CONFIRMATION_REQUIRED' in str(exc), str(exc)
else:
    raise AssertionError('missing startup confirmation')
"""
        result = subprocess.run([single.PYTHON, "-I", "-B", "-X", "utf8", "-c", probe,
                                 single.ROOT, folder / "initial.bin", self.info["ese_source"]], stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
