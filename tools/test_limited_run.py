"""只模拟系统读数、Job 和子进程，验证常规验收的物理内存保留线。"""
from contextlib import redirect_stderr, redirect_stdout
import ctypes as ct
from io import StringIO
import subprocess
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
            self.assertEqual(limited_run.available_bytes(), 500_000_001)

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


if __name__ == "__main__":
    unittest.main()
