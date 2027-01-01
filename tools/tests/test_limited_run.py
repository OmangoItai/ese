"""模拟系统读数，实测短时子孙进程。绝不分配大量内存来触发保留线。"""
from contextlib import redirect_stderr, redirect_stdout
import ctypes as ct
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import limited_run


class LimitedRunTest(unittest.TestCase):
    def setUp(self):
        self.command = ["mock-validation"]
        self.output = StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.enterContext(redirect_stderr(self.output))
        self.enterContext(patch.object(limited_run.os, "name", "nt"))
        self.popen = self.enterContext(patch.object(limited_run.subprocess, "Popen"))
        self.wait = self.popen.return_value.wait
        self.peak = Mock(return_value=123_456_789)
        self.enterContext(patch.object(limited_run, "attach_job", return_value=self.peak))
        self.available = self.enterContext(patch.object(limited_run, "available_bytes"))

    def timeout(self):
        return subprocess.TimeoutExpired(self.command, 0.1)

    def assert_metrics(self, minimum):
        text = self.output.getvalue()
        self.assertRegex(text, rf"\bmin_available_bytes[\s=:]+{minimum}\b")
        self.assertRegex(text, rf"\bpeak_job_bytes[\s=:]+{self.peak.return_value}\b")

    def test_decimal_mb_boundary_before_start(self):
        self.assertEqual(limited_run.RESERVE, 500_000_000)
        for remaining in (500_000_000, 499_999_999):
            with self.subTest(remaining=remaining):
                self.available.return_value = remaining
                with self.assertRaises(SystemExit):
                    limited_run.main(self.command)
                self.popen.assert_not_called()
                self.assert_metrics(remaining)

    def test_one_byte_above_reserve_allows_success(self):
        self.available.return_value = 500_000_001
        self.wait.return_value = 0
        self.assertEqual(limited_run.main(self.command), 0)
        self.popen.assert_called_once()
        self.assertEqual(self.available.call_count, 2)
        self.assert_metrics(500_000_001)

    def test_old_job_peak_does_not_stop_or_mask_child_exit_code(self):
        self.peak.return_value = 5_100_000_000
        self.available.side_effect = [950_000_000, 800_000_000, 650_000_000, 900_000_000]
        self.wait.side_effect = [self.timeout(), self.timeout(), 17]
        self.assertEqual(limited_run.main(self.command), 17)
        self.assertEqual(self.available.call_count, 4)
        self.assert_metrics(650_000_000)

    def test_stop_during_wait(self):
        self.available.side_effect = [900_000_000, 500_000_000]
        self.wait.side_effect = [self.timeout(), 0]
        with self.assertRaises(SystemExit):
            limited_run.main(self.command)
        self.wait.assert_called_once()
        self.assert_metrics(500_000_000)

    def test_final_sample_can_reject_successful_child(self):
        self.available.side_effect = [900_000_000, 499_999_999]
        self.wait.return_value = 0
        with self.assertRaises(SystemExit):
            limited_run.main(self.command)
        self.wait.assert_called_once()
        self.assert_metrics(499_999_999)

    def test_sampling_failure_never_counts_as_success(self):
        for stage in ("before", "running", "after"):
            with self.subTest(stage=stage):
                self.popen.reset_mock()
                error = OSError("physical memory query failed")
                self.available.side_effect = [error] if stage == "before" else [900_000_000, error]
                self.wait.side_effect = [self.timeout(), 0] if stage == "running" else [0]
                with self.assertRaises((SystemExit, OSError)):
                    limited_run.main(self.command)
                if stage == "before":
                    self.popen.assert_not_called()
                else:
                    self.wait.assert_called_once()


