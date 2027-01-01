"""世界定义和主体作用域用例共用的初态。"""


def definition():
    return dict(n_entities=5, bank_id=1, government_id=2, labels={3: [9]}, initial_mi={71: 10}, household_count=1, households={4: (2, 20)},
                entity_kinds=["Sink", "Bank", "Government", "Enterprise", "Household"],
                enterprises={3: ([71], 7)}, recipes={1: ({}, {71: 1}, 1, 0)},
                goods=[(71, [], 0)], holdings=[(3, 71, 2)], precision=0, rate_precision=6,
                pay_period=3, tax_ratio=(1, 5))


def world(labels=None):
    return dict(n_entities=9, bank_id=1, government_id=2,
                entity_kinds=["Sink", "Bank", "Government"] + ["Household"] * 3 + ["Enterprise"] * 3,
                labels={3: [1, 2], 4: [1], 5: [1]} if labels is None else labels,
                goods=[(71, [1, 9], 0)], holdings=[(6, 71, 4)],
                household_count=3, households={3: (1, 30), 4: (1, 40), 5: (1, 50)},
                enterprises={e: ([71], 5) for e in (6, 7, 8)},
                recipes={8: ({}, {71: 1}, 0, 0)}, initial_mi={71: 1}, precision=0,
                rate_precision=6, pay_period=10, tax_ratio=(0, 1))


def group_world():
    return world({e: [1] for e in (3, 4, 6, 7)})
