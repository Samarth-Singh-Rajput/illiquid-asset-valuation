import pytest

from src.data_loader import load_comparables, load_target
from src.pricing_engine import price_bond


def test_sample_valuation():
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    result = price_bond(target, comparables)
    assert 0 < result["point_price"] < 2000
    assert result["comparables_used"] >= 2
    assert result["liquidity_adjustment"] > 0


def test_invalid_target_is_rejected():
    target = load_target("data/target_bond.json")
    invalid = target.__class__(0, 0.05, 5, 2)
    with pytest.raises(ValueError):
        invalid.validate()


def test_missing_comparables_are_rejected():
    target = load_target("data/target_bond.json")
    with pytest.raises(ValueError):
        price_bond(target, [])
