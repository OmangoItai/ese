"""Build a native runner using the same Rust engine as the hot extension."""
import json
from pathlib import Path
import shutil

from . import build_project, generate_project


def generate_native(source, directory, *, filename="strategy.py", roster=None, extensions=None):
    """Write the generated functions, native bridge and Cargo project."""
    project = generate_project(source, directory, filename=filename, roster=roster,
                               extensions=extensions, native=True)
    native = Path(__file__).resolve().parents[1] / "native"
    shutil.copyfile(native / "bridge.rs", project / "src" / "adapter.rs")
    path = json.dumps(native.as_posix(), ensure_ascii=False)
    with (project / "Cargo.toml").open("a", encoding="utf8") as manifest:
        manifest.write(f"\n[dependencies.ese_native]\npath = {path}\n")
    return project


def build_native(source, directory, *, filename="strategy.py", roster=None, extensions=None,
                 debug=False):
    """Build a self-contained Release executable, or a Debug build with debug=True."""
    project = generate_native(source, directory, filename=filename, roster=roster,
                              extensions=extensions)
    return build_project(project, debug=debug)


def run_native(program, world, *, mode, ticks, seed, version, log, build_world, mi_period=1,
               mi_noise=0, gi_noise=0, default_log=None, hashes=None, reports=None,
               report_log=None, checkpoint=None, checkpoint_every=0, units="storage", control=None):
    """Use an already compiled program. The subprocess does not import Python."""
    from ese.units import _actual
    actual = _actual(units)
    from contextlib import ExitStack
    from subprocess import run
    from tempfile import TemporaryDirectory
    from . import validate_config

    validate_config(runtime="compiled", mode=mode)
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("seed 须为非负 u64")
    if type(mi_period) is not int or not 0 < mi_period < 2**32:
        raise ValueError("mi_period 必须是正 u32")
    if type(checkpoint_every) is not int or not 0 <= checkpoint_every < 2**32:
        raise ValueError("checkpoint_every 须为非负 u32")
    if checkpoint_every and checkpoint is None:
        raise ValueError("周期存档须指定 checkpoint 路径")
    if report_log is not None and reports is False:
        raise ValueError("reports=False 与 report_log 冲突")
    for key, value in (("hashes", hashes), ("reports", reports)):
        if value is not None and type(value) is not bool:
            raise TypeError(f"{key} 须为 bool")
    if not isinstance(program, Path):
        raise TypeError("compiled 方式须传入 build_native 返回的可执行文件 Path")
    with ExitStack() as inputs:
        if isinstance(world, dict) and set(world) == {"path"}:
            path = Path(world["path"])
        else:
            folder = inputs.enter_context(TemporaryDirectory())
            path = Path(folder) / "initial.bin"
            builder = build_world(world)
            if hasattr(builder, "write"):
                builder.write(str(path))
            else:
                from ese_kernel import loader
                loader.export(builder, path, False)
        command = [program.resolve(strict=True), "--world", path, "--mode", mode, "--ticks",
                   str(ticks), "--seed", str(seed), "--version", str(version),
                   "--mi-period", str(mi_period), "--mi-noise", str(mi_noise),
                   "--gi-noise", str(gi_noise)]
        if actual:
            command += ["--units", "actual"]
        if log:
            command.extend(["--moves", Path(log)])
        if default_log is not None:
            command.extend(["--default-log", Path(default_log)])
        if report_log is not None:
            command.extend(["--log", Path(report_log)])
        if checkpoint is not None:
            command.extend(["--checkpoint", Path(checkpoint), "--checkpoint-every", str(checkpoint_every)])
        for key, value in (("--hashes", hashes), ("--reports", reports)):
            if value is not None:
                command.extend([key, "on" if value else "off"])
        if control is not None:
            # The native process may not have opened the initial world yet.
            return control(command, actual=actual, inputs=inputs.pop_all())
        result = run(command, capture_output=True, encoding="utf8")
        if result.returncode:
            raise ValueError(result.stderr.strip())
        return json.loads(result.stdout)
