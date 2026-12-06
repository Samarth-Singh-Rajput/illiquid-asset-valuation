import math
from dataclasses import dataclass
from statistics import median
from typing import Iterable, List, Optional, Tuple

from .models import Bond, Comparable

RATING_SCORE = {
    "AAA": 1, "AA+": 2, "AA": 3, "AA-": 4,
    "A+": 5, "A": 6, "A-": 7,
    "BBB+": 8, "BBB": 9, "BBB-": 10,
    "BB+": 11, "BB": 12, "BB-": 13,
    "B+": 14, "B": 15, "B-": 16,
    "CCC": 17, "CC": 18, "C": 19, "D": 20,
}

MIN_COMPARABLES = 2


@dataclass(frozen=True)
class ComparabilityWeightConfig:
    """Heuristic similarity scales; defaults require historical calibration."""

    maturity_scale_years: float = 3.0
    rating_scale_notches: float = 2.0
    coupon_scale: float = 0.03
    freshness_scale_days: float = 30.0
    spread_scale_price_points: float = 20.0
    spread_scale_bps: float = 100.0
    max_rating_distance_notches: int = 6
    outlier_threshold: float = 3.5
    minimum_comparables: int = MIN_COMPARABLES

    def validate(self) -> None:
        positive_scales = (
            self.maturity_scale_years,
            self.rating_scale_notches,
            self.coupon_scale,
            self.freshness_scale_days,
            self.spread_scale_price_points,
            self.spread_scale_bps,
            self.outlier_threshold,
        )
        if any(not math.isfinite(value) or value <= 0 for value in positive_scales):
            raise ValueError("similarity scales and outlier threshold must be finite and positive")
        if self.max_rating_distance_notches < 0:
            raise ValueError("max_rating_distance_notches must be non-negative")
        if self.minimum_comparables < 1:
            raise ValueError("minimum_comparables must be positive")


DEFAULT_WEIGHT_CONFIG = ComparabilityWeightConfig()


@dataclass(frozen=True)
class ComparableAnalysis:
    estimated_yield: Optional[float]
    comparable_details: List[dict]
    diagnostics: List[dict]
    reason: Optional[str] = None


def _rating_score(rating: Optional[str]) -> Optional[int]:
    if not isinstance(rating, str):
        return None
    return RATING_SCORE.get(rating.strip().upper())


def rating_distance(left: Optional[str], right: Optional[str]) -> Optional[int]:
    """Return notch distance, or None when either rating is missing or unrecognized."""
    left_score = _rating_score(left)
    right_score = _rating_score(right)
    if left_score is None or right_score is None:
        return None
    return abs(left_score - right_score)


def _spread_penalty(
    comparable: Comparable, config: ComparabilityWeightConfig
) -> Tuple[float, str]:
    bid = comparable.bid
    ask = comparable.ask
    if bid is not None and ask is not None:
        if (
            math.isfinite(bid)
            and math.isfinite(ask)
            and 0 <= bid < ask
        ):
            return (
                math.exp(-(ask - bid) / config.spread_scale_price_points),
                "observed bid/ask price spread",
            )
        quote_note = "invalid bid/ask; "
    elif bid is not None or ask is not None:
        quote_note = "incomplete bid/ask; "
    else:
        quote_note = ""

    spread_bps = comparable.spread_bps
    if spread_bps is not None and math.isfinite(spread_bps) and spread_bps >= 0:
        return (
            math.exp(-spread_bps / config.spread_scale_bps),
            quote_note + "observed spread_bps",
        )
    if quote_note:
        return 1.0, quote_note + "no valid spread penalty applied"
    return 1.0, "bid/ask and spread_bps unavailable; no spread penalty applied"


def comparability_weight(
    target: Bond,
    comparable: Comparable,
    config: ComparabilityWeightConfig = DEFAULT_WEIGHT_CONFIG,
) -> float:
    """Calculate a configurable heuristic weight, not a statistically fitted probability."""
    config.validate()
    distance = rating_distance(target.rating, comparable.rating)
    if distance is None:
        return 0.0
    if (
        not math.isfinite(comparable.years_to_maturity)
        or comparable.years_to_maturity <= 0
        or not math.isfinite(comparable.coupon_rate)
        or comparable.coupon_rate < 0
        or not math.isfinite(comparable.age_days)
        or comparable.age_days < 0
    ):
        return 0.0

    maturity_distance = abs(target.years_to_maturity - comparable.years_to_maturity)
    maturity_score = math.exp(-maturity_distance / config.maturity_scale_years)
    credit_score = math.exp(-distance / config.rating_scale_notches)
    coupon_score = math.exp(
        -abs(target.coupon_rate - comparable.coupon_rate) / config.coupon_scale
    )
    freshness_score = math.exp(-comparable.age_days / config.freshness_scale_days)
    spread_penalty, _ = _spread_penalty(comparable, config)
    return maturity_score * credit_score * coupon_score * freshness_score * spread_penalty


def weighted_median(values: List[float], weights: List[float]) -> float:
    if not values or len(values) != len(weights):
        raise ValueError("values and weights must be non-empty and have equal length")
    if any(not math.isfinite(value) for value in values):
        raise ValueError("values must be finite")
    if any(not math.isfinite(weight) or weight <= 0 for weight in weights):
        raise ValueError("weights must be finite and positive")

    pairs = sorted(zip(values, weights), key=lambda pair: pair[0])
    cutoff = sum(weights) / 2.0
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= cutoff:
            return value
    return pairs[-1][0]


