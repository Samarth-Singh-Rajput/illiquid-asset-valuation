import pytest

from src.data_loader import load_comparables, load_target
from src.models import Bond, Comparable
from src.pricing_engine import price_bond
from src.uncertainty import bootstrap_prices


def test_interval_is_ordered_and_point_matches_pricing_engine():
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    interval = bootstrap_prices(target, comparables, simulations=500, seed=123)
    assert interval["status"] == "estimated"
    assert interval["interval_low"] < interval["interval_high"]
    assert interval["interval_width"] == (
        interval["interval_high"] - interval["interval_low"]
    )
    assert interval["point_price"] == price_bond(target, comparables)["point_price"]
    assert "not a prediction interval" in interval["assumption"]
    assert interval["residual_scale_decimal"] is None


def test_bootstrap_is_reproducible():
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    first = bootstrap_prices(target, comparables, simulations=500, seed=123)
    second = bootstrap_prices(target, comparables, simulations=500, seed=123)
    assert first == second


def test_identical_yields_do_not_get_an_invented_residual_interval():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable(f"COMP-{index}", "BBB", 5, 0.07, 0.08)
        for index in range(3)
    ]
    result = bootstrap_prices(target, comparables, simulations=100, seed=7)
    assert result["status"] == "insufficient_evidence"
    assert result["point_price"] is not None
    assert result["interval_low"] is None
    assert result["interval_high"] is None
    assert "identical" in result["reason"]


def test_two_usable_comparables_return_point_but_no_uncertainty_interval():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.08),
        Comparable("B", "BBB", 5, 0.07, 0.081),
    ]
    result = bootstrap_prices(target, comparables, simulations=100)
    assert result["status"] == "insufficient_evidence"
    assert result["point_price"] is not None
    assert result["comparables_used"] == 2
    assert result["interval_low"] is None


def test_outlier_is_excluded_and_counted_in_uncertainty_diagnostics():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.079),
        Comparable("B", "BBB", 5, 0.07, 0.080),
        Comparable("C", "BBB", 5, 0.07, 0.081),
        Comparable("OUTLIER", "BBB", 5, 0.07, 0.20),
    ]
    result = bootstrap_prices(target, comparables, simulations=100)
    assert result["status"] == "estimated"
    assert result["comparables_used"] == 3
    assert result["yield_diagnostics"]["outliers_excluded"] == 1


def test_invalid_yields_are_excluded_and_counted_when_valid_peers_remain():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.079),
        Comparable("B", "BBB", 5, 0.07, 0.080),
        Comparable("C", "BBB", 5, 0.07, 0.081),
        Comparable("NAN", "BBB", 5, 0.07, float("nan")),
    ]
    result = bootstrap_prices(target, comparables, simulations=100)
    assert result["status"] == "estimated"
    assert result["comparables_used"] == 3
    assert result["yield_diagnostics"]["invalid_yields_excluded"] == 1


def test_liquidity_fallback_matches_point_price_and_is_not_sampled_as_uncertainty():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.079),
        Comparable("B", "BBB", 5, 0.07, 0.080),
        Comparable("C", "BBB", 5, 0.07, 0.081),
    ]
    result = bootstrap_prices(target, comparables, simulations=100, seed=19)
    point = price_bond(target, comparables)
    assert result["point_price"] == point["point_price"]
    assert result["liquidity_adjustment_status"] == "unavailable_assumed_zero"
    assert result["liquidity_adjustment_fallback_applied"] is True
    liquidity_uncertainty = result["uncertainty_components"][
        "target_liquidity_uncertainty"
    ]
    assert liquidity_uncertainty["modeled"] is False
    assert "numerical zero fallback" in liquidity_uncertainty["reason"]


def test_stale_comparables_are_reported_but_not_silently_treated_as_fresh():
    target = Bond(1000, 0.07, 5, 2, "BBB")
    comparables = [
        Comparable("A", "BBB", 5, 0.07, 0.079, age_days=0),
        Comparable("B", "BBB", 5, 0.07, 0.080, age_days=1),
        Comparable("C", "BBB", 5, 0.07, 0.081, age_days=45),
    ]
    result = bootstrap_prices(target, comparables, simulations=100)
    assert result["yield_diagnostics"]["comparables_older_than_30_days"] == 1
    assert any("older than 30 days" in warning for warning in result["warnings"])


@pytest.mark.parametrize(
    ("simulations", "seed", "interval_level"),
    [
        (99, 1, 0.95),
        (100.5, 1, 0.95),
        (100, True, 0.95),
        (100, 1, 1.0),
        (100, 1, float("nan")),
    ],
)
def test_invalid_simulation_inputs_are_rejected(simulations, seed, interval_level):
    target = load_target("data/target_bond.json")
    comparables = load_comparables("data/sample_bonds.csv")
    with pytest.raises(ValueError):
        bootstrap_prices(
            target,
            comparables,
            simulations=simulations,
            seed=seed,
            interval_level=interval_level,
        )


def test_percentile_validates_requested_proportion():
    from src.uncertainty import percentile

    with pytest.raises(ValueError):
        percentile([1.0, 2.0], 1.1)
