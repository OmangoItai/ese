"""只用标准库和逐件价值、成本重演双向拍卖，独立核对每笔成交。"""

import csv
import random
from collections import defaultdict
from itertools import product

TABLE = {
    "A": ((102, 97, 92, 87, 82, 77), (34, 46, 58, 70, 82, 94)),
    "B": ((117, 105, 93, 81, 69, 57), (49, 54, 59, 64, 69, 74)),
    "C": ((133, 95, 90), (90, 95, 100)),
    "D": ((180, 175, 170, 165, 160), (90, 140, 170, 190, 199)),
}
FIELDS = ("tick", "buyer", "seller", "price", "buyer_profit", "seller_profit", "surplus")


def auction(market, group, seed):
    v, c = TABLE[market]
    restricted = group == "ZI-C"
    rng = random.Random(seed)
    remaining = {who: list(v if who < 9 else c) for who in range(3, 15)}
    tick = 0
    while True:
        buyers = {i: q[0] for i, q in remaining.items() if i < 9 and q}
        sellers = {i: q[0] for i, q in remaining.items() if i >= 9 and q}
        if not buyers or not sellers or (restricted and max(buyers.values()) < min(sellers.values())):
            return
        tick += 1
        order = list(range(3, 15))
        rng.shuffle(order)
        quotes = {i: rng.randint(1, 200) for i in range(3, 15)}
        bids, asks = [], []
        for who in order:
            if who in buyers and (not restricted or quotes[who] <= buyers[who]):
                if asks and quotes[who] >= min(map(quotes.get, asks)):
                    buyer, seller = who, min(asks, key=quotes.get)
                    price = quotes[seller]
                    break
                bids.append(who)
            elif who in sellers and (not restricted or quotes[who] >= sellers[who]):
                if bids and quotes[who] <= max(map(quotes.get, bids)):
                    buyer, seller = max(bids, key=quotes.get), who
                    price = quotes[buyer]
                    break
                asks.append(who)
        else:
            continue
        value = remaining[buyer].pop(0)
        cost = remaining[seller].pop(0)
        yield (tick, buyer, seller, price, value-price, price-cost, value-cost)


def check(expected, path):
    observed = defaultdict(list)
    with open(path, encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            group = row["group"]
            key = row["market"], group, int(row["seed"])
            observed[key].append(tuple(int(row[name]) for name in FIELDS))
    if expected.keys() != observed.keys():
        raise ValueError(f"Different cases: {expected.keys() ^ observed.keys()}")
    for key, trades in expected.items():
        actual = observed[key]
        for index, (want, got) in enumerate(zip(trades, actual), 1):
            if want != got:
                raise ValueError(f"{key} trade {index}: expected {want}, observed {got}")
        if len(actual) != len(trades):
            raise ValueError(f"{key}: expected {len(trades)} rows, observed {len(actual)}")
    print(f"独立拍卖核对通过，共 {len(expected)} 场、{sum(map(len, expected.values())):,} 笔成交。")


def verify(path):
    # 先独立计算全部结果，最后才读取待核对的成交表。
    scenarios = product(TABLE, ("ZI-U", "ZI-C"), range(6))
    expected = {case: list(auction(*case)) for case in scenarios}
    check(expected, path)
