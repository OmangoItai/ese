"""End-to-end vectors through the typed Python → Rust plan boundary."""
from dataclasses import replace
from fractions import Fraction
import struct

import pytest
import ese_kernel as k

from ese.loader import (World, ValidationError, uniform, normal, lognormal, choice,
                        sample, ref, maximum, minimum, ExecutionPolicy)


def draft(chunk=10000, seed=42, precision=2, *, prices=None, threshold=10**9):
    w = World(seed=seed, precision=precision, rate_precision=6, pay_period=1,
              tax_ratio=(0, 1), batch_size=chunk, warning_bytes=threshold,
              initial_mi=prices or {})
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    for name in prices or {}:
        w.good(name, delivery=1)
    if prices:
        w.recipe({}, dict.fromkeys(prices, 1), workers=0, duration=0)
    return w


def test_wage_stream_matches_golden_vectors():
    for rule, expected in (
        (uniform(80, 120), 9225),
        (choice([10, 20], [11295670893732352177, 25597817253686751055]), 2000),
        (0.005, 0),
        ("0.015", 2),
    ):
        w = draft()
        w.enterprise(products=[], wage=rule, money=0)
        assert w.build().world.enterprise(3) == ([], expected)
    for rule, bits in [(normal(8, 1), "401df91a00d6c3c3"),
                       (lognormal(8, 1), "409c0f9cb4ce17c1")]:
        w = draft(precision=15)
        w.enterprise(products=[], wage=rule, money=0)
        exact = Fraction.from_float(struct.unpack(">d", bytes.fromhex(bits))[0])
        assert w.build().world.enterprise(3)[1] == round(exact * 10**15)


def batch_world(chunk, seed=42, count=17):
    w = draft(chunk, seed, prices={name: uniform(3, 7) for name in "abcde"})
    w.households(count, key="homes", money=normal(100, 2), people_per_household=uniform(1, 4))
    firms = w.enterprises(51, key="工业", products=sample(3, list("dcba")),
                          stock_per_product=uniform(1, 100), stock={"e": choice([0, 10])},
                          variables={"amount": ref("scale") * 500, "scale": choice([1, 2, 3])},
                          money=ref("amount") / 3, wage=lognormal(4, "0.25"))
    return w, firms


@pytest.mark.parametrize("chunk", [1, 3, 8, 65536])
def test_chunk_bytes_independent_of_preview_and_validation(tmp_path, chunk):
    a, _ = batch_world(10000)
    b, _ = batch_world(chunk)
    assert b.validate().ok
    before = b.revision
    b.preview(sample_size=5, seed=123)
    assert before == b.revision
    assert b.export(tmp_path / "b.bin").read_bytes() == a.export(tmp_path / "a.bin").read_bytes()
    built = b.build()
    assert World.load(tmp_path / "b.bin").build().fingerprint == built.fingerprint
    assert built.estimate.disk >= built.stats.encoded_bytes
    assert built.world.initial_mi != batch_world(chunk, seed=43)[0].build().world.initial_mi
    assert all(1 <= built.world.household(i)[0] <= 4 for i in built.batches[0].ids)


def test_original_indices_other_batch_width_and_last_write():
    a, _ = batch_world(5)
    b, firms = batch_world(8, count=29)
    firms[2:18][1:10].set(wage=0)
    firms[6:8].set(wage=7)
    ra, rb = a.build(), b.build()
    assert ra.world.initial_mi == rb.world.initial_mi
    for index, (i, j) in enumerate(zip(ra.batches[1].ids, rb.batches[1].ids)):
        products, wage = ra.world.enterprise(i)
        assert len(set(products)) == 3 and products == sorted(products)
        expected = 700 if 6 <= index < 8 else 0 if 3 <= index < 12 else wage
        assert rb.world.enterprise(j) == (products, expected)
        assets = dict(ra.world.holdings(i))
        assert assets == dict(rb.world.holdings(j))
        assert all(100 <= assets[g] <= 10000 for g in products)
        assert assets[0] in {round(Fraction(scale * 50000, 3)) for scale in (1, 2, 3)}


