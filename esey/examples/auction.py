"""零智能拍卖。固定初态和输入，直接运行即可核对。"""
import esey
from ese.loader import World

w = World(seed=42, precision=0, rate_precision=6, pay_period=1,
          tax_ratio=(0, 1), initial_mi={"货": 10})
w.bank(money=0, stock={})
w.government(money=0, stock={})
w.good("货", delivery=0)
w.enterprise("买方", products=[], money=200, wage=0, stock={}, labels=["交易者"])
w.enterprise("卖方", products=[], money=0, wage=0, stock={"货": 1}, labels=["交易者"])
assert w.build().actual.holding(4, 2) == 1

def quotes(constrained, bid, ask, value, cost):
    buy = (1, bid) if not constrained or bid <= value else None
    sell = (ask, 200) if not constrained or ask >= cost else None
    return buy, sell

assert quotes(False, 12, 8, 10, 10) == ((1, 12), (8, 200))
assert quotes(True, 12, 8, 10, 10) == (None, None)
assert quotes(True, 10, 10, 10, 10) == ((1, 10), (10, 200))

def auction(constrained):
    x = esey.Experiment(w)

    @x.decide(label="交易者", together=True)
    def quote(group, ctx):
        buyer, seller = group
        bid, ask = quotes(constrained, 12, 8, 10, 10)
        if bid is not None:
            buyer.buy(2, 1, price=bid)
        if ask is not None:
            seller.sell(2, 1, price=ask)

    @x.market.goods
    def first_cross(goods, ctx):
        book = goods(2)
        if not book.buys or not book.sells:
            return []
        buy, sell = book.buys[0], book.sells[0]
        if buy.max_price < sell.min_price:
            return []
        price = buy.max_price if buy.order_id < sell.order_id else sell.min_price
        return [(buy, sell, 1, price)]

    @x.market
    def market(orders, ctx):
        assert len(orders.goods) == (0 if constrained else 2)
        orders.goods.first_cross()

    r = x.run(1, seed=42, reports=True)
    return [(f.quantity, f.price) for row in r.reports for f in row.accepted]

free, constrained = auction(False), auction(True)
assert free == [(1, 12)] and constrained == []
print("允许亏本，成交价", free[0][1], "禁止亏本，成交笔数", len(constrained))
