import pytest
from tick_runner import TickRunner


@pytest.mark.parametrize("log_enabled", [True, False])
def test_save_with_pending_orders(make, tmp_path, log_enabled):
    r = make(duration=3, log=tmp_path/"moves" if log_enabled else None)
    r.step()
    a = r.save(0, tmp_path/"a")
    strategies = r.policy.functions
    restored = TickRunner.load(a, strategies)
    b = restored.save(0, tmp_path/"b")
    assert a.read_bytes() == b.read_bytes()
    r.run(4)
    other = TickRunner.resume(a, 4, strategies)
    assert other.engine.snapshot() == r.engine.snapshot()
    with pytest.raises(ValueError):
        TickRunner.load(a, strategies, version="other")

@pytest.mark.parametrize("mode", ["negative", "tax"])
def test_invalid_archive_rejected(make, tmp_path, mode):
    import json
    r = make()
    r.step()
    state = json.loads(r.engine.snapshot())
    if mode == "negative":
        row = state["ledger"]["rows"][3][0]["bal"]
        row[0] += row[1]+1
        row[1] = -1
    else:
        state["tax"] = [1,0]
    path = tmp_path/"invalid"
    path.write_text(json.dumps(state))
    with pytest.raises(ValueError):
        TickRunner.load(path, r.policy.functions)


def test_subject_noise_roundtrip(make,tmp_path):
    draws = []
    def decide(c):
        draws.append(c.noise)
        return {}
    decide.prng_use = True
    r = make(decide={"entities":{3:decide}})
    r.step()
    save = r.save(0,tmp_path/"noise")
    r.step()
    TickRunner.resume(save,1,r.policy.functions)
    assert draws[0] is not None and draws[0] != draws[1] == draws[2]
