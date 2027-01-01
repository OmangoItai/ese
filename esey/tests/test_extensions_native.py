"""原生扩展绑定与批量构建。只运行编译后的策略。"""
from types import MappingProxyType

import pytest

from esey import Experiment, compiled
from esey_fixtures.experiment import blank, world


def test_y23_run_options():
    x = Experiment(world())
    x.market(blank)
    with pytest.raises(TypeError, match="extensions"):
        x.run(1, runtime="compiled", extensions=[])
    with pytest.raises(TypeError, match="reuse_build"):
        x.run(1, runtime="compiled", reuse_build=1)
    for options in ({"extensions": {}}, {"reuse_build": True}):
        with pytest.raises(ValueError, match="compiled"):
            x.run(1, **options)


def test_y23_native_extension_and_rebuild(tmp_path, monkeypatch):
    # A relative dependency is resolved at the declaration, even when the
    # experimental policy and generated project live in other directories.
    (tmp_path / "native_input.py").write_text(
        "def target(tick):\n    raise AssertionError('Python fallback')\n", encoding="utf8")
    monkeypatch.syspath_prepend(str(tmp_path))
    from native_input import target

    crate = tmp_path / "native"
    (crate / "src").mkdir(parents=True)
    (crate / "Cargo.toml").write_text(
        '[package]\nname="pause_at"\nversion="1.0.0"\nedition="2021"\n', encoding="utf8")
    lib = crate / "src/lib.rs"
    lib.write_text("pub fn target(tick:u32)->i64 { tick as i64 + 1 }", encoding="utf8")
    spec = dict(abi="rust", symbol="target", args=["u32"], returns="i64",
                dependency=dict(name="pause_at", path="native"))
    options = dict(runtime="compiled", reuse_build=True,
                   extensions=MappingProxyType({"native_input.target": spec}))
    launches = []
    generate = compiled._build_native

    def instrument(*args, **kwargs):
        binary = generate(*args, **kwargs)
        launches.append(binary.parent.name)
        return binary

    monkeypatch.setattr(compiled, "_build_native", instrument)
    x = Experiment(world())
    x.market(blank)

    @x.ese
    def control(ese, ctx):
        if target(ctx.tick) == 3:
            ese.pause()

    for expected in (1, 1, 0):
        if expected == 0:
            lib.write_text("pub fn target(tick:u32)->i64 { tick as i64 + 2 }", encoding="utf8")
        paused = x.run(3, **options)
        assert paused.status == "paused" and paused.ticks == expected
        last = x.resume()
        assert last.ticks == 3 and last.build_seconds == paused.build_seconds > 0
    assert launches == ["release"]
    spec["args"] = []
    with pytest.raises(compiled.CompileError):
        x.run(3, **options)
