import pathlib
import sys

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shopify_ue import cohorts as C  # noqa: E402
from shopify_ue import market as MK  # noqa: E402
from shopify_ue import people as P  # noqa: E402
from shopify_ue.filings import extract_kpis, extract_merchant_count, html_to_text, row_values  # noqa: E402
from shopify_ue.metrics import Assumptions, compute  # noqa: E402

DATA = ROOT / "data"


# ---------------------------------------------------------------- parsing

KPI_THOUSANDS = """<table>
<tr><td><div>Monthly Recurring Revenue</div></td><td>$</td><td>105,249</td><td>$</td><td>89,931</td></tr>
<tr><td>Gross Merchandise Volume</td><td>$</td><td>43,199,952</td><td>$</td><td>37,346,886</td></tr>
<tr><td>Subscription solutions</td><td>344,761</td><td>320,681</td></tr>
<tr><td>Merchant solutions</td><td>858,862</td><td>667,966</td></tr>
<tr><td>Subscription solutions</td><td>28.6</td><td>%</td></tr>
</table>"""

KPI_MILLIONS = """<table>
<tr><td>Monthly Recurring Revenue</td><td>230</td><td>193</td></tr>
<tr><td>Gross Merchandise Volume</td><td>119,145</td><td>92,013</td></tr>
<tr><td>Subscription solutions</td><td>836</td><td>699</td></tr>
<tr><td>Merchant solutions</td><td>2,906</td><td>2,145</td></tr>
</table>"""


def test_units_thousands():
    k = extract_kpis(html_to_text(KPI_THOUSANDS))
    assert k["unit"] == 1e3
    assert k["gmv"] == pytest.approx(43_199_952e3)
    assert k["mrr"] == pytest.approx(105_249e3)
    assert k["sub_rev"] == pytest.approx(344_761e3)


def test_units_millions():
    k = extract_kpis(html_to_text(KPI_MILLIONS))
    assert k["unit"] == 1e6
    assert k["gmv"] == pytest.approx(119_145e6)
    assert k["ms_rev"] == pytest.approx(2_906e6)


def test_percent_rows_skipped():
    text = html_to_text("<table><tr><td>Merchant solutions</td><td>71.4</td><td>%</td></tr></table>")
    assert row_values(text, "merchant solutions") == []


@pytest.mark.parametrize("sentence,expected", [
    ("As of December 31, 2018, we had over 820,000 merchants from approximately 175 countries", 820_000),
    ("As of December 31, 2019, we had over one million merchants from approximately 175 countries", 1_000_000),
    ("As of December 31, 2021, we had approximately 2,063,000 merchants", 2_063_000),
])
def test_merchant_count(sentence, expected):
    assert extract_merchant_count(sentence) == expected


# ---------------------------------------------------------------- metrics


def test_metric_identities():
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end", parse_dates=True)
    a = Assumptions(annual_churn=0.25, acquisition_share=0.8)
    d = compute(q, a).dropna(subset=["ltv_cac"]).iloc[-1]
    assert d.ltv == pytest.approx(d.arpu * d.gross_margin / 0.25)
    assert d.cac == pytest.approx(0.8 * d.sm_ttm / (d.net_adds + 0.25 * d.avg_merchants))
    assert d.payback_months == pytest.approx(d.cac / (d.gp_per_merchant / 12))
    assert d.take_rate == pytest.approx(d.take_rate_ms + d.take_rate_sub)


def test_disclosed_merchants_reproduced():
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end", parse_dates=True)
    d = compute(q, Assumptions())
    disclosed = d["merchants_disclosed"].dropna()
    assert len(disclosed) >= 5
    assert (d.loc[disclosed.index, "merchants"] - disclosed).abs().max() < 1


# ---------------------------------------------------------------- data quality gate (runs in CI before commit)


def test_text_matches_xbrl():
    rec = pd.read_csv(DATA / "reconciliation.csv")
    assert len(rec) >= 50
    bad = rec[rec["diff_pct"].abs() > 0.005]
    assert bad.empty, f"filing text disagrees with XBRL:\n{bad}"


def test_quarters_complete():
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end", parse_dates=True)
    assert q.index.is_monotonic_increasing
    gaps = q.index.to_series().diff().dt.days.dropna()
    assert gaps.between(85, 95).all(), "missing quarter"
    assert q[["gmv", "mrr", "revenue", "gross_profit", "sm"]].notna().all().all()
    assert (q["revenue"].round(-6) == (q["sub_rev"] + q["ms_rev"]).round(-6)).all()


# ---------------------------------------------------------------- cohort charts


