"""内核整轮提交与 Python 回调的兼容性。"""
from driver.ese_driver import kernel
import pytest
from ese_fixtures.failure_fixture import assert_failed

from ese_fixtures.business import direct
from driver.tick_runner import Fill, TickRunner


def test_late_callback_error_terminates_without_publishing(make, tmp_path):
    seen = []

    def admit(fill):
        seen.append(fill["price"])
        if len(seen) == 2:
            raise RuntimeError("second proposal")
        return True

    log = tmp_path / "moves.jsonl"
    runner = make(allocate=direct(Fill(3, 4, 71, 2, 10), Fill(3, 4, 71, 2, 12)),
                  admit=admit, log=log)
    with pytest.raises(RuntimeError, match="second proposal"):
        runner.step()
    assert seen == [10, 12]
    assert_failed(runner)
    assert not log.exists()

    # 失败实例不可重试。相同初始状态新建实例后两项各执行一次。
    runner = make(allocate=direct(Fill(3, 4, 71, 2, 10), Fill(3, 4, 71, 2, 12)),
                  admit=admit, log=log)
    out = runner.step()
    assert out["proposed"] == 2 and len(out["accepted"]) == 2
    assert seen == [10, 12, 10, 12]


def test_market_error_propagates_without_fallback(make):
    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        raise RuntimeError("market failed")

    runner = make(market=market)
    with pytest.raises(RuntimeError, match="market failed"):
        runner.step()
    assert_failed(runner)


@pytest.mark.parametrize("allocate_mode", [False, True])
def test_checkpoint_preserves_each_tick_and_log(make, tmp_path, allocate_mode):
    policy = {"allocate": direct(Fill(3, 4, 71, 1, 10))} if allocate_mode else {}
    left = make(duration=2, log=tmp_path / "left", **policy)
    right = make(duration=2, log=tmp_path / "right", **policy)
    for t in range(1, 6):
        assert left.step() == right.step()
        assert left.engine.snapshot() == right.engine.snapshot()
        assert left.log.read_bytes() == right.log.read_bytes()
        if t == 2:
            saved = right.save(t, tmp_path / "state")
            right = TickRunner.load(saved, right.policy.functions, log=right.log, check=True, reports=True)
            assert right.engine.snapshot().encode() == saved.read_bytes()


def test_invalid_world_and_snapshot_fail_before_policy_lookup():
    import ese_kernel as kernel

    class Unavailable:
        @property
        def allocate_mode(self):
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

    from driver.ese_driver import digest, ledger, replay
    from ese_fixtures.market_fixture import sample_market

    # 仅此用例走旧的顶层导入。两个模块的 kernel 分属各自的回调上下文。
    with monkeypatch.context() as legacy:
        legacy.syspath_prepend(str(Path(__file__).resolve().parents[2] / "driver"))
        from tick_runner import TickRunner as LegacyRunner, kernel as legacy_kernel

    def legacy_market():
        orders = legacy_kernel.orders
        return sample_market(orders.goods, orders.loans, orders.labor)

    log = tmp_path / "moves"
    original = make(duration=2, log=log, runner_type=LegacyRunner, market=legacy_market)
    assert type(original) is not TickRunner
    start = original.engine.snapshot()
    original.step()
    path = original.save(1, tmp_path / "state")
    policies = dict(original.policy.functions, market=sample_market)
    loaded = TickRunner.load(path, policies, log=log, reports=True)
    original.log = None
    assert original.run(3) == loaded.run(3)
    end = loaded.engine.snapshot()
    assert digest(end) == digest(original.engine.snapshot())
    assert replay(log, start) == ledger(end)
