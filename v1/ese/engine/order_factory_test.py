from ese.core.entities import Order, OrderSide
from ese.engine.order_factory import OrderFactory, Sequence


class TestSequence:
    def test_next_increments(self):
        seq = Sequence()
        assert seq.next() == "order_1"
        assert seq.next() == "order_2"
        assert seq.next() == "order_3"


class TestOrderFactory:
    def test_from_params_injects_id(self):
        seq = Sequence()
        factory = OrderFactory(seq)
        o = factory.from_params(
            seller_id=1,
            buyer_id=2,
            good_id=3,
            quantity=5.0,
            price=10.0,
            side=OrderSide.SUPPLY,
            description="test",
        )
        assert isinstance(o, Order)
        assert o.order_id == "order_1"
        assert o.seller_id == 1
        assert o.buyer_id == 2
        assert o.good_id == 3
        assert o.quantity == 5.0
        assert o.price == 10.0
        assert o.side == OrderSide.SUPPLY
        assert o.description == "test"

    def test_from_update_uses_params(self):
        seq = Sequence()
        factory = OrderFactory(seq)
        o = factory.from_params(
            seller_id=10,
            buyer_id=20,
            good_id=30,
            quantity=1.0,
            price=100.0,
            side=OrderSide.DEMAND,
        )
        assert o.order_id == "order_1"
        assert o.seller_id == 10
        assert o.buyer_id == 20

    def test_from_params_defaults(self):
        seq = Sequence()
        factory = OrderFactory(seq)
        o = factory.from_params(
            seller_id=1,
            buyer_id=2,
            good_id=1,
            quantity=1.0,
            price=1.0,
        )
        assert o.side == OrderSide.SUPPLY
        assert o.description == ""
