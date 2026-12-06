import csv
import io
from datetime import date

from src.market_data import MarketObservation
from src.reference_data import (
    RATINGS_COLUMNS as VERSIONED_RATINGS_COLUMNS,
    TERMS_COLUMNS as VERSIONED_TERMS_COLUMNS,
    import_reference_data,
)
from src.real_valuation import (
    TERMS_COLUMNS,
    VerifiedBondTerms,
    import_verified_terms_csv,
    resolve_terms_as_of,
    value_from_nse_observations,
)


VALUATION_DATE = date(2026, 12, 4)


def terms(
    isin,
    maturity_date=date(2031, 12, 4),
    *,
    issuer="Example Issuer",
    rating="BBB",
    agency="CRISIL",
    seniority="senior",
    security_type="secured",
    redemption_type="bullet",
    embedded_option="none",
):
    return VerifiedBondTerms(
        isin=isin,
        issuer=issuer,
        face_value_inr=1000.0,
        coupon_rate_decimal=0.07,
        coupon_frequency=2,
        issue_date=date(2020, 12, 4),
        first_coupon_date=date(2021, 6, 4),
        maturity_date=maturity_date,
        credit_rating=rating,
        rating_agency=agency,
        rating_date=date(2026, 1, 1),
        seniority=seniority,
        security_type=security_type,
        coupon_type="fixed_level",
        redemption_type=redemption_type,
        embedded_option=embedded_option,
        terms_source_url="https://www.nseindia.com/official-issue-document.pdf",
        terms_source_date=date(2025, 1, 1),
        rating_source_url="https://www.crisil.com/official-rating-release.pdf",
    )


def observation(isin, yield_value, trade_date=VALUATION_DATE):
    return MarketObservation(
        source="NSE_CBM_LISTED_MANDATORY_ARCHIVE",
        isin=isin,
        security_description="Exchange-provided descriptor",
        trade_date=trade_date,
        settlement_date=trade_date,
        source_as_of_date=None,
        yield_measure="reported_weighted_average_yield",
        weighted_average_yield_decimal=yield_value,
    )


def _csv_text(columns, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def test_terms_csv_requires_source_references_and_maps_exact_isin():
    row = [
        "INE001A01011",
        "Example Issuer",
        "1000",
        "0.07",
        "2",
        "2020-12-04",
        "2021-06-04",
        "2031-12-04",
        "BBB",
        "CRISIL",
        "2026-01-01",
        "senior",
        "secured",
        "fixed_level",
        "bullet",
        "none",
        "https://www.nseindia.com/issue-document.pdf",
        "2025-01-01",
        "https://www.crisil.com/rating-release.pdf",
    ]
    csv_text = ",".join(TERMS_COLUMNS) + "\n" + ",".join(row) + "\n"
    result = import_verified_terms_csv(csv_text)
    assert result.errors == []
    assert result.terms_by_isin["INE001A01011"].coupon_frequency == 2
    assert result.terms_by_isin["INE001A01011"].terms_source_url.endswith(
        "issue-document.pdf"
    )


def test_real_valuation_uses_only_exact_eligible_observations_and_prices_cashflows():
    target = terms("INE001A01011")
    comparables = [
        terms("INE002A01010", date(2030, 12, 4)),
        terms("INE003A01019", date(2032, 12, 4)),
        terms("INE004A01018", date(2031, 12, 4)),
    ]
    observations = [
        observation(comparables[0].isin, 0.079),
        observation(comparables[1].isin, 0.080),
        observation(comparables[2].isin, 0.081),
        observation("INE005A01017", 0.075),
        observation(target.isin, 0.070),
    ]

    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        {item.isin: item for item in [target, *comparables]},
    )

    assert result["status"] == "valued"
    assert result["comparables_used"] == 3
    assert result["comparable_yield"] == 0.080
    assert result["point_price"] > 0
    assert result["liquidity_adjustment"] == 0
    assert not result["liquidity_adjustment_applied"]
    assert "not a benchmark yield curve" in result["yield_estimation_method"]
    reasons = {row["isin"]: row["reason"] for row in result["diagnostics"]}
    assert reasons["INE005A01017"] == "no verified terms row for this exact ISIN"
    assert reasons[target.isin] == "target ISIN is not its own comparable"


