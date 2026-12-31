"""在独立环境核对两端 Debug 与 Release 的默认输出及显式开关。"""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
# 隔离的 Debug 环境只装内核轮子，从产品目录加载 ESE 和驱动。
sys.path.insert(0, str(ROOT / "ese"))


def compare(runtime, strategy, debug, directory):
    from driver.ese_driver import run

    world = dict(n_entities=3, entity_kinds=["Sink", "Bank", "Government"],
                 bank_id=1, government_id=2, goods=[(71, [], 0)], holdings=[],
                 initial_mi={71: 1}, recipes={}, households={}, household_count=0,
                 enterprises={}, labels={}, precision=0, rate_precision=6, pay_period=1,
                 tax_ratio=(0, 1))
    for ticks in (0, 2):
        base = dict(seed=42, ticks=ticks, strategies=strategy, world=world,
                    mode="allocate", runtime=runtime)
        full = run(**base, reports=True, hashes=True)
        assert len(full["state_hash"]) == ticks + 1 and len(full["reports"]) == ticks
        for hashes, reports in [(None, None), (False, False), (True, False), (False, True)]:
            result = run(**base, hashes=hashes, reports=reports)
            want_hashes = debug if hashes is None else hashes
            want_reports = debug if reports is None else reports
            assert result["ticks"] == ticks
            assert result["reports"] == (full["reports"] if want_reports else [])
            assert result["state_hash"] == (full["state_hash"] if want_hashes else [])
            assert result["fingerprint"] == (full["fingerprint"] if want_hashes else None)
        stream = directory / f"{runtime}-{debug}-{ticks}.jsonl"
        streamed = run(**base, report_log=stream, hashes=False)
        assert not streamed["reports"] and not streamed["defaults"]
        assert (len(stream.read_bytes().splitlines()) if stream.exists() else 0) == ticks
    print(runtime, "Debug" if debug else "Release", "output checks OK", flush=True)


def hot(debug, directory):
    import ese_kernel

    assert ese_kernel.DEBUG_BUILD == debug
    compare("hot", {"allocate": lambda: 1}, debug, directory)


def main():
    from ese.compiler.adapter import build_native

    with TemporaryDirectory() as folder:
        work = Path(folder)
        hot(False, work)
        # 临时环境加载调试轮子。工作区的 Release 扩展始终保留。
        subprocess.run(["maturin", "build", "--locked", "--profile", "dev", "-m",
                        "ese/kernel/Cargo.toml", "-i", sys.executable, "--out", str(work)],
                       check=True, cwd=ROOT)
        wheel, = work.glob("*.whl")
        subprocess.run(["uv", "run", "--no-project", "--isolated", "--python", sys.executable,
                        "--with", str(wheel), "python", "-I", str(Path(__file__).resolve()),
                        "--debug-hot", folder], cwd=work, check=True)
        project = work / "strategy"
        source = "def allocate():\n    return 1\n"
        release = build_native(source, project)
        debug = build_native(source, project, debug=True)
        assert release.parent == project / "target" / "release"
        assert debug.parent == project / "target" / "debug"
        compare("compiled", release, False, work)
        compare("compiled", debug, True, work)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("请勿关闭 Python 断言")
    if sys.argv[1:2] == ["--debug-hot"]:
        hot(True, Path(sys.argv[2]))
    else:
        main()
