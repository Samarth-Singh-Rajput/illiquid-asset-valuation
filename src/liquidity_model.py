import math
from dataclasses import dataclass
from statistics import median
from typing import Iterable, Optional, Tuple

from .models import Comparable


MAX_VALID_SPREAD_BPS = 5000.0
MIN_SPREAD_OBSERVATIONS = 2
CONVERSION_FORMULA = "median_spread_bps / 2 / 10,000"
LIMITATIONS = (
    "The half-spread conversion is an experimental heuristic, not a proven liquidity premium.",
    "spread_bps is assumed to be a bid/ask yield spread; this input does not verify its provenance.",
    "Comparable-bond spreads may not represent the target bond's liquidity.",
    "The heuristic has not been calibrated using historical valuation outcomes.",
)


@dataclass(frozen=True)
class LiquidityAdjustmentEstimate:
    adjustment_decimal: Optional[float]
    status: str
    valid_spread_count: int
    missing_spread_count: int
    invalid_spread_count: int
    out_of_range_spread_count: int
    median_spread_bps: Optional[float]
    conversion_formula: str
    limitations: Tuple[str, ...]
    note: str


def estimate_liquidity_adjustment_detailed(
    comparables: Iterable[Comparable],
) -> LiquidityAdjustmentEstimate:
    """Estimate an experimental half-spread proxy when at least two inputs are valid."""
    spreads = []
    missing_count = 0
    invalid_count = 0
    out_of_range_count = 0
    for comparable in comparables:
        spread = comparable.spread_bps
        if spread is None:
            missing_count += 1
        elif not math.isfinite(spread):
            invalid_count += 1
        elif not 0 <= spread <= MAX_VALID_SPREAD_BPS:
            out_of_range_count += 1
        else:
            spreads.append(spread)

    median_spread = median(spreads) if spreads else None
    if len(spreads) < MIN_SPREAD_OBSERVATIONS:
        return LiquidityAdjustmentEstimate(
            adjustment_decimal=None,
            status="unavailable",
            valid_spread_count=len(spreads),
            missing_spread_count=missing_count,
            invalid_spread_count=invalid_count,
            out_of_range_spread_count=out_of_range_count,
            median_spread_bps=median_spread,
            conversion_formula=CONVERSION_FORMULA,
            limitations=LIMITATIONS,
            note=(
                "Liquidity adjustment unavailable: fewer than two valid spread observations; "
                "this is not evidence that target liquidity premium is zero."
            ),
        )

    adjustment = median_spread / 2.0 / 10_000.0
    if adjustment == 0:
        status = "observed_zero_heuristic"
        note = (
            "The experimental half-spread heuristic observed a zero median spread; "
            "this is not proof that the target has no liquidity premium."
        )
    else:
        status = "observed_heuristic"
        note = (
            "Experimental half-median-spread proxy; not a proven or calibrated "
            "liquidity premium."
        )
    return LiquidityAdjustmentEstimate(
        adjustment_decimal=adjustment,
        status=status,
        valid_spread_count=len(spreads),
        missing_spread_count=missing_count,
        invalid_spread_count=invalid_count,
        out_of_range_spread_count=out_of_range_count,
        median_spread_bps=median_spread,
        conversion_formula=CONVERSION_FORMULA,
        limitations=LIMITATIONS,
        note=note,
    )


def estimate_liquidity_adjustment(
    comparables: Iterable[Comparable],
) -> Tuple[Optional[float], str]:
    """Preserve the original interface while exposing detailed results separately."""
    estimate = estimate_liquidity_adjustment_detailed(comparables)
    return estimate.adjustment_decimal, estimate.note