def test_missing_terms_and_too_few_comparables_never_return_a_price():
    market_rows = [observation("INE001A01011", 0.08)]
    missing_target = value_from_nse_observations(
        "INE001A01011", VALUATION_DATE, market_rows, {}
    )
    assert missing_target["status"] == "insufficient_data"
    assert missing_target["point_price"] is None

    target = terms("INE001A01011")
    one_comparable = terms("INE002A01010")
    insufficient = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        market_rows + [observation(one_comparable.isin, 0.08)],
        {target.isin: target, one_comparable.isin: one_comparable},
    )
    assert insufficient["status"] == "insufficient_data"
    assert insufficient["point_price"] is None
    assert "at least 3" in insufficient["reason"]


def test_future_observations_and_incomparable_credit_or_structure_are_excluded():
    target = terms("INE001A01011")
    rating_mismatch = terms("INE002A01010", rating="A")
    security_mismatch = terms(
        "INE003A01019", security_type="unsecured"
    )
    future = terms("INE004A01018")
    observations = [
        observation(rating_mismatch.isin, 0.08),
        observation(security_mismatch.isin, 0.08),
        observation(future.isin, 0.08, date(2026, 12, 5)),
    ]
    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        {
            target.isin: target,
            rating_mismatch.isin: rating_mismatch,
            security_mismatch.isin: security_mismatch,
            future.isin: future,
        },
    )
    assert result["status"] == "insufficient_data"
    assert result["point_price"] is None
    reasons = {row["isin"]: row["reason"] for row in result["diagnostics"]}
    assert reasons[rating_mismatch.isin] == (
        "issue rating is 3 notches from target (maximum 2)"
    )
    assert reasons[security_mismatch.isin] == "security type differs from target"
    assert reasons[future.isin] == "observation is after the valuation date"


def test_embedded_option_bonds_are_never_priced():
    target = terms("INE001A01011", embedded_option="callable")
    peers = [
        terms("INE002A01010", date(2030, 12, 4)),
        terms("INE003A01019", date(2032, 12, 4)),
        terms("INE004A01018", date(2031, 12, 4)),
    ]
    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        [observation(peer.isin, 0.08) for peer in peers],
        {item.isin: item for item in [target, *peers]},
    )
    assert result["status"] == "insufficient_data"
    assert result["point_price"] is None
    assert "embedded options" in result["reason"]


def test_rfq_snapshot_yield_is_not_used_without_a_last_trade_date():
    target = terms("INE001A01011")
    comparable_terms = [
        terms("INE002A01010", date(2030, 12, 4)),
        terms("INE003A01019", date(2032, 12, 4)),
        terms("INE004A01018", date(2031, 12, 4)),
    ]
    observations = [
        MarketObservation(
            source="NSE_RFQ_LIVE",
            isin=item.isin,
            security_description="",
            trade_date=None,
            settlement_date=None,
            source_as_of_date=VALUATION_DATE,
            yield_measure="last_trade_yield_annualized",
            weighted_average_yield_decimal=0.08,
        )
        for item in comparable_terms
    ]
    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        {item.isin: item for item in [target, *comparable_terms]},
    )
    assert result["status"] == "insufficient_data"
    assert all(
        row["reason"] == "source and yield-measure pairing is not supported for valuation"
        for row in result["diagnostics"]
    )


def test_cbrics_snapshot_ytm_can_be_used_as_a_dated_peer_observation():
    target = terms("INE001A01011")
    peers = [
        terms("INE002A01010", date(2030, 12, 4)),
        terms("INE003A01019", date(2032, 12, 4)),
        terms("INE004A01018", date(2031, 12, 4)),
    ]
    observations = [
        MarketObservation(
            source="NSE_CBRICS_LIVE",
            isin=peer.isin,
            security_description="Exchange-provided descriptor",
            trade_date=None,
            settlement_date=None,
            source_as_of_date=VALUATION_DATE,
            yield_measure="reported_weighted_average_ytm",
            weighted_average_yield_decimal=yield_value,
        )
        for peer, yield_value in zip(peers, (0.079, 0.080, 0.081))
    ]
    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        {item.isin: item for item in [target, *peers]},
    )
    assert result["status"] == "valued"
    assert result["comparables_used"] == 3
    assert result["comparable_yield"] == 0.080


def test_import_errors_block_valuation_instead_of_silently_using_partial_rows():
    target = terms("INE001A01011")
    result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        [],
        {target.isin: target},
        import_errors=["Row 3: conflicting duplicate"],
    )
    assert result["status"] == "insufficient_data"
    assert result["point_price"] is None
    assert result["reason"] == "market-data import has unresolved row errors"


