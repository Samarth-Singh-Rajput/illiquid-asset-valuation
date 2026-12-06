import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Union


TERMS_COLUMNS = (
    "isin",
    "issuer",
    "face_value_inr",
    "coupon_rate_decimal",
    "coupon_frequency",
    "issue_date",
    "first_coupon_date",
    "maturity_date",
    "seniority",
    "security_type",
    "coupon_type",
    "redemption_type",
    "embedded_option",
    "terms_effective_from",
    "terms_effective_to",
    "terms_publication_date",
    "terms_source_url",
)
RATINGS_COLUMNS = (
    "isin",
    "rating_agency",
    "credit_rating",
    "rating_effective_from",
    "rating_effective_to",
    "rating_publication_date",
    "rating_source_url",
)

ReferenceCsvSource = Union[str, Path, bytes, bytearray]


@dataclass(frozen=True)
class BondTermsRecord:
    isin: str
    issuer: str
    face_value_inr: float
    coupon_rate_decimal: float
    coupon_frequency: int
    issue_date: date
    first_coupon_date: date
    maturity_date: date
    seniority: str
    security_type: str
    coupon_type: str
    redemption_type: str
    embedded_option: str
    effective_from: date
    effective_to: Optional[date]
    publication_date: date
    source_url: str

    def active_on(self, as_of_date: date) -> bool:
        return (
            self.effective_from <= as_of_date
            and (self.effective_to is None or as_of_date < self.effective_to)
            and self.publication_date <= as_of_date
        )


@dataclass(frozen=True)
class BondRatingRecord:
    isin: str
    rating_agency: str
    credit_rating: str
    effective_from: date
    effective_to: Optional[date]
    publication_date: date
    source_url: str

    def active_on(self, as_of_date: date) -> bool:
        return (
            self.effective_from <= as_of_date
            and (self.effective_to is None or as_of_date < self.effective_to)
            and self.publication_date <= as_of_date
        )


@dataclass(frozen=True)
class ResolvedBondReference:
    terms: BondTermsRecord
    rating: BondRatingRecord


@dataclass(frozen=True)
class ReferenceDataImport:
    terms_row_count: int
    rating_row_count: int
    terms_records: List[BondTermsRecord]
    rating_records: List[BondRatingRecord]
    duplicate_count: int
    errors: List[str]

    def rating_agencies_for(self, isin: str, as_of_date: date) -> List[str]:
        normalized_isin = _normalize_isin(isin)
        active_terms = [
            record
            for record in self.terms_records
            if record.isin == normalized_isin and record.active_on(as_of_date)
        ]
        if len(active_terms) != 1:
            return []
        agencies = {
            record.rating_agency
            for record in self.rating_records
            if record.isin == normalized_isin and record.active_on(as_of_date)
        }
        return sorted(agencies, key=str.casefold)

    def reasons_for(
        self, as_of_date: date, rating_agency: Optional[str] = None
    ) -> Dict[str, str]:
        """Explain why an ISIN cannot be resolved for a given as-of date."""
        agency_key = rating_agency.casefold() if rating_agency else None
        isins = {
            record.isin for record in self.terms_records
        } | {
            record.isin for record in self.rating_records
        }
        reasons = {}
        for isin in isins:
            terms = [
                record
                for record in self.terms_records
                if record.isin == isin and record.active_on(as_of_date)
            ]
            if not terms:
                reasons[isin] = (
                    "no bond-terms version is both effective and published "
                    "as of the valuation date"
                )
                continue
            if len(terms) > 1:
                reasons[isin] = "multiple bond-terms versions are active as of the valuation date"
                continue

            ratings = [
                record
                for record in self.rating_records
                if record.isin == isin
                and record.active_on(as_of_date)
                and (
                    agency_key is None
                    or record.rating_agency.casefold() == agency_key
                )
            ]
            if not ratings:
                reasons[isin] = (
                    "no issue rating from the selected agency is both effective and "
                    "published as of the valuation date"
                )
            elif len(ratings) > 1:
                reasons[isin] = (
                    "multiple issue-rating versions from the selected agency are active "
                    "as of the valuation date"
                )
        return reasons

    def resolve(
        self, as_of_date: date, rating_agency: Optional[str] = None
    ) -> Dict[str, ResolvedBondReference]:
        """Resolve only unique, published, effective records as of the requested date."""
        active_terms: Dict[str, List[BondTermsRecord]] = {}
        active_ratings: Dict[str, List[BondRatingRecord]] = {}
        agency_key = rating_agency.casefold() if rating_agency else None

        for record in self.terms_records:
            if record.active_on(as_of_date):
                active_terms.setdefault(record.isin, []).append(record)
        for record in self.rating_records:
            if not record.active_on(as_of_date):
                continue
            if agency_key and record.rating_agency.casefold() != agency_key:
                continue
            active_ratings.setdefault(record.isin, []).append(record)

        resolved = {}
        for isin, term_versions in active_terms.items():
            rating_versions = active_ratings.get(isin, [])
            if len(term_versions) != 1 or len(rating_versions) != 1:
                continue
            resolved[isin] = ResolvedBondReference(
                terms=term_versions[0],
                rating=rating_versions[0],
            )
        return resolved


