"""Static validation reports independent failures even within a declaration."""
import pytest

from ese.loader import ValidationError, World, sample


def draft(**prices):
    return World(seed=42, precision=2, rate_precision=6, pay_period=30,
                 tax_ratio=(0, 1), initial_mi=prices)


def errors(world):
    with pytest.raises(ValidationError) as caught:
        world.validate()
    assert world._validated is world._cache is None
    issues = caught.value.report.errors
    assert all(e.source.origin.endswith("test_loader_static_diagnostics.py") for e in issues)
    return [(e.code, e.batch_key, e.field_path, e.actual) for e in issues]


def test_products_and_stock_are_independent_in_every_batch():
    w = draft()
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.enterprises(1, key="a", products=["badA"], stock={"badB": 2}, wage=0, money=0)
    w.enterprises(1, key="b", products=["badC"], stock={"badD": 2}, wage=0, money=0)
    expected = [
        ("REFERENCE", "a", "products", "badA"),
        ("REFERENCE", "a", "stock", "badB"),
        ("REFERENCE", "b", "products", "badC"),
        ("REFERENCE", "b", "stock", "badD"),
    ]
    assert errors(w) == errors(w) == expected


def test_multiple_symbols_and_no_dependent_sample_error():
    w = draft()
    w.government(money=0, stock={"z": 1, "a": 2})
    w.bank(money=0, stock={})
    w.recipe({"k": 1, "j": 1}, {"x": 1, "y": 1}, workers=1, duration=1)
    w.enterprises(10, key="a", products=sample(2, ["c", "b"]),
                  stock={"f": 1, "e": 1}, money=0, wage=0)
    assert errors(w) == [
        ("REFERENCE", None, "stock", "a"),
        ("REFERENCE", None, "stock", "z"),
        ("REFERENCE", None, "inputs", "j"),
        ("REFERENCE", None, "inputs", "k"),
        ("REFERENCE", None, "outputs", "x"),
        ("REFERENCE", None, "outputs", "y"),
        ("REFERENCE", "a", "products", "b"),
        ("REFERENCE", "a", "products", "c"),
        ("REFERENCE", "a", "stock", "e"),
        ("REFERENCE", "a", "stock", "f"),
    ]


def test_invalid_sibling_output_preserves_known_source_and_price_validation():
    w = draft(known=1, unknown=-2)
    w.bank(money=0, stock={})
    w.government(money=0, stock={})
    w.good("known", delivery=1)
    w.recipe({}, {"known": 1, "bad": 1}, workers=1, duration=1)
    w.enterprise(products=["known"], wage=0, money=0)
    assert [(code, path) for code, _, path, _ in errors(w)] == [
        ("NUMERIC", "initial_mi"),
        ("REFERENCE", "initial_mi"),
        ("REFERENCE", "outputs"),
    ]
