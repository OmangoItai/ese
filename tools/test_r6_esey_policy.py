"""R6.1 策略边界。只用合成视图，真实初态与内核由单场入口验收。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

if __package__:
    from .r6_esey_policy import MAX_TICK, Strategy
else:
    from r6_esey_policy import MAX_TICK, Strategy


def books(tick):
    """17 户、3 家企业。按实际登记顺序分配订单号后分组。"""
    rows = {3: [], 0: [], 1: []}
    oid = (tick - 1) * 120
    for entity in range(3, 23):
        household = entity < 20
        for good, sell in [(3, True), (3, False), (0, True), (0, False), (1, household)]:
            order = SimpleNamespace(order_id=oid, good_id=good, status="挂单", created_at=tick,
                                    deleted_at=MAX_TICK if good == 3 and sell else tick + 1,
                                    seller_id=entity if sell else 0, buyer_id=0 if sell else entity)
            if good == 3:
                order.quantity = 2 if sell else 1
                order.min_price = order.max_price = 0
            elif good == 0:
                order.principal = order.duration = 1
                order.min_rate = order.max_rate = 0
            else:
                order.headcount = 4 if household else (20 if entity == 22 else 24)
                order.min_wage = order.max_wage = 0
            rows[good].append(order)
            oid += 1
    return rows


class PolicyTest(unittest.TestCase):
    def test_identity_and_admission(self):
        policy = Strategy(20)
        ctx = SimpleNamespace(tick=1)
        rows = books(1)
        for good, buyers in [(3, [*range(4, 23), 3]), (0, [22, *range(3, 22)]),
                             (1, [20] * 6 + [21] * 6 + [22] * 5)]:
            pairs = policy.pair(rows[good], ctx, good)
            self.assertEqual(len(pairs), len(buyers))
            for i, (buy, sell, *terms) in enumerate(pairs):
                self.assertEqual((buy.buyer_id, sell.seller_id), (buyers[i], 3 + i))
                self.assertIs(sell, rows[good][i if good == 1 else 2 * i])
                self.assertIs(buy, rows[good][buyers[i] - 3 if good == 1 else 2 * (buyers[i] - 3) + 1])
                self.assertEqual(terms, {3: [1, 0], 0: [0], 1: [4]}[good])
                fill = dict(seller_id=sell.seller_id, buyer_id=buy.buyer_id, good_id=good,
                            ask_order=sell.order_id, bid_order=buy.order_id,
                            qty=4 if good == 1 else 1, price=0)
                if good == 0:
                    fill["duration"] = 1
                if i == 0:
                    for bad in (dict(ask_order=99), dict(bid_order=99), dict(buyer_id=3),
                                dict(price=1), dict(qty=2), dict(duration=3)):
                        with self.assertRaises(ValueError):
                            policy._admit(fill | bad, ctx)
                self.assertTrue(policy._admit(fill, ctx))
            with self.assertRaises(ValueError):
                policy._admit(fill, ctx)
        self.assertEqual(policy.counts(), dict(
            decisions=0, cancellations=0, goods_orders=40, loan_orders=40, labor_orders=20,
            goods_matches=20, loan_matches=20, labor_matches=17,
            goods_admitted=20, loans_admitted=20, labor_admitted=17))
        with self.assertRaises(ValueError):
            policy._market(None, ctx)
        policy.begin(2)
        with self.assertRaises(ValueError):
            policy.counts()

    def test_real_residual_only(self):
        policy = Strategy(20)
        policy.begin(2)
        ctx = SimpleNamespace(tick=2)
        old = books(1)[3][-2]
        old.quantity, old.cancel = 1, Mock()
        subject = Mock(id=22, labels=(1,), wage=0, debts=(), claims=(), production=(), orders=(old,))
        old.order_id += 1
        with self.assertRaises(ValueError):
            policy._decide(subject, ctx)
        old.cancel.assert_not_called()
        old.order_id -= 1
        policy._decide(subject, ctx)
        old.cancel.assert_called_once_with()
        subject.sell.assert_called_once_with(3, 2, price=0, expires_at=MAX_TICK)
        subject.hire.assert_called_once_with(20, expires_at=3)
        subject.fire.assert_called_once_with(20)
        subject.produce.assert_called_once_with(0, 1)
        for good, rows in books(2).items():
            policy.pair(rows, ctx, good)
        self.assertEqual(policy.counts()["cancellations"], 1)
        self.assertEqual(policy.counts()["decisions"], 1)

    def test_corrupt_book(self):
        policy = Strategy(20)
        ctx = SimpleNamespace(tick=1)
        for good, attr, value in [(3, "buyer_id", 5), (3, "quantity", 1), (3, "deleted_at", 2),
                                  (0, "order_id", 3), (0, "duration", 2), (1, "max_wage", 1)]:
            with self.subTest(good=good, attr=attr):
                rows = books(1)[good]
                setattr(rows[0], attr, value)
                with self.assertRaises(ValueError):
                    policy.pair(rows, ctx, good)

    def test_tick_boundary(self):
        for n in (8, 15):
            with self.assertRaises(ValueError):
                Strategy(n)
        policy = Strategy(20)
        for tick in (0, MAX_TICK):
            with self.assertRaises(OverflowError):
                policy.begin(tick)
        policy.begin(MAX_TICK - 1)
        for good, rows in books(MAX_TICK - 1).items():
            policy.pair(rows, SimpleNamespace(tick=MAX_TICK - 1), good)


if __name__ == "__main__":
    unittest.main()
