"""Shopify Payments penetration and transaction & loan losses, from MD&A text.

Each MD&A states the quarter's payments volume in a sentence, in one of two forms:
  2018-2021: "...Shopify Payments penetration rate, which was 42.0%, resulting in GMV of $5.8 billion that was
              facilitated using Shopify Payments for the three months ended June 30, 2019."
  2021-:     "For the three months ended June 30, 2024, the Shopify Payments penetration rate was 61%, resulting in
              GMV of $41.1 billion that was facilitated using Shopify Payments."
Annual filings give the full year ("For the year ended December 31, 2024, ... was 61.9%, resulting in GMV of
$181.0 billion"), followed by the prior year as a comparative. When a fourth quarter is not stated it is
derived as the year minus the first three quarters.

"Transaction and loan losses" is an operating expense line from 2020 (payments fraud and chargebacks plus
Shopify Capital credit losses); Q4 = full year minus Q1-Q3.
"""
from __future__ import annotations

import re

import pandas as pd

from .filings import html_to_text, row_values
from .sec import SECClient

COLS = ["accession", "form", "period_end", "period_type", "payments_gmv", "penetration", "tll",
        "prior_fy_payments_gmv", "prior_fy_penetration"]

_DATE = r"([A-Z][a-z]+ \d{1,2}, ?\d{4})"
_Q_OLD = re.compile(r"penetration rate, which was ([\d.]+) ?% ?, resulting in GMV of \$ ?([\d.,]+) billion that was "
                    r"facilitated using Shopify Payments for the three months ended " + _DATE)
_Q_NEW = re.compile(r"For the three months ended " + _DATE + r" ?, the Shopify Payments penetration rate was ([\d.]+) ?% ?, "
                    r"resulting in GMV of \$ ?([\d.,]+) billion")
_FY = re.compile(r"For the year ended December 31, ?(\d{4}) ?, the Shopify Payments penetration rate was ([\d.]+) ?% ?, "
                 r"resulting in GMV of \$ ?([\d.,]+) billion[^.]*?\. This compares to a penetration rate of ([\d.]+) ?% ?, "
                 r"resulting in GMV of \$ ?([\d.,]+) billion")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def extract(text: str, period_end: pd.Timestamp, period_type: str) -> dict:
    flat = re.sub(r"\s+", " ", text)
    out: dict = {}
    q = None
    for m in _Q_NEW.finditer(flat):
        if pd.Timestamp(m.group(1)).normalize() == period_end:
            q = (_num(m.group(2)), _num(m.group(3)))
            break
    if q is None:
        for m in _Q_OLD.finditer(flat):
            if pd.Timestamp(m.group(3)).normalize() == period_end:
                q = (_num(m.group(1)), _num(m.group(2)))
                break
    if period_type == "FY":
        for m in _FY.finditer(flat):
            if int(m.group(1)) == period_end.year:
                out.update(fy_penetration=_num(m.group(2)) / 100, fy_payments_gmv=_num(m.group(3)) * 1e9,
                           prior_fy_penetration=_num(m.group(4)) / 100, prior_fy_payments_gmv=_num(m.group(5)) * 1e9)
                break
    if q:
        out.update(penetration=q[0] / 100, payments_gmv=q[1] * 1e9)
    return out


def quarter_history(text: str, label: str = r"transaction and loan losses") -> list[float]:
    """The eight-quarter table row (most recent quarter first), or [] if the filing has none."""
    pat = re.compile(r"^[\s|]*" + label + r"\s*\|(.*)$", re.I | re.M)
    for m in pat.finditer(text):
        cells = [c.replace("$", "").strip() for c in m.group(1).split("|")]
        cells = [c for c in cells if c]
        if len(cells) >= 8 and not any("%" in c for c in cells):
            try:
                return [float(c.replace(",", "")) for c in cells[:8]]
            except ValueError:
                continue
    return []


