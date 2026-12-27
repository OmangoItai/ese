"""从项目根目录执行 uv run python tools/run_gates.py。"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    for command in (
        ["cargo", "test", "--locked", "--manifest-path", "kernel/Cargo.toml"],
        ["uv", "sync", "--locked", "--reinstall-package", "ese-kernel"],
        ["uv", "run", "--locked", "pytest", "driver/", "-q"],
    ):
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
