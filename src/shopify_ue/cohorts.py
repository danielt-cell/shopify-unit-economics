"""Merchant cohorts from the "Revenue by Cohort" chart in each annual filing.

Every 40-F (FY2017-FY2023) and 10-K (FY2024+) carries a stacked bar chart of
annual revenue split by the year merchants joined. It is published only as an
image, so the values are read from its pixels:

  * bars are found as long vertical runs of non-background colour;
  * each bar is split into colour bands from the bottom up (oldest cohort first);
  * a band's value = its share of the bar's height x that year's reported revenue.

Using shares (not the axis) makes the read independent of axis ticks. The bar
heights themselves are a check: in a faithful read they are proportional to
reported revenue (FY2018-FY2023 charts agree within 1%).

Chart layout (FY2018+): bars for FY-3..FY; layers "pre-(FY-2)", FY-2, FY-1, FY.
FY2017 has three bars (2015-2017) and layers pre-2015, 2015, 2016, 2017.
The FY2016 chart shows billings, not revenue, and is not used.

Shopify re-assigns merchants between cohorts from one chart to the next (the
same cohort-year can differ by 20%+ across charts), so every metric is computed
inside one chart; the value shown is the median across the charts that contain
it (up to three), with the min-max range across charts alongside.
"""
from __future__ import annotations

import io
import re

import numpy as np
import pandas as pd

from .filings import ARCHIVE, _filing_docs
from .sec import SECClient

FIRST_CHART_FY = 2017
POINT_COLS = ["chart_fy", "accession", "image_url", "bar_year", "layer", "cohort_from", "cohort_to",
              "px", "bar_px", "share"]


# ---------------------------------------------------------------- finding the chart


def find_chart_image(client: SECClient, accession: str, form: str, primary_doc: str | None = None) -> str | None:
    """URL of the first image after the first mention of merchant cohorts in an annual filing."""
    base = f"{ARCHIVE}/{accession.replace('-', '')}"
    names = [primary_doc] if form == "10-K" and primary_doc else [d["name"] for d in _filing_docs(client, accession)]
    for name in [n for n in names if not re.match(r"R\d+\.htm", n)][:8]:
        raw = client.get_text(f"{base}/{name}")
        for m in re.finditer(r"merchant cohorts|revenue by cohort|historical cohorts", raw, re.I):
            img = re.search(r'<img[^>]+src="([^"]+\.(?:jpe?g|png|gif))"', raw[m.start():m.start() + 30000], re.I)
            if img:
                return f"{base}/{img.group(1)}"
    return None


# ---------------------------------------------------------------- reading the chart


