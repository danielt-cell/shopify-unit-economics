"""Shopify GMV against a panel of major e-commerce markets (ex-China), from official statistics.

No free official series covers "global e-commerce ex-China", so the denominator
is a panel of the largest markets with official e-commerce statistics, in USD:

  market  source (free API)                                         unit / frequency
  US      Census Quarterly Retail E-Commerce, not adjusted (xlsx)   USD m, quarterly
  Canada  StatCan 20-10-0056, retail e-commerce, unadjusted        CAD k, monthly
  UK      ONS RSI JE2J, internet retail sales, all retailing       GBP m, average weekly, monthly/quarterly
  EU-27   Eurostat sts_trtu_m G47.91 net turnover index (calendar   index, monthly; level from
          adjusted), levelled with SBS annual turnover (sbs_ovw_act) annual EUR m anchors
  Japan   METI e-commerce market survey, B2C goods (data/market_manual.csv)  JPY, annual

FX: monthly average ECB reference rates (EUR crosses converted to USD).

Coverage differs by market (EU G47.91 counts only retailers whose main activity
is online/mail order; the others count all retailers' online sales), but each
series is consistent over time, so the panel's growth is meaningful. The share
is shown mainly as an index: Shopify GMV is global and also includes in-store
(POS) and B2B sales, so its level is not a true share of online retail.
"""
from __future__ import annotations

import io
import json
import pathlib
import re
import time
import zipfile

import numpy as np
import pandas as pd
import requests

UA = "shopify-unit-economics-dashboard (research; contact via repository)"
MARKETS = ["US", "EU-27", "UK", "Japan", "Canada"]
CURRENCY = {"US": "USD", "Canada": "CAD", "UK": "GBP", "EU-27": "EUR", "Japan": "JPY"}
PANEL_COLS = ["period_end", "market", "local", "currency", "usd_per_local", "usd", "basis"]


class Http:
    """Plain client for the statistics APIs. Sends no personal details (unlike the SEC client)."""

    def __init__(self, min_interval: float = 1.0):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA})
        self.min_interval, self._last = min_interval, 0.0

    def get(self, url: str, json: list | None = None) -> requests.Response:
        """GET (or POST when a JSON body is given) with throttling and retries.

        Some hosts answer bursts with an HTML "Access Denied" page, so that counts as a failure too."""
        err = None
        for attempt in range(5):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.s.post(url, json=json, timeout=120) if json is not None else self.s.get(url, timeout=120)
                if r.status_code == 200 and "Access Denied" not in r.text[:300]:
                    return r
                err = f"HTTP {r.status_code}"
            except requests.RequestException as e:  # connection resets happen on some of these hosts
                err = type(e).__name__
            time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"request failed ({err}): {url}")


# ---------------------------------------------------------------- fetchers (each returns a monthly or quarterly series)


def us_ecommerce(http: Http) -> pd.Series:
    """Quarterly, USD, indexed by quarter start: Census 'Estimated Quarterly U.S. Retail Sales (Not Adjusted)' table."""
    r = http.get("https://www.census.gov/retail/mrts/www/data/excel/tsnotadjustedsales.xlsx")
    x = pd.read_excel(io.BytesIO(r.content), header=None)
    out = {}
    for label, ecom in zip(x.iloc[:, 1], x.iloc[:, 3]):
        m = re.match(r"\s*(\d)(?:st|nd|rd|th) quarter (\d{4})", str(label))
        if m and pd.notna(ecom):
            out[pd.Period(f"{m.group(2)}Q{m.group(1)}", freq="Q").start_time] = float(ecom) * 1e6
    if not out:
        raise ValueError("Census e-commerce table: no quarters found")
    return pd.Series(out).sort_index()


def canada_ecommerce(http: Http) -> pd.Series:
    """Monthly, CAD. StatCan 20-10-0056: Canada, Retail trade [44-45], retail e-commerce sales, unadjusted."""
    r = http.get("https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorsAndLatestNPeriods",
                 json=[{"vectorId": 1446859482, "latestN": 400}])
    pts = r.json()[0]["object"]["vectorDataPoint"]
    return pd.Series({pd.Timestamp(p["refPer"]): p["value"] * 1e3 for p in pts if p["value"] is not None}).sort_index()


