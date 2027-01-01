"""两种运行方式共用的交易与生产世界。"""


def world(**params):
    base = dict(n_entities=9, bank_id=1, government_id=2, goods=[(2, [], 0), (3, [], 4)],
                entity_kinds=["Sink", "Bank", "Government"] + ["Enterprise"] * 3 + ["Household"] * 2 + ["Enterprise"],
                enterprises={4: ([3], 5), 5: ([3], 5)}, household_count=2, households={6: (2, 0), 7: (1, 0)}, pay_period=1,
                labels={}, holdings=[], initial_mi={2: 1, 3: 1}, precision=0, rate_precision=6, tax_ratio=(0, 1),
                recipes={8: ({2: 2}, {3: 3}, 1, 3)})
    result = dict(base, **params)
    # 3 和 8 是只做交易的企业。
    result["enterprises"] = {3: ([], 0), 8: ([], 0), **result["enterprises"]}
    return result
