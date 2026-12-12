import threading

from ese.core.entities import Order, OrderSide


class Sequence:
    def __init__(self):
        self._n = 0
        self._lock = threading.Lock()

    def next(self) -> str:
        with self._lock:
            self._n += 1
            return f"order_{self._n}"


class OrderFactory:
    def __init__(self, id_seq: Sequence):
        self._seq = id_seq

    def from_params(
        self,
        *,
        seller_id: int,
        buyer_id: int,
        good_id: int,
        quantity: float,
        price: float,
        side=None,
        description: str = "",
    ) -> Order:
        if side is None:
            side = OrderSide.SUPPLY
        return Order(
            order_id=self._seq.next(),
            seller_id=seller_id,
            buyer_id=buyer_id,
            good_id=good_id,
            quantity=quantity,
            price=price,
            side=side,
            description=description,
        )

    def from_update(self, params: dict) -> Order:
        return self.from_params(**{k: v for k, v in params.items() if k != "order_id"})
