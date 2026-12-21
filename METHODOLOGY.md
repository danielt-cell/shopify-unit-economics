**Sources (all SEC EDGAR, Shopify Inc., CIK 1594805)**

| Data | Where it comes from | Periods |
|---|---|---|
| Revenue, gross profit, S&M, advertising | XBRL company-facts API (`data.sec.gov/api/xbrl/companyfacts`) | FY2013 onward; quarterly from 2024 |
| GMV, MRR, subscription and merchant-solutions revenue | "Key performance indicators" and revenue tables in the MD&A | Q1 2016 onward |
| Paying-merchant counts | Annual Information Form (40-F exhibit) | FY2016 to FY2021 (no longer disclosed) |
| Year-end headcount | AIF (40-F exhibit) / Human Capital section of the 10-K | FY2016 onward |
| Impairments, 2023 logistics write-down | XBRL company-facts API | FY2019 onward |
| E-commerce in major markets | Census, Eurostat, ONS, StatCan, METI, ECB FX (not SEC) | 2019 onward |
| Revenue by merchant cohort | "Revenue by Cohort" chart (image) in the AIF / 10-K | One chart per year, FY2017 onward, each covering four years |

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

**Cohorts (Cohorts tab)**

- **Source.** Each annual filing has a stacked bar chart of revenue by the year merchants joined, published only as an
  image. The refresh finds it (first image after the cohort discussion), reads the colour bands of each bar from the
  pixels, and stores them in `data/cohort_points.csv`. A band's value = its share of the bar's height × that year's
  reported revenue. Bar heights are a check: they should be proportional to revenue (FY2018–FY2023 charts within 1%).
  The FY2016 chart shows billings, not revenue, and is not used.
- **Restatements.** Shopify re-assigns merchants between cohorts from one chart to the next, so the same cohort-year
  can differ by 20%+ across charts. Every metric is computed inside one chart; the value shown is the median across
  the (up to three) charts that contain it, with the min–max range.
- **Revenue retention, all existing merchants** = revenue in year t from merchants who joined before t ÷ total revenue in t−1.
- **Revenue retention, merchants 2+ years old** = revenue in t from cohorts that joined in t−2 or earlier ÷ their revenue in t−1.
- **Cohort ramp** = a cohort's revenue in its second year ÷ its join year (a partial year), and third ÷ second.
- **Gross profit per $ of join-year S&M** = cumulative cohort revenue × that year's gross margin ÷ (S&M in the join year
  × the sidebar acquisition share).

**People (People tab)**

- **Headcount** is the single year-end figure in each annual filing, rounded by Shopify ("approximately 7,600").
  It counts employees and contractors through FY2023 and employees only from FY2024. No split by function or region is disclosed.
- **Per employee** = the fiscal year's result ÷ average headcount (start and end of year ÷ 2), FY2017 onward.
- **EBIT ex-impairments** = GAAP operating income + asset impairments + the 2023 write-down on the sale of the logistics businesses.
  **Free cash flow** = operating cash flow − capital expenditure.
- **Spend by function per employee** divides S&M (split into advertising and the rest), R&D and G&A by *total* headcount:
  it is spend intensity, not the productivity of each team. Operating expense mixes people and non-people costs.

**Market share (Market share tab)**

- **Denominator:** no free official series covers global e-commerce ex-China, so the tab uses a panel of the largest
  markets with official statistics, in USD at monthly ECB reference rates: US (Census quarterly retail e-commerce, not
  adjusted), EU-27 (Eurostat G47.91 online/mail-order retail turnover index, calendar adjusted, levelled with SBS annual
  turnover), UK (ONS internet retail sales, JE2J), Canada (StatCan 20-10-0056 retail e-commerce, unadjusted) and Japan
  (METI B2C goods, annual, in `data/market_manual.csv` with a source for each year). The panel is roughly 60% of
  e-commerce outside China.
- **Share** = Shopify GMV (TTM) ÷ panel e-commerce (TTM). **Share index** = share ÷ share in 2019 Q4 × 100.
  **Growth gap** = Shopify GMV growth − panel growth (TTM, USD); positive = gaining share.
