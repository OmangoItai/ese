"""Windows 下用 Job Object 限制一次验证的整棵进程树，超额或设置失败即停止。"""
import ctypes as ct
from ctypes import wintypes as win
import os
import subprocess
import sys

# 给启动外壳、运行环境和停止过程留出余量。单位均为字节。
LIMIT = 3_400_000_000
STOP = 3_300_000_000
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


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
    limits.basic.flags = JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    limits.job_limit = LIMIT
    types = [win.HANDLE, win.INT, win.LPVOID, win.DWORD]
    args = (job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ct.byref(limits), ct.sizeof(limits))
    call("SetInformationJobObject", win.BOOL, types, *args)
    # 先加入 Job 再创建子进程，避免子进程在限额生效前启动编译器。
    call("AssignProcessToJobObject", win.BOOL, [win.HANDLE, win.HANDLE], job, -1)

    def peak():
        call("QueryInformationJobObject", win.BOOL, types + [win.LPVOID], *args, None)
        if not (STOP <= limits.job_limit <= LIMIT and limits.basic.flags & JOB_OBJECT_LIMIT_JOB_MEMORY):
            raise RuntimeError("进程树内存限额未生效")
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
    process = subprocess.Popen(command, env=env)
    try:
        while True:
            try:
                return process.wait(0.2)
            except subprocess.TimeoutExpired:
                if peak() >= STOP:
                    raise SystemExit("已接近进程树内存上限，终止验证")
    finally:
        print("peak_job_bytes", peak(), flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
