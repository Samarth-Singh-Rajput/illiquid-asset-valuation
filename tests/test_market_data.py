from datetime import date

from src.market_data import import_nse_archive_csv, import_nse_cbrics_csv, import_nse_rfq_csv


def test_imports_nse_archive_with_real_header_and_indian_number_format():
    csv_text = (
        "\ufeff\"Settlement Date \",\"ISIN \",\"Descriptor \",\"Trade Date \","
        "\"Quantity \",\"Nominal Value \",\"Weighted Average Price (Rs.)\","
        "\"Weighted Average Yield (%)\"\n"
        "\"03-Dec-2026\",\"INE476A08225\",\"CANARA BANK SR II\","
        "\"01-Dec-2026\",\"8\",\"8,00,00,000\",\"100.07\",\"8.32\"\n"
    )
    result = import_nse_archive_csv(csv_text.encode("utf-8"))
    assert result.row_count == 1
    assert result.rejected_count == 0
    assert result.source == "NSE CBM listed-mandatory archive"
    row = result.observations[0]
    assert row.source == "NSE_CBM_LISTED_MANDATORY_ARCHIVE"
    assert row.trade_date == date(2026, 12, 1)
    assert row.settlement_date == date(2026, 12, 3)
    assert row.source_as_of_date is None
    assert row.weighted_average_yield_decimal == 0.0832
    assert row.nominal_value_inr == 80_000_000
    assert row.raw_record["Nominal Value "] == "8,00,00,000"


def test_archive_import_deduplicates_identical_records_and_reports_conflicts():
    header = (
        "Settlement Date,ISIN,Descriptor,Trade Date,Quantity,Nominal Value,"
        "Weighted Average Price (Rs.),Weighted Average Yield (%)\n"
    )
    row = (
        "03-Dec-2026,INE476A08225,CANARA BANK SR II,01-Dec-2026,8,"
        "80000000,100.07,8.32\n"
    )
    identical = import_nse_archive_csv(header + row + row)
    assert len(identical.observations) == 1
    assert identical.duplicate_count == 1
    assert identical.errors == []

    conflict = import_nse_archive_csv(
        header + row + row.replace("100.07", "100.08")
    )
    assert len(conflict.observations) == 1
    assert conflict.duplicate_count == 0
    assert "conflicting duplicate" in conflict.errors[0]


def test_archive_import_reports_invalid_yield_and_isin():
    data = (
        "Settlement Date,ISIN,Descriptor,Trade Date,Quantity,Nominal Value,"
        "Weighted Average Price (Rs.),Weighted Average Yield (%)\n"
        "03-Dec-2026,NOT-AN-ISIN,Bad row,01-Dec-2026,8,80000000,100.07,8.32\n"
        "03-Dec-2026,INE476A08225,Bad yield,01-Dec-2026,8,80000000,100.07,NaN\n"
    )
    result = import_nse_archive_csv(data)
    assert not result.observations
    assert result.rejected_count == 2
    assert "ISIN is invalid" in result.errors[0]
    assert "must be finite" in result.errors[1]


def test_cbrics_snapshot_requires_and_preserves_explicit_as_of_date():
    data = (
        '"ISIN \n","DESCRIPTOR \n","WEIGHTED AVERAGE PRICE \n",'
        '"LAST TRADE PRICE \n","WEIGHTED  AVERAGE YIELD \n(YTM) (%)",'
        '"LAST  TRADE YIELD  \n(Annualized) (%)","VALUE \n (₹ Crores)",'
        '"NO. OF TRADES \n"\n'
        "INE556F08LG1,SIDBI bond,97.1847,97.1836,8.3998,8.4000,550.00,7\n"
    )
    result = import_nse_cbrics_csv(data, date(2026, 12, 4))
    assert result.source == "NSE CBRICS live snapshot"
    row = result.observations[0]
    assert row.source == "NSE_CBRICS_LIVE"
    assert row.trade_date is None
    assert row.source_as_of_date == date(2026, 12, 4)
    assert row.weighted_average_yield_decimal == 0.083998
    assert row.yield_measure == "reported_weighted_average_ytm"
    assert row.last_trade_yield_decimal == 0.084
    assert row.trade_count == 7
    assert row.trade_value_inr == 5_500_000_000


def test_rfq_import_keeps_missing_quotes_missing_and_rejects_crossed_market():
    data = (
        "ISIN,Description,Best Bid,Best Ask,LTY,LTP\n"
        "INE476A08225,Canara bond,,,8.32,100.07\n"
        "INE556F08LG1,SIDBI bond,100.5,100.2,8.4,97.2\n"
    )
    result = import_nse_rfq_csv(data, date(2026, 12, 4))
    assert len(result.observations) == 1
    assert result.observations[0].best_bid_price is None
    assert result.observations[0].best_ask_price is None
    assert "Best Ask cannot be below Best Bid" in result.errors[0]
