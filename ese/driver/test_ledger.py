"""三态账本、库存视图与逐笔约束。"""
import pytest
import ese_kernel as k


@pytest.fixture
def ledger():
    l = k.LedgerView(4, 0)
    l.seed(1, 2, 100)
    l.seed(1, 0, 400)
    return l


def test_states(ledger):
    assert list(k.STATE_NAMES) == ["hold", "in_transit", "gone"]
    with pytest.raises(ValueError):
        ledger.balance(1, 2, "frozen")


@pytest.mark.parametrize("e,g,q", [(0, 2, 1), (1, 1, 2), (1, 2, -1), (4, 2, 3)])
def test_invalid_seed(ledger, e, g, q):
    with pytest.raises(ValueError):
        ledger.seed(e, g, q)


@pytest.mark.parametrize("q", [0, 40, 100])
def test_global_transit_and_sparse_inventory(ledger, q):
    ledger.t2_fill(1, 2, q)
    assert ledger.states_of(1, 2) == dict(hold=100-q, in_transit=0, gone=0)
    assert ledger.holdings(1) == ({2: 100-q} if q < 100 else {})
    assert ledger.balance(1, 0, "hold") == 400
    assert ledger.total_in_transit(2) == ledger.balance(0, 2, "in_transit") == q
    assert ledger.total_in_circulation(2) == 100
    assert ledger.move_count() == int(q > 0)


@pytest.mark.parametrize("q", [-1, 101])
def test_overdraw_is_atomic(ledger, q):
    with pytest.raises(ValueError):
        ledger.t2_fill(1, 2, q)
    assert ledger.holdings(1) == {2: 100}
    assert ledger.move_count() == 0


def test_sink_out_of_range():
    with pytest.raises(ValueError):
        k.LedgerView(3, 3)
