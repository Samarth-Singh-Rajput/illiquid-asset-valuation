import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from .data_loader import load_comparables, load_target
from .market_data import (
    NSE_ARCHIVE_REPORT_URL,
    NSE_LIVE_REPORT_URL,
    NSE_RFQ_REPORT_URL,
    import_nse_archive_csv,
    import_nse_cbrics_csv,
    import_nse_rfq_csv,
)
from .pricing_engine import price_bond
from .reporting import valuation_report
from .real_valuation import resolve_terms_as_of, value_from_nse_observations
from .reference_data import import_reference_data
from .uncertainty import bootstrap_prices


def run(target_path: str, comparables_path: str, simulations: int = 2000) -> dict:
    target = load_target(target_path)
    comparables = load_comparables(comparables_path)
    result = price_bond(target, comparables)
    uncertainty = bootstrap_prices(target, comparables, simulations=simulations)
    result["uncertainty"] = uncertainty
    return result


def cli() -> None:
    parser = argparse.ArgumentParser(description="Illiquid fixed-income valuation engine")
    parser.add_argument("--target", default="data/target_bond.json")
    parser.add_argument("--comparables", default="data/sample_bonds.csv")
    parser.add_argument("--simulations", type=int, default=2000)
    args = parser.parse_args()
    result = run(args.target, args.comparables, args.simulations)
    print(valuation_report(result))


