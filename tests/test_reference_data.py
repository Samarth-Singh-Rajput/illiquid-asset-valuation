import csv
import io
from datetime import date

from src.reference_data import (
    RATINGS_COLUMNS,
    TERMS_COLUMNS,
    import_reference_data,
)


TERMS_SOURCE = "https://exchange.example/issue-terms.pdf"
RATING_SOURCE = "https://agency.example/issue-rating.pdf"


def _csv_text(columns, records):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(records)
    return output.getvalue()


def _terms_row(
    isin="INE001A01011",
    effective_from="2020-01-01",
    effective_to="",
    publication_date="2019-12-01",
    coupon="0.07",
):
    return {
        "isin": isin,
        "issuer": "Test Issuer",
        "face_value_inr": "1000",
        "coupon_rate_decimal": coupon,
        "coupon_frequency": "2",
        "issue_date": "2020-01-01",
        "first_coupon_date": "2020-07-01",
        "maturity_date": "2030-01-01",
        "seniority": "senior",
        "security_type": "secured",
        "coupon_type": "fixed_level",
        "redemption_type": "bullet",
        "embedded_option": "none",
        "terms_effective_from": effective_from,
        "terms_effective_to": effective_to,
        "terms_publication_date": publication_date,
        "terms_source_url": TERMS_SOURCE,
    }


def _rating_row(
    isin="INE001A01011",
    agency="CRISIL",
    rating="BBB",
    effective_from="2020-01-01",
    effective_to="",
    publication_date="2019-12-01",
):
    return {
        "isin": isin,
        "rating_agency": agency,
        "credit_rating": rating,
        "rating_effective_from": effective_from,
        "rating_effective_to": effective_to,
        "rating_publication_date": publication_date,
        "rating_source_url": RATING_SOURCE,
    }


def _import(terms_rows, rating_rows):
    return import_reference_data(
        _csv_text(TERMS_COLUMNS, terms_rows),
        _csv_text(RATINGS_COLUMNS, rating_rows),
    )


def test_reference_records_resolve_by_exact_isin_date_and_agency():
    data = _import(
        [_terms_row()],
        [
            _rating_row(agency="CRISIL", rating="BBB"),
            _rating_row(agency="CARE", rating="A"),
        ],
    )
    assert data.errors == []
    assert data.rating_agencies_for(" ine001a01011 ", date(2024, 1, 1)) == [
        "CARE",
        "CRISIL",
    ]
    resolved = data.resolve(date(2024, 1, 1), "CRISIL")
    assert resolved["INE001A01011"].rating.credit_rating == "BBB"
    assert resolved["INE001A01011"].terms.coupon_rate_decimal == 0.07
    assert data.resolve(date(2024, 1, 1), "CRISIL").get("INE001A01010") is None


def test_missing_rating_is_diagnosed_instead_of_filled_from_description():
    data = _import([_terms_row()], [])
    assert data.resolve(date(2024, 1, 1), "CRISIL") == {}
    assert "no issue rating" in data.reasons_for(
        date(2024, 1, 1), "CRISIL"
    )["INE001A01011"]


def test_missing_isin_does_not_match_another_reference_record():
    data = _import([_terms_row()], [_rating_row()])
    resolved = data.resolve(date(2024, 1, 1), "CRISIL")
    assert "INE001A01010" not in resolved


def test_identical_duplicate_reference_rows_are_counted_and_deduplicated():
    row = _terms_row()
    data = _import([row, row], [_rating_row()])
    assert data.duplicate_count == 1
    assert data.errors == []
    assert len(data.terms_records) == 1


def test_conflicting_duplicate_reference_rows_are_reported():
    data = _import(
        [_terms_row(), _terms_row(coupon="0.08")],
        [_rating_row()],
    )
    assert data.duplicate_count == 0
    assert any("conflicting duplicate version" in error for error in data.errors)


def test_overlapping_terms_versions_are_rejected():
    data = _import(
        [
            _terms_row(effective_from="2020-01-01", effective_to="2025-01-01"),
            _terms_row(effective_from="2024-12-01", effective_to=""),
        ],
        [_rating_row()],
    )
    assert any("overlapping effective intervals" in error for error in data.errors)


def test_overlapping_rating_versions_for_same_agency_are_rejected():
    data = _import(
        [_terms_row()],
        [
            _rating_row(effective_from="2020-01-01", effective_to="2025-01-01"),
            _rating_row(
                effective_from="2024-12-01",
                effective_to="",
                rating="A",
            ),
        ],
    )
    assert any("overlapping effective intervals" in error for error in data.errors)


def test_effective_interval_end_is_exclusive_and_new_version_is_selected():
    data = _import(
        [
            _terms_row(effective_from="2020-01-01", effective_to="2024-01-01"),
            _terms_row(
                effective_from="2024-01-01",
                effective_to="",
                publication_date="2024-01-01",
                coupon="0.08",
            ),
        ],
        [
            _rating_row(effective_from="2020-01-01", effective_to="2024-01-01"),
            _rating_row(
                effective_from="2024-01-01",
                effective_to="",
                publication_date="2024-01-01",
                rating="A",
            ),
        ],
    )
    before_boundary = data.resolve(date(2023, 12, 31), "CRISIL")
    on_boundary = data.resolve(date(2024, 1, 1), "CRISIL")
    assert before_boundary["INE001A01011"].rating.credit_rating == "BBB"
    assert on_boundary["INE001A01011"].rating.credit_rating == "A"
    assert on_boundary["INE001A01011"].terms.coupon_rate_decimal == 0.08


def test_records_published_after_valuation_date_are_not_selected():
    data = _import(
        [_terms_row(publication_date="2025-01-01")],
        [_rating_row(publication_date="2025-01-01")],
    )
    assert data.resolve(date(2024, 12, 31), "CRISIL") == {}
    reasons = data.reasons_for(date(2024, 12, 31), "CRISIL")
    assert "published" in reasons["INE001A01011"]


def test_invalid_dates_and_numeric_terms_are_reported():
    bad_date = _terms_row()
    bad_date["terms_effective_from"] = "01-01-2020"
    date_result = _import([bad_date], [_rating_row()])
    assert any("YYYY-MM-DD" in error for error in date_result.errors)
    assert len(date_result.terms_records) == 0

    bad_number = _terms_row()
    bad_number["face_value_inr"] = "NaN"
    number_result = _import([bad_number], [_rating_row()])
    assert any("finite and positive" in error for error in number_result.errors)
    assert len(number_result.terms_records) == 0