def uk_ecommerce(http: Http) -> pd.Series:
    """Monthly, GBP: ONS JE2J average weekly internet sales x weeks in the month."""
    r = http.get("https://www.ons.gov.uk/generator?format=csv&uri=/businessindustryandtrade/retailindustry/timeseries/je2j/drsi")
    rows = [line.split('","') for line in r.text.splitlines()]
    out = {}
    for row in rows:
        if len(row) != 2:
            continue
        label, val = row[0].strip('"'), row[1].strip('"')
        try:
            d = pd.to_datetime(label, format="%Y %b")
        except ValueError:
            continue
        out[d] = float(val) * 1e6 * d.days_in_month / 7
    return pd.Series(out).sort_index()


def _eurostat(http: Http, dataset: str, params: str) -> dict[str, float]:
    r = http.get(f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?{params}&format=JSON")
    d = r.json()
    inv = {v: k for k, v in d["dimension"]["time"]["category"]["index"].items()}
    n = len(inv)
    return {inv[int(k) % n]: float(v) for k, v in d["value"].items()}


def eu_ecommerce(http: Http) -> tuple[pd.Series, dict]:
    """Monthly, EUR: G47.91 net turnover index levelled to SBS annual turnover."""
    idx = _eurostat(http, "sts_trtu_m", "geo=EU27_2020&nace_r2=G4791&indic_bt=NETTUR&s_adj=CA&unit=I21&sinceTimePeriod=2015-01")
    idx = pd.Series({pd.Timestamp(k + "-01"): v for k, v in idx.items()}).sort_index()
    anchors = _eurostat(http, "sbs_ovw_act", "geo=EU27_2020&nace_r2=G4791&indic_sbs=NETTUR_MEUR")
    factors = {}
    for y, level in anchors.items():
        months = idx[idx.index.year == int(y)]
        if len(months) == 12:
            factors[int(y)] = level * 1e6 / months.sum()
    if not factors:
        raise ValueError("no Eurostat SBS anchor year with 12 months of index")
    f = float(np.mean(list(factors.values())))
    info = {"anchors_meur": anchors, "factor_spread": (max(factors.values()) / min(factors.values()) - 1) if len(factors) > 1 else 0.0}
    return idx * f, info


def fx(http: Http) -> pd.DataFrame:
    """Monthly average USD per unit of local currency, from ECB reference rates (all quoted per EUR)."""
    r = http.get("https://data-api.ecb.europa.eu/service/data/EXR/M.USD+GBP+JPY+CAD.EUR.SP00.A?format=csvdata&startPeriod=2010-01")
    d = pd.read_csv(io.StringIO(r.text), usecols=["CURRENCY", "TIME_PERIOD", "OBS_VALUE"])
    per_eur = d.pivot(index="TIME_PERIOD", columns="CURRENCY", values="OBS_VALUE")
    per_eur.index = pd.to_datetime(per_eur.index)
    usd = per_eur["USD"]  # USD per EUR
    out = pd.DataFrame({"EUR": usd, "GBP": usd / per_eur["GBP"], "JPY": usd / per_eur["JPY"], "CAD": usd / per_eur["CAD"]})
    out["USD"] = 1.0
    return out.sort_index()


# ---------------------------------------------------------------- panel


def _quarterly_from_monthly(local: pd.Series, fxm: pd.Series) -> pd.DataFrame:
    """Sum complete quarters; USD = sum of monthly local x monthly FX."""
    df = pd.DataFrame({"local": local, "usd": local * fxm.reindex(local.index)})
    df["q"] = df.index.to_period("Q")
    g = df.groupby("q").agg(local=("local", "sum"), usd=("usd", "sum"), n=("local", "count"), nfx=("usd", "count"))
    g = g[(g.n == 3) & (g.nfx == 3)]
    return g[["local", "usd"]]


def build_panel(http: Http, manual: pd.DataFrame, log=print) -> tuple[pd.DataFrame, dict]:
    f = fx(http)
    fq = f.groupby(f.index.to_period("Q")).mean()
    frames, info = [], {}

    us = us_ecommerce(http)
    q = pd.DataFrame({"local": us.values}, index=us.index.to_period("Q"))
    q["usd"] = q["local"]
    frames.append(q.assign(market="US", basis="reported"))

    for name, series, cur in (("Canada", canada_ecommerce(http), "CAD"), ("UK", uk_ecommerce(http), "GBP")):
        frames.append(_quarterly_from_monthly(series, f[cur]).assign(market=name, basis="reported"))

    eu, info["eu"] = eu_ecommerce(http)
    frames.append(_quarterly_from_monthly(eu, f["EUR"]).assign(market="EU-27", basis="index x annual level"))

    # Japan: annual -> quarters (a quarter of the year's total); years after the last survey extend the last growth rate
    jp = manual[manual.market == "Japan"].set_index("year")["value"].sort_index()
    last_year, growth = int(jp.index.max()), jp.iloc[-1] / jp.iloc[-2]
    quarters = pd.period_range(f"{int(jp.index.min())}Q1", fq.index.max(), freq="Q")
    rows = []
    for p in quarters:
        y = p.year
        val = jp[y] / 4 if y in jp.index else jp[last_year] * growth ** (y - last_year) / 4
        basis = "annual survey / 4" if y in jp.index else "extrapolated (last growth rate)"
        rows.append(dict(q=p, local=val, usd=val * fq.loc[p, "JPY"] if p in fq.index else np.nan, basis=basis))
    frames.append(pd.DataFrame(rows).set_index("q").assign(market="Japan"))

    panel = pd.concat(frames).dropna(subset=["usd"])
    panel["currency"] = panel["market"].map(CURRENCY)
    panel["usd_per_local"] = panel["usd"] / panel["local"]
    panel["period_end"] = panel.index.to_timestamp(how="end").normalize()
    for m in MARKETS:
        last = panel[panel.market == m]["period_end"].max()
        log(f"  market {m}: through {last.date() if pd.notna(last) else 'n/a'}")
    return panel.reset_index(drop=True)[PANEL_COLS].sort_values(["period_end", "market"]), info


def refresh_market(data_dir: pathlib.Path, log=print) -> pd.DataFrame | None:
    manual = pd.read_csv(data_dir / "market_manual.csv")
    try:
        panel, info = build_panel(Http(), manual, log=log)
    except Exception as e:  # a statistics API being down must not block the SEC refresh
        log(f"  market panel: skipped ({e})")
        return None
    panel.to_csv(data_dir / "market_panel.csv", index=False)
    (data_dir / "market_meta.json").write_text(json.dumps(info, indent=2, default=str))
    return panel


# ---------------------------------------------------------------- metrics


def share(panel: pd.DataFrame, quarterly: pd.DataFrame, base: str = "2019-12-31") -> pd.DataFrame:
    """Quarterly: panel size (only quarters where every market is present), Shopify GMV, TTM share and its index."""
    p = panel.copy()
    p["period_end"] = pd.to_datetime(p["period_end"])
    wide = p.pivot_table(index="period_end", columns="market", values="usd", aggfunc="sum")
    wide = wide[[m for m in MARKETS if m in wide]].dropna()
    q = quarterly.copy()
    q.index = pd.to_datetime(q.index)
    d = wide.join(q["gmv"], how="inner")
    d["panel"] = d[[m for m in MARKETS if m in d]].sum(axis=1)
    ttm = d.rolling(4).sum().add_suffix("_ttm")
    d = d.join(ttm)
    d["share"] = d["gmv_ttm"] / d["panel_ttm"]
    b = pd.Timestamp(base)
    d["share_index"] = d["share"] / d.loc[b, "share"] * 100 if b in d.index and pd.notna(d.loc[b, "share"]) else np.nan
    d["gmv_yoy"] = d["gmv_ttm"] / d["gmv_ttm"].shift(4) - 1
    d["panel_yoy"] = d["panel_ttm"] / d["panel_ttm"].shift(4) - 1
    d["gap_pp"] = d["gmv_yoy"] - d["panel_yoy"]
    d["share_change_pp"] = d["share"] - d["share"].shift(4)
    for m in MARKETS:
        if f"{m}_ttm" in d:
            d[f"{m}_yoy"] = d[f"{m}_ttm"] / d[f"{m}_ttm"].shift(4) - 1
    d["quarter"] = [f"{t.year} Q{(t.month - 1) // 3 + 1}" for t in d.index]
    return d


def local_growth(panel: pd.DataFrame) -> pd.DataFrame:
    """TTM growth by market in local currency (removes FX), for the latest quarters."""
    p = panel.copy()
    p["period_end"] = pd.to_datetime(p["period_end"])
    w = p.pivot_table(index="period_end", columns="market", values="local", aggfunc="sum").rolling(4).sum()
    return w / w.shift(4) - 1
