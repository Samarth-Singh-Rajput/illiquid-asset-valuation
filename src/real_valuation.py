"""Strict, auditable valuation from manually supplied NSE observations and terms."""

import csv
import io
import math
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, Optional, Union

from .market_data import MarketObservation
from .reference_data import ReferenceDataImport


TERMS_COLUMNS = (
    "isin",
    "issuer",
    "face_value_inr",
    "coupon_rate_decimal",
    "coupon_frequency",
    "issue_date",
    "first_coupon_date",
    "maturity_date",
    "credit_rating",
    "rating_agency",
    "rating_date",
    "seniority",
    "security_type",
    "coupon_type",
    "redemption_type",
    "embedded_option",
    "terms_source_url",
    "terms_source_date",
    "rating_source_url",
)

RATING_ORDER = (
    "AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-",
    "BB+", "BB", "BB-", "B+", "B", "B-", "CCC", "CC", "C", "D",
)
RATING_SCORE = {rating: score for score, rating in enumerate(RATING_ORDER)}
MIN_COMPARABLES = 3
MAX_OBSERVATION_AGE_DAYS = 30
MAX_SNAPSHOT_AGE_DAYS = 5
MAX_RATING_AGE_DAYS = 365
MAX_RATING_NOTCH_DISTANCE = 2
MAX_MATURITY_DISTANCE_YEARS = 2.5
MAX_COUPON_DISTANCE = 0.03
VALUATION_YIELD_MEASURES = {
    "NSE_CBM_LISTED_MANDATORY_ARCHIVE": "reported_weighted_average_yield",
    "NSE_CBRICS_LIVE": "reported_weighted_average_ytm",
}

TermsCsvSource = Union[str, Path, bytes, bytearray]


@dataclass(frozen=True)
class VerifiedBondTerms:
    isin: str
    issuer: str
    face_value_inr: float
    coupon_rate_decimal: float
    coupon_frequency: int
    issue_date: date
    first_coupon_date: date
    maturity_date: date
    credit_rating: str
    rating_agency: str
    rating_date: date
    seniority: str
    security_type: str
    coupon_type: str
    redemption_type: str
    embedded_option: str
    terms_source_url: str
    terms_source_date: date
    rating_source_url: str


@dataclass(frozen=True)
class TermsImportDiagnostics:
    row_count: int
    terms_by_isin: Dict[str, VerifiedBondTerms]
    errors: list


def _read_terms_csv(source: TermsCsvSource) -> tuple:
    if isinstance(source, (bytes, bytearray)):
        handle = io.StringIO(bytes(source).decode("utf-8-sig"), newline="")
        close_handle = True
    elif isinstance(source, str) and ("\n" in source or "\r" in source):
        handle = io.StringIO(source, newline="")
        close_handle = True
    elif isinstance(source, (str, Path)):
        handle = open(source, "r", encoding="utf-8-sig", newline="")
        close_handle = True
    else:
        raise TypeError("terms CSV must be bytes, CSV text, or a file path")

    try:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("terms CSV has no header row")
        header_map = {
            re.sub(r"\s+", "_", header.strip().lstrip("\ufeff").casefold()): header
            for header in reader.fieldnames
        }
        missing = [column for column in TERMS_COLUMNS if column not in header_map]
        if missing:
            raise ValueError("terms CSV is missing required columns: " + ", ".join(missing))
        return header_map, list(reader)
    finally:
        if close_handle:
            handle.close()


def _required_text(row: dict, header_map: dict, key: str) -> str:
    value = (row.get(header_map[key]) or "").strip()
    if not value:
        raise ValueError(f"{key} is missing")
    return value


def _parse_iso_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field} must use YYYY-MM-DD format") from error


