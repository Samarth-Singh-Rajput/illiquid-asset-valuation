import math

import pytest

from src.cashflows import discount_cashflows
from src.models import Bond, Comparable
from src.pricing_engine import price_bond


def test_nan_comparable_does_not_crash_other_observations():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.08),
        Comparable("B", "BBB", 5, 0.07, float("nan")),
        Comparable("C", "BBB", 5, 0.07, 0.081),
    ]
    result = price_bond(target, comparables)
    assert math.isfinite(result["point_price"])


def test_no_nan_or_infinite_valid_price():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    for yield_value in (-0.5, 0.0, 0.05, 0.5):
        price = discount_cashflows(target, yield_value)
        assert math.isfinite(price)


def test_extreme_comparable_yield_is_capped_by_mad_filter():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.078),
        Comparable("B", "BBB", 5, 0.07, 0.080),
        Comparable("C", "BBB", 5, 0.07, 0.082),
        Comparable("OUT", "BBB", 5, 0.07, 5.0),
    ]
    result = price_bond(target, comparables)
    assert result["valuation_yield"] < 0.2
