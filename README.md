# Illiquid Fixed-Income Valuation Engine

This repository implements Problem 2 of the Yubi Engineering Campus Challenge: estimate a defensible value for an illiquid fixed-income instrument when direct, current market evidence is sparse. The synthetic demo and NSE real-data path are intentionally separate. The real-data engine returns no price if verified issue terms, point-in-time ratings, or enough eligible observations are missing.

## Quick start

Python 3.12 is required. All Python dependencies are pinned in `requirements.txt`.

```bash
make install
```

After this one-time setup, run the sample evaluation with one command:

```bash
make run
```

`make run` uses `data/target_bond.json` and `data/sample_bonds.csv`, runs 2,000 seeded uncertainty simulations, and prints an auditable JSON report. This is synthetic demonstration data, not a real-market valuation.

Docker alternative (requires a running Docker daemon):

```bash
docker build -t yubi-illiquid-pricer .
docker run --rm yubi-illiquid-pricer
```

## Architecture

- `src/models.py`: bond and comparable data structures.
- `src/cashflows.py`: fixed-frequency cash-flow and DCF calculations.
- `src/comparable_analysis.py`: rating, maturity, coupon, freshness, and spread weighting.
- `src/liquidity_model.py`: observed spread-based liquidity adjustment.
- `src/pricing_engine.py`: valuation orchestration and diagnostics.
- `src/uncertainty.py`: seeded, uncalibrated conditional uncertainty interval from comparable-yield resampling.
- `src/app.py`: CLI and Streamlit interface.
- `src/data_loader.py`: JSON/CSV loading.
- `src/market_data.py`: manual NSE archive, CBRICS and RFQ CSV adapters.
- `src/real_valuation.py`: exact-ISIN term enrichment, comparable eligibility, diagnostics, yield estimation, and dated cash-flow valuation.
- `tests/`: unit, edge, and invariant tests.
- `benchmarks/benchmark.py`: reproducible local benchmark.

## Pricing and model methods

For the synthetic fixed-frequency demo, let face value be \(F\), annual coupon rate \(c\), coupon frequency \(f\), and annual yield \(y\). It creates \(N=\operatorname{round}(T f)\) payments; each coupon is \(Fc/f\), with principal \(F\) added to the final payment. The reported model price is:

```text
P = Σ[i=1..N] CF_i / (1 + y/f)^i
```

Comparable eligibility requires a recognized rating and valid yield, maturity, coupon, and age. Rating distance is measured on the project's ordinal rating scale. A robust median-absolute-deviation (MAD) rule can exclude yield outliers. The synthetic similarity weight is a documented, uncalibrated heuristic:

```text
w = exp(-maturity_distance/3)
  * exp(-rating_notches/2)
  * exp(-coupon_distance/0.03)
  * exp(-age_days/30)
  * spread_penalty
```

When valid bid/ask prices exist, `spread_penalty = exp(-(ask-bid)/20)`; otherwise a valid non-negative `spread_bps` uses `exp(-spread_bps/100)`. Missing spread evidence applies no spread penalty. The comparable yield is the weighted median of retained yields. The scales are configurable for future historical calibration, not statistically fitted today.

In the synthetic path, at least two valid comparable `spread_bps` observations are needed for the experimental half-median-spread proxy:

```text
liquidity_adjustment = median(spread_bps) / 2 / 10,000
valuation_yield = comparable_yield + liquidity_adjustment
```

It is not a proven or calibrated liquidity premium. If evidence is insufficient, zero is used only as a disclosed numerical fallback for point pricing.

The synthetic uncertainty routine samples eligible yields with replacement using weights as sampling probabilities, takes the sample median, adds the fixed point-price liquidity amount, and reprices cash flows. Its interval is conditional and uncalibrated: it captures peer-yield resampling variation only, not model error, target-liquidity uncertainty, or out-of-sample coverage. It is withheld when fewer than three usable comparables remain or yields are identical.

For NSE data, the engine uses a weighted median of eligible, exact-ISIN-mapped observed yields—not a benchmark curve. It discounts verified future coupons and bullet principal on actual payment dates:

```text
P = Σ[j] CF_j / (1 + Y)^(days_to_payment_j / 365.25)
```

Here `Y` is the matched-peer estimate treated as an annual-effective rate for discounting only. The output is a modeled dirty present value; no clean-price or accrued-interest conversion is asserted. No real-data liquidity premium or uncertainty interval is produced.

## Input format

