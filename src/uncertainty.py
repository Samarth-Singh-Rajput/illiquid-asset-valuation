import math
import random
from statistics import median, pstdev
from typing import Dict, Iterable, List

from .cashflows import discount_cashflows
from .comparable_analysis import analyze_comparables_detailed, weighted_median
from .models import Bond, Comparable
from .pricing_engine import price_bond

MIN_SIMULATIONS = 100
MAX_SIMULATIONS = 1_000_000
MIN_UNCERTAINTY_COMPARABLES = 3
STALE_COMPARABLE_AGE_DAYS = 30
INTERVAL_TYPE = "conditional model-based uncertainty interval (uncalibrated)"
ASSUMPTION = (
    "Conditional on the selected comparable set and weighting model. Resampling captures "
    "finite-sample variation among comparable yields only; it is not a prediction interval "
    "and is not calibrated to historical out-of-sample coverage."
)
RESIDUAL_SCALE_ASSUMPTION = (
    "No residual scale was estimated or added. The previous arbitrary 25 bp Gaussian floor "
    "is removed because no historical residual dataset supports it."
)


def percentile(values: List[float], proportion: float) -> float:
    if not math.isfinite(proportion) or not 0 <= proportion <= 1:
        raise ValueError("proportion must be finite and between 0 and 1")
    ordered = sorted(values)
    if not ordered:
        raise ValueError("cannot calculate percentile of empty values")
    if any(not math.isfinite(value) for value in ordered):
        raise ValueError("percentile values must be finite")
    position = (len(ordered) - 1) * proportion
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def _validate_simulation_inputs(
    simulations: int, seed: int, interval_level: float
) -> None:
    if (
        isinstance(simulations, bool)
        or not isinstance(simulations, int)
        or not MIN_SIMULATIONS <= simulations <= MAX_SIMULATIONS
    ):
        raise ValueError(
            f"simulations must be an integer between {MIN_SIMULATIONS} and {MAX_SIMULATIONS}"
        )
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if (
        isinstance(interval_level, bool)
        or not isinstance(interval_level, (int, float))
        or not math.isfinite(interval_level)
        or not 0 < interval_level < 1
    ):
        raise ValueError("interval_level must be finite and strictly between 0 and 1")


def _yield_diagnostics(
    candidate_count: int, comparable_details: List[dict], analysis_diagnostics: List[dict]
) -> dict:
    yields = [row["yield_decimal"] for row in comparable_details]
    weights = [row["weight"] for row in comparable_details]
    if yields:
        total_weight = sum(weights)
        weighted_mean = sum(value * weight for value, weight in zip(yields, weights)) / total_weight
        weighted_stddev = math.sqrt(
            sum(
                weight * (value - weighted_mean) ** 2
                for value, weight in zip(yields, weights)
            )
            / total_weight
        )
        median_yield = median(yields)
        median_absolute_deviation = median(
            [abs(value - median_yield) for value in yields]
        )
    else:
        weighted_stddev = None
        median_absolute_deviation = None

    included = [row for row in analysis_diagnostics if row.get("included")]
    ages = [row["age_days"] for row in included if math.isfinite(row["age_days"])]
    return {
        "candidate_count": candidate_count,
        "comparables_used": len(comparable_details),
        "excluded_comparables": candidate_count - len(comparable_details),
        "outliers_excluded": sum(
            row.get("reason") == "yield is a robust MAD outlier"
            for row in analysis_diagnostics
        ),
        "invalid_yields_excluded": sum(
            row.get("reason") == "yield must be finite and greater than -100%"
            for row in analysis_diagnostics
        ),
        "unique_yields": len(set(yields)),
        "yield_dispersion_stddev": weighted_stddev,
        "yield_median_absolute_deviation": median_absolute_deviation,
        "minimum_yield": min(yields) if yields else None,
        "maximum_yield": max(yields) if yields else None,
        "oldest_comparable_age_days": max(ages) if ages else None,
        "comparables_older_than_30_days": sum(
            age > STALE_COMPARABLE_AGE_DAYS for age in ages
        ),
    }