def streamlit_app() -> None:
    import streamlit as st

    st.set_page_config(page_title="Illiquid Bond Valuation", layout="wide")
    st.title("Illiquid Fixed-Income Valuation")
    valuation_tab, market_data_tab = st.tabs(["Demo valuation", "Import NSE CSV"])

    with valuation_tab:
        target_file = st.sidebar.file_uploader("Target bond JSON", type=["json"])
        comparable_file = st.sidebar.file_uploader("Comparable bonds CSV", type=["csv"])
        if target_file and comparable_file:
            target_path = Path("/tmp/yubi_target.json")
            comparable_path = Path("/tmp/yubi_comparables.csv")
            target_path.write_bytes(target_file.getvalue())
            comparable_path.write_bytes(comparable_file.getvalue())
            try:
                result = run(str(target_path), str(comparable_path))
                st.metric("Estimated clean price", f"{result['point_price']:.4f}")
                yield_col, liquidity_col, valuation_col = st.columns(3)
                yield_col.metric(
                    "Comparable yield",
                    f"{result['comparable_yield']:.4%}",
                )
                liquidity_col.metric(
                    "Liquidity adjustment used",
                    f"{result['liquidity_adjustment'] * 10000:.1f} bps",
                )
                valuation_col.metric(
                    "Final valuation yield",
                    f"{result['valuation_yield']:.4%}",
                )
                liquidity_diagnostics = result["liquidity_diagnostics"]
                st.caption(
                    f"Liquidity status: {result['liquidity_adjustment_status']} · "
                    f"Valid spreads: {liquidity_diagnostics['valid_spread_count']} · "
                    f"Median: {liquidity_diagnostics['median_spread_bps']} bps · "
                    f"{result['liquidity_note']}"
                )
                interval = result["uncertainty"]
                if interval["status"] == "estimated":
                    st.metric(
                        f"{interval['interval_level']:.0%} conditional model-based interval (uncalibrated)",
                        f"{interval['interval_low']:.4f} to {interval['interval_high']:.4f}",
                    )
                else:
                    st.warning(
                        f"Uncertainty interval not reported: {interval['reason']}"
                    )
                st.caption(interval["assumption"])
                st.subheader("Valuation details")
                st.json(result)
                st.download_button(
                    "Export valuation report",
                    valuation_report(result),
                    file_name="valuation.json",
                    mime="application/json",
                )
            except Exception as error:
                st.error(str(error))
        else:
            st.info("Upload target JSON and comparable CSV files to run the demonstration valuation.")

    with market_data_tab:
        st.warning(
            "NSE observations are used only with source-linked, exact-ISIN bond terms. "
            "Missing terms, stale ratings, unsupported structures, unresolved import errors, "
            "or too few eligible peers block a point price."
        )
        report = st.selectbox(
            "NSE report format",
            (
                "CBM historical archive",
                "CBRICS live snapshot",
                "RFQ market snapshot",
            ),
        )
        if report == "CBM historical archive":
            st.markdown(f"[Open the NSE CBM archive]({NSE_ARCHIVE_REPORT_URL})")
            snapshot_date = None
        elif report == "CBRICS live snapshot":
            st.markdown(f"[Open NSE corporate-bond market data]({NSE_LIVE_REPORT_URL})")
            snapshot_date = st.date_input(
                "Snapshot date shown on the NSE page",
                help="This is an as-of date, not an individual trade date.",
            )
        else:
            st.markdown(f"[Open NSE RFQ market data]({NSE_RFQ_REPORT_URL})")
            snapshot_date = st.date_input(
                "Snapshot date shown on the NSE page",
                help="This is an as-of date, not an individual trade date.",
            )

        uploaded_market_file = st.file_uploader(
            "Upload the CSV downloaded from the selected NSE page",
            type=["csv"],
            key="nse_market_csv",
        )
        if uploaded_market_file is not None:
            try:
                content = uploaded_market_file.getvalue()
                if report == "CBM historical archive":
                    imported = import_nse_archive_csv(content)
                elif report == "CBRICS live snapshot":
                    imported = import_nse_cbrics_csv(content, snapshot_date)
                else:
                    imported = import_nse_rfq_csv(content, snapshot_date)
            except (UnicodeDecodeError, ValueError, csv.Error) as error:
                st.error(f"Could not import this NSE CSV: {error}")
            else:
                st.caption(
                    f"Source: {imported.source} · Rows read: {imported.row_count} · "
                    f"Imported: {len(imported.observations)} · "
                    f"Exact duplicates skipped: {imported.duplicate_count} · "
                    f"Import errors: {len(imported.errors)} · "
                    f"Rows requiring review: {imported.rejected_count}"
                )
                isin_counts = Counter(
                    item.isin for item in imported.observations
                )
                st.caption(
                    f"Unique ISINs: {len(isin_counts)} · "
                    f"ISINs with multiple observations: "
                    f"{sum(count > 1 for count in isin_counts.values())}"
                )
                trade_dates = sorted(
                    {
                        item.trade_date
                        for item in imported.observations
                        if item.trade_date is not None
                    }
                )
                snapshot_dates = sorted(
                    {
                        item.source_as_of_date
                        for item in imported.observations
                        if item.source_as_of_date is not None
                    }
                )
                if trade_dates:
                    st.caption(
                        f"Trade-date coverage: {trade_dates[0]} to "
                        f"{trade_dates[-1]} · {len(trade_dates)} distinct trade dates"
                    )
                if snapshot_dates:
                    st.caption(
                        f"Snapshot-date coverage: {snapshot_dates[0]} to "
                        f"{snapshot_dates[-1]} · {len(snapshot_dates)} distinct "
                        "snapshot dates (not trade dates)"
                    )
                if imported.errors:
                    st.error("Import issues")
                    st.write(imported.errors[:25])
                    if len(imported.errors) > 25:
                        st.caption("Showing the first 25 issues.")
                rows = [
                    {
                        "ISIN": item.isin,
                        "Description": item.security_description,
                        "Trade date": item.trade_date,
                        "Settlement date": item.settlement_date,
                        "Snapshot as of": item.source_as_of_date,
                        "Yield measure": item.yield_measure,
                        "W.A. price": item.weighted_average_price,
                        "W.A. yield (decimal)": item.weighted_average_yield_decimal,
                        "Last trade price": item.last_trade_price,
                        "Last trade yield (decimal)": item.last_trade_yield_decimal,
                        "Trades": item.trade_count,
                        "Quantity": item.quantity,
                        "Nominal value (INR)": item.nominal_value_inr,
                        "Trade value (INR)": item.trade_value_inr,
                        "Best bid": item.best_bid_price,
                        "Best ask": item.best_ask_price,
                    }
                    for item in imported.observations
                ]
                st.dataframe(rows, use_container_width=True)
                st.info(
                    "Unreported fields remain missing. The original source row is retained in "
                    "the import result for audit; a descriptor is never parsed as bond terms."
                )
                st.subheader("Real-data valuation")
                st.caption(
                    "Upload versioned terms and issue-rating CSVs with exact ISINs and "
                    "source references. The app does not fetch or infer bond terms."
                )
                terms_file = st.file_uploader(
                    "Versioned, source-linked bond terms CSV",
                    type=["csv"],
                    key="versioned_bond_terms_csv",
                )
                ratings_file = st.file_uploader(
                    "Versioned, issue-specific ratings CSV",
                    type=["csv"],
                    key="versioned_bond_ratings_csv",
                )
                reference_data = None
                reference_errors = []
                if terms_file is not None and ratings_file is not None:
                    try:
                        reference_data = import_reference_data(
                            terms_file.getvalue(),
                            ratings_file.getvalue(),
                        )
                        st.caption(
                            f"Terms rows: {reference_data.terms_row_count} · "
                            f"Terms versions parsed: {len(reference_data.terms_records)} · "
                            f"Rating rows: {reference_data.rating_row_count} · "
                            f"Rating versions parsed: {len(reference_data.rating_records)} · "
                            f"Exact duplicates skipped: {reference_data.duplicate_count} · "
                            f"Rows requiring review: {len(reference_data.errors)}"
                        )
                        reference_errors = list(reference_data.errors)
                        if reference_errors:
                            st.error("Reference-data issues")
                            st.write(reference_errors[:25])
                    except (UnicodeDecodeError, ValueError, csv.Error, TypeError) as error:
                        reference_errors = [str(error)]
                        st.error(f"Could not import the reference CSV files: {error}")
                elif terms_file is not None or ratings_file is not None:
                    reference_errors = [
                        "Upload both the versioned bond-terms CSV and issue-ratings CSV."
                    ]
                    st.warning(reference_errors[0])
                else:
                    st.info(
                        "No real NSE valuation has been produced. Upload verified, "
                        "versioned terms and issue-rating CSVs for the selected ISIN; "
                        "no price will be calculated until the required records are available."
                    )

                observation_dates = [
                    item.trade_date or item.source_as_of_date
                    for item in imported.observations
                    if item.trade_date or item.source_as_of_date
                ]
                available_isins = sorted(
                    {item.isin for item in imported.observations}
                )
                terms_isins = (
                    {record.isin for record in reference_data.terms_records}
                    if reference_data is not None
                    else set()
                )
                target_options = sorted(terms_isins | set(available_isins))
                if not target_options:
                    st.warning("No valid ISINs are available to select for valuation.")
                else:
                    target_isin = st.selectbox("Target bond ISIN", target_options)
                    if observation_dates:
                        valuation_date = st.date_input(
                            "Valuation as-of date",
                            value=max(observation_dates),
                            min_value=min(observation_dates),
                            max_value=max(observation_dates),
                            help=(
                                "Only observations dated on or before this date may be used. "
                                "A CBRICS/RFQ snapshot date is not treated as an individual trade date."
                            ),
                        )
                    else:
                        valuation_date = st.date_input("Valuation as-of date")

                    rating_agency = None
                    terms_by_isin = {}
                    reference_data_reasons = {}
                    if reference_data is not None:
                        rating_agencies = reference_data.rating_agencies_for(
                            target_isin, valuation_date
                        )
                        if len(rating_agencies) == 1:
                            rating_agency = rating_agencies[0]
                        elif len(rating_agencies) > 1:
                            rating_agency = st.selectbox(
                                "Target issue-rating agency",
                                rating_agencies,
                                key="target_rating_agency",
                            )
                        if rating_agency is None:
                            st.warning(
                                "No unique issue-rating agency is available for this target "
                                "on the selected valuation date."
                            )
                        else:
                            terms_by_isin = resolve_terms_as_of(
                                reference_data,
                                valuation_date,
                                rating_agency,
                            )
                        reference_data_reasons = reference_data.reasons_for(
                            valuation_date, rating_agency
                        )

                    unresolved_import_errors = (
                        list(imported.errors) + reference_errors
                    )
                    result = value_from_nse_observations(
                        target_isin,
                        valuation_date,
                        imported.observations,
                        terms_by_isin,
                        import_errors=unresolved_import_errors,
                        reference_data_reasons=reference_data_reasons,
                    )
                    if result["status"] == "valued":
                        st.metric(
                            "Modeled dirty present value",
                            f"INR {result['point_price']:,.4f}",
                        )
                        st.caption(
                            f"Source yields: {result['comparable_yield']:.4%} · "
                            f"Eligible comparables: {result['comparables_used']} · "
                            f"As of: {result['valuation_date']}"
                        )
                    else:
                        st.warning(f"No price calculated: {result['reason']}")
                    st.json(result)
                    if result["diagnostics"]:
                        st.subheader("Comparable selection diagnostics")
                        st.dataframe(result["diagnostics"], use_container_width=True)
                    st.download_button(
                        "Export real-data valuation report",
                        valuation_report(result),
                        file_name="real-data-valuation.json",
                        mime="application/json",
                    )


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        streamlit_app()
    else:
        cli()
