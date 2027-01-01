"""R4.1 两端配置的热替换路径与可重放失败。"""
import json
from hashlib import sha256

import pytest
import ese_kernel

from driver.ese_driver import interrupt, kernel, run
from ese_fixtures.failure_fixture import assert_failed
from ese_fixtures.worlds import world
from driver.tick_runner import TickRunner, Fill


def sell():
    kernel.plan.goods[kernel.tick].append(Fill(6, 3, 71, 1, 2))
    return 1


OPTIONS = dict(mode="allocate", runtime="hot", seed=42)
POLICY = dict(allocate=sell, admit=lambda f: True, kind=str)


@pytest.mark.parametrize("hashes", [False, True])
@pytest.mark.parametrize("reports", [False, True])
def test_optional_results_are_independent(hashes, reports, tmp_path):
    path, log = tmp_path / "end", tmp_path / "moves"
    result = run(world=world(), strategies=POLICY, **OPTIONS, ticks=2, hashes=hashes,
                 reports=reports, checkpoint_every=2, checkpoint=path, log=log)
    full = run(world=world(), strategies=POLICY, **OPTIONS, ticks=2, hashes=True, reports=True)
    assert result["ticks"] == 2 and result["replay_match"]
    assert result["state_hash"] == (full["state_hash"] if hashes else [])
    assert result["fingerprint"] == (full["fingerprint"] if hashes else None)
    assert result["reports"] == (full["reports"] if reports else [])
    assert full["state_hash"][-1] == sha256(path.read_bytes()).hexdigest()
    assert all(row["accepted"] and row["moves"] for row in full["reports"])


def test_default_build_and_stream(tmp_path):
    r = TickRunner(world(), POLICY, **OPTIONS)
    assert r.hashes == r.reports == ese_kernel.DEBUG_BUILD
    stream = tmp_path / "reports"
    streamed = run(world=world(), strategies=POLICY, **OPTIONS, ticks=2, hashes=False, report_log=stream)
    assert not streamed["reports"] and not streamed["defaults"]
    full = run(world=world(), strategies=POLICY, **OPTIONS, ticks=2, reports=True)
    assert [json.loads(line) for line in stream.read_bytes().splitlines()] == full["reports"]
    zero = run(world=world(), strategies=POLICY, **OPTIONS, ticks=0, hashes=True)
    assert zero["ticks"] == 0 and len(zero["state_hash"]) == 1


@pytest.mark.parametrize("bad", [dict(hashes=1), dict(reports="off"), dict(checkpoint_every=True),
                                  dict(checkpoint_every=1), dict(checkpoint_every=-1),
                                  dict(reports=False, report_log="invalid")])
def test_invalid_output_selection(bad):
    with pytest.raises(ValueError):
        TickRunner(world(), POLICY, **OPTIONS, **bad)


@pytest.mark.parametrize("period", [1, 2, 7])
@pytest.mark.parametrize("noise", [0, "0.05"])
def test_rolling_extremes_match_full_window_after_restart(period, noise, tmp_path):
    from fractions import Fraction

    prices = [5, 5, 3, None, None, 2, None, None]
    def allocate():
        price = prices[kernel.tick - 1]
        if price is not None:
            kernel.plan.goods[kernel.tick].append(Fill(6, 3, 71, 1, price))
        return 1

    policy = dict(POLICY, allocate=allocate)
    r = TickRunner(world(), policy, **OPTIONS, mi_period=period, mi_noise=noise,
                   hashes=False, reports=False)
    for tick in range(1, len(prices) + 1):
        assert r.step() == {"tick": tick}
        state = json.loads(r.engine.snapshot())
        contributions = [x["71"] for x in state["history"] if "71" in x]
        q = state["market"]["goods"]["71"]
        assert len(state["history"]) == min(tick, period)
        for key in ("volume", "trades", "turnover"):
            assert q[key] == sum(f[key] for f in contributions)
        assert q["price_high"] == max((f["high"] for f in contributions), default=None)
        assert q["price_low"] == min((f["low"] for f in contributions), default=None)
        weighted = sum(f["weighted"] for f in contributions)
        assert q["price_avg"] == (round(Fraction(weighted, q["volume"])) if q["volume"] else None)
        if period == 2 and not noise and tick <= 5:
            assert q["price_high"] == [5, 5, 5, 3, None][tick - 1]
        if tick in (2, 4):
            path = r.save(tick, tmp_path / str(tick))
            r = TickRunner.load(path, policy, reports=False, hashes=False)
            assert r.engine.snapshot().encode() == path.read_bytes()


@pytest.mark.parametrize("stage", ["P2.1", "P2.2"])
def test_parallel_decision_failure_has_exact_stage(stage):
    from driver.ese_driver import decide

    @decide(entity_id=3)
    def decide_one(me, plan):
        if stage == "P2.1":
            raise RuntimeError("decision error")
        return plan, 1

    def regulate():
        raise RuntimeError("government error")

    policy = dict(decide=decide_one, regulate=regulate, market=lambda: ([], [], []))
    runner = TickRunner(world(), policy, seed=42, mode="market", runtime="hot")
    with pytest.raises(RuntimeError) as exc:
        runner.step()
    reason = "decision error" if stage == "P2.1" else "government error"
    assert str(exc.value).startswith(f"tick=1 {stage} ") and reason in str(exc.value)
    assert_failed(runner)


def test_failure_replay_and_legacy_p0(tmp_path):
    checkpoint, p0 = tmp_path / "50", tmp_path / "53"
    def fail():
        if kernel.tick == 53:
            raise RuntimeError("bad allocation")
        return 1

    policy = dict(allocate=fail)
    @interrupt(when=lambda: kernel.tick == 53)
    def capture():
        kernel.save_as(p0)
        kernel.run()

    first = TickRunner(world(), policy, **OPTIONS, hashes=True, reports=False,
                       checkpoint=checkpoint, checkpoint_every=10)
    with pytest.raises(RuntimeError, match="tick=53 P3.2 .*bad allocation"):
        first.run(55)
    assert_failed(first)
    with pytest.raises(RuntimeError):
        first.save(52, checkpoint)
    raw = checkpoint.read_bytes()
    assert first.completed == 52 and json.loads(raw)["tick"] == 51
    again = TickRunner.load(checkpoint, policy, macros=[capture], hashes=True)
    with pytest.raises(RuntimeError, match="tick=53 P3.2 .*bad allocation"):
        again.run(3)
    assert again.state_hash == first.state_hash[50:]
    saved = json.loads(p0.read_bytes())
    assert "before" not in saved and saved["next_macro"] == 1
    assert saved["completed_tick"] == 52 and saved["control_tick"] == 53
    for old in (False, True):
        if old:
            p0.write_text(json.dumps(dict(saved, before=saved["state"])), encoding="utf8")
        resumed = TickRunner.load(p0, policy, macros=[capture])
        with pytest.raises(RuntimeError, match="tick=53 P3.2 .*bad allocation"):
            resumed.step()
        assert_failed(resumed)
    assert raw == checkpoint.read_bytes()
    alias = tmp_path / "hardlink"
    alias.hardlink_to(checkpoint)
    with pytest.raises(ValueError):
        TickRunner.load(checkpoint, policy, checkpoint=alias, checkpoint_every=1)
    assert raw == checkpoint.read_bytes()