def _liquidity_uncertainty_component(point_result: dict) -> dict:
    if point_result is None:
        return {
            "modeled": False,
            "status": "unavailable",
            "reason": "No point-price result was available.",
        }
    fallback = point_result["liquidity_adjustment_fallback_applied"]
    if fallback:
        reason = (
            "The point price uses an explicit numerical zero fallback because liquidity "
            "evidence is unavailable; liquidity uncertainty is not sampled."
        )
    else:
        reason = (
            "The point estimate, including any experimental liquidity heuristic, is held "
            "fixed in every resample; uncertainty in that adjustment is not modeled."
        )
    return {
        "modeled": False,
        "status": point_result["liquidity_adjustment_status"],
        "adjustment_used": point_result["liquidity_adjustment"],
        "fallback_applied": fallback,
        "reason": reason,
    }


def _result(
    *,
    point_result: dict,
    simulations: int,
    seed: int,
    interval_level: float,
    diagnostics: dict,
    analysis_diagnostics: List[dict],
    reason: str,
    simulations_run: int = 0,
) -> dict:
    warnings = [
        "No historical out-of-sample coverage validation has been performed; do not interpret this as calibrated coverage at the requested interval level.",
        "Model error and liquidity uncertainty are not included.",
    ]
    if diagnostics["comparables_used"] < MIN_UNCERTAINTY_COMPARABLES:
        warnings.append(
            f"Fewer than {MIN_UNCERTAINTY_COMPARABLES} eligible comparables; interval not reported."
        )
    if diagnostics["comparables_older_than_30_days"]:
        warnings.append(
            "Some selected observations are older than 30 days; freshness is not separately modeled."
        )
    if diagnostics["outliers_excluded"]:
        warnings.append("One or more comparable yields were excluded by the MAD outlier rule.")
    if diagnostics["invalid_yields_excluded"]:
        warnings.append("One or more invalid comparable yields were excluded.")
    if point_result is not None:
        warnings.extend(point_result["warnings"])

    return {
        "status": "insufficient_evidence",
        "reason": reason,
        "point_price": point_result["point_price"] if point_result else None,
        "interval_low": None,
        "interval_high": None,
        "interval_width": None,
        "interval_level": interval_level,
        "interval_type": INTERVAL_TYPE,
        "assumption": ASSUMPTION,
        "simulations": simulations,
        "simulations_run": simulations_run,
        "seed": seed,
        "comparables_used": diagnostics["comparables_used"],
        "yield_diagnostics": diagnostics,
        "comparable_details": (
            point_result["comparable_details"] if point_result else []
        ),
        "comparable_diagnostics": analysis_diagnostics,
        "residual_scale_decimal": None,
        "residual_scale_assumption": RESIDUAL_SCALE_ASSUMPTION,
        "uncertainty_components": {
            "comparable_yield_variation": {
                "modeled": False,
                "reason": reason,
            },
            "target_liquidity_uncertainty": _liquidity_uncertainty_component(
                point_result
            ),
            "model_error": {
                "modeled": False,
                "reason": "No historical residual data is available to estimate model error.",
            },
            "sparse_or_stale_data": {
                "modeled": False,
                "reason": "Reported in yield_diagnostics and warnings, not converted into an interval component.",
            },
        },
        "liquidity_adjustment": (
            point_result["liquidity_adjustment"] if point_result else None
        ),
        "liquidity_adjustment_status": (
            point_result["liquidity_adjustment_status"] if point_result else None
        ),
        "liquidity_adjustment_fallback_applied": (
            point_result["liquidity_adjustment_fallback_applied"]
            if point_result
            else None
        ),
        "warnings": warnings,
    }


