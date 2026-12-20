"""Extract operating KPIs (GMV, MRR, revenue mix, P&L lines) from filing text.

GMV and MRR are not XBRL-tagged, so they are read from the "Key Performance
Indicators" table of the MD&A:
  * 2015-2024 quarters: 6-K "results" filings (MD&A exhibit)
  * 2016-2023 years:    40-F annual MD&A exhibit
  * 2024+:              10-K / 10-Q (MD&A is in the main document)

Each value is checked against a plausibility band, which also decides whether
the table is in thousands or millions of USD.
"""
from __future__ import annotations

import html
import re

import pandas as pd

from . import CIK, CIK10
from .sec import SECClient

ARCHIVE = f"https://www.sec.gov/Archives/edgar/data/{CIK}"

# 6-Ks that never hold quarterly results
SKIP_6K = re.compile(
    r"press|circular|notice|conduct|annualreport|nomrd|agm|bfcm|blackfriday|dispos|tobias|ny\d",
    re.I,
)

# label -> (regex for row label, plausible USD range for a single period value)
# Ranges are deliberately wide; their main job is choosing thousands vs millions
# and rejecting % rows or stock-based-compensation rows that share a label.
ROWS = {
    "mrr": (r"monthly recurring revenue", (1e6, 5e9)),
    "gmv": (r"gross merchandise volume", (5e8, 5e12)),
    "sub_rev": (r"subscription solutions", (5e6, 5e10)),
    "ms_rev": (r"merchant solutions", (5e6, 5e11)),
    "total_rev": (r"total revenues?", (1e7, 5e11)),
    "gross_profit": (r"gross profit", (5e6, 5e11)),
    "sm": (r"sales and marketing", (5e6, 2e11)),
}
SCALES = (1e3, 1e6)  # tables are in thousands (to 2022) or millions (2023+)


_CELL = re.compile(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>")


def _flatten_row(m: re.Match) -> str:
    cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in _CELL.findall(m.group(0))]
    return "\n" + " | ".join(cells) + " |\n"