def read_bars(img_bytes: bytes, min_run_frac: float = 0.06) -> list[dict]:
    """Stacked bars in a chart image, left to right; each with band heights (px) bottom-up."""
    from PIL import Image  # only needed when refreshing data

    a = np.asarray(Image.open(io.BytesIO(img_bytes)).convert("RGB")).astype(int)
    H, W, _ = a.shape
    dist_white = np.sqrt(((255 - a) ** 2).sum(-1))
    fg = (dist_white > 45) & (a.sum(-1) > 150)  # coloured or gray, not white, not black text/axes

    # longest vertical run of foreground per column
    runs = np.zeros((W, 3), dtype=int)  # length, top, bottom
    for x in range(W):
        col = fg[:, x]
        best, start, run = (0, 0, 0), 0, 0
        for y in range(H):
            if col[y]:
                start = y if run == 0 else start
                run += 1
                if run > best[0]:
                    best = (run, start, y)
            else:
                run = 0
        runs[x] = best

    cols = np.flatnonzero(runs[:, 0] > min_run_frac * H)
    groups: list[list[int]] = []
    for x in cols:
        if groups and x - groups[-1][-1] <= 2:
            groups[-1].append(int(x))
        else:
            groups.append([int(x)])
    groups = [g for g in groups if len(g) > 0.03 * W]  # drop legend swatches and text

    bars = []
    for g in groups:
        mid = g[len(g) // 5: len(g) - len(g) // 5]  # avoid anti-aliased / rounded edges
        bottom = int(np.median(runs[mid, 2]))
        top = int(np.median(runs[mid, 1]))
        prof = np.median(a[top:bottom + 1, mid, :], axis=1)
        bands = [[bottom, bottom, prof[-1]]]  # rows bottom..top, chained while the colour is similar
        for y in range(bottom - 1, top - 1, -1):
            c = prof[y - top]
            if np.abs(c - bands[-1][2]).max() < 22:
                bands[-1][1], bands[-1][2] = y, c
            else:
                bands.append([y, y, c])
        bands = [b for b in bands if b[0] - b[1] + 1 >= 3]  # drop separator / blend rows
        edges = [bottom + 0.5] + [(b0[1] + b1[0]) / 2 for b0, b1 in zip(bands, bands[1:])] + [top - 0.5]
        bars.append(dict(x0=g[0], x1=g[-1], bottom=bottom, top=top,
                         bands=[edges[i] - edges[i + 1] for i in range(len(edges) - 1)]))
    return bars


def label_bars(chart_fy: int, bars: list[dict]) -> pd.DataFrame:
    """Assign years and cohort layers to the bands; raises if the layout is not the expected one."""
    if len(bars) < 3:
        raise ValueError(f"FY{chart_fy}: found {len(bars)} bars")
    years = list(range(chart_fy - len(bars) + 1, chart_fy + 1))
    first = chart_fy - (len(bars[-1]["bands"]) - 2)  # first cohort with its own layer
    rows = []
    for yr, b in zip(years, bars):
        expected = max(1, yr - first + 2)
        if len(b["bands"]) != expected:
            raise ValueError(f"FY{chart_fy} bar {yr}: {len(b['bands'])} bands, expected {expected}")
        layers = [("pre", None, first - 1)] + [(str(c), c, c) for c in range(first, yr + 1)]
        bar_px = sum(b["bands"])
        for (name, c_from, c_to), px in zip(layers, b["bands"]):
            rows.append(dict(chart_fy=chart_fy, bar_year=yr, layer=name if name != "pre" else f"pre-{first}",
                             cohort_from=c_from, cohort_to=c_to, px=px, bar_px=bar_px, share=px / bar_px))
    return pd.DataFrame(rows)


def refresh_cohort_points(client: SECClient, kpis: pd.DataFrame, filings: pd.DataFrame | None,
                          old: pd.DataFrame, log=print) -> pd.DataFrame:
    """Read the cohort chart of every annual filing not yet in `old`."""
    annual = kpis[(kpis["period_type"] == "FY") & kpis["form"].isin(["40-F", "10-K"])].copy()
    annual["fy"] = pd.to_datetime(annual["period_end"]).dt.year
    annual = annual[annual["fy"] >= FIRST_CHART_FY].sort_values(["fy", "filing_date"]).drop_duplicates("fy", keep="last")
    done = set(old["chart_fy"]) if len(old) else set()
    prim = filings.set_index("accessionNumber")["primaryDocument"] if filings is not None else pd.Series(dtype=str)
    frames = [old] if len(old) else []
    for _, r in annual[~annual["fy"].isin(done)].iterrows():
        try:
            url = find_chart_image(client, r["accession"], r["form"], prim.get(r["accession"]))
            if url is None:
                log(f"  cohort chart FY{r.fy}: not found")
                continue
            pts = label_bars(int(r.fy), read_bars(client.get_bytes(url, cache=True)))
            pts.insert(1, "accession", r["accession"])
            pts.insert(2, "image_url", url)
            frames.append(pts)
            log(f"  cohort chart FY{r.fy}: {pts['bar_year'].nunique()} bars read")
        except Exception as e:  # a new chart style must not break the refresh; the data tests flag gaps
            log(f"  cohort chart FY{r.fy}: skipped ({e})")
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=POINT_COLS)
    return out[POINT_COLS].sort_values(["chart_fy", "bar_year"], kind="stable").reset_index(drop=True)


# ---------------------------------------------------------------- metrics


def values(points: pd.DataFrame, revenue: pd.Series) -> pd.DataFrame:
    """Band value in USD = share of bar x reported revenue of that year. `revenue` is indexed by fiscal year."""
    p = points.copy()
    p["revenue"] = p["bar_year"].map(revenue)
    p["value"] = p["share"] * p["revenue"]
    # bar height per $ relative to the chart's median: 0 means the bar is exactly proportional to reported revenue
    px_per_usd = p.drop_duplicates(["chart_fy", "bar_year"]).set_index(["chart_fy", "bar_year"])
    px_per_usd = px_per_usd["bar_px"] / px_per_usd["revenue"]
    med = px_per_usd.groupby(level=0).transform("median")
    p["bar_fit"] = [(px_per_usd / med - 1)[(c, y)] for c, y in zip(p["chart_fy"], p["bar_year"])]
    return p


def _upto(v: pd.DataFrame, chart: int, k: int, year: int) -> float:
    """Revenue in `year` from merchants who joined in or before `k`, as drawn in one chart (NaN if not separable)."""
    s = v[(v.chart_fy == chart) & (v.bar_year == year)]
    if s.empty:
        return np.nan
    pre_to = s["cohort_to"][s["cohort_from"].isna()].iloc[0]
    if k < pre_to:
        return np.nan
    return s.loc[s["cohort_to"] <= k, "value"].sum()


def _cohort(v: pd.DataFrame, chart: int, c: int, year: int) -> float:
    s = v[(v.chart_fy == chart) & (v.bar_year == year) & (v.cohort_from == c)]
    return s["value"].iloc[0] if len(s) else np.nan