def bootstrap_prices(
    target: Bond,
    comparables: Iterable[Comparable],
    simulations: int = 2000,
    seed: int = 2026,
    interval_level: float = 0.95,
) -> Dict:
    """Bootstrap comparable-yield sampling variation, not prediction or model error."""
    _validate_simulation_inputs(simulations, seed, interval_level)
    target.validate()
    comparable_list = list(comparables)
    analysis = analyze_comparables_detailed(target, comparable_list)
    details = analysis.comparable_details
    diagnostics = _yield_diagnostics(
        len(comparable_list), details, analysis.diagnostics
    )

    point_result = price_bond(target, comparable_list) if len(details) >= 2 else None
    if analysis.estimated_yield is None:
        return _result(
            point_result=point_result,
            simulations=simulations,
            seed=seed,
            interval_level=interval_level,
            diagnostics=diagnostics,
            analysis_diagnostics=analysis.diagnostics,
            reason=analysis.reason or "No eligible comparable yield estimate exists.",
        )
    if len(details) < MIN_UNCERTAINTY_COMPARABLES:
        return _result(
            point_result=point_result,
            simulations=simulations,
            seed=seed,
            interval_level=interval_level,
            diagnostics=diagnostics,
            analysis_diagnostics=analysis.diagnostics,
            reason=(
                f"At least {MIN_UNCERTAINTY_COMPARABLES} usable comparables are required "
                "to report an uncertainty interval."
            ),
        )

    values = [row["yield_decimal"] for row in details]
    weights = [row["weight"] for row in details]
    if len(set(values)) < 2:
        return _result(
            point_result=point_result,
            simulations=simulations,
            seed=seed,
            interval_level=interval_level,
            diagnostics=diagnostics,
            analysis_diagnostics=analysis.diagnostics,
            reason=(
                "Eligible comparable yields are identical; resampling has no observed "
                "yield variation from which to estimate a meaningful interval."
            ),
        )

    rng = random.Random(seed)
    liquidity_adjustment = point_result["liquidity_adjustment"]
    prices = []
    for _ in range(simulations):
        sample = rng.choices(values, weights=weights, k=len(values))
        sampled_yield = weighted_median(sample, [1.0] * len(sample))
        prices.append(
            discount_cashflows(target, sampled_yield + liquidity_adjustment)
        )

    tail_probability = (1.0 - interval_level) / 2.0
    lower = percentile(prices, tail_probability)
    upper = percentile(prices, 1.0 - tail_probability)
    if lower == upper:
        return _result(
            point_result=point_result,
            simulations=simulations,
            seed=seed,
            interval_level=interval_level,
            diagnostics=diagnostics,
            analysis_diagnostics=analysis.diagnostics,
            reason="The bootstrap price distribution collapsed to a single value.",
            simulations_run=simulations,
        )

    warnings = [
        "Uncalibrated: no historical out-of-sample coverage validation has been performed.",
        "This interval captures comparable-yield resampling variation only; it is not a prediction interval.",
        "Model error and uncertainty in target liquidity are not included.",
    ]
    if diagnostics["comparables_older_than_30_days"]:
        warnings.append(
            "Some selected observations are older than 30 days; freshness is not separately modeled."
        )
    if diagnostics["comparables_used"] < 5:
        warnings.append("The comparable sample is sparse.")
    if diagnostics["outliers_excluded"]:
        warnings.append("One or more comparable yields were excluded by the MAD outlier rule.")
    if diagnostics["invalid_yields_excluded"]:
        warnings.append("One or more invalid comparable yields were excluded.")
    warnings.extend(point_result["warnings"])
    return {
        "status": "estimated",
        "reason": None,
        "point_price": point_result["point_price"],
        "interval_low": lower,
        "interval_high": upper,
        "interval_width": upper - lower,
        "interval_level": interval_level,
        "interval_type": INTERVAL_TYPE,
        "assumption": ASSUMPTION,
        "simulations": simulations,
        "simulations_run": simulations,
        "seed": seed,
        "comparables_used": len(details),
        "yield_diagnostics": diagnostics,
        "comparable_details": point_result["comparable_details"],
        "comparable_diagnostics": analysis.diagnostics,
        "residual_scale_decimal": None,
        "residual_scale_assumption": RESIDUAL_SCALE_ASSUMPTION,
        "uncertainty_components": {
            "comparable_yield_variation": {
                "modeled": True,
                "method": "Weighted sampling with replacement, followed by a sample median.",
                "yield_dispersion_stddev": diagnostics["yield_dispersion_stddev"],
                "yield_median_absolute_deviation": diagnostics[
                    "yield_median_absolute_deviation"
                ],
            },
            "target_liquidity_uncertainty": _liquidity_uncertainty_component(
                point_result
            ),
            "model_error": {
                "modeled": False,
                "reason": "No historical residual data is available to estimate model error.",
            },
            "sparse_or_stale_data": {
                "modeled": False,
                "reason": "Reported in yield_diagnostics and warnings, not converted into an interval component.",
            },
        },
        "liquidity_adjustment": point_result["liquidity_adjustment"],
        "liquidity_adjustment_status": point_result["liquidity_adjustment_status"],
        "liquidity_adjustment_fallback_applied": point_result[
            "liquidity_adjustment_fallback_applied"
        ],
        "warnings": warnings,
    }