Target JSON:

```json
{
  "isin": "TARGET-DEMO",
  "face_value": 1000,
  "coupon_rate": 0.0725,
  "years_to_maturity": 5,
  "coupon_frequency": 2,
  "rating": "BBB"
}
```

Comparable CSV fields:

```text
isin,rating,years_to_maturity,coupon_rate,yield_decimal,spread_bps,age_days,bid,ask
```

Yields must be decimals, e.g. `0.0800` for 8%.

## Import official NSE observations

The dashboard's **Import NSE CSV** tab accepts manually downloaded NSE CSVs. The app does not fetch, scrape, or infer private download endpoints.

1. Download a CSV using the visible download control on one of the official reports:
   - [NSE CBM historical archive](https://www.nseindia.in/report-detail/corp_bond_cbm_stt)
   - [NSE corporate-bond market report](https://www.nseindia.in/market-data/debt-market-reporting-corporate-bonds-traded-on-exchange)
   - [NSE RFQ market report](https://www.nseindia.in/market-data/debt-market-request-for-quote-rfq)
   - [SEBI Corporate Bond Data Directory](https://www.sebi.gov.in/curation/corporate_bonds.html)
2. In the dashboard, select the matching format and upload that CSV.
3. For live CBRICS and RFQ snapshots, enter the as-of date displayed on the source page. It is not treated as a trade date.

The CBM archive adapter recognizes `Settlement Date`, `ISIN`, `Descriptor`, `Trade Date`, `Quantity`, `Nominal Value`, `Weighted Average Price (Rs.)`, and `Weighted Average Yield (%)`. It parses Indian comma grouping and converts percentage yields to decimal yields. The other adapters recognize the current CBRICS and RFQ table headings. Unsupported headers fail with a clear error rather than being guessed.

Each accepted observation retains its raw source row, source label, import timestamp, and yield-measure label. The CBM archive has a trade date and reported weighted-average yield; CBRICS has a snapshot date and explicitly labels weighted-average YTM; RFQ is a quote snapshot and its last-trade yield has no last-trade date in the imported format. Snapshot dates are never relabelled as trade dates. Duplicate archive rows are identified by ISIN/trade date/settlement date; exact duplicates are skipped and conflicting duplicates are reported.

**Data-use note:** NSE's [Copyright Policy](https://www.nseindia.in/nse-copyright) and [Terms of Use](https://www.nseindia.in/nse-terms-of-use) govern downloading and reuse. This project intentionally requires manual downloads, does not automate collection, and does not include raw NSE records in the repository. The local `data/raw/` folder is git-ignored; do not publish source data unless your permission expressly allows redistribution. Obtain appropriate written permissions for intended uses.

The current release has verified NSE format adapters only. A BSE adapter should be added after obtaining and validating a representative official BSE debt-market CSV; the generic BSE Bhavcopy page is not assumed to be a bond-data schema.

## Real-data valuation and verified term enrichment

The **Import NSE CSV** tab now has a separate real-data valuation flow; the synthetic demo tab and its existing model are unchanged. NSE observation rows are joined to an uploaded terms master by exact ISIN only. An NSE descriptor is not parsed as coupon, maturity, or security data.

Use the [SEBI Corporate Bond Data Directory](https://www.sebi.gov.in/curation/corporate_bonds.html) to navigate to NSE/BSE listed-bond sources. For contractual terms, use the exact-series offer document, information memorandum, final terms, and subsequent exchange-filed amendments (or issuer filings hosted by the exchange). For ratings, use a dated issue-specific rating rationale/release naming the exact instrument/ISIN; confirm the rating agency against SEBI's [recognised intermediaries](https://www.sebi.gov.in/intermediaries.html). Verify security and seniority from issue documents or trust-deed disclosures, not issuer-level assumptions. A parent-company rating or a different series' rating is not a substitute.

The real-data dashboard takes two versioned reference CSVs. The terms file must contain:

```text
isin,issuer,face_value_inr,coupon_rate_decimal,coupon_frequency,issue_date,first_coupon_date,maturity_date,seniority,security_type,coupon_type,redemption_type,embedded_option,terms_effective_from,terms_effective_to,terms_publication_date,terms_source_url
```

The issue-rating file must contain:

```text
isin,rating_agency,credit_rating,rating_effective_from,rating_effective_to,rating_publication_date,rating_source_url
```

Dates use `YYYY-MM-DD`; coupon rates are decimals (`0.08` means 8%); URLs must use HTTPS. A blank `effective_to` is open-ended, and each interval is `[effective_from, effective_to)`. A version is eligible only when its effective interval includes the valuation date and its publication date is no later than that date. Keep prior versions rather than replacing them when terms or ratings change. Overlapping versions for one ISIN (or one ISIN/rating agency) are errors; exact duplicate rows are reported and deduplicated. Conflicting versions are not resolved by choosing the first or latest row.

If multiple issue-rating agencies are current for the target, select one; the valuation compares only ratings from that same agency and never averages agency ratings. Missing target terms or rating blocks a price; missing peer reference data excludes that peer with a diagnostic. The current 365-day rating freshness limit still applies. Use `coupon_type=fixed_level`, `redemption_type=bullet`, and `embedded_option=none` only when supported by exact issue documents. The terms and rating source links must be issue-specific. The app validates and retains the references but does not retrieve or authenticate the documents; users must verify each ISIN, term, rating, publication date, and effective period. Descriptions are never used as a fallback for missing terms.

The real valuation flow:

1. Uses one dated observation per exact comparable ISIN, never the target bond itself. A future trade/snapshot is excluded. Historical trades are limited to 30 calendar days; CBRICS snapshots are limited to five calendar days. RFQ last-trade yields without an actual trade date are not used as dated yield observations.
2. Requires exact rating-agency agreement, an issue rating within two notches, matching seniority and security type, maturity within 2.5 years, and coupon within 3 percentage points. Similarity weights also account for rating distance, issuer identity, coupon/maturity distance, and observation age. Same rating alone does not make two issues identical.
3. Estimates yield as the similarity-weighted median of eligible reported peer yields. This is a local cross-sectional estimate from individual observations, **not** a benchmark yield curve. It requires at least three eligible ISINs.
4. Discounts the target's remaining regular level fixed coupons and bullet principal on actual payment dates. The report labels the modeled dirty present value and discloses the annual-effective ACT/365.25 discounting convention; it does not assert an exchange-matched clean-price/accrued-interest convention.
5. Applies no liquidity premium by default. There is no validated target-specific yield premium in the imported fields; RFQ price spreads are not silently converted to yield spreads.

Every imported observation gets an inclusion/exclusion diagnostic. Import errors, missing target terms, unsupported structures, or fewer than three eligible ISINs produce `status: insufficient_data` and a null price. The real-data path does not generate an uncertainty interval; that requires Phase 4 calibration and backtesting. Keep source records private unless redistribution is explicitly permitted.

## Tests and benchmark

```bash
make test
make benchmark
```

`make benchmark` measures the local synthetic demo only; it is not a market backtest or model-accuracy result.

Run the dashboard:

```bash
make dashboard
```

## Synthetic demo method

The synthetic path retains its existing regular-frequency cash flows, comparable weighting, and seeded bootstrap interval. Its liquidity adjustment is an experimental heuristic: when at least two supplied `spread_bps` values pass validation, it applies `median_spread_bps / 2 / 10,000` to yield. This assumes the values represent bid/ask yield spreads; their provenance and transferability to the target are not established, and the heuristic is not calibrated as a liquidity premium.

With fewer than two valid spreads, the estimate is unavailable. The legacy point-pricing calculation uses `0.0` only as an explicit numerical fallback, records that status and warning, and does not treat it as evidence of zero target liquidity premium. An observed zero spread is reported separately from unavailable evidence.

The uncertainty output is an uncalibrated, conditional model-based interval from weighted resampling of eligible comparable yields. It captures variation in that finite peer sample only. The point-price liquidity amount is held fixed in each resample; target-liquidity uncertainty, model error, and stale-data risk are not included. No 95% out-of-sample coverage claim is made. The interval is withheld when fewer than three comparable yields are usable or the selected yields are identical.

## Limitations

- The real-data method estimates a local peer yield, not a complete benchmark/issuer curve or calibrated default model.
- The current real-data pricer supports only verified regular level fixed-rate bullet bonds with no embedded option; callable, puttable, amortizing, floating-rate, step-up, and irregular-coupon bonds are not priced.
- Rating/outlook, issuer fundamentals, covenants, guarantees, tax, recovery risk, and clean/dirty convention can materially affect value; unsupported terms remain explicit limitations.
- The real-data result has no uncertainty interval until Phase 4 coverage/backtesting is completed.
- The synthetic sample and benchmark remain demonstrations, not market recommendations.
