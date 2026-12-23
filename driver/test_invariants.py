import json
import pytest
import ese_kernel as k


@pytest.mark.parametrize("mutation", ["lost", "extra", "net", "goods", "missing"])
def test_invariants_detect_damage(make, mutation):
    r = make()
    r.step()
    r.engine.verify()
    s = json.loads(r.engine.snapshot())
    if mutation == "lost":
        s["ledger"]["rows"][3][0]["bal"][0] -= 1
    elif mutation == "extra":
        s["ledger"]["rows"][3][0]["bal"][2] += 1
    elif mutation == "missing":
        s["clearing"]["entries"].clear()
    else:
        s["pending"]["2"][mutation] -= 1
    with pytest.raises(ValueError, match="A2|A3"):
        k.Engine.restore(json.dumps(s), r.policy, "1", False)
