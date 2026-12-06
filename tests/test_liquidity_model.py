from src.liquidity_model import (
    estimate_liquidity_adjustment,
    estimate_liquidity_adjustment_detailed,
)
from src.models import Bond, Comparable
from src.pricing_engine import price_bond


def comparable(isin, yield_value=0.08, spread_bps=None, rating="BBB"):
    return Comparable(
        isin=isin,
        rating=rating,
        years_to_maturity=5.0,
        coupon_rate=0.07,
        yield_decimal=yield_value,
        spread_bps=spread_bps,
    )


def target():
    return Bond(1000, 0.07, 5, 2, "BBB")


def test_fewer_than_two_valid_spreads_makes_estimate_unavailable():
    result = estimate_liquidity_adjustment_detailed(
        [comparable("A", spread_bps=50), comparable("B")]
    )
    assert result.adjustment_decimal is None
    assert result.status == "unavailable"
    assert result.valid_spread_count == 1
    assert result.median_spread_bps == 50
    assert result.missing_spread_count == 1


def test_missing_spreads_are_counted_not_interpreted_as_zero():
    result = estimate_liquidity_adjustment_detailed(
        [comparable("A"), comparable("B")]
    )
    assert result.adjustment_decimal is None
    assert result.valid_spread_count == 0
    assert result.missing_spread_count == 2
    assert result.median_spread_bps is None
    assert "not evidence" in result.note


def test_invalid_and_out_of_range_spreads_are_excluded_and_counted():
    result = estimate_liquidity_adjustment_detailed(
        [
            comparable("NEG", spread_bps=-1),
            comparable("HIGH", spread_bps=5001),
            comparable("NAN", spread_bps=float("nan")),
            comparable("VALID", spread_bps=25),
        ]
    )
    assert result.adjustment_decimal is None
    assert result.valid_spread_count == 1
    assert result.invalid_spread_count == 1
    assert result.out_of_range_spread_count == 2
    assert result.median_spread_bps == 25


def test_normal_spreads_use_the_disclosed_experimental_conversion():
    result = estimate_liquidity_adjustment_detailed(
        [
            comparable("A", spread_bps=20),
            comparable("B", spread_bps=40),
            comparable("C", spread_bps=60),
        ]
    )
    assert result.status == "observed_heuristic"
    assert result.valid_spread_count == 3
    assert result.median_spread_bps == 40
    assert result.adjustment_decimal == 40 / 2 / 10_000
    assert result.conversion_formula == "median_spread_bps / 2 / 10,000"
    assert "experimental" in result.note.casefold()
    assert any("not a proven" in item for item in result.limitations)


def test_observed_zero_is_distinct_from_unavailable_evidence():
    observed_zero = estimate_liquidity_adjustment_detailed(
        [comparable("A", spread_bps=0), comparable("B", spread_bps=0)]
    )
    unavailable, _ = estimate_liquidity_adjustment([comparable("C"), comparable("D")])
    assert observed_zero.adjustment_decimal == 0
    assert observed_zero.status == "observed_zero_heuristic"
    assert unavailable is None


def test_pricing_reports_numerical_zero_fallback_without_claiming_zero_liquidity():
    result = price_bond(
        target(),
        [comparable("A", yield_value=0.08), comparable("B", yield_value=0.081)],
    )
    assert result["liquidity_adjustment"] == 0.0
    assert result["liquidity_adjustment_observed"] is None
    assert result["liquidity_adjustment_status"] == "unavailable_assumed_zero"
    assert result["liquidity_adjustment_fallback_applied"] is True
    assert result["liquidity_adjustment_applied"] is False
    assert result["valuation_yield"] == result["comparable_yield"]
    assert any("does not imply zero" in warning for warning in result["warnings"])
    assert result["liquidity_diagnostics"]["valid_spread_count"] == 0


def test_only_selected_comparables_contribute_spread_evidence():
    result = price_bond(
        target(),
        [
            comparable("A", yield_value=0.08, spread_bps=40),
            comparable("B", yield_value=0.081, spread_bps=60),
            comparable("RATING-OUTLIER", yield_value=0.082, spread_bps=500, rating="AAA"),
        ],
    )
    assert result["liquidity_diagnostics"]["valid_spread_count"] == 2
    assert result["liquidity_diagnostics"]["median_spread_bps"] == 50


def test_pricing_distinguishes_observed_zero_from_fallback_zero():
    result = price_bond(
        target(),
        [
            comparable("A", yield_value=0.08, spread_bps=0),
            comparable("B", yield_value=0.081, spread_bps=0),
        ],
    )
    assert result["liquidity_adjustment"] == 0
    assert result["liquidity_adjustment_observed"] == 0
    assert result["liquidity_adjustment_status"] == "observed_zero_heuristic"
    assert result["liquidity_adjustment_fallback_applied"] is False
    assert any("not proof" in warning for warning in result["warnings"])