def _normalize_header(value: str) -> str:
    return re.sub(
        r"\s+",
        "_",
        value.strip().lstrip("\ufeff").casefold(),
    )


def _normalize_isin(value: str) -> str:
    isin = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        raise ValueError(f"invalid ISIN: {value!r}")
    return isin


def _read_rows(source: ReferenceCsvSource, table: str) -> tuple:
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
        raise TypeError(f"{table} CSV must be bytes, CSV text, or a file path")

    try:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{table} CSV has no header row")
        header_map = {}
        for header in reader.fieldnames:
            normalized = _normalize_header(header)
            if normalized in header_map:
                raise ValueError(
                    f"{table} CSV has duplicate normalized column {normalized!r}"
                )
            header_map[normalized] = header
        missing = [column for column in _required_columns(table) if column not in header_map]
        if missing:
            raise ValueError(
                f"{table} CSV is missing required columns: " + ", ".join(missing)
            )
        return header_map, list(reader)
    finally:
        if close_handle:
            handle.close()


def _required_columns(table: str) -> tuple:
    return TERMS_COLUMNS if table == "terms" else RATINGS_COLUMNS


def _required_text(row: dict, header_map: dict, key: str) -> str:
    value = (row.get(header_map[key]) or "").strip()
    if not value:
        raise ValueError(f"{key} is missing")
    return value


def _parse_date(value: str, field: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{field} must use YYYY-MM-DD format")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field} must use YYYY-MM-DD format") from error


def _parse_optional_date(value: Optional[str], field: str) -> Optional[date]:
    text = (value or "").strip()
    return _parse_date(text, field) if text else None


def _parse_number(value: str, field: str, allow_zero: bool = False) -> float:
    try:
        number = float(value)
    except ValueError as error:
        raise ValueError(f"{field} must be numeric") from error
    if not math.isfinite(number) or number < 0 or (number == 0 and not allow_zero):
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{field} must be finite and {qualifier}")
    return number


def _parse_terms_row(row: dict, header_map: dict) -> BondTermsRecord:
    isin = _normalize_isin(_required_text(row, header_map, "isin"))
    face_value = _parse_number(
        _required_text(row, header_map, "face_value_inr"), "face_value_inr"
    )
    coupon_rate = _parse_number(
        _required_text(row, header_map, "coupon_rate_decimal"),
        "coupon_rate_decimal",
        allow_zero=True,
    )
    frequency_text = _required_text(row, header_map, "coupon_frequency")
    try:
        frequency = int(frequency_text)
    except ValueError as error:
        raise ValueError("coupon_frequency must be a whole number") from error
    if frequency not in (1, 2, 4, 12):
        raise ValueError("coupon_frequency must be 1, 2, 4, or 12")

    effective_from = _parse_date(
        _required_text(row, header_map, "terms_effective_from"),
        "terms_effective_from",
    )
    effective_to = _parse_optional_date(
        row.get(header_map["terms_effective_to"]), "terms_effective_to"
    )
    if effective_to is not None and effective_to <= effective_from:
        raise ValueError("terms_effective_to must be after terms_effective_from")

    source_url = _required_text(row, header_map, "terms_source_url")
    if not source_url.startswith("https://"):
        raise ValueError("terms_source_url must be an HTTPS source reference")

    issue_date = _parse_date(
        _required_text(row, header_map, "issue_date"), "issue_date"
    )
    first_coupon_date = _parse_date(
        _required_text(row, header_map, "first_coupon_date"), "first_coupon_date"
    )
    maturity_date = _parse_date(
        _required_text(row, header_map, "maturity_date"), "maturity_date"
    )
    if maturity_date <= issue_date:
        raise ValueError("maturity_date must be after issue_date")
    if first_coupon_date <= issue_date or first_coupon_date > maturity_date:
        raise ValueError("first_coupon_date must be after issue_date and not after maturity")

    return BondTermsRecord(
        isin=isin,
        issuer=_required_text(row, header_map, "issuer"),
        face_value_inr=face_value,
        coupon_rate_decimal=coupon_rate,
        coupon_frequency=frequency,
        issue_date=issue_date,
        first_coupon_date=first_coupon_date,
        maturity_date=maturity_date,
        seniority=_required_text(row, header_map, "seniority").casefold(),
        security_type=_required_text(row, header_map, "security_type").casefold(),
        coupon_type=_required_text(row, header_map, "coupon_type").casefold(),
        redemption_type=_required_text(row, header_map, "redemption_type").casefold(),
        embedded_option=_required_text(row, header_map, "embedded_option").casefold(),
        effective_from=effective_from,
        effective_to=effective_to,
        publication_date=_parse_date(
            _required_text(row, header_map, "terms_publication_date"),
            "terms_publication_date",
        ),
        source_url=source_url,
    )