def test_versioned_reference_resolution_preserves_existing_valuation_price():
    target = terms("INE001A01011")
    peers = [
        terms("INE002A01010", date(2030, 12, 4)),
        terms("INE003A01019", date(2032, 12, 4)),
        terms("INE004A01018", date(2031, 12, 4)),
    ]
    all_terms = [target, *peers]
    terms_rows = [
        {
            "isin": item.isin,
            "issuer": item.issuer,
            "face_value_inr": str(item.face_value_inr),
            "coupon_rate_decimal": str(item.coupon_rate_decimal),
            "coupon_frequency": str(item.coupon_frequency),
            "issue_date": item.issue_date.isoformat(),
            "first_coupon_date": item.first_coupon_date.isoformat(),
            "maturity_date": item.maturity_date.isoformat(),
            "seniority": item.seniority,
            "security_type": item.security_type,
            "coupon_type": item.coupon_type,
            "redemption_type": item.redemption_type,
            "embedded_option": item.embedded_option,
            "terms_effective_from": item.issue_date.isoformat(),
            "terms_effective_to": "",
            "terms_publication_date": item.terms_source_date.isoformat(),
            "terms_source_url": item.terms_source_url,
        }
        for item in all_terms
    ]
    rating_rows = [
        {
            "isin": item.isin,
            "rating_agency": item.rating_agency,
            "credit_rating": item.credit_rating,
            "rating_effective_from": item.rating_date.isoformat(),
            "rating_effective_to": "",
            "rating_publication_date": item.rating_date.isoformat(),
            "rating_source_url": item.rating_source_url,
        }
        for item in all_terms
    ]
    reference_data = import_reference_data(
        _csv_text(VERSIONED_TERMS_COLUMNS, terms_rows),
        _csv_text(VERSIONED_RATINGS_COLUMNS, rating_rows),
    )
    assert reference_data.errors == []
    resolved = resolve_terms_as_of(
        reference_data, VALUATION_DATE, rating_agency="CRISIL"
    )
    observations = [
        observation(peer.isin, yield_value)
        for peer, yield_value in zip(peers, (0.079, 0.080, 0.081))
    ]

    versioned_result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        resolved,
    )
    original_result = value_from_nse_observations(
        target.isin,
        VALUATION_DATE,
        observations,
        {item.isin: item for item in all_terms},
    )
    assert versioned_result["status"] == "valued"
    assert versioned_result["point_price"] == original_result["point_price"]


def test_versioned_reference_rating_must_meet_existing_freshness_limit():
    stale_target = terms("INE001A01011")
    terms_row = {
        "isin": stale_target.isin,
        "issuer": stale_target.issuer,
        "face_value_inr": str(stale_target.face_value_inr),
        "coupon_rate_decimal": str(stale_target.coupon_rate_decimal),
        "coupon_frequency": str(stale_target.coupon_frequency),
        "issue_date": stale_target.issue_date.isoformat(),
        "first_coupon_date": stale_target.first_coupon_date.isoformat(),
        "maturity_date": stale_target.maturity_date.isoformat(),
        "seniority": stale_target.seniority,
        "security_type": stale_target.security_type,
        "coupon_type": stale_target.coupon_type,
        "redemption_type": stale_target.redemption_type,
        "embedded_option": stale_target.embedded_option,
        "terms_effective_from": stale_target.issue_date.isoformat(),
        "terms_effective_to": "",
        "terms_publication_date": stale_target.terms_source_date.isoformat(),
        "terms_source_url": stale_target.terms_source_url,
    }
    rating_row = {
        "isin": stale_target.isin,
        "rating_agency": stale_target.rating_agency,
        "credit_rating": stale_target.credit_rating,
        "rating_effective_from": "2024-01-01",
        "rating_effective_to": "",
        "rating_publication_date": "2024-01-01",
        "rating_source_url": stale_target.rating_source_url,
    }
    reference_data = import_reference_data(
        _csv_text(VERSIONED_TERMS_COLUMNS, [terms_row]),
        _csv_text(VERSIONED_RATINGS_COLUMNS, [rating_row]),
    )
    resolved = resolve_terms_as_of(
        reference_data, VALUATION_DATE, rating_agency="CRISIL"
    )
    result = value_from_nse_observations(
        stale_target.isin,
        VALUATION_DATE,
        [],
        resolved,
    )
    assert result["status"] == "insufficient_data"
    assert "more than 365 days old" in result["reason"]