- **Why an index:** Shopify GMV is global and includes in-store (POS) and B2B sales and markets outside the panel, so the
  share level overstates its online share; the trend is the signal. The gap mixes online share gains with Shopify's
  expansion into offline, B2B and new countries, none of which is disclosed separately.
- Coverage differs by market (EU G47.91 counts only online/mail-order retailers), but each series is consistent over time.
  Japan is annual (quarters = a quarter of the year; years after the latest survey extend its growth rate).

**Per share (Per share tab)**

- **Shares:** weighted-average diluted shares from XBRL (basic-and-diluted before 2019, when losses made them equal). Values
  from filings made before the 10-for-1 split of 28 June 2022 are multiplied by 10; later filings restate earlier years.
  FY2016 onward (first full year after the May 2015 IPO).
- **FCF** = operating cash flow − capital expenditure. **FCF − SBC** charges stock-based compensation as if paid in cash.
  **Net cash** = cash + marketable securities − convertible notes, at year-end; equity stakes and the Capital loan book are
  excluded. Shopify has not repurchased shares, so dilution is not offset.

**Shopify Payments (GMV & take rate tab)**

- **Payments GMV** is parsed from the MD&A sentence stating the penetration rate and the GMV facilitated using Shopify
  Payments for the quarter (Q2 2018 onward). Q1 2018 and Q4 of years whose annual filing states only the full year are the
  year minus the other three quarters. **Penetration** = Payments GMV ÷ GMV.
- **Decomposition:** merchant solutions revenue ÷ GMV = penetration × merchant solutions revenue per dollar of Payments GMV (TTM).
  The YoY change = Δpenetration × average rate + Δrate × average penetration, which adds up exactly. Merchant solutions also
  includes Capital, shipping and partner revenue, so the "rate" is an upper bound on payments pricing.

**Credit risk (Credit risk tab)**

- **Transaction and loan losses** (payments chargebacks/fraud plus Shopify Capital credit losses, one line) is read from the
  MD&A results table from 2020 and from the eight-quarter table back to Q2 2018; Q4 = year − Q1–Q3 when not stated.
  Ratios use TTM sums: bps of GMV, bps of Payments GMV, % of revenue and of gross profit.
- **Capital book** = merchant cash advances and loans, net of allowance (XBRL `NotesAndLoansReceivableNetCurrent`), at
  year-ends to 2023 and quarter-ends from 2025; allowance where tagged (2017–2020, 2024 on). Loss provision is the
  cash-flow add-back (`ProvisionForDoubtfulAccounts`). Originations and charge-offs are not consistently tagged, so loss
  rates on the book itself are not computed.

**Peers (Peers tab)**

- Annual 10-K / 20-F / 40-F XBRL facts for Shopify, BigCommerce (Commerce.com), Wix, Etsy, Global-E and Amazon, preferred
  tag first and the latest filing for restated years. FCF = operating cash flow − (property and equipment purchases +
  capitalised software where tagged); the capex basis is shown per company. Wix has not tagged property purchases since
  2021. Amazon tags no S&M or R&D line. Diluted share growth above ±50% (IPO conversions, splits) is left out.

**Upmarket mix.** Shopify does not disclose Plus or enterprise MRR, GMV or merchant counts, only qualitative statements,
so the dashboard has no upmarket panel.

**Limitations.** Churn and the acquisition share of S&M are not disclosed, so they are inputs, and the sensitivity tab shows
how much they matter. Averages hide a skewed base: a small number of Plus and enterprise merchants generate a large share of GMV.
Gross profit is consolidated, so it includes non-merchant items such as Shopify Capital interest. Q2 2020 MRR excluded merchants
on extended free trials, which understates that quarter's merchant estimate. Cohort values carry the error of reading a
chart image (about 1–2% of a bar) on top of Shopify's own restatements; trends across years are more reliable than any
single number. Cohort retention is revenue-based, so it mixes price increases, payments adoption and merchant GMV growth
with churn.
