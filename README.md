# Shopify unit economics

An automated dashboard of Shopify's merchant unit economics (LTV/CAC, CAC payback, and the drivers behind them), built entirely from SEC EDGAR filings.

**Live app:** _add your Streamlit Community Cloud URL here_

| As of Q3 2026 (TTM, default assumptions) | |
|---|---|
| LTV / CAC | 5.6x |
| CAC payback | 7.1 months |
| GMV | $459B, +32% YoY |
| Take rate | 3.08% (2.40% merchant solutions, 0.68% subscription) |
| Paying merchants (est.) | 3.9M |
| GMV per merchant | $128K |

## What it shows

- **LTV build:** revenue per merchant (subscription vs merchant solutions) × gross margin = gross profit per merchant, ÷ churn = LTV
- **CAC build:** sales & marketing (advertising vs other) ÷ gross new merchants (net adds + replaced churn) = CAC, and the payback in months
- **GMV economics:** GMV, growth, take rate by revenue stream, GMV per merchant, merchant count
- **Sensitivity:** LTV/CAC and payback across the two inputs Shopify does not disclose (churn, and the share of S&M spent on acquisition)
- **Cross-check:** an aggregate payback (S&M ÷ incremental gross profit) that needs no merchant-count or churn assumption
- **Data & method:** every quarter with a link to its source filing, plus a reconciliation of text-extracted values against XBRL

## How the data pipeline works

```
SEC EDGAR ──► submissions API ──► list of 10-Q / 10-K / 40-F / 6-K filings
          ├─► XBRL companyfacts ──► revenue, gross profit, S&M, advertising (GAAP, tagged)
          └─► filing documents ──► MD&A tables: GMV, MRR, revenue by stream; AIF: merchant counts
                                     │
                     unit detection (thousands vs millions), plausibility bands,
                     Q4 = FY − Q1..Q3, reconciliation vs XBRL (57/57 checks agree)
                                     ▼
                     data/*.csv ──► Streamlit app (assumption sliders recompute everything)
```

- GMV and MRR are operating KPIs, not XBRL-tagged, so they are parsed from the MD&A "Key performance indicators" table, Q1 2016 onward.
- Shopify filed as a foreign private issuer (40-F/6-K) until FY2023, which means no quarterly XBRL before 2024. Quarterly GAAP lines for those years come from MD&A text, and every one is reconciled to XBRL wherever both exist.
- **Automation:** a GitHub Action runs daily. It parses only filings it has not seen, runs the test suite as a data-quality gate, and commits new data. Streamlit Cloud redeploys on each commit. The sidebar button pulls new filings on demand.

## Key assumption: merchant counts

Shopify disclosed year-end paying merchants only for FY2016–FY2021. Over those years MRR per merchant was steady at $47–54 a month, so later merchant counts are estimated as MRR ÷ MRR per merchant, with a configurable uplift for the 2023 plan price increase. The full method and its limitations are in [METHODOLOGY.md](METHODOLOGY.md).

## Run locally

```bash
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
export SEC_USER_AGENT="Your Name you@example.com"   # SEC fair-access policy asks for contact details
python scripts/refresh_data.py                       # incremental; add --full to re-parse every filing
streamlit run app.py
pip install pytest && pytest -q
```

## Deploy

1. Push this repo to GitHub.
2. Under **Settings → Secrets and variables → Actions**, add the secret `SEC_USER_AGENT` (e.g. `Your Name you@example.com`).
3. At [share.streamlit.io](https://share.streamlit.io), create an app from the repo with main file `app.py` and Python 3.12. Optionally add `SEC_USER_AGENT` under the app's secrets so the refresh button uses it.

## Repo layout

```
app.py                      Streamlit dashboard
src/shopify_ue/sec.py       EDGAR client (rate limit, retries, archive cache)
src/shopify_ue/xbrl.py      XBRL companyfacts → annual and quarterly GAAP lines
src/shopify_ue/filings.py   MD&A/AIF text → GMV, MRR, revenue mix, merchant counts
src/shopify_ue/build.py     incremental refresh → data/*.csv
src/shopify_ue/metrics.py   unit economics, merchant estimate, sensitivity
scripts/refresh_data.py     CLI entry point used by the GitHub Action
tests/                      parser, metric identity and data-quality tests
```
