"""R6.1 独立监护。旧双端命令仅供小世界验证，正式批次从 r6_batch.py 启动。"""
import argparse
from contextlib import ExitStack, contextmanager
import ctypes as ct
from ctypes import wintypes as win
from datetime import UTC, datetime
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter_ns

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools import limited_run


SIZES = (5_000_000, 500_000, 50_000)
STOP = 524_288_000
POLL_MS = 25
MAX_GAP_NS = 200_000_000


def utc():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def compare_initial(output, n, smoke):
    """同档指纹缺失时保持未核对，禁止用另一端的记录补齐。"""
    dirs = [output / mode / str(n) for mode in ("rust", "python")]
    data = [json.loads((d / "summary.json").read_bytes()) for d in dirs]
    left, right = (row["fingerprint"] for row in data)
    equal = (left == right) if left and right else None
    comparison = dict(N=n, rust=left, python=right, same_initial=equal)
    if smoke:
        # 正式场次的有效轮数可能不同，只有三轮验证才逐行比对全部业务字段。
        ignore = {"elapsed_ns", "cumulative_ns", "private_bytes", "working_set_bytes",
                  "available_bytes", "delta_bytes", "growth_bytes", "goods_per_s",
                  "loans_per_s", "labor_per_s"}
        def business(d):
            with (d / "ticks.jsonl").open("rb") as rows:
                return [{k: v for k, v in json.loads(line).items() if k not in ignore}
                        for line in rows]
        comparison["same_business"] = business(dirs[0]) == business(dirs[1])
    write(output / f"compare-{n}.json", comparison)
    return equal is True and comparison.get("same_business", True)


def phase(directory):
    # 强停后读最后阶段，不让磁盘 I/O 拖慢监护。阶段映射还未创建时退回启动日志。
    try:
        with (directory / "phase.txt").open("rb") as stream:
            current = stream.read(32).strip(b" \0\r\n").decode("ascii")
            if current:
                return current
    except (OSError, UnicodeError):
        pass
    stage = "before_world"
    try:
        with (directory / "stages.jsonl").open("rb") as rows:
            for row in rows:
                if row.endswith(b"\n"):
                    stage = json.loads(row)["stage"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return stage


class Memory(ct.Structure):
    # MEMORYSTATUSEX
    _fields_ = [("length", win.DWORD), ("load", win.DWORD),
                ("total", ct.c_uint64), ("available", ct.c_uint64),
                ("other", ct.c_uint64 * 5)]


class Counters(ct.Structure):
    # PROCESS_MEMORY_COUNTERS
    _fields_ = [("cb", win.DWORD), ("faults", win.DWORD),
                ("peak_working_set", ct.c_size_t), ("other", ct.c_size_t * 6),
                ("peak_commit", ct.c_size_t)]


class Processes(ct.Structure):
    # 原生单进程；Windows 虚拟环境可能先启动解释器重定向程序。
    _fields_ = [("assigned", win.DWORD), ("count", win.DWORD),
                ("pids", ct.c_size_t * 16)]


def checked(fn, result, *types, failure=0):
    fn.argtypes, fn.restype = types, result

    def call(*args):
        value = fn(*args)
        if value == failure:
            raise ct.WinError(ct.get_last_error())
        return value
    return call


@contextmanager
def suspended(command, directory):
    """先创建挂起的工作进程并加入独立 Job，再由监护程序决定是否放行。"""
    import _winapi as api
    import msvcrt

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    handle = win.HANDLE
    create = checked(kernel.CreateJobObjectW, handle, win.LPVOID, win.LPCWSTR, failure=None)
    set_limits = checked(kernel.SetInformationJobObject, win.BOOL, handle, win.INT,
                         win.LPVOID, win.DWORD)
    assign = checked(kernel.AssignProcessToJobObject, win.BOOL, handle, handle)
    with ExitStack() as stack:
        job = create(None, None)
        stack.callback(api.CloseHandle, job)
        limits = limited_run.Limits()
        # 仅防孤儿进程。常规验证另由外层的 limited_run.py 监测全机可用物理内存。
        limits.basic.flags = limited_run.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        set_limits(job, limited_run.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                   ct.byref(limits), ct.sizeof(limits))
        with open(os.devnull, "rb") as stdin, (directory / "console.log").open("xb") as log:
            source, target = (msvcrt.get_osfhandle(f.fileno()) for f in (stdin, log))
            for h in (source, target):
                os.set_handle_inheritable(h, True)
            info = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESTDHANDLES,
                                          hStdInput=source, hStdOutput=target, hStdError=target,
                                          lpAttributeList={"handle_list": [source, target]})
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x4  # CREATE_SUSPENDED
            process, thread, pid, _ = api.CreateProcess(
                command[0], subprocess.list2cmdline(command), None, None, True, flags,
                None, None, info)
        stack.callback(api.CloseHandle, process)
        stack.callback(api.CloseHandle, thread)
        try:
            assign(job, process)
        except BaseException:
            api.TerminateProcess(process, 1)
            api.WaitForSingleObject(process, api.INFINITE)
            raise
        yield Worker(kernel, api, job, process, thread, pid, stack)


