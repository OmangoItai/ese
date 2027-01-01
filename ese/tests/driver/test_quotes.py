"""场景 3，报价和定息均由用户市场主动试算。"""
from decimal import Decimal
from fractions import Fraction

import pytest
from ese_fixtures.failure_fixture import assert_failed

from driver.ese_driver import kernel
from ese_fixtures.business import orders
from tools.fixtures.business import world
from driver.tick_runner import Fill, Listing, RegulateDecl, TickRunner


def quote_runner(good, market, **overrides):
    cash = good == 0
    group = {3: [Listing(good, 3, 7, 14, 6, seller_id=3, duration=5 if cash else None)],
             4: [Listing(good, 2, 9, 16, 7, buyer_id=4, duration=3 if cash else None)]}
    model = world(holdings=[(3, good, 3), (4, 0, 100)], precision=0, rate_precision=2)
    return TickRunner(model, dict(decide=orders(group), market=market, admit=lambda _: True,
                                  **overrides), mode="market", runtime="hot", reports=True)


@pytest.mark.parametrize("good", [0, 2])
@pytest.mark.parametrize("ratio,expected", [(0, 9), (1, 14), ((1, 2), 12), (Fraction(1, 3), 11),
                                            (Decimal("0.3"), 10), ("default", 12)])
def test_quote_uses_only_current_pair_and_rounds_once(good, ratio, expected):
    calls = []
    saved = []

    def callback(buyer, seller, *terms):
        assert (buyer["entity_id"], seller["entity_id"]) == (4, 3)
        assert buyer["ledger"][0]["hold"] == 100 and seller["ledger"][good]["hold"] == 3
        assert seller["orders"][0]["good_id"] == good
        assert {"debts", "employment", "production", "payroll", "production_goods"} <= buyer.keys()
        with pytest.raises(TypeError):
            seller["ledger"][good]["hold"] = 0
        with pytest.raises(PermissionError):
            _ = kernel.gov
        with pytest.raises(PermissionError):
            kernel.pricing(*saved)
        if good:
            assert terms == ()
        else:
            buy, sell = terms
            assert buy is saved[0] and sell is saved[1]
            assert (buy["principal"], sell["principal"], buy["duration"], sell["duration"]) == (2, 3, 3, 5)
            with pytest.raises(TypeError):
                sell["max_rate"] = 0
        calls.append(kernel.tick)
        return ratio

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        sell, buy = goods or loans
        saved.extend([buy, sell])
        price = (kernel.pricing if good else kernel.lending)(buy, sell)
        assert price == expected and type(price) is int
        result = [Fill(3, 4, good, 2, price, buy.get("duration"), ask_order=0, bid_order=1)]
        return (result, [], []) if good else ([], result, [])

    hooks = {} if ratio == "default" else {"pricing" if good else "lending": callback}
    runner = quote_runner(good, market, **hooks)
    assert runner.step()["accepted"][0]["price"] == expected
    assert calls == ([] if not hooks else [1])
    with pytest.raises(RuntimeError):
        kernel.pricing(*saved)


@pytest.mark.parametrize("good", [0, 2])
def test_none_leaves_full_quantity_and_only_user_initiates_quotes(good):
    calls = []

    def ratio(*args):
        calls.append(kernel.tick)
        return None if len(calls) == 1 else 1

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        sell, buy = goods or loans
        fn = kernel.pricing if good else kernel.lending
        assert fn(buy, sell) is None
        assert fn(buy, sell) == 14
        fills = [Fill(3, 4, good, 2, 14, buy.get("duration"), ask_order=0, bid_order=1)]
        return (fills, [], []) if good else ([], fills, [])

    runner = quote_runner(good, market, pricing=ratio, lending=ratio)
    assert len(runner.step()["accepted"]) == 1 and calls == [1, 1]


@pytest.mark.parametrize("bad", [True, -1, 2, 0.5, "1", (0, 0), (3, 2), (1, False), (1,),
                                 Fraction(-1, 3), Decimal("NaN")])
@pytest.mark.parametrize("good", [0, 2])
def test_invalid_ratio_stops_tick(good, bad):
    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        sell, buy = goods or loans
        (kernel.pricing if good else kernel.lending)(buy, sell)
        return [], [], []

    runner = quote_runner(good, market, pricing=lambda *_: bad, lending=lambda *_: bad)
    with pytest.raises(ValueError, match="比例"):
        runner.step()
    assert_failed(runner)


def test_identity_direction_scope_and_nested_world(make):
    seen = []

    def nested():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        with pytest.raises(PermissionError):
            kernel.pricing(*seen[0])
        assert kernel.pricing(*goods[::-1]) == 10
        return [], [], []

    inner = make(market=nested, pricing=lambda *_: 0)

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        sell, buy = goods
        if seen:
            with pytest.raises(PermissionError):
                kernel.pricing(*seen[0])
        seen.append((buy, sell))
        with pytest.raises(PermissionError):
            kernel.pricing(dict(buy), sell)
        with pytest.raises(ValueError):
            kernel.pricing(sell, buy)
        with pytest.raises(ValueError):
            kernel.lending(buy, sell)
        inner.step()
        assert kernel.pricing(buy, sell) == 20
        return [], [], []

    make(market=market, pricing=lambda *_: 1).run(2)
    assert len(seen) == 2


@pytest.mark.parametrize("good", [0, 2])
def test_quote_rejects_earlier_stage_and_never_reads_untrusted_arguments(good):
    previous_stage = []
    accesses = []

    class Impostor:
        def __getitem__(self, key):
            accesses.append(key)
            return 1

        def __hash__(self):
            accesses.append("hash")
            return 1

        def __eq__(self, other):
            accesses.append("eq")
            return True

    def regulate():
        if kernel.tick == 2:
            previous_stage.append((kernel.orders.goods or kernel.orders.loans)[::-1])
        return RegulateDecl()

    def market():
        quote = kernel.pricing if good else kernel.lending
        if kernel.tick == 2:
            # 未变动的挂单在两阶段共用内核记录，试算只接受本次市场调用取得的行。
            with pytest.raises(PermissionError):
                quote(*previous_stage[0])
        sell, buy = kernel.orders.goods or kernel.orders.loans
        for other in (Impostor(), buy["order_id"], dict(buy)):
            with pytest.raises(PermissionError):
                quote(other, sell)
        if previous_stage:
            old_buy, old_sell = previous_stage[0]
            assert old_buy == buy and old_sell == sell
            with pytest.raises(PermissionError):
                quote(buy, old_sell)
        assert quote(buy, sell) == 12
        return [], [], []

    quote_runner(good, market, regulate=regulate).run(2)
    assert len(previous_stage) == 1 and accesses == []


def test_quote_exception_is_not_replaced_by_default(make):
    def fail(*args):
        raise TypeError("报价异常")

    def market():
        goods, loans, labor = kernel.orders.goods, kernel.orders.loans, kernel.orders.labor
        kernel.pricing(*goods[::-1])

    runner = make(market=market, pricing=fail)
    with pytest.raises(TypeError, match="报价异常"):
        runner.step()
    assert_failed(runner)
