"""仅供测试显式挂载的用户策略，按来单顺序选择对手。"""
from fractions import Fraction

from driver.tick_runner import Fill, kernel


def sample_market(goods=None, loans=None, labor=None, *, quote=None):
    if goods is None:
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor

    def match(rows, amount, low, high):
        left = {o["order_id"]: o[amount] for o in rows}
        fills = []
        for i, current in enumerate(rows):
            for other in rows[:i]:
                if current["good_id"] != other["good_id"] or bool(current["seller_id"]) == bool(other["seller_id"]):
                    continue
                ask, bid = (current, other) if current["seller_id"] else (other, current)
                a, b = ask["order_id"], bid["order_id"]
                qty = min(left[a], left[b])
                lo, hi = max(ask[low], bid[low]), min(ask[high], bid[high])
                if not qty or lo > hi:
                    continue
                duration = bid.get("duration")
                if duration is not None and (duration > ask["duration"] or qty < bid[amount]):
                    continue
                price = round(Fraction(lo + hi, 2)) if quote is None else quote(bid, ask, lo, hi)
                fills.append(Fill(ask["seller_id"], bid["buyer_id"], bid["good_id"], qty, price,
                                  duration, ask_order=a, bid_order=b))
                left[a] -= qty
                left[b] -= qty
        return fills

    return (match(goods, "quantity", "min_price", "max_price"),
            match(loans, "principal", "min_rate", "max_rate"),
            match(labor, "headcount", "min_wage", "max_wage"))


def switch_engine(runner, strategies, version, *, allocate_mode, clear=False):
    """仅用于 §3.2 内核验收，不定义公开切换信号。"""
    from driver.policies import Policies
    policy = Policies(strategies, allocate_mode=allocate_mode)
    runner.engine._switch(policy, version, clear)
    runner.policy = policy
