import pytest

from src.comparable_analysis import (
    ComparabilityWeightConfig,
    analyze_comparables,
    analyze_comparables_detailed,
    rating_distance,
)
from src.models import Bond, Comparable


def target(rating="BBB"):
    return Bond(1000, 0.07, 5, 2, rating)


def comparable(isin, yield_value, rating="BBB", **overrides):
    values = {
        "isin": isin,
        "rating": rating,
        "years_to_maturity": 5.0,
        "coupon_rate": 0.07,
        "yield_decimal": yield_value,
    }
    values.update(overrides)
    return Comparable(**values)


def test_missing_or_unrecognized_ratings_are_not_given_a_fallback_distance():
    assert rating_distance("BBB", "NR") is None
    assert rating_distance(None, "BBB") is None
    analysis = analyze_comparables_detailed(
        target(),
        [
            comparable("UNKNOWN", 0.08, rating="NR"),
            comparable("GOOD-A", 0.079),
            comparable("GOOD-B", 0.081),
        ],
    )
    rejected = next(row for row in analysis.diagnostics if row["isin"] == "UNKNOWN")
    assert rejected["included"] is False
    assert rejected["reason"] == "comparable rating is missing or unrecognized"
    assert analysis.estimated_yield == 0.079


def test_identical_yields_on_distinct_isins_remain_distinct_candidates():
    analysis = analyze_comparables_detailed(
        target(),
        [
            comparable("A", 0.08),
            comparable("B", 0.08),
            comparable("C", 0.081),
        ],
    )
    assert analysis.estimated_yield == 0.08
    assert {row["isin"] for row in analysis.comparable_details} == {"A", "B", "C"}


def test_outlier_filter_marks_the_record_without_losing_same_yield_records():
    records = [
        comparable("A", 0.078),
        comparable("B", 0.080),
        comparable("C", 0.080),
        comparable("D", 0.081),
        comparable("E", 0.082),
        comparable("OUTLIER", 0.20),
    ]
    analysis = analyze_comparables_detailed(target(), records)
    by_isin = {row["isin"]: row for row in analysis.diagnostics}
    assert analysis.estimated_yield is not None
    assert by_isin["OUTLIER"]["included"] is False
    assert by_isin["OUTLIER"]["reason"] == "yield is a robust MAD outlier"
    assert by_isin["B"]["included"] is True
    assert by_isin["C"]["included"] is True


def test_unknown_rating_exclusions_can_leave_too_few_comparables():
    analysis = analyze_comparables_detailed(
        target(),
        [
            comparable("A", 0.08),
            comparable("UNKNOWN", 0.081, rating="NR"),
        ],
    )
    assert analysis.estimated_yield is None
    assert analysis.reason == "only 1 eligible comparable(s); at least 2 are required"
    with pytest.raises(ValueError, match="at least 2"):
        analyze_comparables(target(), [comparable("A", 0.08), comparable("UNKNOWN", 0.081, rating="NR")])


def test_missing_spreads_are_reported_and_do_not_create_a_liquidity_score():
    analysis = analyze_comparables_detailed(
        target(),
        [
            comparable("A", 0.08),
            comparable("B", 0.081),
        ],
    )
    assert all(
        "no spread penalty applied" in row["spread_diagnostic"]
        for row in analysis.diagnostics
    )


def test_similarity_scales_are_named_and_can_be_changed_for_backtesting():
    comp = comparable("A", 0.08, years_to_maturity=6.0)
    default_weight = analyze_comparables_detailed(target(), [comp, comparable("B", 0.081)]).diagnostics[0]["weight"]
    config = ComparabilityWeightConfig(maturity_scale_years=6.0)
    wider_weight = analyze_comparables_detailed(
        target(), [comp, comparable("B", 0.081)], config
    ).diagnostics[0]["weight"]
    assert wider_weight > default_weight


def test_invalid_age_is_excluded_with_a_reason():
    analysis = analyze_comparables_detailed(
        target(),
        [
            comparable("A", 0.08, age_days=float("nan")),
            comparable("B", 0.081),
        ],
    )
    rejected = next(row for row in analysis.diagnostics if row["isin"] == "A")
    assert rejected["included"] is False
    assert rejected["reason"] == "age_days must be finite and non-negative"