class Worker:
    def __init__(self, kernel, api, job, process, thread, pid, stack):
        self.job, self.process, self.thread, self.pid = job, process, thread, pid
        self.api, self.stack = api, stack
        self.handles = {pid: process}
        self.memory = Memory(length=ct.sizeof(Memory))
        self.counters = Counters(cb=ct.sizeof(Counters))
        self.processes = Processes()
        self.status = checked(kernel.GlobalMemoryStatusEx, win.BOOL, win.LPVOID)
        self.resume = checked(kernel.ResumeThread, win.DWORD, win.HANDLE, failure=0xFFFFFFFF)
        self.kill = checked(kernel.TerminateJobObject, win.BOOL, win.HANDLE, win.UINT)
        self.open = checked(kernel.OpenProcess, win.HANDLE, win.DWORD, win.BOOL,
                            win.DWORD, failure=None)
        self.query = checked(kernel.QueryInformationJobObject, win.BOOL, win.HANDLE,
                             win.INT, win.LPVOID, win.DWORD, win.LPVOID)
        self.read = checked(kernel.K32GetProcessMemoryInfo, win.BOOL, win.HANDLE,
                            win.LPVOID, win.DWORD)

    def physical(self):
        self.status(ct.byref(self.memory))
        return self.memory

    def exited(self, timeout_ms):
        return self.api.WaitForSingleObject(self.process, timeout_ms) == self.api.WAIT_OBJECT_0

    def terminate(self):
        self.kill(self.job, 1)
        # 虚拟环境启动器可能先退出，等实际执行进程也释放资源后再归档。
        for handle in self.handles.values():
            self.api.WaitForSingleObject(handle, self.api.INFINITE)

    def peaks(self, result):
        # Job 记录整场进程私有提交量峰值。工作集峰值由系统对各进程累计。
        limits = limited_run.Limits()
        self.query(self.job, limited_run.JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                   ct.byref(limits), ct.sizeof(limits), None)
        result["peak_private_bytes"] = max(result["peak_private_bytes"], limits.peak_process)
        result["peak_job_bytes"] = max(result.get("peak_job_bytes", 0), limits.peak_job)
        self.query(self.job, 3, ct.byref(self.processes), ct.sizeof(self.processes), None)
        for pid in self.processes.pids[:self.processes.count]:
            if pid not in self.handles:
                handle = self.open(0x100410, False, pid)  # SYNCHRONIZE | QUERY_INFORMATION | VM_READ
                self.stack.callback(self.api.CloseHandle, handle)
                self.handles[pid] = handle
        for handle in self.handles.values():
            self.read(handle, ct.byref(self.counters), ct.sizeof(self.counters))
            result["peak_private_bytes"] = max(result["peak_private_bytes"],
                                               self.counters.peak_commit)
            result["peak_working_set_bytes"] = max(result["peak_working_set_bytes"],
                                                   self.counters.peak_working_set)


def sample(result, available, gap_ns):
    result["samples"] += 1
    result["max_sample_gap_ns"] = max(result["max_sample_gap_ns"], gap_ns)
    minimum = result["min_available_bytes"]
    result["min_available_bytes"] = available if minimum is None else min(minimum, available)
    if available <= STOP:
        result["trigger_available_bytes"] = available
        result["shortfall_gb"] = (STOP - available) / 1_000_000_000
        return "memory"
    if gap_ns > MAX_GAP_NS:
        result["error"] = f"采样间隔超出 0.2 s ({gap_ns} ns)"
        return "monitor_error"
    return None