def robustly_filter_yields(values: List[float]) -> List[float]:
    """Filter scalar yields; record-level analysis below does not infer records by membership."""
    if len(values) < 4:
        return values
    center = median(values)
    deviations = [abs(value - center) for value in values]
    mad = median(deviations)
    if mad == 0:
        return values
    return [
        value
        for value in values
        if abs(value - center) / (1.4826 * mad) <= DEFAULT_WEIGHT_CONFIG.outlier_threshold
    ]


def _candidate_rejection_reason(
    target: Bond, comparable: Comparable, config: ComparabilityWeightConfig
) -> Optional[str]:
    if _rating_score(target.rating) is None:
        return "target rating is missing or unrecognized"
    distance = rating_distance(target.rating, comparable.rating)
    if distance is None:
        return "comparable rating is missing or unrecognized"
    if distance > config.max_rating_distance_notches:
        return (
            f"rating is {distance} notches from target "
            f"(maximum {config.max_rating_distance_notches})"
        )
    if not math.isfinite(comparable.yield_decimal) or comparable.yield_decimal <= -1.0:
        return "yield must be finite and greater than -100%"
    if (
        not math.isfinite(comparable.years_to_maturity)
        or comparable.years_to_maturity <= 0
    ):
        return "years_to_maturity must be finite and positive"
    if not math.isfinite(comparable.coupon_rate) or comparable.coupon_rate < 0:
        return "coupon_rate must be finite and non-negative"
    if not math.isfinite(comparable.age_days) or comparable.age_days < 0:
        return "age_days must be finite and non-negative"
    return None


def _is_outlier(values: List[float], index: int, threshold: float) -> bool:
    if len(values) < 4:
        return False
    center = median(values)
    mad = median([abs(value - center) for value in values])
    if mad == 0:
        return False
    return abs(values[index] - center) / (1.4826 * mad) > threshold


def analyze_comparables_detailed(
    target: Bond,
    comparables: Iterable[Comparable],
    config: ComparabilityWeightConfig = DEFAULT_WEIGHT_CONFIG,
) -> ComparableAnalysis:
    """Return an estimate plus inclusion/exclusion diagnostics for every candidate.

    Current inputs support rating, maturity, coupon, age, and optional spread weighting.
    Historical backtesting should calibrate the named scales using strictly as-of samples.
    """
    target.validate()
    config.validate()
    comparable_list = list(comparables)
    diagnostics = []
    eligible = []

    for comparable in comparable_list:
        spread_penalty, spread_note = _spread_penalty(comparable, config)
        reason = _candidate_rejection_reason(target, comparable, config)
        weight = (
            comparability_weight(target, comparable, config)
            if reason is None
            else 0.0
        )
        if reason is None and (not math.isfinite(weight) or weight <= 0):
            reason = "similarity weight is not finite and positive"
        row = {
            "isin": comparable.isin,
            "rating": comparable.rating,
            "years_to_maturity": comparable.years_to_maturity,
            "coupon_rate": comparable.coupon_rate,
            "yield_decimal": comparable.yield_decimal,
            "age_days": comparable.age_days,
            "weight": weight,
            "included": False,
            "reason": reason,
            "spread_diagnostic": spread_note,
            "trading_activity": "not supplied; not weighted",
            "source_quality": "not supplied; not weighted",
        }
        diagnostics.append(row)
        if reason is None:
            eligible.append((comparable, weight, row))

    yields = [item[0].yield_decimal for item in eligible]
    retained = []
    for index, (comparable, weight, row) in enumerate(eligible):
        if _is_outlier(yields, index, config.outlier_threshold):
            row["reason"] = "yield is a robust MAD outlier"
        else:
            row["included"] = True
            row["reason"] = "eligible under available rating, maturity, coupon, and age fields"
            retained.append((comparable, weight, row))

    if len(retained) < config.minimum_comparables:
        return ComparableAnalysis(
            estimated_yield=None,
            comparable_details=[],
            diagnostics=diagnostics,
            reason=(
                f"only {len(retained)} eligible comparable(s); at least "
                f"{config.minimum_comparables} are required"
            ),
        )

    estimated_yield = weighted_median(
        [item[0].yield_decimal for item in retained],
        [item[1] for item in retained],
    )
    details = [
        {
            "isin": comparable.isin,
            "rating": comparable.rating,
            "years_to_maturity": comparable.years_to_maturity,
            "yield_decimal": comparable.yield_decimal,
            "weight": weight,
            "included": True,
            "reason": row["reason"],
            "spread_diagnostic": row["spread_diagnostic"],
        }
        for comparable, weight, row in retained
    ]
    return ComparableAnalysis(
        estimated_yield=estimated_yield,
        comparable_details=details,
        diagnostics=diagnostics,
    )


def analyze_comparables(
    target: Bond,
    comparables: Iterable[Comparable],
    config: ComparabilityWeightConfig = DEFAULT_WEIGHT_CONFIG,
) -> Tuple[float, List[dict]]:
    """Preserve the original interface for callers that only need eligible rows."""
    analysis = analyze_comparables_detailed(target, comparables, config)
    if analysis.estimated_yield is None:
        raise ValueError(analysis.reason or "no sufficiently valid comparable instruments")
    return analysis.estimated_yield, analysis.comparable_details
