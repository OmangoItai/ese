def trade(x):
    @x.decide(entity=3)
    def sell(self, ctx):
        self.sell(2, 1, price=1)

    @x.decide(entity=4)
    def buy(self, ctx):
        self.buy(2, 1, price=1)

    @x.market
    def clear(orders, ctx):
        orders.goods.match()
