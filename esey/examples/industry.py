"""列昂惕夫两部门。固定初态和输入，直接运行即可核对。"""
from ese.loader import World, industry_inputs, solve_industry

w = World(seed=42, precision=2, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"麦": 1, "布": 1})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("麦", delivery=0)
w.good("布", delivery=0)
w.recipe({"麦": "0.25", "布": "0.14"}, {"麦": 1}, workers=1, duration=1)
w.recipe({"麦": "0.40", "布": "0.12"}, {"布": 1}, workers=1, duration=1)
for _ in range(2):
    data = industry_inputs(w, period=(1, 2), opening={2: 0, 3: 0},
                           closing_on_hand={2: 0, 3: 0}, units="actual")
    s = solve_industry(data, final_demand={2: 55, 3: 30}, units="actual")
    assert s.status == "solved" and not s.missing and not s.conflicts
    assert s.actual.output == {2: 100, 3: 50}
    assert s.actual.consumption == {2: 45, 3: 20}
    assert s.multiples == {0: 100, 1: 50}

print("麦和布的总产量", s.actual.output[2], s.actual.output[3])
