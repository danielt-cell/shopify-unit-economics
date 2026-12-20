import pathlib
import sys

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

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
