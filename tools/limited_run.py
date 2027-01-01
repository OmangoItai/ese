"""Windows、Linux 和 macOS 的开发验证入口。退出时回收本次启动的进程。"""
from contextlib import suppress
import ctypes as ct
from ctypes import wintypes as win
from functools import cache
import os
import signal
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


def _windows_available():
    status = MemoryStatus(length=ct.sizeof(MemoryStatus))
    if not _memory_reader()(ct.byref(status)):
        raise ct.WinError(ct.get_last_error())
    return status.available


def _linux_available():
    with open("/proc/meminfo", encoding="ascii") as stream:
        for line in stream:
            if line.startswith("MemAvailable:"):
                _, value, unit = line.split()
                if value.isdecimal() and unit == "kB":
                    return int(value) * 1024
                break
    raise OSError("/proc/meminfo 缺少有效的 MemAvailable")


@cache
def _mach_host():
    # 同一启动器只持有一个 host 端口，避免每 50 ms 新增一次发送权。
    lib = ct.CDLL(None)
    lib.mach_host_self.restype = ct.c_uint32
    host = lib.mach_host_self()
    page_size = ct.c_size_t()
    if not host or lib.host_page_size(host, ct.byref(page_size)) or not page_size.value:
        raise OSError("无法取得 Mach 主机页大小")
    return lib.host_statistics64, host, page_size.value


def _mac_available():
    read, host, page_size = _mach_host()
    # HOST_VM_INFO64。只取 vm_statistics64 的稳定前缀，预读页已在 free_count 内。
    stats = (ct.c_uint32 * 40)()
    count = ct.c_uint32(len(stats))
    if read(host, 4, stats, ct.byref(count)) or count.value < 3:
        raise OSError("host_statistics64 采样失败")
    return (stats[0] + stats[2]) * page_size


def available_bytes():
    if os.name == "nt":
        return _windows_available()
    if sys.platform == "linux":
        return _linux_available()
    if sys.platform == "darwin":
        return _mac_available()
    raise OSError(f"不支持在 {sys.platform} 上监护")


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


def _reap_group(process):
    # start_new_session 在 exec 前完成，失败则 Popen 抛出异常，不会运行待测命令。
    # 即使组长已经退出，也要终止和回收同组后代。
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    if sys.platform == "linux":
        with suppress(ChildProcessError):
            while True:
                os.waitpid(-process.pid, 0)


def _posix_peak():
    import resource
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    print("peak_job_bytes unavailable (POSIX has no Job commit counter)", flush=True)
    print("max_child_rss_bytes", peak * (1024 if sys.platform == "linux" else 1), flush=True)


def main(command):
    if not command:
        raise SystemExit("用法 python tools/limited_run.py 命令 [参数...]")
    windows = os.name == "nt"
    if windows:
        peak = attach_job()
    elif sys.platform == "linux":
        # PR_SET_CHILD_SUBREAPER。组长提前结束时由启动器接收其孤儿，避免容器内遗留僵尸。
        if ct.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0):
            raise OSError(ct.get_errno(), "无法建立 Linux 子进程回收机制")
    env = dict(os.environ, CARGO_BUILD_JOBS="2", RUST_TEST_THREADS="1", RAYON_NUM_THREADS="1",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", UV_CONCURRENT_BUILDS="1")
    minimum = None

    def check_memory():
        nonlocal minimum
        available = available_bytes()
        minimum = available if minimum is None else min(minimum, available)
        if available <= RESERVE:
            raise SystemExit(f"系统可用物理内存 {available} B 已触及 500 MB 保留线，停止验证")

    process = None
    try:
        check_memory()
        process = subprocess.Popen(command, env=env, start_new_session=not windows)
        while True:
            try:
                code = process.wait(POLL_SECONDS)
            except subprocess.TimeoutExpired:
                check_memory()
            else:
                check_memory()
                return 128 - code if not windows and code < 0 else code
    finally:
        if not windows and process is not None:
            _reap_group(process)
        print("min_available_bytes", minimum, flush=True)
        if windows:
            print("peak_job_bytes", peak(), flush=True)
        elif process is not None:
            _posix_peak()


if __name__ == "__main__":
    if os.name == "posix":
        def interrupted(signum, _frame):
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGHUP, interrupted)
    sys.exit(main(sys.argv[1:]))
