"""蛛网实验。只改变供给系数或首笔加价，交由 esey 编译为 Rust 策略。"""
from esey import Experiment, World

from .recording import main, record
from .theory import BUYER_CASH, EQUILIBRIUM, INITIAL_Q, SEED, Case


def initial_world():
    world = World(seed=SEED, precision=0, rate_precision=6, pay_period=1,
                  tax_ratio=(0, 1), initial_mi={"grain": EQUILIBRIUM})
    world.bank(money=0, stock={})
    world.government(money=0, stock={})
    grain = world.good("grain", delivery=0)
    world.recipe({}, {grain: 1}, workers=0, duration=1)
    world.enterprise("producer", products=[grain], wage=0, money=0,
                     stock={grain: INITIAL_Q}, labels=["market"])
    world.enterprise("buyer", products=[], wage=0, money=BUYER_CASH, labels=["market"])
    return world


def experiment(world, case: Case):
    trial = Experiment(world)
    numerator, denominator, premium = case.numerator, case.denominator, case.premium

    @trial.decide(label="market", together=True)
    def decide_trade(group, ctx):
        seller, buyer = group
        if ctx.tick % 2 == 1:
            q = seller.stock[2]
            if 0 < q < 65536:
                seller.sell(2, q, price=(1, 65535))
                buyer.buy(2, q, price=(1, 65535))
        else:
            # 仅从刚公布的实际成交价计算产量。缺价或非整数批数均不开工。
            quote = ctx.mi[2]
            price = quote.price_avg
            if quote.trades == 1 and price is not None and 0 < price < 65536:
                change = numerator * (price - EQUILIBRIUM)
                batches = 0
                if denominator > 0 and change % denominator == 0:
                    batches = EQUILIBRIUM + change // denominator
                    if 0 < batches < 65536:
                        seller.produce(0, batches)
                # 数量与金额的精度均为 0，记录时按整数传给 Rust。
                record([ctx.tick, quote.trades, price // 1, batches])

    @trial.market.goods
    def clear_grain(goods, ctx):
        if ctx.tick % 2 == 0 or len(goods) != 2:
            return []
        ask, bid = goods[0], goods[1]
        q = ask.quantity
        # 除干预场首笔加价外，始终按逆需求函数出清。
        price = 65536 - q + (premium if ctx.tick == 1 else 0)
        if (ask.seller_id != 3 or bid.buyer_id != 4 or bid.quantity != q
                or q <= 0 or price < 1 or price > 65535):
            return []
        record([ctx.tick, ask.order_id, bid.order_id, ask.seller_id, bid.buyer_id,
                ask.good_id, bid.good_id, q // 1, bid.quantity // 1, price // 1,
                ask.min_price // 1, ask.max_price // 1, bid.min_price // 1, bid.max_price // 1,
                ask.created_at, ask.deleted_at, bid.created_at, bid.deleted_at])
        return [(bid, ask, q, price)]

    @trial.market
    def market(orders, ctx):
        orders.goods.clear_grain()

    @trial.ese
    def checkpoint(ese, ctx):
        # 轮前停稳，保留上一轮刚开工、尚未完工的任务。
        ese.pause()

    return trial


if __name__ == "__main__":
    main(initial_world, experiment)