def refresh_payments(client: SECClient, kpis: pd.DataFrame, old: pd.DataFrame, log=print) -> pd.DataFrame:
    """One row per filing with a KPI table: quarter (or full-year) payments GMV, penetration and TLL."""
    k = kpis.dropna(subset=["doc_url"]).copy()
    done = set(old["accession"]) if len(old) else set()
    rows = []
    for _, r in k[~k["accession"].isin(done)].iterrows():
        pe = pd.Timestamp(r["period_end"]).normalize()
        text = html_to_text(client.get_text(r["doc_url"]))
        ext = extract(text, pe, r["period_type"])
        tll = row_values(text, r"transaction and loan losses")
        rec = dict(accession=r["accession"], form=r["form"], period_end=pe.date().isoformat(), period_type=r["period_type"],
                   tll=tll[0] * float(r["unit"]) if tll and pd.notna(r["unit"]) else None,
                   payments_gmv=ext.get("payments_gmv"), penetration=ext.get("penetration"),
                   prior_fy_payments_gmv=ext.get("prior_fy_payments_gmv"), prior_fy_penetration=ext.get("prior_fy_penetration"))
        unit = float(r["unit"]) if pd.notna(r["unit"]) else None
        for i, v in enumerate(quarter_history(text) if unit else []):
            rows.append(dict(accession=r["accession"], form=r["form"], period_type="Qhist", tll=v * unit,
                             period_end=(pe - pd.offsets.QuarterEnd(i) if i else pe).date().isoformat()))
        if r["period_type"] == "FY":  # keep the full year separately; the quarter (if stated) goes in its own row
            rows.append({**rec, "period_type": "FY", "payments_gmv": ext.get("fy_payments_gmv"),
                         "penetration": ext.get("fy_penetration")})
            rows.append({**rec, "period_type": "Q4", "tll": None, "prior_fy_payments_gmv": None, "prior_fy_penetration": None})
        else:
            rows.append(rec)
    new = pd.DataFrame(rows, columns=COLS)
    if len(new):
        log(f"  payments/losses: {new['payments_gmv'].notna().sum()} values from {len(new)} new rows")
    out = pd.concat([old, new], ignore_index=True) if len(old) else new
    return out[COLS].sort_values(["period_end", "period_type"]).reset_index(drop=True)


def _year(q: pd.DataFrame, end: pd.Timestamp) -> pd.DataFrame:
    return q[(q.index > end - pd.DateOffset(years=1)) & (q.index <= end)]


def quarterly(raw: pd.DataFrame) -> pd.DataFrame:
    """Quarterly payments GMV and transaction & loan losses.

    A quarter that no filing states is backed out of its full year when the other three are known
    (Q4 from 2024 on; Q1 2018, the first quarter before the sentence appeared). `*_derived` flags them.
    Transaction and loan losses before 2020 come from the eight-quarter table in each filing (Q2 2018 on).
    """
    r = raw.copy()
    r["period_end"] = pd.to_datetime(r["period_end"])
    q = r[r.period_type.isin(["Q", "Q4"])].groupby("period_end")[["payments_gmv", "penetration", "tll"]].first()
    # quarters before the line had its own table row come from the earliest eight-quarter table that shows them
    hist = r[r.period_type == "Qhist"].sort_values("accession").groupby("period_end")["tll"].first()
    q = q.reindex(q.index.union(hist.index))
    q["tll"] = q["tll"].fillna(hist)
    fy = r[r.period_type == "FY"].set_index("period_end")
    totals = {"payments_gmv": fy["payments_gmv"].dropna().to_dict(), "tll": fy["tll"].dropna().to_dict()}
    for end, v in fy["prior_fy_payments_gmv"].dropna().items():  # comparative year in each annual filing
        totals["payments_gmv"].setdefault(end - pd.DateOffset(years=1), v)
    for col, tot in totals.items():
        q[f"{col}_derived"] = False
        for end, total in tot.items():
            if end not in q.index:
                q.loc[end] = None
                q.loc[end, [f"{c}_derived" for c in totals if f"{c}_derived" in q]] = False
            q = q.sort_index()
            yr = _year(q, end)
            miss = yr.index[yr[col].isna()]
            if len(yr) == 4 and len(miss) == 1:
                q.loc[miss[0], col] = total - yr[col].sum()
                q.loc[miss[0], f"{col}_derived"] = True
    return q.sort_index()
