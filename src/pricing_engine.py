from math import isfinite
from typing import Dict, Iterable, List

from .cashflows import discount_cashflows
from .comparable_analysis import analyze_comparables
from .liquidity_model import estimate_liquidity_adjustment_detailed
from .models import Bond, Comparable


def price_bond(target: Bond, comparables: Iterable[Comparable]) -> Dict:
    target.validate()
    comparable_list = list(comparables)
    if len(comparable_list) < 2:
        raise ValueError("at least two comparable observations are required")

    comparable_yield, rows = analyze_comparables(target, comparable_list)
    included_isins = {row["isin"] for row in rows}
    liquidity_comparables = [
        comparable
        for comparable in comparable_list
        if comparable.isin in included_isins
    ]
    liquidity_estimate = estimate_liquidity_adjustment_detailed(liquidity_comparables)
    observed_liquidity_adjustment = liquidity_estimate.adjustment_decimal
    liquidity_fallback_applied = observed_liquidity_adjustment is None
    liquidity_adjustment = (
        0.0 if liquidity_fallback_applied else observed_liquidity_adjustment
    )

    valuation_yield = comparable_yield + liquidity_adjustment
    price = discount_cashflows(target, valuation_yield)
    if not isfinite(price) or price < 0:
        raise ArithmeticError("valuation produced an invalid price")

    warnings = []
    if len(rows) < 3:
        warnings.append("Fewer than three robust comparable observations")
    if liquidity_fallback_applied:
        warnings.append(
            "Liquidity evidence is unavailable or insufficient; 0.0 was used only as a "
            "numerical fallback. This does not imply zero target liquidity premium."
        )
    elif liquidity_estimate.status == "observed_zero_heuristic":
        warnings.append(
            "The experimental spread heuristic produced zero; this is not proof of no "
            "target liquidity premium."
        )
    else:
        warnings.append(
            "The liquidity adjustment is an experimental half-spread heuristic, not a "
            "proven or calibrated premium."
        )

    liquidity_note = liquidity_estimate.note
    if liquidity_fallback_applied:
        liquidity_note = (
            f"{liquidity_note} Numerical fallback applied: liquidity_adjustment_used=0.0."
        )

    return {
        "isin": target.isin,
        "point_price": price,
        "comparable_yield": comparable_yield,
        "liquidity_adjustment": liquidity_adjustment,
        "liquidity_adjustment_observed": observed_liquidity_adjustment,
        "liquidity_adjustment_status": (
            "unavailable_assumed_zero"
            if liquidity_fallback_applied
            else liquidity_estimate.status
        ),
        "liquidity_adjustment_fallback_applied": liquidity_fallback_applied,
        "valuation_yield": valuation_yield,
        "liquidity_adjustment_applied": (
            not liquidity_fallback_applied and liquidity_adjustment > 0
        ),
        "liquidity_note": liquidity_note,
        "liquidity_diagnostics": {
            "valid_spread_count": liquidity_estimate.valid_spread_count,
            "missing_spread_count": liquidity_estimate.missing_spread_count,
            "invalid_spread_count": liquidity_estimate.invalid_spread_count,
            "out_of_range_spread_count": liquidity_estimate.out_of_range_spread_count,
            "median_spread_bps": liquidity_estimate.median_spread_bps,
            "conversion_formula": liquidity_estimate.conversion_formula,
            "limitations": list(liquidity_estimate.limitations),
        },
        "comparables_used": len(rows),
        "comparable_details": rows,
        "warnings": warnings,
    }
