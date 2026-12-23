from ese_driver import run, experiment


def config(make):
    return dict(world=dict(initial_mi={}, household_count=0, households={}, enterprises={}, recipes={}, precision=0, rate_precision=6, pay_period=1,
                           tax_ratio=(0, 1), labels={}, n_entities=6, goods=[(71, [], 1)], bank_id=1,
                           government_id=2, holdings=[(3,71,20),(4,0,200)]),
                strategies=make().policy.functions, ticks=4)


def test_single_variable(make):
    results = experiment(**config(make), seeds=[1,2], entry="admit",
                         alternatives={"yes":lambda f:True, "no":lambda f:False,
                                       "same":lambda f:True})
    assert results["yes"] == results["same"]
    for a,b in zip(results["yes"],results["no"]):
        assert a["state_hash"][0] == b["state_hash"][0]
        assert a["fingerprint"] != b["fingerprint"]


def test_report(make,tmp_path):
    cfg = config(make)
    a = run(**cfg, seed=1)
    path = tmp_path / "log"
    for _ in range(2):
        b = run(**cfg, seed=1, log=path)
        assert b["replay_match"] is True
        assert a["replay_match"] is None
        assert a["fingerprint"] == b["fingerprint"]
        assert len(b["state_hash"]) == 5
