"""Windows 验证入口。监测全机可用物理内存，退出时关闭整棵进程树。"""
import ctypes as ct
from ctypes import wintypes as win
from functools import cache
import os
import subprocess
import sys

RESERVE = 500_000_000  # 500 MB
POLL_SECONDS = 0.05
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


class MemoryStatus(ct.Structure):
    # MEMORYSTATUSEX. ullAvailPhys is the fourth field.
    _fields_ = [
        ("length", win.DWORD), ("load", win.DWORD),
        ("total", ct.c_uint64), ("available", ct.c_uint64),
        ("other", ct.c_uint64 * 5),
    ]


@cache
def _memory_reader():
    read = ct.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
    read.argtypes, read.restype = [ct.POINTER(MemoryStatus)], win.BOOL
    return read


def available_bytes():
    status = MemoryStatus(length=ct.sizeof(MemoryStatus))
    if not _memory_reader()(ct.byref(status)):
        raise ct.WinError(ct.get_last_error())
    return status.available


class BasicLimits(ct.Structure):
    _fields_ = [
        ("time_limits", ct.c_int64 * 2), ("flags", win.DWORD),
        ("min_working_set", ct.c_size_t), ("max_working_set", ct.c_size_t),
        ("processes", win.DWORD), ("affinity", ct.c_size_t),
        ("priority", win.DWORD), ("scheduling", win.DWORD),
    ]


class Limits(ct.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io", ct.c_uint64 * 6),
        ("process_limit", ct.c_size_t), ("job_limit", ct.c_size_t),
        ("peak_process", ct.c_size_t), ("peak_job", ct.c_size_t),
    ]


def attach_job():
    kernel = ct.WinDLL("kernel32", use_last_error=True)

    def call(name, result, types, *args):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = types, result
        value = fn(*args)
        if not value:
            raise ct.WinError(ct.get_last_error())
        return value

    job = call("CreateJobObjectW", win.HANDLE, [win.LPVOID, win.LPCWSTR], None, None)
    limits = Limits()
    limits.basic.flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    types = [win.HANDLE, win.INT, win.LPVOID, win.DWORD]
    args = (job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ct.byref(limits), ct.sizeof(limits))
    call("SetInformationJobObject", win.BOOL, types, *args)
    # 先加入 Job，子进程启动的编译器也会随监护进程退出。
    call("AssignProcessToJobObject", win.BOOL, [win.HANDLE, win.HANDLE], job, -1)

    def peak():
        call("QueryInformationJobObject", win.BOOL, types + [win.LPVOID], *args, None)
        if not limits.basic.flags & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE:
            raise RuntimeError("进程树退出保护未生效")
        return limits.peak_job

    # 进程退出时由系统关闭 Job 句柄，终止仍在运行的后代。
    peak()
    return peak


def main(command):
    if not command or os.name != "nt":
        raise SystemExit("在 Windows 上使用 python tools/limited_run.py 命令 [参数...]")
    peak = attach_job()
    env = dict(os.environ, CARGO_BUILD_JOBS="2", RUST_TEST_THREADS="1", RAYON_NUM_THREADS="1",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", UV_CONCURRENT_BUILDS="1")
    minimum = None

    def check_memory():
        nonlocal minimum
        available = available_bytes()
        minimum = available if minimum is None else min(minimum, available)
        if available <= RESERVE:
            raise SystemExit(f"系统可用物理内存 {available} B 已触及 500 MB 保留线，停止验证")

    try:
        check_memory()
        process = subprocess.Popen(command, env=env)
        while True:
            try:
                code = process.wait(POLL_SECONDS)
            except subprocess.TimeoutExpired:
                check_memory()
            else:
                check_memory()
                return code
    finally:
        print("min_available_bytes", minimum, flush=True)
        print("peak_job_bytes", peak(), flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