def test_clip_before_use_and_report_first_index_and_count():
    w = draft(3)
    w.enterprises(10, key="test", products=[], variables={"scale": uniform(10, 10)},
                  bounds={"scale": (1, 4), "wage": (0, 9)},
                  wage=ref("scale") * 3, money=minimum(10, maximum(0, ref("scale") * 2)))
    result = w.build()
    assert all(result.world.enterprise(i) == ([], 900) and result.world.holdings(i) == [(0, 800)]
               for i in result.batches[0].ids)
    warnings = {event.field_path: event for event in result.report.warnings}
    assert set(warnings) == {"v:scale", "wage"}
    assert (warnings["wage"].actual, warnings["wage"].expected) == ("12", "9")
    assert (warnings["v:scale"].actual, warnings["v:scale"].expected) == ("10", "4")
    assert all(e.entity_id == 3 and e.batch_key == "test" and e.count == 10 and e.batch_index == 0
               and e.source.origin.endswith("test_loader_generation.py") for e in warnings.values())
    assert w.build() is result


def test_on_boundary_and_exact_vs_continuous_operations():
    w = draft(precision=17)
    w.enterprise(products=[], variables={"t": normal("0.1", 0), "x": "0.1"},
                 money=ref("x") + "0.2", wage=ref("t") + "0.2")
    w.household(people_per_household=1, money=choice([2]), bounds={"money": (2, 2)})
    result = w.build()
    assert not result.report.warnings
    assert result.world.holdings(4) == [(0, 30000000000000000)]
    assert result.world.enterprise(4) == ([], 30000000000000004)


def test_failure_after_first_chunk_never_publishes(tmp_path):
    w = draft(2)
    firms = w.enterprises(5, key="bad", products=[], variables={"d": choice([0])}, money=1, wage=0)
    saved = w.build()
    firms[4].set(wage=1 / ref("d"))
    path = tmp_path / "keep.bin"
    path.write_bytes(b"previous")
    with pytest.raises(ValidationError) as caught:
        w.export(path, overwrite=True)
    error = caught.value.report.errors[0]
    assert error.code == "NUMERIC" and (error.batch_key, error.batch_index) == ("bad", 4)
    assert (error.entity_id, error.field_path) == (7, "wage")
    assert path.read_bytes() == b"previous" and w._cache is None
    firms[4].set(wage=0)
    assert w.build().fingerprint == saved.fingerprint


def test_limits_do_not_mask_numeric_failure():
    for rule in (lognormal(1000, 0), normal("1e400", 0)):
        w = draft()
        w.household(money=rule, people_per_household=0, bounds={"money": (0, 1)})
        with pytest.raises(ValidationError, match="NUMERIC"):
            w.build()
        assert w._cache is None


def test_typed_native_rules_invalid_candidates_and_workspace():
    w, _ = batch_world(3)
    plan = w._plan()
    firms = plan.batches[1]
    products = firms.fields.products
    for bad in (replace(products.base, k=5),
                replace(products.base, candidates=products.base.candidates[::-1])):
        field = replace(firms.fields, products=replace(products, base=bad))
        mutation = replace(plan, batches=(plan.batches[0], replace(firms, fields=field)))
        with pytest.raises(ValueError):
            k.loader.expand(mutation, ExecutionPolicy(3, 1, True))
    with pytest.raises(ValueError, match="RESOURCE"):
        k.loader.expand(plan, ExecutionPolicy(3, 1, False))


def test_interval_estimate_changes_with_selected_products_not_candidate_count():
    w = draft(prices=dict.fromkeys("abcdefghij", 1))
    b = w.enterprises(1000, products=sample(3), money=0, wage=0, stock_per_product=1)
    first = w.estimate()
    b[:100].set(products=sample(1))
    second = w.estimate()
    assert second.disk < first.disk and second.runtime_memory < first.runtime_memory
    assert w.build().stats.nonzero_holdings == 2800
