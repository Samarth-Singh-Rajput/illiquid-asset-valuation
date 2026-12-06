"""Manual CSV adapters for the NSE corporate-bond reports."""

import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, TextIO, Union


NSE_LIVE_REPORT_URL = (
    "https://www.nseindia.in/market-data/"
    "debt-market-reporting-corporate-bonds-traded-on-exchange"
)
NSE_ARCHIVE_REPORT_URL = "https://www.nseindia.in/report-detail/corp_bond_cbm_stt"
NSE_RFQ_REPORT_URL = (
    "https://www.nseindia.in/market-data/debt-market-request-for-quote-rfq"
)


@dataclass(frozen=True)
class MarketObservation:
    source: str
    isin: str
    security_description: Optional[str]
    trade_date: Optional[date]
    settlement_date: Optional[date]
    source_as_of_date: Optional[date]
    yield_measure: Optional[str] = None
    weighted_average_price: Optional[float] = None
    weighted_average_yield_decimal: Optional[float] = None
    last_trade_price: Optional[float] = None
    last_trade_yield_decimal: Optional[float] = None
    trade_count: Optional[int] = None
    quantity: Optional[float] = None
    nominal_value_inr: Optional[float] = None
    trade_value_inr: Optional[float] = None
    best_bid_price: Optional[float] = None
    best_ask_price: Optional[float] = None
    imported_at_utc: Optional[datetime] = None
    raw_record: Optional[Dict[str, str]] = None


@dataclass(frozen=True)
class ImportDiagnostics:
    source: str
    row_count: int
    observations: List[MarketObservation]
    duplicate_count: int
    errors: List[str]

    @property
    def rejected_count(self) -> int:
        return len(self.errors)


CsvSource = Union[str, Path, bytes, bytearray, TextIO]


def _normalise_header(value: str) -> str:
    value = value.lstrip("\ufeff").replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", value).strip().casefold()


def _read_rows(source: CsvSource) -> tuple:
    if isinstance(source, str) and ("\n" in source or "\r" in source):
        handle = io.StringIO(source, newline="")
        close_handle = True
    elif isinstance(source, (str, Path)):
        handle = open(source, "r", encoding="utf-8-sig", newline="")
        close_handle = True
    elif isinstance(source, (bytes, bytearray)):
        handle = io.StringIO(bytes(source).decode("utf-8-sig"), newline="")
        close_handle = True
    else:
        handle = source
        close_handle = False

    try:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        original_headers = list(reader.fieldnames)
        header_map = {_normalise_header(header): header for header in original_headers}
        rows = list(reader)
        return original_headers, header_map, rows
    finally:
        if close_handle:
            handle.close()


def _column(header_map: Dict[str, str], *aliases: str) -> Optional[str]:
    for alias in aliases:
        found = header_map.get(_normalise_header(alias))
        if found is not None:
            return found
    return None


def _require_columns(header_map: Dict[str, str], fields: Dict[str, tuple]) -> Dict[str, str]:
    columns = {}
    missing = []
    for field, aliases in fields.items():
        column = _column(header_map, *aliases)
        if column is None:
            missing.append(aliases[0])
        else:
            columns[field] = column
    if missing:
        raise ValueError("CSV is missing required columns: " + ", ".join(missing))
    return columns


def _raw_record(row: Dict[str, Optional[str]]) -> Dict[str, str]:
    return {
        str(key): (value or "").strip()
        for key, value in row.items()
        if key is not None
    }


def _parse_number(value: Optional[str], field: str, required: bool = False) -> Optional[float]:
    text = (value or "").strip().replace(",", "").replace("₹", "").replace("%", "")
    if not text:
        if required:
            raise ValueError(f"{field} is missing")
        return None
    try:
        number = float(text)
    except ValueError as error:
        raise ValueError(f"{field} is not numeric: {value!r}") from error
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite")
    return number


def _parse_yield_percent(value: Optional[str], field: str, required: bool = False) -> Optional[float]:
    percent = _parse_number(value, field, required=required)
    if percent is None:
        return None
    decimal_yield = percent / 100.0
    if decimal_yield <= -1.0:
        raise ValueError(f"{field} must be greater than -100 percent")
    return decimal_yield


def _parse_date(value: Optional[str], field: str, required: bool = False) -> Optional[date]:
    text = (value or "").strip()
    if not text:
        if required:
            raise ValueError(f"{field} is missing")
        return None
    for pattern in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"{field} has an unsupported date: {value!r}")


