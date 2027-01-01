"""按同一组两部门配方计算家庭需求翻倍前后的产量。"""
from esey import World, solve_industry

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"麦": 1, "布": 1})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("麦", delivery=0)
w.good("布", delivery=0)
w.recipe({"麦": "0.25", "布": "0.14"}, {"麦": 1}, workers=1, duration=1)
w.recipe({"麦": "0.40", "布": "0.12"}, {"布": 1}, workers=1, duration=1)


def annual(wheat, cloth):
    result = solve_industry(w, period=(1, 2), opening={2: 0, 3: 0},
                            closing_on_hand={2: 0, 3: 0}, final_demand={2: wheat, 3: cloth})
    assert result.status == "solved" and not result.missing and not result.conflicts
    return result


if __name__ == "__main__":
    baseline = annual(55, 30)
    assert annual(55, 30) == baseline
    assert baseline.actual.output == {2: 100, 3: 50}
    assert baseline.actual.consumption == {2: 45, 3: 20}
    assert baseline.multiples == {0: 100, 1: 50}
    doubled = annual(110, 60)
    assert doubled.actual.output == {2: 200, 3: 100}
    print("麦和布的总产量", baseline.actual.output[2], baseline.actual.output[3])
    print("需求翻倍后的总产量", doubled.actual.output[2], doubled.actual.output[3])
