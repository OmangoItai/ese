"""Scarf 的独立预算解、连续解和定点重演。只用标准库，不加载策略或 ESE。"""
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_HALF_EVEN, localcontext
from fractions import Fraction as F
from heapq import heappop, heappush
from math import prod


OWNERSHIP = {"CCW": (0, 1, 2), "CW": (1, 2, 0), "CONV": (2, 0, 1)}
PAIRS = ((0, 1), (1, 2), (2, 0))
STARTS = {"P1": (2, 1, 1), "P2": (1, D("1.5"), 1), "P3": (1, 1, D("1.25"))}
SCALE = 10**8


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def optimum(family, holdings, prices, sizes):
    """价格用同一单位，目标与 holdings 同单位。以每份成本除总财富。"""
    if min(prices) <= 0 or min(holdings) < 0:
        raise ValueError("价格须为正，持仓须非负")
    bundle = tuple(s if j in PAIRS[family] else 0 for j, s in enumerate(sizes))
    k = F(dot(holdings, prices)) / F(dot(bundle, prices))
    return tuple(k * x for x in bundle)


def solve(rows, rhs):
    """精确行消元。三条出清条件与归一化后的三条价格方程均有唯一解。"""
    matrix = [[F(x) for x in (*r, y)] for r, y in zip(rows, rhs, strict=True)]
    for j in range(len(matrix)):
        pivot = next(i for i in range(j, len(matrix)) if matrix[i][j])
        matrix[j], matrix[pivot] = matrix[pivot], matrix[j]
        row = matrix[j] = [x / matrix[j][j] for x in matrix[j]]
        for i, other in enumerate(matrix):
            if i != j:
                matrix[i] = [x - other[j] * y for x, y in zip(other, row)]
    return tuple(r[-1] for r in matrix)


def equilibrium(group, sizes):
    """先由出清求各户份数，再由两户预算与 pC=1 求价，回代全部三户。"""
    shares = solve([[int(g in pair) for pair in PAIRS] for g in range(3)], (1, 1, 1))
    x = [tuple(shares[i] * s if g in pair else 0 for g, s in enumerate(sizes))
         for i, pair in enumerate(PAIRS)]
    v = [tuple(s if g == owner else 0 for g, s in enumerate(sizes))
         for owner in OWNERSHIP[group]]
    budget = [[a - b for a, b in zip(aft, bef)] for aft, bef in zip(x, v)]
    prices = solve([*budget[:2], (0, 0, 1)], (0, 0, 1))
    if any(dot(row, prices) or x[i] != optimum(i, v[i], prices, sizes)
           for i, row in enumerate(budget)):
        raise ValueError("均衡配置不满足家庭最优和预算等式")
    return prices, tuple(x)


def excess(group, prices):
    """每户各有一份商品，两个需要 g 的家庭的目标份数之和减一。"""
    if min(prices) <= 0:
        raise ValueError("试探价非正")
    if not isinstance(prices[0], D):
        prices = tuple(map(F, prices))
    a, b, c = prices
    i, j, k = OWNERSHIP[group]
    ab, bc, ca = prices[i] / (a + b), prices[j] / (b + c), prices[k] / (c + a)
    return ab + ca - 1, ab + bc - 1, bc + ca - 1


def integrate(group, start, h, count, subdivisions):
    """只保留共同基点，子步内不作定点舍入。"""
    def advance(p, z, step):
        return tuple(x + step * v for x, v in zip(p, z))

    dt = h / subdivisions
    p = tuple(map(D, start))
    path = [p]
    for _ in range(count - 1):
        for _ in range(subdivisions):
            k1 = excess(group, p)
            k2 = excess(group, advance(p, k1, dt / 2))
            k3 = excess(group, advance(p, k2, dt / 2))
            k4 = excess(group, advance(p, k3, dt))
            p = advance(p, (a + 2*b + 2*c + d for a, b, c, d in zip(k1, k2, k3, k4)), dt / 6)
        path.append(p)
    return path


def max_gap(left, right):
    return max(abs(a - b) for x, y in zip(left, right, strict=True)
               for a, b in zip(x, y, strict=True))


def reference(group, start, h, count):
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = 40, ROUND_HALF_EVEN
        coarse = integrate(group, start, D(h), count, 16)
        fine = integrate(group, start, D(h), count, 32)
        gap = max_gap(coarse, fine)
        if gap > D("0.000001"):
            raise ValueError(f"两次独立积分未吻合 {group} {start} {gap}")
        return fine, gap


