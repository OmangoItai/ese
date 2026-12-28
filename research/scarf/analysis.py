"""只分析价格和资产。缺价不补值，不跨无效线段累计连续圈数。"""
from dataclasses import dataclass
from decimal import Decimal as D
from fractions import Fraction as F
from itertools import combinations
from math import atan2, fsum, hypot, tau


def mean(values):
    return fsum(values) / len(values) if values else None


def angle(v, w):
    if v is None or w is None:
        return None
    cross = v[0]*w[1] - v[1]*w[0]
    dot = v[0]*w[0] + v[1]*w[1]
    # 有理数先精确判断中心和反向，仅在求角度时转为浮点。
    return None if not cross and dot <= 0 else atan2(cross, dot)


def motion(points, probe):
    """points 为两项相对均衡价的偏差向量，空点用 None 表示。"""
    angles = [angle(a, b) for a, b in zip(points, points[1:])]
    segments = [x for x in angles if x is not None]
    runs = [[]]
    for x in angles:
        if x is None:
            runs.append([])
        else:
            runs[-1].append(x)
    longest = max(runs, key=len)
    # 最大连续有向绕行可在一条有效折线的中途开始或结束。
    best = 0.0
    for run in runs:
        low = high = total = 0.0
        for a in run:
            total += a
            best = max(best, total - low, total - high, key=abs)
            low, high = min(low, total), max(high, total)
    total = fsum(segments)
    direction = ("CCW" if total > 0 else "CW" if total < 0 else "zero")
    if not segments or (not probe and len(segments) < 7):
        direction = "insufficient"
    width = max(1, len(points)//10) if probe else 5
    head = [hypot(*v) for v in points[:width] if v is not None]
    tail = [hypot(*v) for v in points[-width:] if v is not None]
    enough = min(len(head), len(tail)) >= (1 if probe else 3)
    valid = sum(v is not None for v in points)
    return dict(points=len(points), valid=valid, missing=len(points)-valid,
                head_n=len(head), tail_n=len(tail), head_rho=mean(head), tail_rho=mean(tail),
                closer=int(mean(tail) < mean(head)) if enough else None, segments=len(segments),
                positive=sum(a > 0 for a in segments), negative=sum(a < 0 for a in segments),
                angle=total, direction=direction, turns=total/tau, longest=len(longest),
                longest_turns=fsum(longest)/tau, max_arc_turns=best/tau, full_turn=int(abs(best) >= tau))


def numerical_ok(info):
    return (info["rk_gap"] <= D("0.000001") and info["max_error"] <= D("0.01")
            and info["norm_drift"] <= D("0.001")
            and (info["product_drift"] is None or info["product_drift"] <= D("0.001")))


def prediction(group, measures):
    head, tail = measures["head_rho"], measures["tail_rho"]
    if group == "CONV":
        return 10 * tail < head
    return (measures["direction"] == group and abs(measures["longest_turns"]) >= 1
            and 4 * tail > head)


@dataclass
class Market:
    volume: int = 0
    payment: int = 0
    trades: int = 0
    first: int | None = None
    last: int | None = None
    late: int = 0

    def add(self, tick, ticks, qty, payment):
        self.volume += qty
        self.payment += payment
        self.trades += 1
        self.first = self.first or tick
        self.last = tick
        if 10*tick > 9*ticks:
            self.late += qty

    @property
    def price(self):
        return F(self.payment, self.volume) if self.volume else None

    def columns(self, suffix):
        price = self.price
        late = F(self.late, self.volume) if self.volume else None
        data = dict(volume=self.volume, payment=self.payment, trades=self.trades, first=self.first,
                    last=self.last, late=self.late, late_share=late, missing=int(not self.volume),
                    price_num=price.numerator if self.volume else None,
                    price_den=price.denominator if self.volume else None)
        return {f"{name}_{suffix}": value for name, value in data.items()}


def period_row(case, period, markets, utility, clips):
    a, b = markets
    valid = bool(a.volume and b.volume)
    inside = (F(73, 2) <= a.price <= F(87, 2) and F(33, 2) <= b.price <= F(47, 2)) if valid else None
    return dict(case=case.key, period=period, **a.columns("a"), **b.columns("b"),
                valid=int(valid), inside=int(inside) if valid else None,
                rho=hypot(a.price/40-1, b.price/20-1) if valid else None,
                mean_utility=utility, price_clips=clips[0], limit_clips=clips[1])


def summary(case, periods, bases, info):
    probe = bool(case.h)
    if probe:
        points = [(F(a, c)-1, F(b, c)-1) for a, b, c in bases]
    else:
        points = [(F(r["payment_a"], 40*r["volume_a"])-1, F(r["payment_b"], 20*r["volume_b"])-1)
                  if r["valid"] else None for r in periods]
    measures = motion(points, probe)
    last = periods[-7:]
    valid7 = sum(r["valid"] for r in last)
    sums = {k: sum(r[k] for r in periods) for k in (
        "volume_a", "volume_b", "late_a", "late_b", "trades_a", "trades_b", "price_clips", "limit_clips")}
    return dict(case=case.key, mode=case.mode, group=case.group, run=case.run, ticks=case.ticks,
                periods=len(periods), h=case.h, **measures, valid7=None if probe else valid7,
                missing7=None if probe else len(last)-valid7,
                inside7=None if probe else sum(r["inside"] or 0 for r in last),
                **sums, mean_utility=sum(r["mean_utility"] for r in periods)/len(periods),
                **{k: info.get(k) for k in ("rk_gap", "max_error", "norm_drift", "product_drift")},
                replay="ok", numerical=int(numerical_ok(info)) if probe else None,
                predicted=int(prediction(case.group, measures)) if probe else None)


def paired(summaries):
    """差值方向固定为左组减右组，每行只用同种子两场。"""
    by_seed = {}
    for row in summaries:
        if row["mode"] == "auction":
            by_seed.setdefault(row["run"], {})[row["group"]] = row
    for seed, rows in by_seed.items():
        for left, right in combinations(rows, 2):
            def diff(k):
                a, b = rows[left][k], rows[right][k]
                return a-b if a is not None and b is not None else None
            yield dict(seed=seed, left=left, right=right, **{k: diff(k) for k in (
                "valid", "segments", "turns", "head_rho", "tail_rho", "inside7", "valid7",
                "volume_a", "volume_b", "mean_utility")})
