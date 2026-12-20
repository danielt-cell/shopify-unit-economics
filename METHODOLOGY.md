**Sources (all SEC EDGAR, Shopify Inc., CIK 1594805)**

| Data | Where it comes from | Periods |
|---|---|---|
| Revenue, gross profit, S&M, advertising | XBRL company-facts API (`data.sec.gov/api/xbrl/companyfacts`) | FY2013 onward; quarterly from 2024 |
| GMV, MRR, subscription and merchant-solutions revenue | "Key performance indicators" and revenue tables in the MD&A | Q1 2016 onward |
| Paying-merchant counts | Annual Information Form (40-F exhibit) | FY2016 to FY2021 (no longer disclosed) |

Shopify filed as a foreign private issuer (40-F annual, 6-K quarterly) until FY2023 and has filed 10-K/10-Q since FY2024.
6-K filings carry no quarterly XBRL, so quarterly GAAP lines before 2024 are read from the MD&A text. Every value read
from text is reconciled against XBRL wherever both exist (see the data-quality table). Q4 is fiscal year minus Q1 to Q3.

**Definitions (trailing twelve months unless noted)**

- **Customer** = paying merchant.
- **Merchants (estimated)** = MRR ÷ MRR per merchant. MRR per merchant is taken from the disclosed years
  (interpolated between them), held at the FY2021 level afterwards, and raised by the sidebar uplift from Q2 2023
  for that year's plan price increases.
- **Revenue per merchant** = TTM revenue ÷ average merchants (5 quarter-end points), split into subscription and merchant solutions.
- **Gross profit per merchant** = revenue per merchant × gross margin.
- **LTV** = gross profit per merchant ÷ (churn + discount rate − gross-profit growth). With the defaults this is GP ÷ churn.
- **Gross new merchants** = net adds over the year + churn × average merchants.
- **CAC** = (S&M × acquisition share) ÷ gross new merchants. It splits into advertising (disclosed annually, allocated
  to quarters by S&M) and other S&M.
- **CAC payback (months)** = CAC ÷ (gross profit per merchant ÷ 12).
- **Aggregate payback (months)** = TTM S&M ÷ year-over-year increase in TTM gross profit × 12. This uses no merchant or churn assumption.
- **Take rate** = revenue ÷ GMV, split into merchant solutions (mainly payments) and subscription.

**Limitations.** Churn and the acquisition share of S&M are not disclosed, so they are inputs, and the sensitivity tab shows
how much they matter. Averages hide a skewed base: a small number of Plus and enterprise merchants generate a large share of GMV.
Gross profit is consolidated, so it includes non-merchant items such as Shopify Capital interest. Q2 2020 MRR excluded merchants
on extended free trials, which understates that quarter's merchant estimate.