def _parse_positive_number(value: str, field: str, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise ValueError(f"{field} must be numeric") from error
    if not math.isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be finite and {qualifier}")
    return number


def _parse_terms_row(row: dict, header_map: dict) -> VerifiedBondTerms:
    isin = _required_text(row, header_map, "isin").upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        raise ValueError(f"invalid ISIN: {isin}")

    face_value = _parse_positive_number(
        _required_text(row, header_map, "face_value_inr"), "face_value_inr"
    )
    coupon_rate = _parse_positive_number(
        _required_text(row, header_map, "coupon_rate_decimal"),
        "coupon_rate_decimal",
        allow_zero=True,
    )
    try:
        frequency = int(_required_text(row, header_map, "coupon_frequency"))
    except ValueError as error:
        raise ValueError("coupon_frequency must be a whole number") from error
    if frequency not in (1, 2, 4, 12) or 12 % frequency:
        raise ValueError("coupon_frequency must be 1, 2, 4, or 12")

    terms = VerifiedBondTerms(
        isin=isin,
        issuer=_required_text(row, header_map, "issuer"),
        face_value_inr=face_value,
        coupon_rate_decimal=coupon_rate,
        coupon_frequency=frequency,
        issue_date=_parse_iso_date(
            _required_text(row, header_map, "issue_date"), "issue_date"
        ),
        first_coupon_date=_parse_iso_date(
            _required_text(row, header_map, "first_coupon_date"), "first_coupon_date"
        ),
        maturity_date=_parse_iso_date(
            _required_text(row, header_map, "maturity_date"), "maturity_date"
        ),
        credit_rating=_required_text(row, header_map, "credit_rating").upper(),
        rating_agency=_required_text(row, header_map, "rating_agency"),
        rating_date=_parse_iso_date(
            _required_text(row, header_map, "rating_date"), "rating_date"
        ),
        seniority=_required_text(row, header_map, "seniority").casefold(),
        security_type=_required_text(row, header_map, "security_type").casefold(),
        coupon_type=_required_text(row, header_map, "coupon_type").casefold(),
        redemption_type=_required_text(row, header_map, "redemption_type").casefold(),
        embedded_option=_required_text(row, header_map, "embedded_option").casefold(),
        terms_source_url=_required_text(row, header_map, "terms_source_url"),
        terms_source_date=_parse_iso_date(
            _required_text(row, header_map, "terms_source_date"), "terms_source_date"
        ),
        rating_source_url=_required_text(row, header_map, "rating_source_url"),
    )
    if not terms.terms_source_url.startswith("https://"):
        raise ValueError("terms_source_url must be an HTTPS source reference")
    if not terms.rating_source_url.startswith("https://"):
        raise ValueError("rating_source_url must be an HTTPS source reference")
    if terms.maturity_date <= terms.issue_date:
        raise ValueError("maturity_date must be after issue_date")
    if terms.first_coupon_date <= terms.issue_date:
        raise ValueError("first_coupon_date must be after issue_date")
    if terms.first_coupon_date > terms.maturity_date:
        raise ValueError("first_coupon_date cannot be after maturity_date")
    if terms.credit_rating not in RATING_SCORE:
        raise ValueError(f"unsupported rating notation: {terms.credit_rating}")
    return terms


def import_verified_terms_csv(source: TermsCsvSource) -> TermsImportDiagnostics:
    """Read an exact-ISIN terms master with source references for terms and rating."""
    header_map, rows = _read_terms_csv(source)
    terms_by_isin = {}
    errors = []
    seen_isins = set()
    row_count = 0
    for line_number, row in enumerate(rows, start=2):
        if not any((value or "").strip() for value in row.values() if value is not None):
            continue
        row_count += 1
        try:
            terms = _parse_terms_row(row, header_map)
            if terms.isin in seen_isins:
                errors.append(f"Row {line_number}: duplicate terms row for {terms.isin}")
                terms_by_isin.pop(terms.isin)
                continue
            seen_isins.add(terms.isin)
            terms_by_isin[terms.isin] = terms
        except (TypeError, ValueError) as error:
            errors.append(f"Row {line_number}: {error}")
    return TermsImportDiagnostics(row_count, terms_by_isin, errors)


def resolve_terms_as_of(
    reference_data: ReferenceDataImport,
    valuation_date: date,
    rating_agency: Optional[str] = None,
) -> Dict[str, VerifiedBondTerms]:
    """Build the existing valuation terms map from published, effective records."""
    resolved = reference_data.resolve(valuation_date, rating_agency)
    return {
        isin: VerifiedBondTerms(
            isin=isin,
            issuer=reference.terms.issuer,
            face_value_inr=reference.terms.face_value_inr,
            coupon_rate_decimal=reference.terms.coupon_rate_decimal,
            coupon_frequency=reference.terms.coupon_frequency,
            issue_date=reference.terms.issue_date,
            first_coupon_date=reference.terms.first_coupon_date,
            maturity_date=reference.terms.maturity_date,
            credit_rating=reference.rating.credit_rating,
            rating_agency=reference.rating.rating_agency,
            rating_date=reference.rating.publication_date,
            seniority=reference.terms.seniority,
            security_type=reference.terms.security_type,
            coupon_type=reference.terms.coupon_type,
            redemption_type=reference.terms.redemption_type,
            embedded_option=reference.terms.embedded_option,
            terms_source_url=reference.terms.source_url,
            terms_source_date=reference.terms.publication_date,
            rating_source_url=reference.rating.source_url,
        )
        for isin, reference in resolved.items()
    }


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    last_day = monthrange(year, month)[1]
    day = (
        last_day
        if value.day == monthrange(value.year, value.month)[1]
        else min(value.day, last_day)
    )
    return date(year, month, day)


def _coupon_dates(terms: VerifiedBondTerms) -> list:
    months_per_period = 12 // terms.coupon_frequency
    expected_first_coupon = _add_months(terms.issue_date, months_per_period)
    if terms.first_coupon_date != expected_first_coupon:
        raise ValueError("irregular first coupon period is not supported")

    dates = []
    payment_date = terms.first_coupon_date
    while payment_date <= terms.maturity_date:
        dates.append(payment_date)
        payment_date = _add_months(payment_date, months_per_period)
    if not dates or dates[-1] != terms.maturity_date:
        raise ValueError("maturity date does not align with the verified coupon schedule")
    return dates


def _maturity_years(terms: VerifiedBondTerms, valuation_date: date) -> float:
    return (terms.maturity_date - valuation_date).days / 365.25


def _term_problem(terms: VerifiedBondTerms, valuation_date: date) -> Optional[str]:
    if terms.terms_source_date > valuation_date:
        return "instrument terms source is dated after the valuation date"
    if terms.rating_date > valuation_date:
        return "issue rating is dated after the valuation date"
    if (valuation_date - terms.rating_date).days > MAX_RATING_AGE_DAYS:
        return "issue rating is more than 365 days old"
    if valuation_date < terms.issue_date:
        return "valuation date precedes the bond issue date"
    if valuation_date >= terms.maturity_date:
        return "bond has matured on or before the valuation date"
    if terms.coupon_type != "fixed_level":
        return "only verified level fixed-coupon bonds are supported"
    if terms.redemption_type != "bullet":
        return "only verified bullet-redemption bonds are supported"
    if terms.embedded_option != "none":
        return "bonds with embedded options are not supported"
    try:
        _coupon_dates(terms)
    except ValueError as error:
        return str(error)
    if terms.credit_rating not in RATING_SCORE:
        return "rating notation is not on the supported ordinal scale"
    return None


def _observed_yield(observation: MarketObservation) -> Optional[float]:
    return observation.weighted_average_yield_decimal


def _observation_date(observation: MarketObservation) -> Optional[date]:
    return observation.trade_date or observation.source_as_of_date


def _weighted_median(values: list, weights: list) -> float:
    pairs = sorted(zip(values, weights), key=lambda pair: pair[0])
    total_weight = sum(weights)
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= total_weight / 2.0:
            return value
    return pairs[-1][0]


def _candidate_reason(
    target: VerifiedBondTerms,
    comparable: Optional[VerifiedBondTerms],
    observation: MarketObservation,
    valuation_date: date,
) -> Optional[str]:
    if observation.isin == target.isin:
        return "target ISIN is not its own comparable"
    if comparable is None:
        return "no verified terms row for this exact ISIN"
    problem = _term_problem(comparable, valuation_date)
    if problem:
        return problem
    expected_measure = VALUATION_YIELD_MEASURES.get(observation.source)
    if expected_measure is None or getattr(observation, "yield_measure", None) != expected_measure:
        return "source and yield-measure pairing is not supported for valuation"
    observed_date = _observation_date(observation)
    if observed_date is None:
        return "observation has no trade date or report snapshot date"
    if observed_date > valuation_date:
        return "observation is after the valuation date"
    age_days = (valuation_date - observed_date).days
    max_age = (
        MAX_SNAPSHOT_AGE_DAYS
        if observation.trade_date is None
        else MAX_OBSERVATION_AGE_DAYS
    )
    if age_days > max_age:
        return f"observation is stale ({age_days} days; maximum is {max_age})"
    if observation.trade_date is None and observation.source != "NSE_CBRICS_LIVE":
        return "snapshot does not establish the date of the last trade"
    yield_value = _observed_yield(observation)
    if yield_value is None:
        return "source row has no weighted-average yield observation"
    if not math.isfinite(yield_value) or yield_value <= -1.0:
        return "reported yield is not a finite usable annualized yield"
    if comparable.rating_agency.casefold() != target.rating_agency.casefold():
        return "issue ratings are from different rating agencies"
    rating_distance = abs(
        RATING_SCORE[comparable.credit_rating] - RATING_SCORE[target.credit_rating]
    )
    if rating_distance > MAX_RATING_NOTCH_DISTANCE:
        return f"issue rating is {rating_distance} notches from target (maximum 2)"
    if comparable.seniority != target.seniority:
        return "seniority differs from target"
    if comparable.security_type != target.security_type:
        return "security type differs from target"
    maturity_distance = abs(
        _maturity_years(comparable, valuation_date) - _maturity_years(target, valuation_date)
    )
    if maturity_distance > MAX_MATURITY_DISTANCE_YEARS:
        return (
            f"maturity differs by {maturity_distance:.2f} years "
            f"(maximum {MAX_MATURITY_DISTANCE_YEARS:.1f})"
        )
    coupon_distance = abs(comparable.coupon_rate_decimal - target.coupon_rate_decimal)
    if coupon_distance > MAX_COUPON_DISTANCE:
        return f"coupon differs by {coupon_distance:.2%} (maximum 3.00%)"
    return None


def _similarity_weight(
    target: VerifiedBondTerms,
    comparable: VerifiedBondTerms,
    observation: MarketObservation,
    valuation_date: date,
) -> float:
    maturity_distance = abs(
        _maturity_years(comparable, valuation_date) - _maturity_years(target, valuation_date)
    )
    coupon_distance = abs(comparable.coupon_rate_decimal - target.coupon_rate_decimal)
    rating_distance = abs(
        RATING_SCORE[comparable.credit_rating] - RATING_SCORE[target.credit_rating]
    )
    observed_date = _observation_date(observation)
    age_days = (valuation_date - observed_date).days if observed_date else 0
    issuer_factor = 1.0 if comparable.issuer.casefold() == target.issuer.casefold() else 0.65
    return (
        math.exp(-maturity_distance / 1.5)
        * math.exp(-coupon_distance / 0.02)
        * math.exp(-rating_distance / 1.5)
        * math.exp(-age_days / 14.0)
        * issuer_factor
    )


def _cashflow_price(
    terms: VerifiedBondTerms, valuation_date: date, annual_effective_yield: float
) -> float:
    if not math.isfinite(annual_effective_yield) or annual_effective_yield <= -1.0:
        raise ValueError("estimated annual yield must be finite and greater than -100%")
    coupon = terms.face_value_inr * terms.coupon_rate_decimal / terms.coupon_frequency
    price = 0.0
    future_dates = [day for day in _coupon_dates(terms) if day > valuation_date]
    if not future_dates:
        raise ValueError("no future coupon cash flows remain")
    for payment_date in future_dates:
        amount = coupon
        if payment_date == terms.maturity_date:
            amount += terms.face_value_inr
        year_fraction = (payment_date - valuation_date).days / 365.25
        price += amount / ((1.0 + annual_effective_yield) ** year_fraction)
    return price


def value_from_nse_observations(
    target_isin: str,
    valuation_date: date,
    observations: Iterable[MarketObservation],
    terms_by_isin: Dict[str, VerifiedBondTerms],
    import_errors: Optional[list] = None,
    reference_data_reasons: Optional[Dict[str, str]] = None,
) -> dict:
    """Estimate a point-in-time value or return an explicit no-price diagnostic."""
    target_isin = target_isin.strip().upper()
    diagnostics = []
    base = {
        "status": "insufficient_data",
        "target_isin": target_isin,
        "valuation_date": valuation_date.isoformat(),
        "point_price": None,
        "comparable_yield": None,
        "valuation_yield": None,
        "comparables_used": 0,
        "comparable_details": [],
        "diagnostics": diagnostics,
        "liquidity_adjustment": 0.0,
        "liquidity_adjustment_applied": False,
        "liquidity_note": (
            "No liquidity adjustment: the imported spread/quote data does not establish "
            "a validated yield premium for this target."
        ),
        "yield_estimation_method": (
            "Weighted median of eligible, exact-ISIN-mapped observed peer yields; "
            "a local comparable estimate, not a benchmark yield curve."
        ),
        "price_basis": (
            "Modeled dirty present value per stated face value; no clean-price or accrued-"
            "interest conversion is asserted."
        ),
        "yield_convention": (
            "For discounting only, each source-reported annualized peer yield is treated as "
            "an effective annual rate on ACT/365.25; this convention is disclosed, not "
            "claimed as the exchange's calculation convention."
        ),
    }

    if import_errors:
        base["reason"] = "market-data import has unresolved row errors"
        base["diagnostics"].extend(
            {"kind": "import_error", "message": error} for error in import_errors
        )
        return base

    target = terms_by_isin.get(target_isin)
    if target is None:
        base["reason"] = (
            (reference_data_reasons or {}).get(target_isin)
            or "no verified target terms row exists for this exact ISIN"
        )
        for observation in observations:
            if observation.isin == target_isin:
                diagnostics.append(
                    {
                        "isin": target_isin,
                        "source": observation.source,
                        "observation_date": (
                            _observation_date(observation).isoformat()
                            if _observation_date(observation)
                            else None
                        ),
                        "included": False,
                        "reason": "target terms are missing; no price was calculated",
                    }
                )
                break
        return base

    target_problem = _term_problem(target, valuation_date)
    base["target_terms_source"] = target.terms_source_url
    base["target_rating_source"] = target.rating_source_url
    base["target_rating"] = target.credit_rating
    if target_problem:
        base["reason"] = f"target terms are unsupported or not point-in-time valid: {target_problem}"
        return base

    candidates = []
    for observation in observations:
        comparable = terms_by_isin.get(observation.isin)
        reason = (
            (reference_data_reasons or {}).get(observation.isin)
            if comparable is None
            else None
        ) or _candidate_reason(target, comparable, observation, valuation_date)
        row = {
            "isin": observation.isin,
            "source": observation.source,
            "observation_date": (
                _observation_date(observation).isoformat()
                if _observation_date(observation)
                else None
            ),
            "yield_measure": getattr(observation, "yield_measure", None),
            "yield_decimal": _observed_yield(observation),
            "included": False,
            "reason": reason,
        }
        if reason:
            diagnostics.append(row)
            continue
        row.update(
            {
                "issuer": comparable.issuer,
                "rating": comparable.credit_rating,
                "rating_agency": comparable.rating_agency,
                "maturity_date": comparable.maturity_date.isoformat(),
                "coupon_rate_decimal": comparable.coupon_rate_decimal,
                "seniority": comparable.seniority,
                "security_type": comparable.security_type,
                "weight": _similarity_weight(target, comparable, observation, valuation_date),
            }
        )
        candidates.append((observation, comparable, row))

    latest_by_isin = {}
    for candidate in candidates:
        observation, _, _ = candidate
        obs_date = _observation_date(observation)
        current = latest_by_isin.get(observation.isin)
        current_date = _observation_date(current[0]) if current else None
        if current is None or obs_date > current_date or (
            obs_date == current_date
            and observation.trade_date is not None
            and current[0].trade_date is None
        ):
            latest_by_isin[observation.isin] = candidate

    selected = []
    for candidate in candidates:
        observation, _, row = candidate
        chosen = latest_by_isin[observation.isin]
        if candidate is not chosen:
            row["reason"] = "superseded by a more recent observation for the same ISIN"
            diagnostics.append(row)
        else:
            selected.append(candidate)

    if len(selected) >= 4:
        yields = [_observed_yield(item[0]) for item in selected]
        center = median(yields)
        mad = median([abs(value - center) for value in yields])
        if mad > 0:
            retained = []
            for candidate in selected:
                value = _observed_yield(candidate[0])
                if abs(value - center) / (1.4826 * mad) > 3.5:
                    candidate[2]["reason"] = "reported yield is a robust MAD outlier"
                    diagnostics.append(candidate[2])
                else:
                    retained.append(candidate)
            selected = retained

    for observation, _, row in selected:
        row["included"] = True
        row["reason"] = "eligible exact-ISIN observation; weighted by issuer, rating, maturity, coupon, and age"
        diagnostics.append(row)

    if len(selected) < MIN_COMPARABLES:
        base["reason"] = (
            f"only {len(selected)} eligible comparable ISIN(s); at least "
            f"{MIN_COMPARABLES} are required"
        )
        base["diagnostics"] = diagnostics
        return base

    yields = [_observed_yield(item[0]) for item in selected]
    weights = [item[2]["weight"] for item in selected]
    estimate = _weighted_median(yields, weights)
    price = _cashflow_price(target, valuation_date, estimate)
    comparable_details = []
    for observation, comparable, row in selected:
        comparable_details.append(
            {
                "isin": observation.isin,
                "source": observation.source,
                "observation_date": _observation_date(observation).isoformat(),
                "yield_measure": getattr(observation, "yield_measure", None),
                "yield_decimal": _observed_yield(observation),
                "issuer": comparable.issuer,
                "rating": comparable.credit_rating,
                "rating_agency": comparable.rating_agency,
                "maturity_date": comparable.maturity_date.isoformat(),
                "coupon_rate_decimal": comparable.coupon_rate_decimal,
                "seniority": comparable.seniority,
                "security_type": comparable.security_type,
                "weight": row["weight"],
            }
        )
    base.update(
        {
            "status": "valued",
            "reason": None,
            "point_price": price,
            "comparable_yield": estimate,
            "valuation_yield": estimate,
            "comparables_used": len(selected),
            "comparable_details": comparable_details,
            "diagnostics": diagnostics,
            "target_face_value_inr": target.face_value_inr,
            "estimated_yield_method": "weighted median of matched issue-level market yields",
            "cash_flow_method": (
                "Fixed periodic coupons plus bullet principal, discounted on exact payment "
                "dates using the disclosed annual-effective ACT/365.25 convention."
            ),
            "warnings": [
                "The estimate is conditional on the supplied, source-linked instrument terms.",
                "No empirical uncertainty interval or historical calibration is included.",
                "No liquidity premium is applied without a defensible target-specific basis.",
            ],
        }
    )
    return base