def html_to_text(raw: str) -> str:
    """Flatten HTML so each table row becomes one line with cells split by '|'."""
    t = re.sub(r"(?is)<(script|style|ix:header).*?</\1>", " ", raw)
    t = re.sub(r"(?is)<tr\b[^>]*>.*?</tr>", _flatten_row, t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ").replace("\u200b", "")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t)


_NUM = re.compile(r"^\(?\s*\$?\s*([\d,]+(?:\.\d+)?)\s*\)?$")


def row_values(text: str, label: str) -> list[float]:
    """First numeric cell of every table row whose label matches.

    Rows whose first number is followed by a '%' cell are skipped.
    """
    pat = re.compile(
        r"^[\s|]*" + label + r"(?:\s*\([^)|]*\))*\s*:?\s*\|(.*)$", re.I | re.M
    )
    out = []
    for m in pat.finditer(text):
        cells = [c.strip() for c in m.group(1).split("|")]
        for i, c in enumerate(cells):
            c = c.replace("$", "").strip()
            if not c:
                continue
            nm = _NUM.match(c)
            if not nm:
                break  # text cell before any number: not a data row
            nxt = next((x for x in cells[i + 1 :] if x.strip()), "")
            if nxt.startswith("%"):
                break
            out.append(float(nm.group(1).replace(",", "")))
            break
    return out


def pick(values: list[float], lo: float, hi: float, scales=SCALES) -> tuple[float | None, float | None]:
    """First value that lands in [lo, hi] after scaling; returns (usd, scale)."""
    for v in values:
        for s in scales:
            if lo <= v * s <= hi:
                return v * s, s
    return None, None


def extract_kpis(text: str) -> dict:
    """KPI values in USD. GMV fixes the document's unit (thousands vs millions):
    its plausible range is unambiguous, and every table in a filing shares it."""
    label, (lo, hi) = ROWS["gmv"]
    gmv, scale = pick(row_values(text, label), lo, hi)
    scales = (scale,) if scale else SCALES
    out: dict = {"gmv": gmv, "unit": scale}
    for key, (label, (lo, hi)) in ROWS.items():
        if key != "gmv":
            out[key] = pick(row_values(text, label), lo, hi, scales)[0]
    return out


_WORDS = {"one": 1, "two": 2, "three": 3}


def extract_merchant_count(text: str) -> float | None:
    """Year-end paying-merchant count from the Annual Information Form, e.g.
    'As of December 31, 2018, we had over 820,000 merchants'. Shopify stopped
    disclosing this after FY2021."""
    flat = re.sub(r"\s+", " ", text)
    m = re.search(
        r"As of December 31, \d{4},? we had (?:over |more than |approximately |nearly )?"
        r"(\d[\d,]*(?:\.\d+)?|one|two|three)\s*(million)?\s+merchants",
        flat,
        re.I,
    )
    if not m:
        return None
    raw = m.group(1).lower()
    n = float(_WORDS.get(raw, 0) or raw.replace(",", ""))
    return n * 1e6 if m.group(2) else n


def list_filings(client: SECClient) -> pd.DataFrame:
    sub = client.get_json(f"https://data.sec.gov/submissions/CIK{CIK10}.json")
    frames = [pd.DataFrame(sub["filings"]["recent"])]
    for f in sub["filings"].get("files", []):
        frames.append(pd.DataFrame(client.get_json(f"https://data.sec.gov/submissions/{f['name']}")))
    df = pd.concat(frames, ignore_index=True)
    return df[["accessionNumber", "filingDate", "reportDate", "form", "primaryDocument"]]


def candidate_filings(filings: pd.DataFrame) -> pd.DataFrame:
    f = filings.copy()
    q_end = f["reportDate"].str[5:].isin(["03-31", "06-30", "09-30", "12-31"])
    is_main = f["form"].isin(["10-Q", "10-K", "40-F"])
    is_6k = (f["form"] == "6-K") & q_end & ~f["primaryDocument"].str.contains(SKIP_6K)
    # 6-K results stop once Shopify moved to 10-Q/10-K (FY2025 onward)
    f = f[is_main | is_6k].copy()
    f["period_type"] = f["form"].map({"10-K": "FY", "40-F": "FY"}).fillna("Q")
    f.loc[(f["form"] == "6-K") & (f["reportDate"].str[5:] == "12-31"), "period_type"] = "skip"
    return f[f["period_type"] != "skip"].sort_values("filingDate").reset_index(drop=True)


def _filing_docs(client: SECClient, acc: str) -> list[dict]:
    idx = client.get_json(f"{ARCHIVE}/{acc.replace('-', '')}/index.json", cache=True)
    docs = [
        d
        for d in idx["directory"]["item"]
        if d["name"].lower().endswith(".htm") and not d["name"].startswith(acc)
    ]

    def rank(d):
        n = d["name"].lower()
        prio = 0 if re.search(r"md.?a|992|99-?2|management", n) else 1
        size = int(d.get("size") or 0)
        return (prio, -size)

    return sorted(docs, key=rank)


def parse_filing(client: SECClient, row: pd.Series) -> dict:
    """Find the document in a filing that carries the KPI table and extract it."""
    acc = row["accessionNumber"]
    base = f"{ARCHIVE}/{acc.replace('-', '')}"
    rec = {
        "accession": acc,
        "form": row["form"],
        "filing_date": row["filingDate"],
        "period_end": row["reportDate"],
        "period_type": row["period_type"],
        "doc_url": None,
        "merchants_disclosed": None,
    }
    if row["form"] in ("10-Q", "10-K"):
        docs = [{"name": row["primaryDocument"]}]
    else:
        docs = _filing_docs(client, acc)
    docs = [d for d in docs if not re.match(r"R\d+\.htm", d["name"])][:6]
    for d in docs:
        url = f"{base}/{d['name']}"
        text = html_to_text(client.get_text(url))
        if rec["period_type"] == "FY" and rec["merchants_disclosed"] is None:
            rec["merchants_disclosed"] = extract_merchant_count(text)
        if rec["doc_url"] is None:
            k = extract_kpis(text)
            if k["gmv"] is not None and k["mrr"] is not None:
                rec.update(k)
                rec["doc_url"] = url
                if rec["period_type"] == "Q":
                    break
    return rec
