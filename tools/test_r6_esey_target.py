"""定轮 esey 场次。仅使用 200 主体实测，正式场只检查配置。"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import r6_esey as worker, r6_single as single
else:
    import r6_esey as worker, r6_single as single


class TargetTest(unittest.TestCase):
    def test_configuration(self):
        self.assertEqual(worker.target_ticks(dict(smoke=True)), 3)
        self.assertEqual(worker.target_ticks(dict(smoke=False)), worker.MAX_TICKS)
        self.assertEqual(worker.target_ticks(dict(smoke=False, target_ticks=3650)), 3650)
        for smoke, invalid in ((True, (None, 0, -1, True, 2.0, 4)), (False, (365, 3650.0, "3650"))):
            for target in invalid:
                with self.subTest(smoke=smoke, target=target), self.assertRaises(ValueError):
                    worker.target_ticks(dict(smoke=smoke, target_ticks=target))


@unittest.skipUnless(os.name == "nt" and single.PYTHON.exists(), "需原版 Windows Release 扩展")
class TargetWorkerTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.info = dict(single.inputs(True), target_ticks=2)

    def test_exact_target(self):
        path, summary = single.scene(self.out, 200, "esey", self.info)
        self.assertTrue(summary["verified"], summary)
        self.assertEqual((summary["reason"], summary["stage"]), ("target", "verify"))
        self.assertEqual((summary["last_timed_tick"], summary["last_full_load_tick"]), (2, 2))
        self.assertIsNone(summary["tick_error"])
        self.assertGreater(summary["startup_ns"], 0)
        ready = json.loads((path / "ready.json").read_bytes())
        self.assertEqual((ready["pid"], ready["target"], ready["units"]), (summary["pid"], 2, "actual"))
        end = json.loads((path / "end.json").read_bytes())
        self.assertEqual((end["last_tick"], end["reason"], end["verified"]), (2, "target", True))
        self.assertFalse((path / "STOP").exists())

    def test_manual_before_target(self):
        # 进程仍挂起时投递 STOP，确保第一轮决策前即可读到，避免依赖轮耗时。
        resume_watch = single.guard.watch

        def stop(child, path, start):
            (path / "STOP").touch()
            return resume_watch(child, path, start)

        with patch.object(single.guard, "watch", stop):
            _, summary = single.scene(self.out, 200, "esey", self.info)
        self.assertTrue(summary["verified"], summary)
        self.assertEqual((summary["reason"], summary["last_timed_tick"]), ("manual", 0))


if __name__ == "__main__":
    unittest.main()