def _parse_isin(value: Optional[str]) -> str:
    isin = (value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        raise ValueError(f"ISIN is invalid: {value!r}")
    return isin


def _optional_row_number(row, column, field, scale=1.0):
    if column is None:
        return None
    value = _parse_number(row.get(column), field)
    return None if value is None else value * scale


def _signature(observation: MarketObservation) -> tuple:
    return (
        observation.isin,
        observation.security_description,
        observation.trade_date,
        observation.settlement_date,
        observation.source_as_of_date,
        observation.weighted_average_price,
        observation.weighted_average_yield_decimal,
        observation.last_trade_price,
        observation.last_trade_yield_decimal,
        observation.trade_count,
        observation.quantity,
        observation.nominal_value_inr,
        observation.trade_value_inr,
        observation.best_bid_price,
        observation.best_ask_price,
    )


def _finish_import(
    source_name: str,
    original_headers: List[str],
    rows: Iterable[Dict[str, Optional[str]]],
    convert_row,
    dedup_key,
) -> ImportDiagnostics:
    accepted = []
    errors = []
    seen = {}
    duplicates = 0
    row_count = 0
    imported_at = datetime.now(timezone.utc)

    for line_number, row in enumerate(rows, start=2):
        if not any((value or "").strip() for value in row.values() if value is not None):
            continue
        row_count += 1
        try:
            if None in row and any((value or "").strip() for value in row[None] or []):
                raise ValueError("row contains more fields than the CSV header")
            observation = convert_row(row, imported_at)
            key = dedup_key(observation)
            previous = seen.get(key)
            if previous is not None:
                if _signature(previous) == _signature(observation):
                    duplicates += 1
                else:
                    errors.append(
                        f"Row {line_number}: conflicting duplicate for "
                        f"{observation.isin}; resolve before valuation"
                    )
                continue
            seen[key] = observation
            accepted.append(observation)
        except (TypeError, ValueError) as error:
            errors.append(f"Row {line_number}: {error}")

    return ImportDiagnostics(
        source=source_name,
        row_count=row_count,
        observations=accepted,
        duplicate_count=duplicates,
        errors=errors,
    )


def import_nse_archive_csv(source: CsvSource) -> ImportDiagnostics:
    """Import NSE CBM clearing/settlement archive rows without inventing fields."""
    original_headers, header_map, rows = _read_rows(source)
    columns = _require_columns(
        header_map,
        {
            "isin": ("ISIN",),
            "description": ("Descriptor",),
            "settlement_date": ("Settlement Date",),
            "trade_date": ("Trade Date",),
            "quantity": ("Quantity",),
            "nominal_value": ("Nominal Value",),
            "price": ("Weighted Average Price (Rs.)",),
            "yield": ("Weighted Average Yield (%)",),
        },
    )

    def convert(row, imported_at):
        return MarketObservation(
            source="NSE_CBM_LISTED_MANDATORY_ARCHIVE",
            isin=_parse_isin(row.get(columns["isin"])),
            security_description=(row.get(columns["description"]) or "").strip() or None,
            trade_date=_parse_date(row.get(columns["trade_date"]), "Trade Date", required=True),
            settlement_date=_parse_date(
                row.get(columns["settlement_date"]), "Settlement Date", required=True
            ),
            source_as_of_date=None,
            yield_measure="reported_weighted_average_yield",
            weighted_average_price=_parse_number(
                row.get(columns["price"]), "Weighted Average Price", required=True
            ),
            weighted_average_yield_decimal=_parse_yield_percent(
                row.get(columns["yield"]), "Weighted Average Yield", required=True
            ),
            quantity=_parse_number(row.get(columns["quantity"]), "Quantity", required=True),
            nominal_value_inr=_parse_number(
                row.get(columns["nominal_value"]), "Nominal Value", required=True
            ),
            imported_at_utc=imported_at,
            raw_record=_raw_record(row),
        )

    return _finish_import(
        "NSE CBM listed-mandatory archive",
        original_headers,
        rows,
        convert,
        lambda item: (item.isin, item.trade_date, item.settlement_date),
    )


def import_nse_cbrics_csv(
    source: CsvSource, snapshot_as_of: date
) -> ImportDiagnostics:
    """Import NSE CBRICS CSV; the caller must supply its visible snapshot date."""
    if not isinstance(snapshot_as_of, date):
        raise ValueError("snapshot_as_of must be a date visible on the NSE report")
    original_headers, header_map, rows = _read_rows(source)
    columns = _require_columns(
        header_map,
        {
            "isin": ("ISIN",),
            "description": ("Descriptor",),
            "price": ("Weighted Average Price",),
            "last_price": ("Last Trade Price",),
            "yield": ("Weighted Average Yield (YTM) (%)", "Weighted Average Yield"),
            "last_yield": ("Last Trade Yield (Annualized) (%)",),
            "trade_value": ("Value (₹ Crores)", "Value"),
            "trade_count": ("No. of Trades", "Number of Trades"),
        },
    )

    def convert(row, imported_at):
        trade_count_value = _parse_number(row.get(columns["trade_count"]), "No. of Trades")
        if trade_count_value is not None and not trade_count_value.is_integer():
            raise ValueError("No. of Trades must be a whole number")
        return MarketObservation(
            source="NSE_CBRICS_LIVE",
            isin=_parse_isin(row.get(columns["isin"])),
            security_description=(row.get(columns["description"]) or "").strip() or None,
            trade_date=None,
            settlement_date=None,
            source_as_of_date=snapshot_as_of,
            yield_measure="reported_weighted_average_ytm",
            weighted_average_price=_parse_number(
                row.get(columns["price"]), "Weighted Average Price", required=True
            ),
            weighted_average_yield_decimal=_parse_yield_percent(
                row.get(columns["yield"]), "Weighted Average Yield", required=True
            ),
            last_trade_price=_parse_number(row.get(columns["last_price"]), "Last Trade Price"),
            last_trade_yield_decimal=_parse_yield_percent(
                row.get(columns["last_yield"]), "Last Trade Yield"
            ),
            trade_count=None if trade_count_value is None else int(trade_count_value),
            trade_value_inr=_optional_row_number(
                row, columns["trade_value"], "Value (₹ Crores)", scale=10_000_000.0
            ),
            imported_at_utc=imported_at,
            raw_record=_raw_record(row),
        )

    return _finish_import(
        "NSE CBRICS live snapshot",
        original_headers,
        rows,
        convert,
        lambda item: (item.isin, item.source_as_of_date),
    )


def import_nse_rfq_csv(
    source: CsvSource, snapshot_as_of: date
) -> ImportDiagnostics:
    """Import NSE RFQ market-watch CSV; trade date is not inferred from snapshot date."""
    if not isinstance(snapshot_as_of, date):
        raise ValueError("snapshot_as_of must be a date visible on the NSE report")
    original_headers, header_map, rows = _read_rows(source)
    columns = _require_columns(
        header_map,
        {
            "isin": ("ISIN",),
            "description": ("Description", "Descriptor"),
            "bid": ("Best Bid",),
            "ask": ("Best Ask",),
            "last_yield": ("LTY", "Last Trade Yield"),
            "last_price": ("LTP", "Last Trade Price"),
        },
    )

    def convert(row, imported_at):
        bid = _parse_number(row.get(columns["bid"]), "Best Bid")
        ask = _parse_number(row.get(columns["ask"]), "Best Ask")
        if bid is not None and bid < 0:
            raise ValueError("Best Bid cannot be negative")
        if ask is not None and ask < 0:
            raise ValueError("Best Ask cannot be negative")
        if bid is not None and ask is not None and ask < bid:
            raise ValueError("Best Ask cannot be below Best Bid")
        return MarketObservation(
            source="NSE_RFQ_LIVE",
            isin=_parse_isin(row.get(columns["isin"])),
            security_description=(row.get(columns["description"]) or "").strip() or None,
            trade_date=None,
            settlement_date=None,
            source_as_of_date=snapshot_as_of,
            yield_measure="last_trade_yield_annualized",
            last_trade_price=_parse_number(row.get(columns["last_price"]), "LTP"),
            last_trade_yield_decimal=_parse_yield_percent(
                row.get(columns["last_yield"]), "LTY"
            ),
            best_bid_price=bid,
            best_ask_price=ask,
            imported_at_utc=imported_at,
            raw_record=_raw_record(row),
        )

    return _finish_import(
        "NSE RFQ snapshot",
        original_headers,
        rows,
        convert,
        lambda item: (item.isin, item.source_as_of_date),
    )
