"""Workforce productivity: year-end headcount from annual filings, and results per employee.

Shopify discloses one number a year, in the Annual Information Form (40-F,
FY2016-FY2023) or the Human Capital section of the 10-K (FY2024+), e.g.
"As of December 31, 2022, we had approximately 11,600 employees and contractors
worldwide". It is rounded ("approximately", "more than") and not split by
function or region. Through FY2023 it counts employees *and contractors*; from
FY2024 it counts employees only, so per-employee figures from FY2024 are
slightly flattered relative to earlier years.

Flow metrics divide by average headcount (start + end of year) / 2.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .filings import ARCHIVE, _filing_docs, html_to_text
from .sec import SECClient

HEADCOUNT_COLS = ["fy", "headcount", "qualifier", "basis", "accession", "doc_url", "sentence"]

_HC = re.compile(
    r"As of December 31, (\d{4}) ?,? (?:Shopify had|we had|Shopify has) "
    r"(more than|over|approximately|nearly|about)? ?(\d[\d,]*) "
    r"(employees and contractors|employees and consultants|full-time employees|employees)",
    re.I,
)


def extract_headcount(text: str, fy: int) -> dict | None:
    flat = re.sub(r"\s+", " ", text)
    for m in _HC.finditer(flat):
        if int(m.group(1)) == fy:
            basis = m.group(4).lower()
            return dict(headcount=float(m.group(3).replace(",", "")), qualifier=(m.group(2) or "").lower(),
                        basis="employees and contractors" if ("contractor" in basis or "consultant" in basis) else "employees",
                        sentence=m.group(0))
    return None


def refresh_headcount(client: SECClient, kpis: pd.DataFrame, filings: pd.DataFrame | None, old: pd.DataFrame,
                      log=print) -> pd.DataFrame:
    """Year-end headcount from every annual filing not yet in `old`."""
    annual = kpis[(kpis["period_type"] == "FY") & kpis["form"].isin(["40-F", "10-K"])].copy()
    annual["fy"] = pd.to_datetime(annual["period_end"]).dt.year
    annual = annual.sort_values(["fy", "filing_date"]).drop_duplicates("fy", keep="last")
    done = set(old["fy"]) if len(old) else set()
    prim = filings.set_index("accessionNumber")["primaryDocument"] if filings is not None else pd.Series(dtype=str)
    rows = []
    for _, r in annual[~annual["fy"].isin(done)].iterrows():
        acc, base = r["accession"], f"{ARCHIVE}/{r['accession'].replace('-', '')}"
        names = [prim.get(acc)] if r["form"] == "10-K" and prim.get(acc) else [d["name"] for d in _filing_docs(client, acc)]
        found = None
        for name in [n for n in names if n and not re.match(r"R\d+\.htm", n)][:8]:
            url = f"{base}/{name}"
            found = extract_headcount(html_to_text(client.get_text(url)), int(r.fy))
            if found:
                rows.append(dict(fy=int(r.fy), accession=acc, doc_url=url, **found))
                log(f"  headcount FY{r.fy}: {found['qualifier']} {found['headcount']:,.0f} {found['basis']}")
                break
        if not found:
            log(f"  headcount FY{r.fy}: not found")
    new = pd.DataFrame(rows, columns=HEADCOUNT_COLS)
    out = pd.concat([old, new], ignore_index=True) if len(old) else new
    return out[HEADCOUNT_COLS].sort_values("fy").reset_index(drop=True)


def per_employee(annual_xbrl: pd.DataFrame, headcount: pd.DataFrame, quarterly: pd.DataFrame,
                 merchants: pd.Series | None = None) -> pd.DataFrame:
    """One row per fiscal year with results per average employee.

    annual_xbrl: indexed by fiscal year-end date (data/annual_xbrl.csv).
    quarterly:   data/quarterly.csv (for GMV, which is not in XBRL).
    merchants:   average paying merchants per fiscal year (estimate from metrics.compute), optional.
    """
    a = annual_xbrl.copy()
    a.index = pd.to_datetime(a.index).year
    for c in ["impairment", "disposal_writedown"]:
        a[c] = a[c].fillna(0) if c in a else 0.0
    hc = headcount.set_index("fy")
    q = quarterly.copy()
    q.index = pd.to_datetime(q.index)
    g = q.groupby(q.index.year)["gmv"].agg(["sum", "count"])
    a["gmv"] = g["sum"].where(g["count"] == 4)

    d = a.join(hc[["headcount", "basis", "qualifier"]], how="inner")
    d["avg_headcount"] = (d["headcount"] + d["headcount"].shift(1)) / 2
    d["headcount_growth"] = d["headcount"] / d["headcount"].shift(1) - 1
    d["revenue_growth"] = d["revenue"] / d["revenue"].shift(1) - 1
    d["jaws"] = d["revenue_growth"] - d["headcount_growth"]  # revenue growing faster than the team

    d["opex"] = d["sm"] + d["rd"] + d["ga"]
    d["sm_other"] = d["sm"] - d["advertising"]
    d["ebit_adj"] = d["operating_income"] + d["impairment"] + d["disposal_writedown"]
    d["fcf"] = d["cfo"] - d["capex"]
    for c in ["revenue", "gross_profit", "operating_income", "ebit_adj", "fcf", "sbc", "opex", "sm", "advertising",
              "sm_other", "rd", "ga", "gmv"]:
        d[f"{c}_pe"] = d[c] / d["avg_headcount"]
    d["opex_ex_adv_pe"] = (d["opex"] - d["advertising"]) / d["avg_headcount"]
    d["ebit_adj_plus_sbc_pe"] = (d["ebit_adj"] + d["sbc"]) / d["avg_headcount"]
    d["sbc_pct_rev"] = d["sbc"] / d["revenue"]
    d["sbc_pct_opex"] = d["sbc"] / d["opex"]
    d["gp_per_opex"] = d["gross_profit"] / d["opex"]  # gross profit per $ of operating spend
    if merchants is not None:
        d["merchants_pe"] = merchants.reindex(d.index) / d["avg_headcount"]
    else:
        d["merchants_pe"] = np.nan
    return d