def discrete(group, start, h, ticks):
    """逐次从预算重建所有报价，不从模拟器取行情。数量与价格均按 10⁸ 存储。"""
    unit = 10 * SCALE
    base = p = tuple(round(F(x) * SCALE) for x in start)
    q = [tuple(unit if g == j else 0 for g in range(3)) for j in OWNERSHIP[group]]
    for tick in range(1, ticks + 1):
        targets = [optimum(i, v, p, (10, 10, 10)) for i, v in enumerate(q)]
        orders = [tuple(round(x - held) for x, held in zip(goal, v))
                  for goal, v in zip(targets, q)]
        yield p, targets, orders
        if tick == ticks:
            break
        step = F(h) / (20 if tick % 2 else 10)
        p = tuple(round(x + step * sum(side)) for x, side in zip(base, zip(*orders)))
        if tick % 2 == 0:
            base = p


def drift(path, function):
    first = function(path[0])
    return max(abs(function(v) - first) / first for v in path)


def diagnostics(group, bases, fine, gap):
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = 40, ROUND_HALF_EVEN
        p = [tuple(D(x) / SCALE for x in v) for v in bases]
        return dict(rk_gap=gap, max_error=max_gap(p, fine),
                    norm_drift=drift(p, lambda x: dot(x, x)),
                    product_drift=drift(p, prod) if group != "CONV" else None)


@dataclass
class Order:
    owner: int
    good: int
    price: int
    target: F
    signed: int
    limit: int
    arrival: int | None = None
    shock: int | None = None
    price_clip: int = 0
    limit_clip: int = 0
    reason: str = ""
    number: int | None = None
    done: int = 0

    @property
    def left(self):
        return abs(self.signed) - self.done


def cents(x):
    """输入以分为单位，返回存储整数和是否发生截价。"""
    n = round(x)
    return 100 * max(1, min(n, 20000)), int(not 1 <= n <= 20000)


def bids(e, v, expectations, rng):
    """先按分算限价及总支出，再将每一买量按同一可支付比例缩小。"""
    draws = [(rng.getrandbits(64), rng.randrange(-4, 5)) for _ in range(2)]
    prices = [x[0] for x in expectations] + [10000]
    goal = optimum((e-3)//5, v, prices, (10, 20, 400))
    limits = [cents(F(prices[j] * (100 + draws[j][1]), 10000)) for j in range(2)]
    changes = [(goal[j] - v[j]) / 100 for j in range(2)]  # 以交易格计数
    cost = sum(max(x, 0) * (price // 100) for x, (price, _) in zip(changes, limits))
    free = max(v[2] - goal[2], 0)
    for j, delta in enumerate(changes):
        quantity = int(delta * min(1, free / cost)) if delta > 0 else int(delta)
        why = ""
        if not quantity:
            if not delta:
                why = "zero"
            elif delta > 0 and not free:
                why = "budget"
            else:
                why = "grid"
        yield Order(e, j + 2, prices[j], goal[j], 100 * quantity, limits[j][0], *draws[j],
                    expectations[j][1], limits[j][1], why)


def clear(orders):
    """独立簿先将新单入队，再从两边的堆顶取相交对，按较早者的限价成交。"""
    queue = []
    books = {2: ([], []), 3: ([], [])}
    for order in orders:
        if order.signed:
            heappush(queue, (order.arrival, order.number, order))
    while queue:
        arrival, number, order = heappop(queue)
        buy, sell = books[order.good]
        if order.signed > 0:
            heappush(buy, (-order.limit, arrival, number, order))
        else:
            heappush(sell, (order.limit, arrival, number, order))
        while buy and sell and -buy[0][0] >= sell[0][0]:
            bid, ask = buy[0][-1], sell[0][-1]
            qty = min(bid.left, ask.left)
            price = bid.limit if buy[0][1:3] < sell[0][1:3] else ask.limit
            bid.done += qty
            ask.done += qty
            if not bid.left:
                heappop(buy)
            if not ask.left:
                heappop(sell)
            yield ask, bid, qty, price


def learn(order, average):
    """从簿上余量和已成交均价重算下轮预期，不查模拟器的持仓差。"""
    cent = F(order.price, 100) if average is None else F(order.price + average, 200)
    if order.left:
        cent *= F(102 if order.signed > 0 else 98, 100)
    return cents(cent)


def check_theory(h="0.08"):
    count = int(D(40) / D(h))
    for group in OWNERSHIP:
        for sizes in ((10, 10, 10), (10, 20, 400)):
            p, x = equilibrium(group, sizes)
            print(group, sizes, "均衡", tuple(map(str, p)), [tuple(map(str, v)) for v in x])
        for name, start in STARTS.items():
            fine, gap = reference(group, start, h, count)
            bases = [p for t, (p, _, _) in enumerate(discrete(group, start, h, 2 * count))
                     if t % 2 == 0]
            for p in bases:
                if dot(p, excess(group, tuple(map(F, p)))) != 0:
                    raise ValueError("预算加总不为零")
            info = diagnostics(group, bases, fine, gap)
            print(group, name, *(f"{k}={v:.6g}" for k, v in info.items() if v is not None))


if __name__ == "__main__":
    check_theory()
