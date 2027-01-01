"""零智能双向拍卖。两组只改变一条规则，是否允许可能亏本的报价。"""

from itertools import product

import esey

from .inputs import BLOCK, EXTENSIONS, case_number, inputs, observe, quotation, record_failed


# 每行依次为每名买方的逐件估值、每名卖方的逐件成本。
MARKETS = {
    "A": ((102, 97, 92, 87, 82, 77), (34, 46, 58, 70, 82, 94)),
    "B": ((117, 105, 93, 81, 69, 57), (49, 54, 59, 64, 69, 74)),
    "C": ((133, 95, 90), (90, 95, 100)),
    "D": ((180, 175, 170, 165, 160), (90, 140, 170, 190, 199)),
}
GROUPS = ("ZI-U", "ZI-C")
CASES = tuple(product(MARKETS, GROUPS, range(6)))
SCHEDULES = tuple(MARKETS.values())
BUYERS = tuple(range(3, 9))
SELLERS = tuple(range(9, 15))
TRADERS = (*BUYERS, *SELLERS)
ITEM = 2
MIN_PRICE, MAX_PRICE = 1, 200


def new_world(seed, capacity):
    """先登记银行和政府，再登记 6 名持币买方和 6 名持货卖方。"""
    world = esey.World(
        seed=seed, precision=0, rate_precision=6, pay_period=1,
        tax_ratio=(0, 1), initial_mi={"item": 100},
    )
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    world.good("item", delivery=0)
    for trader in TRADERS:
        world.enterprise(
            products=[], labels=["trader"], wage=0,
            money=MAX_PRICE * capacity if trader in BUYERS else 0,
            stock={"item": capacity} if trader in SELLERS else {},
        )
    return world


def first_match(orders):
    """同价保留先到单。首对交叉订单按先到价成交，不再考虑后面的报价。"""
    bid = ask = None
    for order in orders:
        if order.buyer_id:
            if bid is None or order.max_price > bid.max_price:
                bid = order
        elif ask is None or order.min_price < ask.min_price:
            ask = order
        if bid is not None and ask is not None and bid.max_price >= ask.min_price:
            price = bid.max_price if bid.order_id < ask.order_id else ask.min_price
            return bid, ask, price
    return None


def finished(entities, values, costs, restricted):
    """交收后以实际持仓判停。估值等于成本时仍允许交易。"""
    bought, sold = len(values), len(costs)
    for buyer in BUYERS:
        bought = min(bought, entities[buyer].inventory[ITEM] // 1)
    for seller in SELLERS:
        sold = min(sold, len(costs) - entities[seller].inventory[ITEM] // 1)
    if bought == len(values) or sold == len(costs):
        return True
    return restricted and values[bought] < costs[sold]


def auction(name, group, seed, folder):
    """每场从独立的初态和随机序列开始，所有经济策略和停止条件均编译到 Rust。"""
    world = new_world(seed, len(MARKETS[name][0]))
    world.export(folder / "initial.bin")
    world.export_roster(folder / "roster.csv")
    experiment = esey.Experiment(world)

    @experiment.decide(label="trader", together=True)
    def submit(traders, ctx):
        case = case_number()
        values, costs = SCHEDULES[case // 2]
        restricted = case % 2 == 1
        for position in range(12):
            pair = quotation(ctx.tick, position)
            who, price = pair // 256, pair % 256
            trader = traders[who - 3]
            stock = trader.stock[ITEM] // 1
            if who < 9:
                if stock < len(values) and (not restricted or price <= values[stock]):
                    trader.buy(ITEM, 1, price=(MIN_PRICE, price))
            elif stock > 0 and (not restricted or price >= costs[len(costs) - stock]):
                trader.sell(ITEM, 1, price=(price, MAX_PRICE))

    @experiment.market.goods
    def first_cross(goods, ctx):
        match = first_match(goods)
        if match is None:
            return []
        bid, ask, price = match
        if not observe(ctx.tick, bid.order_id, ask.order_id, bid.max_price // 1, ask.min_price // 1,
                       bid.buyer_id, ask.seller_id, price // 1):
            return []
        return [(bid, ask, 1, price)]

    @experiment.market
    def market(orders, ctx):
        orders.goods.first_cross()

    @experiment.ese
    def refill(ese, ctx):
        if record_failed():
            ese.stop()
        elif ctx.tick > 1 and (ctx.tick - 1) % BLOCK == 0:
            ese.pause()

    @experiment.ese
    def close_market(ese, ctx):
        # 单轮行情窗口只含上一轮的真实成交。此处暂停时尚未开始新一轮业务。
        if ctx.tick > 1 and ctx.mi[ITEM].trades:
            case = case_number()
            values, costs = SCHEDULES[case // 2]
            if finished(ctx.gi.entities, values, costs, case % 2 == 1):
                ese.pause()

    case = tuple(MARKETS).index(name) * 2 + GROUPS.index(group)
    with inputs(folder, case, seed, TRADERS) as supply:
        result = experiment.run(2**32 - 1, seed=seed, runtime="compiled",
                                extensions=EXTENSIONS, reuse_build=True,
                                reports=folder / "rounds.jsonl", log=folder / "moves.jsonl")
        end = BLOCK
        # 分块只限制随机输入缓冲大小。两次暂停同时到期时先补输入，再原地判停。
        failure = None
        try:
            while result.status == "paused" and result.ticks == end:
                supply(result.tick)
                end += BLOCK
                result = experiment.resume()
            if result.status == "terminated":
                try:
                    reason = (folder / "error.txt").read_text(encoding="utf-8")
                except OSError as error:
                    reason = f"proposals.csv 写入失败，无法读取诊断信息 {error}"
                raise OSError(f"{folder.name} tick {result.ticks} {reason}")
            if result.status != "paused":
                raise ValueError("已到轮数上限，拍卖仍未结束")
            experiment.save(folder / "final.json")
        except BaseException as error:
            failure = error
            raise
        finally:
            if result.status == "paused":
                try:
                    result = experiment.stop()
                except Exception as stop_error:
                    if failure is None:
                        raise
                    failure.add_note(f"结束原生进程时另有错误 {stop_error}")
        return result
