"""Incremental refresh: SEC EDGAR -> tidy quarterly dataset in data/.

Only filings not yet in data/filing_kpis.csv are downloaded, so a routine
refresh costs a handful of requests.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

import pandas as pd

from . import cohorts as C
from . import filings as F
from . import market as M
from . import payments as PM
from . import peers as PR
from . import people as P
from . import xbrl as X
from .sec import SECClient

FLOWS = ["gmv", "sub_rev", "ms_rev", "gross_profit", "sm"]
KPI_COLS = ["accession", "form", "filing_date", "period_end", "period_type", "doc_url", "unit",
            "gmv", "mrr", "sub_rev", "ms_rev", "total_rev", "gross_profit", "sm", "merchants_disclosed"]


def _quarter_label(d: pd.Timestamp) -> str:
    return f"{d.year} Q{(d.month - 1) // 3 + 1}"


def text_quarters(kpis: pd.DataFrame) -> pd.DataFrame:
    """Quarterly KPIs from filing text; Q4 = FY minus Q1-Q3 (MRR is a point-in-time stock)."""
    k = kpis.dropna(subset=["gmv"]).copy()
    k["period_end"] = pd.to_datetime(k["period_end"])
    form_rank = {"10-Q": 0, "10-K": 0, "40-F": 1, "6-K": 2}
    k["rank"] = k["form"].map(form_rank)
    k = k.sort_values(["period_type", "period_end", "rank", "filing_date"], ascending=[True, True, True, False])
    k = k.drop_duplicates(["period_type", "period_end"])
    q = k[k.period_type == "Q"].set_index("period_end")
    fy = k[k.period_type == "FY"].set_index("period_end")

    rows = []
    for end, r in fy.iterrows():
        prior = q[(q.index > end - pd.DateOffset(years=1)) & (q.index < end)]
        if len(prior) != 3:
            continue
        row = {c: r[c] - prior[c].sum() for c in FLOWS}
        row.update(mrr=r["mrr"], doc_url=r["doc_url"], form=r["form"], period_end=end)
        rows.append(row)
    q4 = pd.DataFrame(rows).set_index("period_end") if rows else pd.DataFrame()
    cols = FLOWS + ["mrr", "doc_url", "form"]
    out = pd.concat([q[cols], q4[cols] if len(q4) else None]).sort_index()
    out["merchants_disclosed"] = fy["merchants_disclosed"].reindex(out.index)
    return out


def build_quarterly(kpis: pd.DataFrame, xq: pd.DataFrame, xa: pd.DataFrame) -> pd.DataFrame:
    t = text_quarters(kpis)
    df = t.join(xq.add_prefix("x_"), how="left")
    df["revenue_text"] = df["sub_rev"] + df["ms_rev"]
    df["revenue"] = df["x_revenue"].fillna(df["revenue_text"])
    df["gross_profit"] = df["x_gross_profit"].fillna(df["gross_profit"])
    df["sm"] = df["x_sm"].fillna(df["sm"])
    df["gaap_source"] = df["x_revenue"].notna().map({True: "XBRL", False: "MD&A text"})
    df["cost_of_revenue"] = df["revenue"] - df["gross_profit"]

    # Advertising is only disclosed annually: allocate by each quarter's share of FY S&M.
    # For the year in progress, apply the latest FY advertising/S&M ratio.
    ad = xa.get("advertising", pd.Series(dtype=float)).dropna()
    df["year"] = df.index.year
    sm_fy = df.groupby("year")["sm"].transform("sum")
    ratio = {d.year: ad[d] / xa.loc[d, "sm"] for d in ad.index if pd.notna(xa.loc[d, "sm"])}
    last_ratio = ratio[max(ratio)] if ratio else float("nan")
    df["advertising"] = [
        (ad[ad.index.year == y].iloc[0] * s / sfy) if y in ratio else s * last_ratio
        for y, s, sfy in zip(df["year"], df["sm"], sm_fy)
    ]
    df["advertising_basis"] = ["allocated from FY" if y in ratio else "estimated (last FY ratio)" for y in df["year"]]

    df.index.name = "period_end"
    df.insert(0, "quarter", [_quarter_label(d) for d in df.index])
    keep = ["quarter", "gmv", "mrr", "sub_rev", "ms_rev", "revenue", "cost_of_revenue", "gross_profit", "sm",
            "advertising", "advertising_basis", "x_rd", "x_ga", "x_operating_income", "merchants_disclosed",
            "gaap_source", "form", "doc_url"]
    return df[keep].rename(columns={"x_rd": "rd", "x_ga": "ga", "x_operating_income": "operating_income"})


def reconciliation(kpis: pd.DataFrame, xa: pd.DataFrame, xq: pd.DataFrame) -> pd.DataFrame:
    """Text-extracted values vs XBRL, for the data-quality tab."""
    k = kpis.dropna(subset=["gmv"]).copy()
    k["period_end"] = pd.to_datetime(k["period_end"])
    k["revenue"] = k["sub_rev"] + k["ms_rev"]
    rows = []
    for _, r in k.iterrows():
        ref = xa if r.period_type == "FY" else xq
        if r.period_end not in ref.index:
            continue
        for m in ["revenue", "gross_profit", "sm"]:
            x = ref.loc[r.period_end].get(m)
            if pd.notna(x) and pd.notna(r[m]):
                rows.append(dict(period_end=r.period_end.date(), period_type=r.period_type, form=r.form, metric=m,
                                 text_value=r[m], xbrl_value=x, diff_pct=(r[m] - x) / x))
    return pd.DataFrame(rows)


def refresh(data_dir: str | pathlib.Path = "data", client: SECClient | None = None, full: bool = False,
            log=print) -> dict:
    data_dir = pathlib.Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    client = client or SECClient(cache_dir=pathlib.Path(".cache/sec"))
    kpi_path = data_dir / "filing_kpis.csv"
    old = pd.read_csv(kpi_path) if kpi_path.exists() and not full else pd.DataFrame(columns=KPI_COLS)

    cand = F.candidate_filings(F.list_filings(client))
    new = cand[~cand["accessionNumber"].isin(old["accession"])]
    log(f"{len(cand)} candidate filings, {len(new)} new")
    recs = []
    for _, row in new.iterrows():
        rec = F.parse_filing(client, row)
        log(f"  {row['form']} {row['reportDate']}: {'KPIs found' if rec.get('gmv') else 'no KPI table'}")
        recs.append(rec)
    kpis = pd.concat([old, pd.DataFrame(recs, columns=KPI_COLS)], ignore_index=True) if recs else old
    kpis = kpis.sort_values(["filing_date", "accession"])
    kpis.to_csv(kpi_path, index=False)

    companyfacts = X.fetch_companyfacts(client)
    facts = X.duration_facts(companyfacts)
    xa, xq = X.annual(facts), X.quarterly(facts)
    X.shares(companyfacts).to_csv(data_dir / "shares.csv")
    X.instants(companyfacts).to_csv(data_dir / "balance_sheet.csv")
    q = build_quarterly(kpis, xq, xa)
    q.to_csv(data_dir / "quarterly.csv")
    xa.to_csv(data_dir / "annual_xbrl.csv")
    reconciliation(kpis, xa, xq).to_csv(data_dir / "reconciliation.csv", index=False)

    coh_path = data_dir / "cohort_points.csv"
    old_coh = pd.read_csv(coh_path) if coh_path.exists() and not full else pd.DataFrame(columns=C.POINT_COLS)
    coh = C.refresh_cohort_points(client, kpis, cand, old_coh, log=log)
    coh.to_csv(coh_path, index=False)

    hc_path = data_dir / "headcount.csv"
    old_hc = pd.read_csv(hc_path) if hc_path.exists() and not full else pd.DataFrame(columns=P.HEADCOUNT_COLS)
    hc = P.refresh_headcount(client, kpis, cand, old_hc, log=log)
    hc.to_csv(hc_path, index=False)

    pay_path = data_dir / "payments.csv"
    old_pay = pd.read_csv(pay_path) if pay_path.exists() and not full else pd.DataFrame(columns=PM.COLS)
    pay = PM.refresh_payments(client, kpis, old_pay, log=log)
    pay.to_csv(pay_path, index=False)

    try:  # peer XBRL (SEC); a failure keeps the last saved file
        PR.refresh_peers(client, log=log).to_csv(data_dir / "peers.csv", index=False)
    except Exception as e:
        log(f"  peers: refresh failed ({e}); keeping previous file")

    panel = M.refresh_market(data_dir, log=log)  # official e-commerce statistics (not SEC)

    meta = {
        "refreshed_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "latest_quarter": q["quarter"].iloc[-1],
        "latest_filing_date": str(kpis.dropna(subset=["gmv"])["filing_date"].max()),
        "new_filings_parsed": int(len(new)),
        "quarters": int(len(q)),
        "cohort_charts": sorted(int(x) for x in coh["chart_fy"].unique()),
        "headcount_years": sorted(int(x) for x in hc["fy"]),
        "payments_quarters": int(PM.quarterly(pay)["payments_gmv"].notna().sum()),
        "market_panel_through": str(panel.pivot_table(index="period_end", columns="market", values="usd").dropna().index.max())[:10]
        if panel is not None else None,  # last quarter with every market
    }
    (data_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    log(json.dumps(meta))
    return meta