class WindowsMemoryTest(unittest.TestCase):
    def test_physical_availability_is_not_total_memory(self):
        limited_run._memory_reader.cache_clear()
        self.addCleanup(limited_run._memory_reader.cache_clear)
        kernel = Mock()

        def sample(pointer):
            status = ct.cast(pointer, ct.POINTER(limited_run.MemoryStatus)).contents
            self.assertEqual(status.length, ct.sizeof(status))
            status.total = 16_000_000_000
            status.available = 500_000_001
            return True

        kernel.GlobalMemoryStatusEx.side_effect = sample
        with patch.object(ct, "WinDLL", return_value=kernel, create=True):
            self.assertEqual(limited_run._windows_available(), 500_000_001)

    def test_job_retains_exit_protection_without_a_memory_cap(self):
        kernel = Mock()

        def configure(job, kind, pointer, size):
            limits = ct.cast(pointer, ct.POINTER(limited_run.Limits)).contents
            self.assertTrue(limits.basic.flags & limited_run.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
            self.assertFalse(limits.basic.flags & 0x200)  # JOB_OBJECT_LIMIT_JOB_MEMORY
            return True

        kernel.SetInformationJobObject.side_effect = configure
        with patch.object(ct, "WinDLL", return_value=kernel, create=True):
            limited_run.attach_job()
        kernel.SetInformationJobObject.assert_called_once()
        kernel.AssignProcessToJobObject.assert_called_once()


class PosixMemoryTest(unittest.TestCase):
    def test_linux_memavailable_in_kib(self):
        data = "MemFree: 1 kB\nMemAvailable: 12345 kB\nCached: 10 kB\n"
        with patch("builtins.open", return_value=StringIO(data)):
            self.assertEqual(limited_run._linux_available(), 12345 * 1024)
        for bad in ("MemFree: 5000000 kB", "MemAvailable: 5000000 MB", "MemAvailable: -1 kB"):
            with self.subTest(bad=bad), patch("builtins.open", return_value=StringIO(bad)):
                with self.assertRaises(OSError):
                    limited_run._linux_available()

    def test_macos_free_and_inactive_pages(self):
        def sample(host, kind, stats, count):
            self.assertEqual((host, kind), (7, 4))
            stats[:4] = [100, 1000, 250, 500]
            return 0

        with patch.object(limited_run, "_mach_host", return_value=(sample, 7, 16384)):
            self.assertEqual(limited_run._mac_available(), 350 * 16384)
        with patch.object(limited_run, "_mach_host", return_value=(Mock(return_value=5), 7, 4096)):
            with self.assertRaises(OSError):
                limited_run._mac_available()

    def test_session_failure_refuses_launch(self):
        with patch.object(limited_run.os, "name", "posix"), patch.object(sys, "platform", "darwin"), \
                patch.object(limited_run, "available_bytes", return_value=900_000_000), \
                patch.object(subprocess, "Popen", side_effect=PermissionError) as launch, \
                redirect_stdout(StringIO()), self.assertRaises(PermissionError):
            limited_run.main(["mock-validation"])
        self.assertTrue(launch.call_args.kwargs["start_new_session"])


class ProcessTreeTest(unittest.TestCase):
    def test_group_cleanup_and_sibling_survives(self):
        # 孙进程继承 stdout。若未被回收，run 会等到它写出 orphan 或超时。
        grandchild = """
from pathlib import Path
import sys, time
Path(sys.argv[1]).touch()
time.sleep(5)
print('orphan', flush=True)
"""
        child = """
from pathlib import Path
import subprocess, sys, time
ready, mode, code = sys.argv[1:]
subprocess.Popen([sys.executable, '-B', '-c', code, ready])
while not Path(ready).exists():
    time.sleep(0.01)
if mode in ('low', 'failure'):
    time.sleep(5)
    print('orphan', flush=True)
else:
    sys.exit(int(mode))
"""
        supervisor = """
from pathlib import Path
import sys
from tools import limited_run
ready, mode, child, grandchild = sys.argv[1:]
read = limited_run.available_bytes
def sample():
    if Path(ready).exists():
        if mode == 'low':
            return limited_run.RESERVE
        if mode == 'failure':
            raise OSError('sample failed')
    return read()
limited_run.available_bytes = sample
sys.exit(limited_run.main([sys.executable, '-B', '-c', child, ready, mode, grandchild]))
"""
        with TemporaryDirectory() as tmp, subprocess.Popen(
                [sys.executable, "-B", "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE) as other:
            for mode, expected in (("0", 0), ("17", 17), ("low", 1), ("failure", 1)):
                with self.subTest(mode=mode):
                    ready = Path(tmp) / mode
                    result = subprocess.run(
                        [sys.executable, "-B", "-c", supervisor, ready, mode, child, grandchild],
                        cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=12,
                    )
                    self.assertTrue(ready.exists(), result.stderr)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertIn(b"min_available_bytes", result.stdout)
                    self.assertNotIn(b"orphan", result.stdout)
                    if mode == "failure":
                        self.assertIn(b"sample failed", result.stderr)
                    self.assertIsNone(other.poll())


if __name__ == "__main__":
    unittest.main()