def watch(child, directory, start):
    result = dict(samples=0, poll_ms=POLL_MS, max_sample_gap_ns=0, min_available_bytes=None,
                  trigger_available_bytes=None, shortfall_gb=None, threshold_bytes=STOP,
                  peak_private_bytes=0, peak_working_set_bytes=0, resumed=False)
    start_path = directory / "start.json"
    start.update(pid=child.pid, start_utc=utc(), total_physical_bytes=None)
    begin = perf_counter_ns()
    start["clock_ns"] = begin
    try:
        status = child.physical()
        start["total_physical_bytes"] = status.total
        reason = sample(result, status.available, 0)
        if reason is None:
            write(start_path, start)
            # 启动信息落盘后再采一次，ResumeThread 至退出之间不读写监护日志。
            previous = None
            while True:
                available = child.physical().available
                now = perf_counter_ns()
                reason = sample(result, available, 0 if previous is None else now - previous)
                if reason:
                    break
                if previous is None:
                    child.resume(child.thread)
                    result["resumed"] = True
                previous = now
                child.peaks(result)
                if child.exited(POLL_MS):
                    reason = "exited"
                    break
    except KeyboardInterrupt:
        reason = "manual"
    except Exception as exc:
        reason = "monitor_error"
        result["error"] = repr(exc)

    result.update(reason=reason, stop_utc=utc(), elapsed_ns=perf_counter_ns() - begin)
    if reason != "exited":
        child.terminate()
    result.update(exit_code=child.api.GetExitCodeProcess(child.process), stage=phase(directory),
                  process_ids=list(child.handles))
    try:
        child.peaks(result)
    except OSError as exc:
        result["peak_error"] = repr(exc)
    if reason == "exited":
        try:
            end = json.loads((directory / "end.json").read_bytes())
            trigger = end.get("trigger_available_bytes")
            if end.get("reason") == "memory" and type(trigger) is int and 0 <= trigger <= STOP:
                # 两次独立采样之间，轮末或阶段读数也可率先触线。
                result.update(reason="memory", trigger_available_bytes=trigger,
                              min_available_bytes=min(trigger, result["min_available_bytes"]),
                              shortfall_gb=(STOP - trigger) / 1_000_000_000)
        except (OSError, ValueError, AttributeError):
            result["reason"] = "process_error"
    if not start_path.exists():
        write(start_path, start)
    write(directory / "watch.json", result)
    return result


def main():
    if __package__:
        from .r6_report import summarize
    else:
        from r6_report import summarize

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "python", "script", "output", "build-info"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--smoke", type=int, metavar="N", required=True)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("监护程序需要 Windows")
    if not (14 <= args.smoke < min(SIZES) and args.smoke % 6 == 2):
        parser.error("验证规模须为 6F+2，且 14 ≤ N < 50000")
    sizes = (args.smoke,)
    exe, python, script = (p.resolve(strict=True) for p in (args.exe, args.python, args.script))
    build = json.loads(args.build_info.read_text(encoding="utf-8-sig"))
    if not isinstance(build, dict) or not build.get("snapshot") or not build.get("build_ns"):
        parser.error("--build-info 需要 r6_build.py 的构建记录")
    hashes = {}
    for file in (exe, python, script):
        with file.open("rb") as stream:
            hashes[str(file)] = file_digest(stream, "sha256").hexdigest()
    if hashes[str(exe)] != build["native_sha256"]:
        parser.error("原生程序与构建记录不符")
    root = Path(__file__).resolve().parents[3]
    for source, expected in build["sources"].items():
        with (root / source).open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                parser.error(f"构建后发生变动，需要重新核对 {source}")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    failed = False
    for mode, prefix in (("rust", [str(exe)]), ("python", [str(python), "-B", "-X", "utf8", str(script)])):
        for n in sizes:
            directory = output / mode / str(n)
            directory.mkdir(parents=True)
            command = prefix + ["--output", str(directory), "--subjects", str(n), "--confirm-large"]
            if args.smoke is not None:
                command += ["--smoke", "3"]
            start = dict(runtime=mode, smoke=args.smoke is not None, N=n, H=n - n // 6, F=n // 6,
                         seed=42, command=command, build=build, sha256=hashes,
                         platform=platform.platform(), architecture=platform.machine(),
                         supervisor=[sys.executable, *sys.argv])
            print(utc(), "start", mode, n, flush=True)
            with suspended(command, directory) as child:
                result = watch(child, directory, start)
            print(utc(), mode, n, json.dumps(result), flush=True)
            if result["reason"] != "exited" or result["exit_code"]:
                failed = True
            try:
                summary = summarize(directory)
                if args.smoke is not None and not (
                    summary["last_timed_tick"] == summary["last_full_load_tick"] == 3
                    and summary["verified"] and summary["tick_error"] is None
                ):
                    failed = True
                    print(directory, "三轮验证未通过", file=sys.stderr, flush=True)
                if mode == "python" and not compare_initial(output, n, args.smoke is not None):
                    failed = True
                    print(directory, "同档核对未通过或缺少指纹", file=sys.stderr, flush=True)
            except Exception as exc:
                failed = True
                print(directory, "统计失败", repr(exc), file=sys.stderr, flush=True)
            if result["reason"] == "manual" or (output / "STOP").exists():
                return 130
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
