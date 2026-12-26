"""内核整轮提交与 Python 回调的兼容性。"""
from ese_driver import kernel
import pytest

from test_allocation import direct
from tick_runner import Fill, TickRunner


def test_late_callback_error_rolls_back_whole_tick(make, tmp_path):
    seen = []

    def admit(fill):
        seen.append(fill["price"])
        if len(seen) == 2:
            raise RuntimeError("second proposal")
        return True

    log = tmp_path / "moves.jsonl"
    runner = make(allocate=direct(Fill(3, 4, 71, 2, 10), Fill(3, 4, 71, 2, 12)),
                  admit=admit, log=log)
    before = runner.engine.snapshot()
    with pytest.raises(RuntimeError, match="second proposal"):
        runner.step()
    assert seen == [10, 12]
    assert runner.engine.snapshot() == before
    assert not log.exists()

    # 回滚不把旧队列项带入下一轮；新一轮两项各执行一次。
    out = runner.step()
    assert out["proposed"] == 2 and len(out["accepted"]) == 2
    assert seen == [10, 12, 10, 12]


def test_market_error_propagates_without_fallback(make):
    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        raise RuntimeError("market failed")

    runner = make(market=market)
    before = runner.engine.snapshot()
    with pytest.raises(RuntimeError, match="market failed"):
        runner.step()
    assert runner.engine.snapshot() == before


@pytest.mark.parametrize("custom", [False, True])
def test_checkpoint_preserves_each_tick_and_log(make, tmp_path, custom):
    policy = {"allocate": direct(Fill(3, 4, 71, 1, 10))} if custom else {}
    left = make(duration=2, log=tmp_path / "left", **policy)
    right = make(duration=2, log=tmp_path / "right", **policy)
    for t in range(1, 6):
        assert left.step() == right.step()
        assert left.engine.snapshot() == right.engine.snapshot()
        assert left.log.read_bytes() == right.log.read_bytes()
        if t == 2:
            saved = right.save(t, tmp_path / "state")
            right = TickRunner.load(saved, right.policy.functions, log=right.log, check=True)
            assert right.engine.snapshot().encode() == saved.read_bytes()


def test_invalid_world_and_snapshot_fail_before_policy_lookup():
    import ese_kernel as kernel

    class Unavailable:
        @property
        def custom(self):
            pytest.fail("策略读取早于输入校验")

    view = kernel.WorldBuilder(5)
    with pytest.raises(ValueError, match="初始世界"):
        kernel.Engine(view, Unavailable(), 0, "1")
    with pytest.raises(ValueError):
        kernel.Engine.restore("invalid", Unavailable(), "1", True)
    with pytest.raises(ValueError, match="企业"):
        view.configure(1, 2, {}, 0, {}, {1: ([], 0), 4: ([], 0)}, {}, 0, 6, 1, (0, 1), {},
                       ["Sink", "Bank", "Government", "Enterprise", "Enterprise"])


def test_package_imports_resume_top_level_snapshot(make, tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from driver.ese_driver import digest, ledger, replay
    from driver.tick_runner import TickRunner as PackageRunner

    log = tmp_path / "moves"
    original = make(duration=2, log=log)
    start = original.engine.snapshot()
    original.step()
    path = original.save(1, tmp_path / "state")
    loaded = PackageRunner.load(path, original.policy.functions, log=log)
    original.log = None
    assert original.run(3) == loaded.run(3)
    end = loaded.engine.snapshot()
    assert digest(end) == digest(original.engine.snapshot())
    assert replay(log, start) == ledger(end)