def _collect(by_chart: dict[int, float]) -> dict:
    s = pd.Series(by_chart, dtype=float).dropna()
    if s.empty:
        return dict(value=np.nan, lo=np.nan, hi=np.nan, charts=0)
    return dict(value=s.median(), lo=s.min(), hi=s.max(), charts=len(s))


def yearly(v: pd.DataFrame, annual: pd.DataFrame) -> pd.DataFrame:
    """One row per fiscal year: retention of the existing base and the size/quality of the new cohort.

    annual: indexed by fiscal year with revenue, gross_profit, sm.
    """
    charts = sorted(v["chart_fy"].unique())
    years = sorted(v["bar_year"].unique())
    rows = []
    for t in years:
        prev_rev = annual["revenue"].get(t - 1, np.nan)
        nrr, mature, new = {}, {}, {}
        for c in charts:
            base_t = _upto(v, c, t - 1, t)  # everyone who joined before t
            if not np.isnan(base_t):
                nrr[c] = base_t / prev_rev
                new[c] = annual["revenue"].get(t) - base_t
            m_t, m_prev = _upto(v, c, t - 2, t), _upto(v, c, t - 2, t - 1)
            if not (np.isnan(m_t) or np.isnan(m_prev)):
                mature[c] = m_t / m_prev
        row = dict(year=t, revenue=annual["revenue"].get(t), sm=annual["sm"].get(t),
                   gross_margin=annual["gross_profit"].get(t) / annual["revenue"].get(t))
        for name, d in (("nrr", nrr), ("mature_nrr", mature), ("new_rev", new)):
            res = _collect(d)
            row[name] = res["value"]
            row[f"{name}_lo"], row[f"{name}_hi"], row[f"{name}_charts"] = res["lo"], res["hi"], res["charts"]
        rows.append(row)
    y = pd.DataFrame(rows).set_index("year")
    y["new_share"] = y["new_rev"] / y["revenue"]
    y["new_rev_per_sm"] = y["new_rev"] / y["sm"]
    y["growth_from_base"] = y["nrr"] - 1                     # contribution to growth from existing merchants
    y["growth_from_new"] = y["new_rev"] / y["revenue"].shift(1)  # contribution from the year's new cohort
    return y


def triangle(v: pd.DataFrame, annual: pd.DataFrame) -> pd.DataFrame:
    """One row per (cohort, age): revenue at age 1 (join year), 2 and 3; median across the charts showing it."""
    named = v[v["cohort_from"].notna()]
    rows = []
    for (c, yr), g in named.groupby(["cohort_from", "bar_year"]):
        res = _collect(dict(zip(g["chart_fy"], g["value"])))
        rows.append(dict(cohort=int(c), age=int(yr - c + 1), year=int(yr), revenue=res["value"],
                         lo=res["lo"], hi=res["hi"], charts=res["charts"]))
    t = pd.DataFrame(rows).sort_values(["cohort", "age"]).reset_index(drop=True)
    t["gross_profit"] = t["revenue"] * t["year"].map(annual["gross_profit"] / annual["revenue"])
    return t


def multiples(v: pd.DataFrame) -> pd.DataFrame:
    """Per cohort: age-2/age-1 and age-3/age-2 revenue multiples, each computed inside one chart."""
    rows = []
    for c in sorted(v["cohort_from"].dropna().unique().astype(int)):
        m21, m32 = {}, {}
        for ch in sorted(v["chart_fy"].unique()):
            a1, a2, a3 = (_cohort(v, ch, c, c + k) for k in range(3))
            if a1 > 0 and not np.isnan(a2):
                m21[ch] = a2 / a1
            if a2 > 0 and not np.isnan(a3):
                m32[ch] = a3 / a2
        r = dict(cohort=c)
        for name, d in (("m21", m21), ("m32", m32)):
            res = _collect(d)
            r[name], r[f"{name}_lo"], r[f"{name}_hi"], r[f"{name}_charts"] = res["value"], res["lo"], res["hi"], res["charts"]
        rows.append(r)
    return pd.DataFrame(rows).set_index("cohort")


def roi(tri: pd.DataFrame, annual: pd.DataFrame, acquisition_share: float = 1.0) -> pd.DataFrame:
    """Cumulative cohort gross profit per dollar of acquisition S&M spent in the cohort's join year."""
    cum = tri.sort_values("age").groupby("cohort")["gross_profit"].cumsum()
    t = tri.assign(cum_gp=cum)
    t["acq_sm"] = t["cohort"].map(annual["sm"]) * acquisition_share
    t["gp_per_sm"] = t["cum_gp"] / t["acq_sm"]
    return t.pivot(index="cohort", columns="age", values="gp_per_sm").rename(columns=lambda a: f"age{a}")


def annual_table(annual_xbrl: pd.DataFrame) -> pd.DataFrame:
    a = annual_xbrl.copy()
    a.index = pd.to_datetime(a.index).year
    return a[["revenue", "gross_profit", "sm"]]
