# Problem 2 — Illiquid Asset Valuation & Uncertainty Calibration

Candidate Name: Samarth Singh

Institution & Roll Identifier: VIT Bhopal University | 23BAI10460

GitHub Repository Link: [illiquid-asset-valuation](https://github.com/Samarth-Singh-Rajput/illiquid-asset-valuation)

Target Commit Hash: Reported in the final delivery; a commit cannot contain its own SHA.

### 1. Problem Definition

Illiquid bonds may have few recent trades, so a direct market quote may be absent or stale. The project estimates a conditional value from documented cash flows and observable peers, and refuses a real-data price when required evidence is missing.

### 2. Solution Approach with use case

The user can run the synthetic sample or upload an NSE CSV, select an ISIN and valuation date, then provide versioned, source-linked issue terms and ratings. Exact ISIN matching and point-in-time rules prevent descriptor-based guesses and look-ahead. Missing terms or too few eligible peers produce diagnostics, not a forced price.

### 3. User Interface Design

The Streamlit dashboard has a **Demo valuation** tab for supplied synthetic JSON/CSV and an **Import NSE CSV** tab for CBM, CBRICS, and RFQ data. The latter shows import counts, date/source semantics, previews, selection diagnostics, and an explicit no-price result when verified reference data is unavailable.

### 4. System Architecture & Technical Approach

For face value \(F\), annual coupon \(c\), frequency \(f\), yield \(y\), and \(N=\operatorname{round}(Tf)\), the synthetic model pays \(Fc/f\) each period and adds \(F\) at maturity:

```text
P = Σ[i=1..N] CF_i / (1 + y/f)^i
```

Its heuristic comparable weight is the product `exp(-maturity_distance/3) * exp(-rating_notches/2) * exp(-coupon_distance/0.03) * exp(-age_days/30) * spread_penalty`. Valid bid/ask prices use `exp(-(ask-bid)/20)`; otherwise valid `spread_bps` uses `exp(-spread_bps/100)`. Unknown ratings are excluded. Yields are combined by weighted median after MAD outlier filtering; weights are heuristics awaiting backtesting.

The synthetic liquidity proxy is `median(spread_bps)/2/10,000` when at least two valid spreads exist. It is experimental, not a proven premium. Missing evidence is reported and any zero pricing fallback is explicit. The seeded uncertainty routine resamples peer yields with replacement according to weights, reprices the sample median, and reports a conditional, uncalibrated interval. It models neither model error nor target-liquidity uncertainty and has no historical coverage claim.

The NSE path requires exact-ISIN contractual terms and issue ratings with effective and publication dates. It filters by source/yield definition, no-look-ahead, freshness, rating agency/notches, maturity, coupon, seniority, and security; at least three eligible ISINs are required. The weighted-median peer yield \(Y\) discounts verified future coupons and bullet principal on actual dates: `P = Σ[j] CF_j/(1+Y)^(days_j/365.25)`. This is a modeled dirty present value, not an exchange clean-price calculation. No real-data liquidity premium or uncertainty interval is produced.

### 5. Invariants, Concurrency & Edge Conditions

The 64-test suite covers invalid terms, finite pricing, cash-flow schedules, missing/unknown ratings, duplicate and malformed market rows, explicit no-price cases, stale/future data, missing liquidity evidence, ordered intervals, and seeded reproducibility. The application is synchronous; it makes no concurrency guarantees. Historical model calibration and real-data backtesting remain unimplemented.

### 6. Empirical Benchmarks & Performance Metrics

`make run` returned synthetic point price 955.7762, comparable yield 8.1100%, experimental adjustment 24.0 bps, and final yield 8.3500%. Its 95% conditional model-based interval was 946.8329–963.2420; it is uncalibrated, not a prediction interval.

On macOS 26.7.3 arm64 / Python 3.12.14, `make benchmark` measured 100 synthetic pricing runs: mean 0.019 ms, median 0.018 ms, p95 0.020 ms; 2,000-simulation routine 32.284 ms; traced peak 97,216 bytes. These local microbenchmarks are not market or accuracy results.

Local NSE audit: CBM 3,306 rows, 918 unique and 534 repeated ISINs, 21 trade dates (2026-11-04–2026-12-03); CBRICS 106 rows/ISINs, snapshot date 2026-12-06. Both had zero import errors and exact duplicates. Raw NSE files are not included. No real-market valuation or historical coverage result is claimed.

### 7. Trade-Off Analysis & Scalability Limits

The project favors transparent Python and robust medians over fitted regression. Ordinal rating, exponential weights, simple source-age limits, and the synthetic liquidity proxy are assumptions, not calibrated risk factors. NSE data lacks structured terms and ratings without external issue-specific documents. The current synchronous, in-memory design suits a prototype; larger histories may need indexed storage, cached schedules, vectorized pricing, and calibrated out-of-sample testing.

### 8. AI Assistance Audit Log

Development used ChatGPT and GitHub Copilot in VS Code. An earlier AI-assisted uncertainty implementation added an arbitrary 25 bp Gaussian residual floor and called its output a prediction interval. Review found no historical residual or coverage evidence; the floor was removed, the routine now resamples observed comparable yields only, and the UI labels the result conditional and uncalibrated. A live dashboard check also caught an old server on port 8501 showing an obsolete interval label; the current instance was verified separately on port 8502.