def _parse_rating_row(row: dict, header_map: dict) -> BondRatingRecord:
    isin = _normalize_isin(_required_text(row, header_map, "isin"))
    effective_from = _parse_date(
        _required_text(row, header_map, "rating_effective_from"),
        "rating_effective_from",
    )
    effective_to = _parse_optional_date(
        row.get(header_map["rating_effective_to"]), "rating_effective_to"
    )
    if effective_to is not None and effective_to <= effective_from:
        raise ValueError("rating_effective_to must be after rating_effective_from")
    source_url = _required_text(row, header_map, "rating_source_url")
    if not source_url.startswith("https://"):
        raise ValueError("rating_source_url must be an HTTPS source reference")
    return BondRatingRecord(
        isin=isin,
        rating_agency=_required_text(row, header_map, "rating_agency"),
        credit_rating=_required_text(row, header_map, "credit_rating").upper(),
        effective_from=effective_from,
        effective_to=effective_to,
        publication_date=_parse_date(
            _required_text(row, header_map, "rating_publication_date"),
            "rating_publication_date",
        ),
        source_url=source_url,
    )


def _validate_non_overlapping(records: list, table: str, errors: list) -> None:
    groups = {}
    for record in records:
        key = (record.isin, record.rating_agency.casefold()) if table == "ratings" else record.isin
        groups.setdefault(key, []).append(record)
    for key, group in groups.items():
        ordered = sorted(group, key=lambda record: record.effective_from)
        max_end = ordered[0].effective_to if ordered else None
        for current in ordered[1:]:
            if max_end is None or current.effective_from < max_end:
                errors.append(f"{table}: overlapping effective intervals for {key}")
            if max_end is not None and (
                current.effective_to is None or current.effective_to > max_end
            ):
                max_end = current.effective_to


def import_reference_data(
    terms_source: ReferenceCsvSource,
    ratings_source: ReferenceCsvSource,
) -> ReferenceDataImport:
    """Load versioned terms and issue ratings with explicit validity and publication dates."""
    terms_header, terms_rows = _read_rows(terms_source, "terms")
    ratings_header, ratings_rows = _read_rows(ratings_source, "ratings")
    errors = []
    duplicate_count = 0
    terms_records = []
    rating_records = []
    terms_seen = {}
    ratings_seen = {}
    terms_row_count = 0
    rating_row_count = 0

    for line_number, row in enumerate(terms_rows, start=2):
        if not any(
            (value or "").strip()
            for key, value in row.items()
            if key is not None and value is not None
        ):
            continue
        terms_row_count += 1
        try:
            if None in row and any((value or "").strip() for value in row[None] or []):
                raise ValueError("row contains more fields than the CSV header")
            record = _parse_terms_row(row, terms_header)
            key = (record.isin, record.effective_from, record.effective_to)
            previous = terms_seen.get(key)
            if previous is not None:
                if previous == record:
                    duplicate_count += 1
                else:
                    errors.append(
                        f"terms row {line_number}: conflicting duplicate version for {record.isin}"
                    )
                continue
            terms_seen[key] = record
            terms_records.append(record)
        except (TypeError, ValueError) as error:
            errors.append(f"terms row {line_number}: {error}")

    for line_number, row in enumerate(ratings_rows, start=2):
        if not any(
            (value or "").strip()
            for key, value in row.items()
            if key is not None and value is not None
        ):
            continue
        rating_row_count += 1
        try:
            if None in row and any((value or "").strip() for value in row[None] or []):
                raise ValueError("row contains more fields than the CSV header")
            record = _parse_rating_row(row, ratings_header)
            key = (
                record.isin,
                record.rating_agency.casefold(),
                record.effective_from,
                record.effective_to,
            )
            previous = ratings_seen.get(key)
            if previous is not None:
                if previous == record:
                    duplicate_count += 1
                else:
                    errors.append(
                        f"ratings row {line_number}: conflicting duplicate version for "
                        f"{record.isin}/{record.rating_agency}"
                    )
                continue
            ratings_seen[key] = record
            rating_records.append(record)
        except (TypeError, ValueError) as error:
            errors.append(f"ratings row {line_number}: {error}")

    _validate_non_overlapping(terms_records, "terms", errors)
    _validate_non_overlapping(rating_records, "ratings", errors)
    return ReferenceDataImport(
        terms_row_count=terms_row_count,
        rating_row_count=rating_row_count,
        terms_records=terms_records,
        rating_records=rating_records,
        duplicate_count=duplicate_count,
        errors=errors,
    )