def _synthetic_chart(stacks: list[list[int]]) -> bytes:
    """A stacked bar chart like Shopify's: white background, axis line, legend swatches, bands of known height."""
    import io

    from PIL import Image, ImageDraw

    colors = [(52, 40, 190), (150, 140, 235), (140, 250, 200), (0, 130, 100)]
    img = Image.new("RGB", (800, 600), "white")
    d = ImageDraw.Draw(img)
    for i, c in enumerate(colors):  # legend swatches: must be ignored
        d.rectangle([60 + 90 * i, 20, 75 + 90 * i, 35], fill=c)
    base = 540
    for b, stack in enumerate(stacks):
        x0, y = 100 + 170 * b, base
        for h, c in zip(stack, colors):
            d.rectangle([x0, y - h + 1, x0 + 110, y], fill=c)
            y -= h
    d.line([60, base + 1, 760, base + 1], fill=(30, 30, 30), width=2)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_cohort_chart_reader():
    stacks = [[200], [230, 40], [250, 70, 30], [270, 80, 90, 60]]
    bars = C.read_bars(_synthetic_chart(stacks))
    assert [len(b["bands"]) for b in bars] == [1, 2, 3, 4]
    for b, s in zip(bars, stacks):
        assert b["bands"] == pytest.approx(s, abs=1.5)
    pts = C.label_bars(2025, bars)
    assert list(pts[pts.bar_year == 2025]["layer"]) == ["pre-2023", "2023", "2024", "2025"]
    with pytest.raises(ValueError):
        C.label_bars(2025, bars[::-1])


def test_cohort_data_quality():
    p = pd.read_csv(DATA / "cohort_points.csv")
    ann = C.annual_table(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0))
    latest_fy = int(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0, parse_dates=True).index.max().year)
    assert set(range(2017, latest_fy + 1)) <= set(p["chart_fy"]), "an annual cohort chart is missing"
    v = C.values(p, ann["revenue"])
    # bands of each bar add up to that year's reported revenue
    tot = v.groupby(["chart_fy", "bar_year"])["value"].sum()
    rev = tot.index.get_level_values(1).map(ann["revenue"])
    assert (tot / rev - 1).abs().max() < 1e-9
    # bars are drawn proportional to revenue: a bad read shows up as a bar out of line with the rest of its chart
    assert v["bar_fit"].abs().max() < 0.06
    y = C.yearly(v, ann)
    assert y.loc[2016:, "nrr"].between(0.9, 1.8).all()
    m = C.multiples(v)
    assert m["m21"].dropna().between(1.3, 3.5).all()


# ---------------------------------------------------------------- headcount


@pytest.mark.parametrize("sentence,fy,count,basis", [
    ("As of December 31, 2022, we had approximately 11,600 employees and contractors worldwide.", 2022, 11_600,
     "employees and contractors"),
    ("As of December 31, 2016 , Shopify had more than 1,900 employees and consultants.", 2016, 1_900,
     "employees and contractors"),
    ("As of December 31, 2025, Shopify had approximately 7,600 employees worldwide.", 2025, 7_600, "employees"),
])
def test_headcount_sentence(sentence, fy, count, basis):
    h = P.extract_headcount(sentence, fy)
    assert h["headcount"] == count and h["basis"] == basis


def test_headcount_wrong_year_ignored():
    # AIFs also mention the prior year ("We have grown from approximately 3,000 ... at December 31, 2017")
    assert P.extract_headcount("As of December 31, 2017, we had approximately 3,000 employees", 2018) is None


def test_headcount_data_quality():
    hc = pd.read_csv(DATA / "headcount.csv")
    latest_fy = int(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0, parse_dates=True).index.max().year)
    assert set(range(2016, latest_fy + 1)) <= set(hc["fy"]), "an annual headcount is missing"
    assert hc["headcount"].between(500, 100_000).all()
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end")
    d = P.per_employee(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0), hc, q).dropna(subset=["avg_headcount"])
    assert d["revenue_pe"].between(1e5, 1e7).all()
    assert d["opex_pe"].to_numpy() == pytest.approx((d["sm_pe"] + d["rd_pe"] + d["ga_pe"]).to_numpy())
    assert d["sm_pe"].to_numpy() == pytest.approx((d["advertising_pe"] + d["sm_other_pe"]).to_numpy())


# ---------------------------------------------------------------- market share panel


def test_market_share_identities():
    idx = pd.period_range("2019Q1", "2021Q4", freq="Q").to_timestamp(how="end").normalize()
    rows = [dict(period_end=d, market=m, usd=100.0 * (1.1 ** i) * w, local=1.0)
            for i, d in enumerate(idx) for m, w in zip(MK.MARKETS, [5, 2, 1, 1, 0.5])]
    q = pd.DataFrame({"gmv": [10.0 * (1.2 ** i) for i in range(len(idx))]}, index=idx)
    s = MK.share(pd.DataFrame(rows), q)
    last = s.iloc[-1]
    assert last.share == pytest.approx(last.gmv_ttm / last.panel_ttm)
    assert s.loc[pd.Timestamp("2019-12-31"), "share_index"] == pytest.approx(100)
    # Shopify grows 20%/quarter vs the market's 10%: it must be gaining share
    assert (s["gap_pp"].dropna() > 0).all()


def test_market_panel_quality():
    p = pd.read_csv(DATA / "market_panel.csv", parse_dates=["period_end"])
    assert set(MK.MARKETS) <= set(p["market"])
    assert (p["usd"] > 0).all()
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end")
    s = MK.share(p, q).dropna(subset=["share"])
    assert len(s) >= 20, "share series too short: a market is missing quarters"
    # the panel must reach Shopify's latest quarter, or the tab silently stops early
    assert s.index.max() >= pd.to_datetime(q.index).max() - pd.DateOffset(months=6)
    assert s["share"].between(0.01, 0.6).all()
    # US Census e-commerce is the anchor of the panel: quarterly values in a sane range
    us = p[(p.market == "US") & (p.period_end >= "2024-01-01")]["usd"]
    assert us.between(2e11, 6e11).all()
