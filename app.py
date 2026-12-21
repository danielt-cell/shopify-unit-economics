"""Shopify dashboard - Streamlit.

Data: SEC EDGAR (XBRL company facts + MD&A text of 10-Q/10-K/40-F/6-K filings),
refreshed by GitHub Actions and on demand from the sidebar.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = pathlib.Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from shopify_ue import cohorts as C  # noqa: E402
from shopify_ue import market as MK  # noqa: E402
from shopify_ue import owner as O  # noqa: E402
from shopify_ue import payments as PM  # noqa: E402
from shopify_ue import peers as PR  # noqa: E402
from shopify_ue import people as P  # noqa: E402
from shopify_ue.metrics import Assumptions, compute, sensitivity  # noqa: E402

DATA = ROOT / "data"

# ---------------------------------------------------------------- palette
INK, INK2 = "#191919", "#666666"
GRID, AXIS = "#e7e7e7", "#c2c2c2"
S1, S2, S3 = "#257de0", "#f47230", "#00b894"  # categorical slots 1-3 (validated set)
S4 = "#f2a600"  # slot 4: adjacent-pair use only (stacked bars), never scatter
S5 = "#ee7fac"  # slot 5: same rule
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

st.set_page_config(page_title="Shopify Dashboard", layout="wide")
st.markdown(
    """<style>
    [data-testid="stMetricValue"] {font-size: 1.7rem;}
    .op {font-size: 1.6rem; color: #666; text-align: center; padding-top: 1.6rem;}
    </style>""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------- formatting


def usd(x: float, d: int = 1) -> str:
    if pd.isna(x):
        return "n/a"
    a = abs(x)
    if d == 0 and a < 1e6:  # per-merchant amounts: show whole dollars
        return f"${x:,.0f}"
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"${x / div:,.{d}f}{suf}"
    return f"${x:,.0f}"


def pct(x: float, d: int = 1) -> str:
    return "n/a" if pd.isna(x) else f"{x * 100:.{d}f}%"


def mult(x: float) -> str:
    return "n/a" if pd.isna(x) else f"{x:.1f}x"


def delta(cur, prev, kind="pct"):
    if pd.isna(cur) or pd.isna(prev) or prev == 0:
        return None
    if kind == "pp":
        return f"{(cur - prev) * 100:+.1f} pp YoY"
    if kind == "pp2":
        return f"{(cur - prev) * 100:+.2f} pp YoY"
    if kind == "x":
        return f"{cur - prev:+.1f}x YoY"
    if kind == "mo":
        return f"{cur - prev:+.1f} mo YoY"
    return f"{cur / prev - 1:+.0%} YoY"


# ---------------------------------------------------------------- data


@st.cache_data(show_spinner=False)
def load(mtime: float) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    q = pd.read_csv(DATA / "quarterly.csv", index_col="period_end", parse_dates=True)
    rec = pd.read_csv(DATA / "reconciliation.csv")
    meta = json.loads((DATA / "metadata.json").read_text())
    return q, rec, meta


@st.cache_data(show_spinner=False)
def run(q: pd.DataFrame, a: Assumptions) -> pd.DataFrame:
    return compute(q, a)


@st.cache_data(show_spinner=False)
def load_people(mtime: float, merchants: pd.Series) -> pd.DataFrame:
    return P.per_employee(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0), pd.read_csv(DATA / "headcount.csv"),
                          pd.read_csv(DATA / "quarterly.csv", index_col="period_end"), merchants)


@st.cache_data(show_spinner=False)
def load_market(mtime: float):
    panel = pd.read_csv(DATA / "market_panel.csv")
    q_ = pd.read_csv(DATA / "quarterly.csv", index_col="period_end")
    meta_ = json.loads((DATA / "market_meta.json").read_text()) if (DATA / "market_meta.json").exists() else {}
    return panel, MK.share(panel, q_), MK.local_growth(panel), meta_


@st.cache_data(show_spinner=False)
def load_cohorts(mtime: float):
    ann = C.annual_table(pd.read_csv(DATA / "annual_xbrl.csv", index_col=0))
    v = C.values(pd.read_csv(DATA / "cohort_points.csv"), ann["revenue"])
    tri = C.triangle(v, ann)
    return ann, v, C.yearly(v, ann), tri, C.multiples(v)


@st.cache_data(show_spinner=False)
def sens_grid(q: pd.DataFrame, a: Assumptions, churns: tuple, shares: tuple, field: str) -> pd.DataFrame:
    return sensitivity(q, a, list(churns), list(shares), field)


def _csv(name: str, **kw) -> pd.DataFrame:
    return pd.read_csv(DATA / name, **kw)


@st.cache_data(show_spinner=False)
def load_per_share(mtime: float) -> pd.DataFrame:
    return O.per_share(_csv("annual_xbrl.csv", index_col=0), _csv("shares.csv", index_col=0),
                       _csv("balance_sheet.csv", index_col=0), _csv("quarterly.csv", index_col="period_end"))


@st.cache_data(show_spinner=False)
def load_payments(mtime: float) -> pd.DataFrame:
    return O.payments(PM.quarterly(_csv("payments.csv")), _csv("quarterly.csv", index_col="period_end"))


@st.cache_data(show_spinner=False)
def load_credit(mtime: float):
    return O.credit(PM.quarterly(_csv("payments.csv")), _csv("quarterly.csv", index_col="period_end"),
                    _csv("balance_sheet.csv", index_col=0), _csv("annual_xbrl.csv", index_col=0))


@st.cache_data(show_spinner=False)
def load_peers(mtime: float) -> pd.DataFrame:
    return PR.metrics(_csv("peers.csv"))


def data_mtime() -> float:
    return (DATA / "quarterly.csv").stat().st_mtime


# ---------------------------------------------------------------- chart helpers


def style(fig: go.Figure, yfmt: str = "", height: int = 340, ytitle: str = "") -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=40, b=8),
        paper_bgcolor="white",
        plot_bgcolor="white",
        font=dict(family=FONT, color=INK2, size=12),
        hovermode="x unified",
        hoverlabel=dict(font=dict(family=FONT, color=INK), bgcolor="white", bordercolor=AXIS),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None, font=dict(color=INK2), traceorder="normal"),
        bargap=0.25,
        barcornerradius=4,
    )
    fig.update_xaxes(showgrid=False, linecolor=AXIS, ticks="outside", tickcolor=AXIS)
    if fig.layout.showlegend is not False and len([t for t in fig.data if t.showlegend is not False]) > 1:
        fig.update_layout(margin=dict(t=78), legend=dict(y=1.0, yanchor="bottom"),
                          title=dict(y=0.97, yanchor="top"))
    if any(getattr(t, "mode", None) == "markers+text" for t in fig.data):
        fig.update_layout(margin=dict(r=110))
    fig.update_yaxes(gridcolor=GRID, zeroline=True, zerolinecolor=AXIS, tickformat=yfmt,
                     title=dict(text=ytitle, font=dict(color=INK2)), rangemode="tozero")
    return fig


def line(fig, x, y, name, color, fmt, label_end=True, dash=None, hover_fmt=None, short=None):
    fig.add_trace(go.Scatter(x=x, y=y, name=name, mode="lines", line=dict(color=color, width=2, dash=dash),
                             hovertemplate=f"%{{y:{hover_fmt or fmt}}}"))
    if label_end:
        s = pd.Series(list(y), index=list(x)).dropna()
        if len(s):
            fig.add_trace(go.Scatter(x=[s.index[-1]], y=[s.iloc[-1]], mode="markers+text", showlegend=False,
                                     marker=dict(color=color, size=8, line=dict(color="white", width=2)),
                                     text=[short or name], textposition="middle right", textfont=dict(color=INK2),
                                     hoverinfo="skip", cliponaxis=False))
    return fig


def show(fig, table: pd.DataFrame | None = None, key: str = ""):
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=key or None)
    if table is not None:
        with st.expander("Table view"):
            st.dataframe(table, width="stretch")


def table_of(df: pd.DataFrame, cols: dict[str, tuple[str, callable]]) -> pd.DataFrame:
    out = pd.DataFrame({"Quarter": df["quarter"]})
    for c, (label, f) in cols.items():
        out[label] = df[c].map(f)
    return out.set_index("Quarter")


# ---------------------------------------------------------------- sidebar

with st.sidebar:
    st.header("Assumptions")
    st.caption("Shopify does not disclose churn or new-merchant counts. Set them here and press **Apply**; every chart "
               "recomputes.")
    with st.form("assumptions", border=False):
        churn = st.slider("Annual merchant churn", 0.05, 0.60, 0.30, 0.01, format="%.2f",
                          help="Share of the average paying-merchant base lost per year. Drives gross adds (CAC) and lifetime (LTV).")
        acq = st.slider("Share of S&M spent on acquisition", 0.40, 1.00, 1.00, 0.05, format="%.2f",
                        help="100% treats all sales & marketing as customer acquisition (conservative CAC).")
        uplift = st.slider("MRR per merchant uplift from 2023 price increase", 0.0, 0.40, 0.20, 0.01, format="%.2f",
                           help="Used to estimate merchant counts after Shopify stopped disclosing them (FY2021). "
                                "~20% keeps the merchant base flat through the Q2 2023 repricing.")
        with st.expander("Advanced LTV settings"):
            disc = st.slider("Discount rate", 0.0, 0.20, 0.0, 0.01, format="%.2f")
            growth = st.slider("Annual gross-profit growth per retained merchant", 0.0, 0.20, 0.0, 0.01, format="%.2f",
                               help="Expansion from merchants growing GMV on the platform.")
        st.form_submit_button("Apply", type="primary", width="stretch")
    a = Assumptions(annual_churn=churn, acquisition_share=acq, arpu_uplift=uplift, discount_rate=disc, gp_growth=growth)

    st.divider()
    st.header("Data")
    if st.button("Pull latest filings from SEC", width="stretch"):
        from shopify_ue.build import refresh

        if "SEC_USER_AGENT" in st.secrets:
            os.environ["SEC_USER_AGENT"] = st.secrets["SEC_USER_AGENT"]
        with st.status("Checking SEC EDGAR for new filings...", expanded=True) as s:
            m = refresh(DATA, log=s.write)
            s.update(label=f"Up to date: {m['new_filings_parsed']} new filing(s) parsed", state="complete")
        st.cache_data.clear()

q, rec, meta = load(data_mtime())
df = run(q, a)

with st.sidebar:
    quarters = df.dropna(subset=["ltv_cac"])["quarter"].tolist()
    asof = st.selectbox("As-of quarter", quarters[::-1], index=0)
    st.caption(f"Latest filing parsed: {meta['latest_filing_date']} · data updated {meta['refreshed_at_utc']} UTC · checked daily by GitHub Actions")

i = df.index[df["quarter"] == asof][0]
cur = df.loc[i]
prev = df.shift(4).loc[i]
hist = df.loc[:i].dropna(subset=["ltv_cac"])

# ---------------------------------------------------------------- header

st.title("Shopify dashboard")
st.caption(
    f"As of **{asof}** (trailing twelve months) · Source: SEC EDGAR, Shopify Inc. (CIK 1594805): "
    f"XBRL financial data and MD&A of 10-Q / 10-K / 40-F / 6-K filings · Customer = paying merchant"
)

k = st.columns(4)
k[0].metric("LTV / CAC", mult(cur.ltv_cac), delta(cur.ltv_cac, prev.ltv_cac, "x"), border=True)
k[1].metric("CAC payback", f"{cur.payback_months:.1f} months", delta(cur.payback_months, prev.payback_months, "mo"),
            delta_color="inverse", border=True)
k[2].metric("LTV per merchant", usd(cur.ltv, 0), delta(cur.ltv, prev.ltv), border=True)
k[3].metric("CAC per merchant", usd(cur.cac, 0), delta(cur.cac, prev.cac), delta_color="inverse", border=True)
k = st.columns(4)
k[0].metric("GMV (TTM)", usd(cur.gmv_ttm), delta(cur.gmv_ttm, prev.gmv_ttm), border=True)
k[1].metric("Paying merchants (est.)", f"{cur.merchants / 1e6:.2f}M", delta(cur.merchants, prev.merchants), border=True)
k[2].metric("GMV per merchant (TTM)", usd(cur.gmv_per_merchant, 0), delta(cur.gmv_per_merchant, prev.gmv_per_merchant), border=True)
k[3].metric("Take rate (revenue / GMV)", pct(cur.take_rate, 2), delta(cur.take_rate, prev.take_rate, "pp2"), border=True)

(tab_over, tab_coh, tab_ppl, tab_mkt, tab_ps, tab_cr, tab_peer, tab_ltv, tab_cac, tab_gmv, tab_sens,
 tab_data) = st.tabs(["Overview", "Cohorts", "People", "Market share", "Per share", "Credit risk", "Peers", "LTV build",
                      "CAC build", "GMV & take rate", "Sensitivity", "Data & method"])

# ---------------------------------------------------------------- overview
with tab_over:
    trough = hist.loc[hist["ltv_cac"].idxmin()]
    peak = hist.loc[hist["ltv_cac"].idxmax()]
    st.markdown(
        f"- **LTV/CAC is {mult(cur.ltv_cac)}** in {asof}: each merchant returns {mult(cur.ltv_cac)} its acquisition cost in "
        f"lifetime gross profit, and the CAC is recovered in **{cur.payback_months:.1f} months**.\n"
        f"- The range since 2017: a peak of {mult(peak.ltv_cac)} ({peak.quarter}, the pandemic merchant surge) and a trough of "
        f"{mult(trough.ltv_cac)} ({trough.quarter}, as S&M grew faster than the merchant base).\n"
        f"- GMV per merchant is {usd(cur.gmv_per_merchant, 0)} a year, and Shopify keeps {pct(cur.take_rate, 2)} of it as revenue "
        f"({pct(cur.take_rate_ms, 2)} from merchant solutions, mainly payments)."
    )
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, hist.index, hist["ltv_cac"], "LTV / CAC", S1, ".1f", label_end=False, hover_fmt=".1f")
        fig.add_hline(y=3, line=dict(color=AXIS, width=1), annotation_text="3x rule of thumb",
                      annotation_font_color=INK2, annotation_position="bottom right")
        fig.update_layout(title=dict(text="LTV / CAC", font=dict(color=INK, size=15)), showlegend=False)
        show(style(fig, ".1f", ytitle="x"), table_of(hist, {"ltv_cac": ("LTV/CAC", mult)}), "ov1")
    with c2:
        fig = go.Figure()
        line(fig, hist.index, hist["payback_months"], "Per-merchant estimate", S1, ".1f", short="Per merchant")
        line(fig, hist.index, hist["agg_payback_months"], "Aggregate: S&M / incremental gross profit", S2, ".1f", short="Aggregate")
        fig.update_layout(title=dict(text="CAC payback (months)", font=dict(color=INK, size=15)))
        show(style(fig, ".0f", ytitle="months"),
             table_of(hist, {"payback_months": ("Per-merchant (mo)", lambda x: f"{x:.1f}"),
                             "agg_payback_months": ("Aggregate (mo)", lambda x: f"{x:.1f}" if pd.notna(x) else "n/a")}),
             "ov2")
    st.caption("The aggregate line needs no merchant-count or churn assumption: it divides TTM sales & marketing by the "
               "year-over-year increase in TTM gross profit. It is a stricter, net-of-churn view and a useful cross-check.")

# ---------------------------------------------------------------- cohorts


def ranged(fig, x, y, lo, hi, name, color, fmt):
    """Line with markers and a whisker for the min-max across Shopify's charts."""
    fig.add_trace(go.Scatter(
        x=x, y=y, name=name, mode="lines+markers", line=dict(color=color, width=2),
        marker=dict(color=color, size=8, line=dict(color="white", width=2)),
        error_y=dict(type="data", symmetric=False, array=hi - y, arrayminus=y - lo, color=color, thickness=1, width=4),
        customdata=list(zip(lo, hi)),
        hovertemplate=f"%{{y:{fmt}}} (charts: %{{customdata[0]:{fmt}}} to %{{customdata[1]:{fmt}}})"))
    return fig


def bars_with_range(fig, x, y, lo, hi, name, color, fmt):
    fig.add_bar(x=x, y=y, name=name, marker_color=color,
                error_y=dict(type="data", symmetric=False, array=(hi - y).fillna(0), arrayminus=(y - lo).fillna(0),
                             color=INK2, thickness=1, width=3),
                hovertemplate=f"%{{y:{fmt}}}")
    return fig


with tab_coh:
    ann, cv, cy_all, ctri, cmul = load_cohorts((DATA / "cohort_points.csv").stat().st_mtime)
    croi = C.roi(ctri, ann, a.acquisition_share)
    cy = cy_all.loc[cy_all.index >= 2016]  # 2015 rests on a single chart (FY2017) with no prior-year bar
    L = int(cy.index.max())
    pre = cy.loc[2017:2019]
    c21 = int(cmul["m21"].last_valid_index())
    c32 = int(cmul["m32"].last_valid_index())
    r2 = int(croi["age2"].last_valid_index())

    def vs(cur, prev, kind, ref):
        if pd.isna(cur) or pd.isna(prev):
            return None
        d = cur - prev
        return f"{d * 100:+.1f} pp vs {ref}" if kind == "pp" else f"{d:+.2f}x vs {ref}"

    st.subheader("Is Shopify's merchant base getting better or worse?")
    st.caption(
        f"Fiscal years, read from the *Revenue by Cohort* chart in each annual filing (FY{min(cv.chart_fy)}–FY{max(cv.chart_fy)}). "
        "A cohort is the merchants who joined in a given year. Each point is the median across the charts that show it "
        "(up to three); whiskers show the range. This tab ignores the as-of quarter.")
    k = st.columns(4)
    k[0].metric(f"Revenue retention, all existing merchants ({L})", pct(cy.nrr[L], 0),
                vs(cy.nrr[L], cy.nrr[L - 1], "pp", L - 1), border=True,
                help="Revenue this year from merchants who joined before this year ÷ total revenue last year. "
                     "Above 100% means the existing base grew even after merchants who left.")
    k[1].metric(f"Revenue retention, merchants 2+ years old ({L})", pct(cy.mature_nrr[L], 0),
                vs(cy.mature_nrr[L], cy.mature_nrr[L - 1], "pp", L - 1), border=True,
                help="Same measure for cohorts that joined two or more years earlier: past the first-year ramp, so it "
                     "isolates how mature merchants grow (GMV, payments, plan upgrades) net of churn.")
    k[2].metric(f"{c21} cohort: year-2 revenue ÷ year-1", f"{cmul.m21[c21]:.2f}x",
                vs(cmul.m21[c21], cmul.m21[c21 - 1], "x", f"{c21 - 1} cohort"), border=True,
                help="Year 1 is the join year (a partial year), so a multiple near 2x is normal. Higher = the cohort "
                     "ramped faster.")
    k[3].metric(f"{r2} cohort: gross profit by year 2 per $ of S&M", f"${croi.age2[r2]:.2f}",
                f"{croi.age2[r2] - croi.age2[r2 - 1]:+.2f} vs {r2 - 1} cohort" if r2 - 1 in croi.index else None,
                border=True,
                help="Cumulative gross profit from the cohort in its first two years ÷ acquisition S&M in its join year "
                     "(sidebar share of S&M). Above $1 = the cohort has paid back its acquisition year's marketing.")

    trough = int(cy.nrr.idxmin())
    st.markdown(
        f"- **Existing merchants:** revenue from merchants already on the platform grew **{pct(cy.nrr[L] - 1, 0)}** in {L}, "
        f"up from a trough of {pct(cy.nrr[trough] - 1, 0)} in {trough}, but still below the "
        f"{pct(pre.nrr.mean() - 1, 0)} average of 2017–2019 and far from the 2020–21 surge.\n"
        f"- **Mature merchants (2+ years):** {pct(cy.mature_nrr[L] - 1, 0)} growth in {L} vs "
        f"{pct(cy.mature_nrr[L - 1] - 1, 0)} in {L - 1}, against {pct(pre.mature_nrr.mean() - 1, 0)} in 2017–2019: "
        f"{'back at or above' if cy.mature_nrr[L] >= pre.mature_nrr.mean() else 'below'} the pre-pandemic pace.\n"
        f"- **New cohorts:** each new cohort roughly doubles its revenue in its first full year "
        f"({mult(cmul.m21.min())} to {mult(cmul.m21.max())} across cohorts); the {c32} cohort then grew "
        f"{pct(cmul.m32[c32] - 1, 0)} in its third year.\n"
        f"- **Acquisition efficiency:** cohorts since 2021 return less gross profit per \\$ of join-year S&M than the "
        f"2015–2020 cohorts (by year 3: {croi.age3.loc[2021:].min():.2f}–{croi.age3.loc[2021:].max():.2f} vs "
        f"{croi.age3.loc[:2020].min():.2f}–{croi.age3.loc[:2020].max():.2f}). "
        + (f"By year 2 it has improved since the {int(croi.age2.loc[2021:].idxmin())} cohort "
           f"(\\${croi.age2.loc[2021:].min():.2f} → \\${croi.age2[r2]:.2f} for the {r2} cohort)."
           if croi.age2[r2] > croi.age2.loc[2021:].min() else
           f"By year 2 the {r2} cohort is the weakest since 2021 (\\${croi.age2[r2]:.2f})."))

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        ranged(fig, cy.index, cy.nrr, cy.nrr_lo, cy.nrr_hi, "All existing merchants", S1, ".0%")
        ranged(fig, cy.index, cy.mature_nrr, cy.mature_nrr_lo, cy.mature_nrr_hi, "Merchants 2+ years old", S2, ".0%")
        fig.add_hline(y=1, line=dict(color=AXIS, width=1), annotation_text="100% = base flat",
                      annotation_font_color=INK2, annotation_position="bottom right")
        fig.update_layout(title=dict(text="Revenue retention of the existing base", font=dict(color=INK, size=15)))
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({
            "All existing": cy.nrr.map(pct), "range": [f"{pct(l, 0)}–{pct(h, 0)}" for l, h in zip(cy.nrr_lo, cy.nrr_hi)],
            "2+ years": cy.mature_nrr.map(pct),
            "range ": [f"{pct(l, 0)}–{pct(h, 0)}" for l, h in zip(cy.mature_nrr_lo, cy.mature_nrr_hi)],
            "charts": cy.nrr_charts}).rename_axis("Year"), "coh1")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=cy.index, y=cy.growth_from_base, name="From merchants already on Shopify", marker_color=S1,
                    hovertemplate="%{y:.0%}")
        fig.add_bar(x=cy.index, y=cy.growth_from_new, name="From the year's new cohort", marker_color=S2,
                    hovertemplate="%{y:.0%}")
        fig.update_layout(barmode="relative", title=dict(text="Revenue growth by source", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, ".0%")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Existing merchants": cy.growth_from_base.map(pct), "New cohort": cy.growth_from_new.map(pct),
                                "Total revenue growth": (cy.revenue / cy.revenue.shift(1) - 1).map(pct),
                                "New cohort revenue": cy.new_rev.map(usd), "New cohort % of revenue": cy.new_share.map(pct),
                                "New cohort revenue per $ S&M": cy.new_rev_per_sm.map(lambda x: f"${x:.2f}")}
                               ).rename_axis("Year"), "coh2")

    c1, c2 = st.columns(2)
    with c1:
        m = cmul.loc[cmul.index >= 2016]
        fig = go.Figure()
        bars_with_range(fig, m.index, m.m21, m.m21_lo, m.m21_hi, "Year 2 ÷ year 1 (first full year)", S1, ".2f")
        bars_with_range(fig, m.index, m.m32, m.m32_lo, m.m32_hi, "Year 3 ÷ year 2", S2, ".2f")
        fig.add_hline(y=1, line=dict(color=AXIS, width=1))
        fig.update_layout(barmode="group", title=dict(text="How each cohort ramps (revenue multiple)", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, ".1f", ytitle="x")
        fig.update_xaxes(dtick=1, title="Cohort (join year)")
        show(fig, m[["m21", "m32"]].map(lambda x: f"{x:.2f}x" if pd.notna(x) else "n/a")
             .rename(columns={"m21": "Year 2 ÷ 1", "m32": "Year 3 ÷ 2"}).rename_axis("Cohort"), "coh3")
    with c2:
        r = croi.loc[croi.index >= 2016]
        fig = go.Figure()
        for col_, name, color in (("age1", "Join year", S1), ("age2", "By year 2", S2), ("age3", "By year 3", S3)):
            fig.add_bar(x=r.index, y=r[col_], name=name, marker_color=color, hovertemplate="$%{y:.2f}")
        fig.add_hline(y=1, line=dict(color=AXIS, width=1), annotation_text="$1 = join-year S&M recovered",
                      annotation_font_color=INK2, annotation_position="top right")
        fig.update_layout(barmode="group",
                          title=dict(text="Cumulative gross profit per $ of join-year S&M", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, "$.1f")
        fig.update_xaxes(dtick=1, title="Cohort (join year)")
        show(fig, r.map(lambda x: f"${x:.2f}" if pd.notna(x) else "n/a")
             .rename(columns={"age1": "Join year", "age2": "By year 2", "age3": "By year 3"}).rename_axis("Cohort"), "coh4")

    # revenue by merchant tenure: joined this year / last year / earlier
    last = ctri[ctri.age == 2].set_index("year")["revenue"]
    ten = pd.DataFrame({"this": cy.new_rev, "last": last.reindex(cy.index)})
    ten["older"] = cy.revenue - ten["this"] - ten["last"]
    fig = go.Figure()
    for col_, name, color in (("older", "Joined 2+ years earlier", S1), ("last", "Joined the year before", S2),
                              ("this", "Joined this year", S3)):
        fig.add_bar(x=ten.index, y=ten[col_] / 1e9, name=name, marker_color=color, hovertemplate="$%{y:,.2f}B")
    fig.update_layout(barmode="stack", title=dict(text="Revenue by merchant tenure", font=dict(color=INK, size=15)))
    fig.update_traces(marker_line=dict(color="white", width=2))
    fig = style(fig, "$,.0f", height=320)
    fig.update_yaxes(ticksuffix="B")
    fig.update_xaxes(dtick=1)
    show(fig, (ten.div(cy.revenue, axis=0)).map(pct).rename(
        columns={"this": "Joined this year", "last": "Joined year before", "older": "Joined 2+ years earlier"}
    ).rename_axis("Year (% of revenue)"), "coh5")

    with st.expander("Cohort revenue by age ($M): median across charts, with range"):
        tri = ctri.assign(cell=[f"{v_ / 1e6:,.0f}" + (f" ({lo / 1e6:,.0f}–{hi / 1e6:,.0f})" if n_ > 1 else "")
                                for v_, lo, hi, n_ in zip(ctri.revenue, ctri.lo, ctri.hi, ctri.charts)])
        st.dataframe(tri.pivot(index="cohort", columns="age", values="cell")
                     .rename(columns=lambda x: f"Year {x}").rename_axis("Cohort"), width="stretch")

    st.caption(
        "How to read it: year 1 is the join year, a partial year, so first-full-year growth near 2x is mechanical. "
        "Retention here is net revenue retention, not a merchant count: it includes price increases (2023 plan prices), "
        "payments adoption and merchants' own GMV growth, net of merchants who left. S&M funds more than acquisition, so "
        "gross profit per $ of S&M is a conservative view (lower the acquisition share in the sidebar to change it). "
        "Shopify re-assigns merchants between cohorts from one year's chart to the next, so the same cohort-year can "
        "differ across charts; every metric is computed inside one chart and the median across charts is shown.")

# ---------------------------------------------------------------- people (HCM)


def pe(x: float) -> str:
    """Per-employee dollars: $512K, $1.47M."""
    if pd.isna(x):
        return "n/a"
    sign = "−" if x < 0 else ""
    return f"{sign}${abs(x) / 1e6:,.2f}M" if abs(x) >= 1e6 else f"{sign}${abs(x) / 1e3:,.0f}K"


with tab_ppl:
    q4 = df[df.index.month == 12]
    merch = pd.Series(q4["avg_merchants"].values, index=q4.index.year)
    pp_all = load_people((DATA / "headcount.csv").stat().st_mtime, merch)
    pp = pp_all.dropna(subset=["avg_headcount"])
    L = int(pp.index.max())
    cur_p, prev_p = pp.loc[L], pp.loc[L - 1]
    pk = int(pp_all["headcount"].idxmax())

    st.subheader("Workforce productivity")
    st.caption(
        "Fiscal years. Headcount is the year-end figure in each annual filing (rounded by Shopify, not split by function); "
        "per-employee figures divide the year's results by average headcount (start + end ÷ 2). Through FY2023 the count "
        "includes contractors; from FY2024 it is employees only, which flatters later per-employee figures a little. "
        "Spend by function is per *total* employee: it measures intensity, not each team's productivity.")

    k = st.columns(4)
    k[0].metric(f"Revenue per employee ({L})", pe(cur_p.revenue_pe), delta(cur_p.revenue_pe, prev_p.revenue_pe), border=True)
    k[1].metric("Gross profit per employee", pe(cur_p.gross_profit_pe), delta(cur_p.gross_profit_pe, prev_p.gross_profit_pe),
                border=True)
    k[2].metric("EBIT per employee (ex-impairments)", pe(cur_p.ebit_adj_pe), delta(cur_p.ebit_adj_pe, prev_p.ebit_adj_pe),
                border=True, help="GAAP operating income plus asset impairments and the 2023 logistics write-down (XBRL). "
                                  f"GAAP EBIT per employee: {pe(cur_p.operating_income_pe)}.")
    k[3].metric("Free cash flow per employee", pe(cur_p.fcf_pe), delta(cur_p.fcf_pe, prev_p.fcf_pe), border=True,
                help="Operating cash flow − capital expenditure.")
    k = st.columns(4)
    k[0].metric(f"Employees (end of {L})", f"{cur_p.headcount:,.0f}", delta(cur_p.headcount, prev_p.headcount),
                delta_color="off", border=True, help=f"Filing wording: \"{cur_p.qualifier} {cur_p.headcount:,.0f} {cur_p.basis}\"")
    k[1].metric("GMV per employee", pe(cur_p.gmv_pe), delta(cur_p.gmv_pe, prev_p.gmv_pe), border=True)
    k[2].metric("Paying merchants per employee (est.)", f"{cur_p.merchants_pe:,.0f}", delta(cur_p.merchants_pe, prev_p.merchants_pe),
                border=True, help="Average estimated merchants (sidebar uplift assumption) ÷ average headcount.")
    k[3].metric("Stock-based comp per employee", pe(cur_p.sbc_pe), delta(cur_p.sbc_pe, prev_p.sbc_pe), delta_color="off",
                border=True, help=f"SBC is {pct(cur_p.sbc_pct_rev)} of revenue in {L} ({pct(pp.loc[pk, 'sbc_pct_rev'])} in {pk}).")

    st.markdown(
        f"- **A smaller team running a bigger business.** Headcount peaked at {pp_all.loc[pk, 'headcount']:,.0f} in {pk} and "
        f"was {cur_p.headcount:,.0f} at the end of {L} ({cur_p.headcount / pp_all.loc[pk, 'headcount'] - 1:+.0%}), while revenue went "
        f"from {usd(pp_all.loc[pk, 'revenue'])} to {usd(cur_p.revenue)} ({cur_p.revenue / pp_all.loc[pk, 'revenue'] - 1:+.0%}). "
        f"The drop follows workforce reductions in Q3 2022 and Q2 2023 ($30M and $148M of severance) and the Q2 2023 "
        f"sale of the logistics businesses, whose staff left with them.\n"
        f"- **Productivity:** revenue per employee is {pe(cur_p.revenue_pe)} in {L}, {cur_p.revenue_pe / pp.loc[pk, 'revenue_pe']:.1f}x "
        f"the {pk} level ({pe(pp.loc[pk, 'revenue_pe'])}); gross profit per employee is {pe(cur_p.gross_profit_pe)}.\n"
        f"- **Profit per head:** EBIT ex-impairments went from {pe(pp.loc[pk, 'ebit_adj_pe'])} per employee in {pk} to "
        f"{pe(cur_p.ebit_adj_pe)}, and free cash flow from {pe(pp.loc[pk, 'fcf_pe'])} to {pe(cur_p.fcf_pe)}.\n"
        f"- **Spend per head rose too:** operating expense excluding advertising is {pe(cur_p.opex_ex_adv_pe)} per employee vs "
        f"{pe(pp.loc[pk, 'opex_ex_adv_pe'])} in {pk}. Fewer people, but more spend per person: pay, cloud, partner payouts and other "
        f"costs that the filings do not split between people and non-people. Gross profit per $ of operating expense is "
        f"{cur_p.gp_per_opex:.2f} vs {pp.loc[pk, 'gp_per_opex']:.2f}.\n"
        f"- **Equity cost of talent:** stock-based compensation fell from {pct(pp.loc[pk, 'sbc_pct_rev'])} of revenue in {pk} "
        f"to {pct(cur_p.sbc_pct_rev)} in {L}.".replace("$", "\\$"))

    yrs = pp_all.index
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=pp_all["headcount"], name="Year-end headcount", marker_color=S1, hovertemplate="%{y:,.0f}",
                    customdata=pp_all["basis"], text=None)
        fig.add_vline(x=2023.5, line=dict(color=AXIS, width=1, dash="dot"))
        fig.add_annotation(x=2023.5, y=1, yref="paper", text="employees only →", showarrow=False, xanchor="left",
                           font=dict(color=INK2, size=11))
        fig.update_layout(title=dict(text="Employees (year-end)", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, ",.0f")
        fig.update_xaxes(dtick=1)
        show(fig, pp_all[["headcount", "qualifier", "basis"]].assign(headcount=lambda d: d.headcount.map("{:,.0f}".format))
             .rename(columns={"headcount": "Employees", "qualifier": "Filing wording", "basis": "Counts"}).rename_axis("Year"), "ppl1")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=pp.index, y=pp.revenue_growth, name="Revenue growth", marker_color=S1, hovertemplate="%{y:.0%}")
        fig.add_bar(x=pp.index, y=pp.headcount_growth, name="Headcount growth", marker_color=S2, hovertemplate="%{y:.0%}")
        fig.update_layout(barmode="group", title=dict(text="Revenue growth vs headcount growth", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Revenue growth": pp.revenue_growth.map(pct), "Headcount growth": pp.headcount_growth.map(pct),
                                "Gap (pp)": (pp.jaws * 100).map("{:+.0f}".format)}).rename_axis("Year"), "ppl2")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, pp.index, pp.revenue_pe, "Revenue per employee", S1, "$,.0f", short="Revenue")
        line(fig, pp.index, pp.gross_profit_pe, "Gross profit per employee", S2, "$,.0f", short="Gross profit")
        fig.update_layout(title=dict(text="Revenue and gross profit per employee", font=dict(color=INK, size=15)))
        fig = style(fig, "$~s")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Revenue / employee": pp.revenue_pe.map(pe), "Gross profit / employee": pp.gross_profit_pe.map(pe),
                                "GMV / employee": pp.gmv_pe.map(pe),
                                "Merchants / employee": pp.merchants_pe.map(lambda x: f"{x:,.0f}")}).rename_axis("Year"), "ppl3")
    with c2:
        fig = go.Figure()
        line(fig, pp.index, pp.ebit_adj_pe, "EBIT ex-impairments", S1, "$,.0f", label_end=False)
        line(fig, pp.index, pp.fcf_pe, "Free cash flow", S2, "$,.0f", label_end=False)
        line(fig, pp.index, pp.operating_income_pe, "GAAP EBIT", S3, "$,.0f", dash="dot", label_end=False)
        fig.update_layout(title=dict(text="Profit and cash flow per employee", font=dict(color=INK, size=15)))
        fig = style(fig, "$~s")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"GAAP EBIT": pp.operating_income_pe.map(pe), "EBIT ex-impairments": pp.ebit_adj_pe.map(pe),
                                "EBIT ex-imp. + SBC": pp.ebit_adj_plus_sbc_pe.map(pe), "Free cash flow": pp.fcf_pe.map(pe),
                                "Impairments & write-downs": (pp.impairment + pp.disposal_writedown).map(usd)}
                               ).rename_axis("Year"), "ppl4")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        for col_, name, color in (("rd_pe", "R&D", S1), ("sm_other_pe", "S&M ex-advertising", S2),
                                  ("advertising_pe", "Advertising", S3), ("ga_pe", "G&A", S4)):
            fig.add_bar(x=pp.index, y=pp[col_], name=name, marker_color=color, hovertemplate="$%{y:,.0f}")
        fig.update_layout(barmode="stack", title=dict(text="Operating expense per employee, by function", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, "$~s")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"R&D": pp.rd_pe.map(pe), "S&M ex-adv.": pp.sm_other_pe.map(pe), "Advertising": pp.advertising_pe.map(pe),
                                "G&A": pp.ga_pe.map(pe), "Total opex": pp.opex_pe.map(pe),
                                "Opex mix R&D / S&M / G&A": [f"{r:.0%} / {m:.0%} / {g:.0%}" for r, m, g in
                                                             zip(pp.rd / pp.opex, pp.sm / pp.opex, pp.ga / pp.opex)]}
                               ).rename_axis("Year"), "ppl5")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=pp.index, y=pp.sbc_pe, name="Stock-based compensation per employee", marker_color=S1,
                    customdata=pp.sbc_pct_rev, hovertemplate="$%{y:,.0f} (%{customdata:.1%} of revenue)")
        fig.update_layout(title=dict(text="Stock-based compensation per employee", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, "$~s")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"SBC / employee": pp.sbc_pe.map(pe), "SBC % revenue": pp.sbc_pct_rev.map(pct),
                                "SBC % opex": pp.sbc_pct_opex.map(pct)}).rename_axis("Year"), "ppl6")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, pp.index, pp.gmv_pe, "GMV per employee", S1, "$,.0f", label_end=False)
        fig.update_layout(title=dict(text="GMV per employee", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, "$~s")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"GMV / employee": pp.gmv_pe.map(pe)}).rename_axis("Year"), "ppl7")
    with c2:
        fig = go.Figure()
        line(fig, pp.index, pp.gp_per_opex, "Gross profit per $ of operating expense", S1, ".2f", label_end=False)
        fig.add_hline(y=1, line=dict(color=AXIS, width=1), annotation_text="1.0 = gross profit covers opex",
                      annotation_font_color=INK2, annotation_position="bottom right")
        fig.update_layout(title=dict(text="Gross profit per $ of operating expense", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, ".1f")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"GP / opex": pp.gp_per_opex.map("{:.2f}".format)}).rename_axis("Year"), "ppl8")

    with st.expander("Headcount sources"):
        hc_src = pd.read_csv(DATA / "headcount.csv")
        st.dataframe(hc_src[["fy", "headcount", "qualifier", "basis", "sentence", "doc_url"]], width="stretch", hide_index=True,
                     column_config={"fy": st.column_config.NumberColumn("Year", format="%d"),
                                    "headcount": st.column_config.NumberColumn("Employees", format="%,.0f"),
                                    "qualifier": "Wording", "basis": "Counts", "sentence": "Filing text",
                                    "doc_url": st.column_config.LinkColumn("Source", display_text="open")})
    st.caption(
        "Limits: the filings give one rounded headcount a year and no split by function, region or employee type, so "
        "metrics per function use total employees. Operating expense mixes people costs (salaries, SBC) with non-people "
        "costs (advertising, cloud, partner payouts), which the filings do not separate. Results for the year in progress "
        "are not shown because headcount is only disclosed at year-end.")

# ---------------------------------------------------------------- market share

MARKET_COLORS = dict(zip(MK.MARKETS, [S1, S2, S3, S4, S5]))  # fixed per market, never by rank

with tab_mkt:
    panel, ms_all, lg, mmeta = load_market((DATA / "market_panel.csv").stat().st_mtime)
    ms = ms_all.dropna(subset=["share"])
    cur_m = ms.iloc[-1]
    yago = ms.shift(4).iloc[-1]
    base_q = ms.index[0]
    gaining = (ms["gap_pp"].dropna() > 0)
    streak = int((~gaining[::-1]).cumsum().eq(0).sum())

    st.subheader("Is Shopify gaining or losing share?")
    st.caption(
        "Shopify GMV (trailing twelve months) ÷ e-commerce in a panel of the largest markets with official statistics: "
        "US, EU-27, UK, Japan and Canada, in USD. China is excluded by construction; the panel covers roughly 60% of "
        "e-commerce outside China. Shopify's GMV is global and includes in-store (POS) and B2B sales, so the level overstates "
        "its online share. Read the **index and the growth gap**, not the level. This tab ignores the as-of quarter.")

    k = st.columns(4)
    k[0].metric(f"Share index ({cur_m.quarter}, {base_q.year} Q4 = 100)", f"{cur_m.share_index:,.0f}",
                f"{cur_m.share_index - yago.share_index:+.0f} pts YoY", border=True)
    k[1].metric("Shopify GMV ÷ panel e-commerce (TTM)", pct(cur_m.share), delta(cur_m.share, yago.share, "pp"), border=True,
                help="Upper-bound proxy: the numerator includes POS, B2B and countries outside the panel.")
    k[2].metric("Shopify GMV growth (TTM)", pct(cur_m.gmv_yoy, 0), border=True)
    k[3].metric("Panel e-commerce growth (TTM, USD)", pct(cur_m.panel_yoy, 0),
                f"gap {cur_m.gap_pp * 100:+.0f} pp in Shopify's favour" if cur_m.gap_pp > 0 else f"gap {cur_m.gap_pp * 100:+.0f} pp",
                delta_color="off", border=True)

    peak_gap = ms["gap_pp"].idxmax()
    low_gap = ms.loc[peak_gap:, "gap_pp"].idxmin()
    st.markdown((
        f"- **Gaining share:** Shopify's GMV grew **{pct(cur_m.gmv_yoy, 0)}** over the last twelve months against "
        f"**{pct(cur_m.panel_yoy, 0)}** for e-commerce in the panel markets, a gap of {cur_m.gap_pp * 100:+.0f} pp. "
        + (f"It has outgrown the market in every one of the {len(gaining)} quarters measured.\n" if gaining.all() else
           f"It has outgrown the market in {gaining.sum()} of the {len(gaining)} quarters measured"
           + (f", including each of the last {streak}.\n" if streak >= 2 else ".\n"))
        + 
        f"- **Index:** {cur_m.share_index:,.0f} vs 100 in {base_q.year} Q4: Shopify's GMV is {cur_m.share_index / 100:.1f}x as large "
        f"relative to the panel as before the pandemic. The gap peaked in {ms.loc[peak_gap, 'quarter']} "
        f"({ms.loc[peak_gap, 'gap_pp'] * 100:+.0f} pp) and bottomed at {ms.loc[low_gap, 'gap_pp'] * 100:+.0f} pp in "
        f"{ms.loc[low_gap, 'quarter']}; "
        + ("it has widened again since.\n" if cur_m.gap_pp > ms.loc[low_gap, "gap_pp"] + 0.02 else "it is near that low now.\n")
        + f"- **Market backdrop:** panel e-commerce grew {pct(cur_m.panel_yoy, 0)} in USD. In local currency the latest "
        f"twelve-month growth was " + ", ".join(f"{m} {pct(lg[m].dropna().iloc[-1], 0)}" for m in MK.MARKETS if m in lg) + ".\n"
        f"- **What the gap includes:** the growth gap mixes online share gains with Shopify's own expansion into in-store "
        f"(POS) and B2B sales and into markets outside the panel. Shopify has said it had about 14% of US e-commerce in "
        f"2025, up from 12% in 2024, on the same Census base."
    ).replace("$", "\\$"))

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, ms.index, ms.share_index, "Share index", S1, ",.0f", label_end=False)
        fig.add_hline(y=100, line=dict(color=AXIS, width=1), annotation_text=f"{base_q.year} Q4 = 100",
                      annotation_font_color=INK2, annotation_position="bottom right")
        fig.update_layout(title=dict(text="Shopify share index: GMV ÷ panel e-commerce (TTM)", font=dict(color=INK, size=15)),
                          showlegend=False)
        show(style(fig, ",.0f"), table_of(ms, {"share_index": ("Index", lambda x: f"{x:,.0f}"),
                                                "share": ("GMV ÷ panel", pct),
                                                "gmv_ttm": ("Shopify GMV (TTM)", usd),
                                                "panel_ttm": ("Panel e-commerce (TTM)", usd)}), "mkt1")
    with c2:
        g = ms.dropna(subset=["gmv_yoy", "panel_yoy"])
        fig = go.Figure()
        line(fig, g.index, g.gmv_yoy, "Shopify GMV", S1, ".0%", short="Shopify")
        line(fig, g.index, g.panel_yoy, "Panel e-commerce", S2, ".0%", short="Market")
        fig.update_layout(title=dict(text="Growth: Shopify vs the market (TTM, USD)", font=dict(color=INK, size=15)))
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(g, {"gmv_yoy": ("Shopify GMV", pct), "panel_yoy": ("Panel", pct),
                               "gap_pp": ("Gap (pp)", lambda x: f"{x * 100:+.1f}")}), "mkt2")

    c1, c2 = st.columns(2)
    with c1:
        t = ms.dropna(subset=["panel_ttm"])
        fig = go.Figure()
        for m in MK.MARKETS:
            fig.add_bar(x=t.index, y=t[f"{m}_ttm"] / 1e9, name=m, marker_color=MARKET_COLORS[m], hovertemplate="$%{y:,.0f}B")
        fig.update_layout(barmode="stack", title=dict(text="Panel e-commerce by market (TTM, USD)", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=1))
        fig = style(fig, "$,.0f")
        fig.update_yaxes(ticksuffix="B")
        show(fig, table_of(t, {f"{m}_ttm": (m, usd) for m in MK.MARKETS}), "mkt3")
    with c2:
        lgv = lg.loc[(lg.index >= ms.index[0] + pd.DateOffset(months=12)) & (lg.index <= ms.index.max())].dropna(how="all")
        fig = go.Figure()
        for m in MK.MARKETS:
            if m in lgv:
                line(fig, lgv.index, lgv[m], m, MARKET_COLORS[m], ".0%", label_end=False)
        fig.update_layout(title=dict(text="E-commerce growth by market (TTM, local currency)", font=dict(color=INK, size=15)))
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        show(fig, lgv.map(pct).rename_axis("Quarter end"), "mkt4")

    with st.expander("Sources and coverage"):
        last = panel.assign(period_end=pd.to_datetime(panel.period_end)).groupby("market").agg(
            through=("period_end", "max"), basis=("basis", lambda b: ", ".join(sorted(set(b)))))
        src = pd.DataFrame({
            "Source": {"US": "Census, Quarterly Retail E-Commerce (not adjusted)",
                       "EU-27": "Eurostat sts_trtu_m, G47.91 net turnover index, levelled with SBS annual turnover",
                       "UK": "ONS retail sales, internet sales, all retailing (JE2J)",
                       "Japan": "METI e-commerce market survey, B2C goods (annual)",
                       "Canada": "Statistics Canada 20-10-0056, retail e-commerce, unadjusted"},
            "Covers": {"US": "all retailers' online sales", "EU-27": "online / mail-order retailers only (NACE G47.91)",
                       "UK": "all retailers' online sales", "Japan": "B2C goods sold online",
                       "Canada": "all retailers' online sales"}})
        st.dataframe(src.join(last).rename_axis("Market"), width="stretch")
        spread = mmeta.get("eu", {}).get("factor_spread")
        st.caption(
            "FX: monthly ECB reference rates. Japan is published once a year, so each quarter is a quarter of the annual "
            "figure and years after the latest survey extend its growth rate. "
            + (f"The two Eurostat annual levels used to scale the EU index differ from the index's own growth by "
               f"{spread:.0%}; the panel uses their average. " if spread else "")
            + "Missing from the panel: India, Brazil, Mexico, South Korea, Southeast Asia, Australia and other markets "
              "without comparable official series, several of them growing faster than the panel.")

# ---------------------------------------------------------------- per share


def ps_fmt(x: float, d: int = 2) -> str:
    """Per-share dollars: $1.54, −$0.15."""
    if pd.isna(x):
        return "n/a"
    return f"{'−' if x < 0 else ''}${abs(x):,.{d}f}"


with tab_ps:
    ps = load_per_share(data_mtime())
    L = int(ps.index.max())
    cur_s, prev_s = ps.loc[L], ps.loc[L - 1]
    F0, R0 = int(ps.index.min()), 2021  # first public full year; post-pandemic reset
    yrs_all, yrs_r = L - F0, L - R0

    st.subheader("What one share owns")
    st.caption(
        "Fiscal years, per weighted-average **diluted** share, adjusted for the 10-for-1 split of June 2022 (XBRL). "
        "Free cash flow = operating cash flow − capital expenditure. Stock-based compensation (SBC) is a real cost to owners: "
        "it is paid in new shares instead of cash, so **FCF − SBC** is the cash an owner keeps if Shopify bought back the "
        "shares it issues. Shopify has never repurchased shares. This tab ignores the as-of quarter.")

    k = st.columns(4)
    k[0].metric(f"Free cash flow per share ({L})", ps_fmt(cur_s.fcf_ps), delta(cur_s.fcf_ps, prev_s.fcf_ps), border=True)
    k[1].metric("FCF − SBC per share", ps_fmt(cur_s.fcf_less_sbc_ps), delta(cur_s.fcf_less_sbc_ps, prev_s.fcf_less_sbc_ps),
                border=True, help="Free cash flow after charging stock-based compensation as if paid in cash.")
    k[2].metric("Revenue per share", ps_fmt(cur_s.revenue_ps), delta(cur_s.revenue_ps, prev_s.revenue_ps), border=True)
    k[3].metric("Diluted shares", f"{cur_s.diluted_shares / 1e9:.3f}B", f"{cur_s.share_growth:+.1%} YoY",
                delta_color="inverse", border=True)
    k = st.columns(4)
    k[0].metric("SBC % of revenue", pct(cur_s.sbc_pct_rev), delta(cur_s.sbc_pct_rev, prev_s.sbc_pct_rev, "pp"),
                delta_color="inverse", border=True)
    k[1].metric("SBC % of free cash flow", pct(cur_s.sbc_pct_fcf, 0), delta(cur_s.sbc_pct_fcf, prev_s.sbc_pct_fcf, "pp"),
                delta_color="inverse", border=True)
    k[2].metric("Gross profit per share", ps_fmt(cur_s.gross_profit_ps), delta(cur_s.gross_profit_ps, prev_s.gross_profit_ps),
                border=True)
    k[3].metric("Net cash per share (year-end)", ps_fmt(cur_s.net_cash_ps), delta(cur_s.net_cash_ps, prev_s.net_cash_ps),
                border=True, help="Cash + marketable securities − convertible notes. Excludes equity stakes (e.g. Affirm, "
                                  "Global-E, Klaviyo) and the Shopify Capital loan book.")

    rev_cagr = O.cagr(ps.loc[F0, "revenue"], cur_s.revenue, yrs_all)
    rps_cagr = O.cagr(ps.loc[F0, "revenue_ps"], cur_s.revenue_ps, yrs_all)
    rev_cagr_r = O.cagr(ps.loc[R0, "revenue"], cur_s.revenue, yrs_r)
    rps_cagr_r = O.cagr(ps.loc[R0, "revenue_ps"], cur_s.revenue_ps, yrs_r)
    sh_cagr = O.cagr(ps.loc[F0, "diluted_shares"], cur_s.diluted_shares, yrs_all)
    sh_cagr_r = O.cagr(ps.loc[R0, "diluted_shares"], cur_s.diluted_shares, yrs_r)
    st.markdown((
        f"- **Dilution has nearly stopped.** The diluted share count grew {sh_cagr:.1%} a year from {F0} to {L} "
        f"(+{cur_s.diluted_shares / ps.loc[F0, 'diluted_shares'] - 1:.0%} in total), mostly before {R0}; since {R0} it has grown "
        f"{sh_cagr_r:.1%} a year. Revenue per share compounded at {rps_cagr:.0%} a year since {F0} vs {rev_cagr:.0%} for revenue; "
        f"since {R0} the two are {rps_cagr_r:.1%} and {rev_cagr_r:.1%}, so owners now keep almost all of the growth.\n"
        f"- **Cash per share:** free cash flow per share was {ps_fmt(cur_s.fcf_ps)} in {L} "
        f"({ps_fmt(ps.loc[R0, 'fcf_ps'])} in {R0}); after charging SBC it is {ps_fmt(cur_s.fcf_less_sbc_ps)} "
        f"({ps_fmt(ps.loc[R0, 'fcf_less_sbc_ps'])} in {R0}).\n"
        f"- **SBC burden:** stock-based compensation was {pct(cur_s.sbc_pct_rev)} of revenue and {pct(cur_s.sbc_pct_fcf, 0)} of "
        f"free cash flow in {L}, down from a peak of {pct(ps.sbc_pct_rev.max())} of revenue in {int(ps.sbc_pct_rev.idxmax())}.\n"
        f"- **GAAP earnings are noisy:** net income per share was {ps_fmt(cur_s.net_income_ps)} in {L}, but it swings with "
        f"mark-to-market gains and losses on equity stakes (net loss of {usd(-ps.loc[2022, 'net_income'])} in 2022, "
        f"mostly from those stakes), so this tab leans on cash flow."
    ).replace("$", "\\$"))

    yrs = ps.index
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, yrs, ps.revenue_ps, "Revenue per share", S1, "$,.2f", short="Revenue")
        line(fig, yrs, ps.gross_profit_ps, "Gross profit per share", S2, "$,.2f", short="Gross profit")
        line(fig, yrs, ps.fcf_less_sbc_ps, "FCF − SBC per share", S3, "$,.2f", short="FCF − SBC")
        fig.update_layout(title=dict(text="Revenue, gross profit and FCF − SBC per diluted share", font=dict(color=INK, size=15)))
        fig = style(fig, "$,.0f")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Revenue / share": ps.revenue_ps.map(ps_fmt), "Gross profit / share": ps.gross_profit_ps.map(ps_fmt),
                                "FCF − SBC / share": ps.fcf_less_sbc_ps.map(ps_fmt),
                                "GMV / share": ps.gmv_ps.map(lambda x: ps_fmt(x, 0)),
                                "Revenue / share growth": ps.revenue_ps_growth.map(pct)}).rename_axis("Year"), "ps1")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=ps.fcf_ps, name="Free cash flow", marker_color=S1, hovertemplate="$%{y:,.2f}")
        fig.add_bar(x=yrs, y=ps.fcf_less_sbc_ps, name="FCF − SBC", marker_color=S2, hovertemplate="$%{y:,.2f}")
        fig.update_layout(barmode="group", title=dict(text="Free cash flow per diluted share", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, "$,.2f")
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"FCF / share": ps.fcf_ps.map(ps_fmt), "SBC / share": ps.sbc_ps.map(ps_fmt),
                                "FCF − SBC / share": ps.fcf_less_sbc_ps.map(ps_fmt), "FCF": ps.fcf.map(usd),
                                "SBC": ps.sbc.map(usd)}).rename_axis("Year"), "ps2")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=ps.revenue_growth, name="Revenue", marker_color=S1, hovertemplate="%{y:.1%}")
        fig.add_bar(x=yrs, y=ps.revenue_ps_growth, name="Revenue per share", marker_color=S2, hovertemplate="%{y:.1%}")
        fig.update_layout(barmode="group", title=dict(text="Growth: revenue vs revenue per share", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, ".0%")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Revenue growth": ps.revenue_growth.map(pct), "Revenue / share growth": ps.revenue_ps_growth.map(pct),
                                "Dilution drag (pp)": ((ps.revenue_growth - ps.revenue_ps_growth) * 100).map(
                                    lambda x: "n/a" if pd.isna(x) else f"{x:.1f}")}).rename_axis("Year"), "ps3")
        st.caption("The gap between the bars is what dilution cost per-share growth that year.")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=ps.diluted_shares / 1e9, name="Diluted shares", marker_color=S1, customdata=ps.share_growth,
                    hovertemplate="%{y:.3f}B (%{customdata:+.1%} YoY)")
        fig.update_layout(title=dict(text="Weighted-average diluted shares (split-adjusted)", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, ".2f")
        fig.update_yaxes(ticksuffix="B")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Diluted": (ps.diluted_shares / 1e6).map("{:,.1f}M".format),
                                "Basic": (ps.basic_shares / 1e6).map("{:,.1f}M".format),
                                "YoY": ps.share_growth.map(lambda x: "n/a" if pd.isna(x) else f"{x:+.1%}")}).rename_axis("Year"), "ps4")
        st.caption("In loss years diluted equals basic, because options and RSUs would reduce the loss per share.")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=ps.sbc_pct_rev, name="SBC % of revenue", marker_color=S1, hovertemplate="%{y:.1%}")
        fig.update_layout(title=dict(text="Stock-based compensation as % of revenue", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, ".0%")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"SBC % revenue": ps.sbc_pct_rev.map(pct), "SBC % FCF": ps.sbc_pct_fcf.map(lambda x: pct(x, 0)),
                                "FCF margin": ps.fcf_margin.map(pct), "FCF − SBC margin": ps.fcf_less_sbc_margin.map(pct)}
                               ).rename_axis("Year"), "ps5")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=yrs, y=ps.net_cash_ps, name="Net cash per share", marker_color=S1, hovertemplate="$%{y:,.2f}")
        fig.update_layout(title=dict(text="Net cash per diluted share (year-end)", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, "$,.2f")
        fig.update_xaxes(dtick=1)
        show(fig, pd.DataFrame({"Cash + securities": ps.cash_and_securities.map(usd),
                                "Convertible notes": ps.convertible_debt.map(usd), "Net cash": ps.net_cash.map(usd),
                                "Per share": ps.net_cash_ps.map(ps_fmt)}).rename_axis("Year"), "ps6")
        st.caption("The $920M convertible notes were repaid at maturity in November 2025.")

# ---------------------------------------------------------------- credit risk

with tab_cr:
    cq, cb = load_credit(data_mtime())
    lq = cq.dropna(subset=["tll_ttm"])
    cur_c, yago_c = lq.iloc[-1], lq.shift(4).iloc[-1]
    bk = cb.iloc[-1]
    bk_y = cb.loc[cb.index == bk.name - pd.DateOffset(years=1)]
    bk_y = bk_y.iloc[0] if len(bk_y) else None

    st.subheader("Credit and fraud risk")
    st.caption(
        "**Transaction and loan losses** is an operating expense line: chargebacks and fraud on Shopify Payments plus "
        "expected credit losses on Shopify Capital's merchant cash advances and loans. It is read from the MD&A tables of "
        "each filing (an eight-quarter table supplies 2018–2019); Q4 is the year minus Q1–Q3 when not stated. "
        "**Capital book** = merchant cash advances and loans net of allowance (XBRL), year-ends through 2023 and quarter-ends "
        "from 2025. This tab ignores the as-of quarter.")

    k = st.columns(4)
    k[0].metric(f"Transaction & loan losses (TTM, {cur_c.quarter})", usd(cur_c.tll_ttm), delta(cur_c.tll_ttm, yago_c.tll_ttm),
                delta_color="inverse", border=True)
    k[1].metric("Losses as bps of GMV (TTM)", f"{cur_c.tll_bps_gmv:.1f} bps",
                f"{cur_c.tll_bps_gmv - yago_c.tll_bps_gmv:+.1f} bps YoY", delta_color="inverse", border=True)
    k[2].metric("Losses as % of gross profit (TTM)", pct(cur_c.tll_pct_gp), delta(cur_c.tll_pct_gp, yago_c.tll_pct_gp, "pp"),
                delta_color="inverse", border=True)
    k[3].metric("Losses as bps of Payments GMV (TTM)", f"{cur_c.tll_bps_payments_gmv:.1f} bps",
                f"{cur_c.tll_bps_payments_gmv - yago_c.tll_bps_payments_gmv:+.1f} bps YoY", delta_color="inverse", border=True,
                help="Chargebacks and fraud only arise on volume Shopify processes, so Payments GMV is the closer base "
                     "(Capital losses are included in the numerator too).")
    k = st.columns(4)
    k[0].metric(f"Capital book, net ({bk.name:%b %Y})", usd(bk.capital_receivables),
                None if bk_y is None else delta(bk.capital_receivables, bk_y.capital_receivables), delta_color="off", border=True)
    k[1].metric("Allowance % of gross book", pct(bk.allowance_pct_gross),
                None if bk_y is None else delta(bk.allowance_pct_gross, bk_y.allowance_pct_gross, "pp"), delta_color="inverse",
                border=True, help="Allowance for credit losses ÷ (net book + allowance).")
    k[2].metric("Capital book % of equity", pct(bk.pct_equity, 0),
                None if bk_y is None else delta(bk.pct_equity, bk_y.pct_equity, "pp"), delta_color="inverse", border=True)
    k[3].metric("Capital book % of revenue (TTM)", pct(bk.pct_rev_ttm, 0),
                None if bk_y is None else delta(bk.pct_rev_ttm, bk_y.pct_rev_ttm, "pp"), delta_color="off", border=True)

    lo = lq.loc["2021":, "tll_bps_gmv"]
    st.markdown((
        ("- **Losses are growing faster than volume.** " if cur_c.tll_bps_gmv > yago_c.tll_bps_gmv + 0.5 else
           "- **Losses have stabilised relative to volume.** " if cur_c.tll_bps_gmv >= yago_c.tll_bps_gmv - 0.5 else
           "- **Losses are growing slower than volume.** ")
        + f"Transaction and loan losses were {usd(cur_c.tll_ttm)} over the last "
        f"twelve months ({delta(cur_c.tll_ttm, yago_c.tll_ttm).replace(' YoY', '')} vs a year earlier), "
        f"{cur_c.tll_bps_gmv:.1f} bps of GMV ({yago_c.tll_bps_gmv:.1f} a year earlier; low of {lo.min():.1f} bps in "
        f"{lq.loc[lo.idxmin(), 'quarter']}). "
        f"They absorb {pct(cur_c.tll_pct_gp)} of gross profit.\n"
        f"- **The Capital book is the driver to watch.** Net merchant advances and loans reached {usd(bk.capital_receivables)} "
        f"at {bk.name:%B %Y}"
        + (f", {bk.yoy:+.0%} in a year" if pd.notna(bk.yoy) else "")
        + f", {pct(bk.pct_equity, 0)} of shareholders' equity (from {pct(cb.loc[cb.index.year == 2021, 'pct_equity'].iloc[0], 0)} at "
        f"the end of 2021). Its allowance is {pct(bk.allowance_pct_gross)} of the gross book.\n"
        f"- **Not split in the filings:** Shopify reports payments losses and Capital credit losses as one line, so the "
        f"two risks cannot be separated quarter by quarter.\n"
        f"- **Single quarters are lumpy** (for example Q2 2022 and Q3 2025); read the trailing-twelve-month ratios."
    ).replace("$", "\\$"))

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=cq.index, y=cq.tll / 1e6, name="Transaction & loan losses", marker_color=S1,
                    customdata=cq.tll_derived.map({True: " (Q4 derived: year − Q1–Q3)", False: ""}),
                    hovertemplate="$%{y:,.1f}M%{customdata}")
        fig.update_layout(title=dict(text="Transaction and loan losses (quarterly)", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, "$,.0f")
        fig.update_yaxes(ticksuffix="M")
        show(fig, table_of(cq, {"tll": ("Losses", usd), "tll_ttm": ("TTM", usd), "tll_yoy": ("TTM YoY", pct),
                                "tll_derived": ("Q4 derived", lambda x: "yes" if x else "")}), "cr1")
    with c2:
        fig = go.Figure()
        line(fig, lq.index, lq.tll_bps_gmv, "bps of GMV", S1, ".1f", short="GMV")
        line(fig, lq.index, lq.tll_bps_payments_gmv, "bps of Payments GMV", S2, ".1f", short="Payments GMV")
        fig.update_layout(title=dict(text="Losses per $ of volume (TTM, basis points)", font=dict(color=INK, size=15)))
        fig = style(fig, ".0f", ytitle="bps")
        show(fig, table_of(lq, {"tll_bps_gmv": ("bps of GMV", "{:.1f}".format),
                                "tll_bps_payments_gmv": ("bps of Payments GMV", "{:.1f}".format)}), "cr2")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, lq.index, lq.tll_pct_gp, "% of gross profit", S1, ".1%", short="Gross profit")
        line(fig, lq.index, lq.tll_pct_rev, "% of revenue", S2, ".1%", short="Revenue")
        fig.update_layout(title=dict(text="Losses as a share of revenue and gross profit (TTM)", font=dict(color=INK, size=15)))
        show(style(fig, ".0%"), table_of(lq, {"tll_pct_gp": ("% gross profit", pct), "tll_pct_rev": ("% revenue", pct)}), "cr3")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=cb.index, y=cb.capital_receivables / 1e9, name="Net book", marker_color=S1, hovertemplate="$%{y:,.2f}B")
        fig.add_bar(x=cb.index, y=cb.capital_allowance / 1e9, name="Allowance for losses", marker_color=S2,
                    hovertemplate="$%{y:,.2f}B")
        fig.update_layout(barmode="stack", title=dict(text="Shopify Capital: advances and loans", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=1))
        fig = style(fig, "$,.1f")
        fig.update_yaxes(ticksuffix="B")
        show(fig, pd.DataFrame({"Net book": cb.capital_receivables.map(usd), "Allowance": cb.capital_allowance.map(usd),
                                "Allowance % gross": cb.allowance_pct_gross.map(pct), "YoY": cb.yoy.map(pct),
                                "Loss provision (FY, cash flow)": cb.loss_provision_fy.map(usd)}
                               ).rename_axis("Date").rename(index=lambda d: f"{d:%Y-%m-%d}"), "cr4")
        st.caption("Allowance is tagged in XBRL for 2017–2020 and from 2024; gaps are years where it is not.")

    fig = go.Figure()
    line(fig, cb.index, cb.pct_equity, "% of shareholders' equity", S1, ".0%", short="Equity")
    line(fig, cb.index, cb.pct_rev_ttm, "% of revenue (TTM)", S2, ".0%", short="Revenue")
    fig.update_traces(mode="lines+markers", marker=dict(size=8, line=dict(color="white", width=2)), selector=dict(mode="lines"))
    fig.update_layout(title=dict(text="Capital book relative to the company", font=dict(color=INK, size=15)))
    show(style(fig, ".0%", height=320), pd.DataFrame({"% equity": cb.pct_equity.map(pct), "% revenue (TTM)": cb.pct_rev_ttm.map(pct),
                                                       "bps of GMV (TTM)": cb.bps_gmv_ttm.map("{:.0f}".format)}
                                                      ).rename_axis("Date").rename(index=lambda d: f"{d:%Y-%m-%d}"), "cr5")

# ---------------------------------------------------------------- peers

PEER_GREY = "#a0a0a0"
PEER_METRICS = {  # key -> (label, format, higher is better)
    "revenue_growth": ("Revenue growth", ".0%", True),
    "gross_margin": ("Gross margin", ".0%", True),
    "operating_margin": ("GAAP operating margin", ".0%", True),
    "fcf_margin": ("Free cash flow margin", ".0%", True),
    "fcf_less_sbc_margin": ("FCF − SBC margin", ".0%", True),
    "rule_of_40": ("Rule of 40 (growth + FCF margin)", ".0%", True),
    "sbc_pct": ("Stock-based comp % of revenue", ".1%", False),
    "sm_pct": ("Sales & marketing % of revenue", ".0%", False),
    "rd_pct": ("R&D % of revenue", ".0%", False),
    "share_growth": ("Diluted share growth", ".1%", False),
}

with tab_peer:
    pm = load_peers(data_mtime())
    st.subheader("Shopify against its peers")
    st.caption(
        "Annual 10-K / 20-F figures from SEC XBRL, calendar fiscal years. Peers: **BigCommerce** (now Commerce.com) and "
        "**Wix** (commerce and website software), **Etsy** (marketplace), **Global-E** (cross-border checkout, a Shopify "
        "partner) and **Amazon** as a scale reference (it tags no S&M or R&D line). Free cash flow = operating cash flow − "
        "capital expenditure as tagged; Wix has not tagged property purchases since 2021, so its FCF there is before them. "
        "Shopify's figures here use the same tags as its peers. This tab ignores the as-of quarter.")

    key = st.selectbox("Metric", list(PEER_METRICS), format_func=lambda k_: PEER_METRICS[k_][0], key="peer_metric")
    label, fmt, hib = PEER_METRICS[key]
    latest = int(pm.loc[pm.company == "Shopify", "fy"].max())
    snap = pm[pm.fy == latest].set_index("company")[key].dropna().sort_values(ascending=True)
    trend = pm[pm.fy >= 2019].pivot_table(index="fy", columns="company", values=key)

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure(go.Bar(
            x=snap.values, y=snap.index, orientation="h",
            marker_color=[S1 if c_ == "Shopify" else PEER_GREY for c_ in snap.index],
            text=[format(v, fmt) for v in snap.values], textposition="outside", textfont=dict(color=INK2),
            cliponaxis=False, hovertemplate=f"%{{y}}: %{{x:{fmt}}}<extra></extra>"))
        fig.update_layout(title=dict(text=f"{label}, FY{latest}", font=dict(color=INK, size=15)), showlegend=False,
                          hovermode="closest")
        fig = style(fig, height=340)
        fig.update_xaxes(tickformat=fmt, showgrid=True, gridcolor=GRID, zeroline=True, zerolinecolor=AXIS)
        fig.update_yaxes(gridcolor="white", rangemode="normal")
        fig.update_layout(margin=dict(r=60))
        rank = list(snap.sort_values(ascending=not hib).index).index("Shopify") + 1 if "Shopify" in snap else None
        show(fig, snap.map(lambda v: format(v, fmt)).rename(label).rename_axis("Company").to_frame(), "peer1")
        if rank:
            st.caption(f"Shopify ranks {rank} of {len(snap)} on this metric in FY{latest} "
                       f"({'higher' if hib else 'lower'} is better).")
    with c2:
        fig = go.Figure()
        ends = {}
        for c_ in [c for c in trend.columns if c != "Shopify"] + ["Shopify"]:  # Shopify drawn last, on top
            color_ = S1 if c_ == "Shopify" else PEER_GREY
            line(fig, trend.index, trend[c_], c_, color_, fmt, label_end=False)
            s_ = trend[c_].dropna()
            if len(s_):
                fig.add_trace(go.Scatter(x=[s_.index[-1]], y=[s_.iloc[-1]], mode="markers", showlegend=False, hoverinfo="skip",
                                         marker=dict(color=color_, size=8, line=dict(color="white", width=2))))
                ends[c_] = (s_.index[-1], s_.iloc[-1])
        # end labels, nudged apart so close values stay readable
        vals = trend.stack().dropna()
        gap = (vals.max() - vals.min()) * 0.075 or 0.01
        placed = []
        for c_, (x_, y_) in sorted(ends.items(), key=lambda kv: kv[1][1]):
            y_lab = max(y_, placed[-1] + gap) if placed else y_
            placed.append(y_lab)
            fig.add_annotation(x=x_, y=y_lab, text=c_, showarrow=False, xanchor="left", xshift=8,
                               font=dict(color=INK if c_ == "Shopify" else INK2, size=12))
        fig.update_layout(margin=dict(r=110))
        fig.update_layout(title=dict(text=f"{label}, FY2019–FY{latest}", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, fmt, height=340)
        fig.update_layout(margin=dict(r=110))
        fig.update_yaxes(rangemode="normal")
        fig.update_xaxes(dtick=1)
        show(fig, trend.map(lambda v: "n/a" if pd.isna(v) else format(v, fmt)).rename_axis("Year"), "peer2")

    st.markdown(f"**All metrics, FY{latest}**")
    tbl = pm[pm.fy == latest].set_index("company")
    order = ["Shopify"] + [c for c in tbl.index if c != "Shopify"]
    out = pd.DataFrame({"Revenue": tbl.revenue.map(usd)})
    for k_, (lab, f_, _) in PEER_METRICS.items():
        out[lab] = tbl[k_].map(lambda v, f_=f_: "n/a" if pd.isna(v) else format(v, f_))
    out["Capex basis"] = tbl.capex_basis
    st.dataframe(out.loc[order].rename_axis("Company"), width="stretch")
    st.caption(
        "Limits: peers differ in model (Etsy and Amazon are marketplaces/retailers that report take-rate revenue or "
        "gross sales; Global-E records merchant-of-record fees), so margins are comparable as owner economics, not as "
        "product benchmarks. Share growth leaves out IPO and split years. GMV and merchant counts are company-specific "
        "and not tagged in XBRL, so they are not compared here.")

# ---------------------------------------------------------------- LTV build
with tab_ltv:
    st.subheader("LTV = revenue per merchant × gross margin ÷ churn")
    c = st.columns([3, 1, 3, 1, 3, 1, 3, 1, 3])
    c[0].metric("Revenue / merchant", usd(cur.arpu, 0), delta(cur.arpu, prev.arpu))
    c[1].markdown("<div class='op'>×</div>", unsafe_allow_html=True)
    c[2].metric("Gross margin", pct(cur.gross_margin), delta(cur.gross_margin, prev.gross_margin, "pp"))
    c[3].markdown("<div class='op'>=</div>", unsafe_allow_html=True)
    c[4].metric("Gross profit / merchant", usd(cur.gp_per_merchant, 0), delta(cur.gp_per_merchant, prev.gp_per_merchant))
    c[5].markdown("<div class='op'>÷</div>", unsafe_allow_html=True)
    c[6].metric("Annual churn", pct(a.annual_churn + a.discount_rate - a.gp_growth, 0),
                help=f"Churn + discount rate − GP growth (advanced settings). Implied average lifetime: {1 / a.annual_churn:.1f} years")
    c[7].markdown("<div class='op'>=</div>", unsafe_allow_html=True)
    c[8].metric("LTV", usd(cur.ltv, 0), delta(cur.ltv, prev.ltv))

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=hist.index, y=hist["arpu_sub"], name="Subscription solutions", marker_color=S1,
                    hovertemplate="%{y:$,.0f}")
        fig.add_bar(x=hist.index, y=hist["arpu_ms"], name="Merchant solutions", marker_color=S2,
                    hovertemplate="%{y:$,.0f}")
        fig.update_layout(barmode="stack", title=dict(text="Revenue per merchant (TTM)", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        show(style(fig, "$,.0f"), table_of(hist, {"arpu_sub": ("Subscription", lambda x: usd(x, 0)),
                                                  "arpu_ms": ("Merchant solutions", lambda x: usd(x, 0)),
                                                  "arpu": ("Total", lambda x: usd(x, 0))}), "ltv1")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=hist.index, y=hist["gp_per_merchant"], name="Gross profit per merchant", marker_color=S1,
                    hovertemplate="%{y:$,.0f}")
        fig.update_layout(title=dict(text="Gross profit per merchant (TTM)", font=dict(color=INK, size=15)), showlegend=False)
        show(style(fig, "$,.0f"), table_of(hist, {"gp_per_merchant": ("GP / merchant", lambda x: usd(x, 0))}), "ltv2")
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, hist.index, hist["gross_margin"], "Gross margin", S1, ".1%", label_end=False)
        fig.update_layout(title=dict(text="Gross margin (TTM)", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(hist, {"gross_margin": ("Gross margin", pct)}), "ltv3")
    with c2:
        fig = go.Figure()
        line(fig, hist.index, hist["ltv"], "LTV", S1, "$,.0f", label_end=False)
        fig.update_layout(title=dict(text="LTV per merchant", font=dict(color=INK, size=15)), showlegend=False)
        show(style(fig, "$,.0f"), table_of(hist, {"ltv": ("LTV", lambda x: usd(x, 0))}), "ltv4")
    st.caption("Mix shift is the story: merchant solutions (payments, mainly) grow revenue per merchant faster than "
               "subscriptions, but at a lower gross margin, so gross margin drifts down while gross profit per merchant rises.")

# ---------------------------------------------------------------- CAC build
with tab_cac:
    st.subheader("CAC = acquisition S&M ÷ gross new merchants")
    c = st.columns([3, 1, 3, 1, 3, 1, 3])
    c[0].metric("Acquisition S&M (TTM)", usd(cur.cac_spend), delta(cur.cac_spend, prev.cac_spend),
                help=f"{pct(a.acquisition_share, 0)} of TTM sales & marketing ({usd(cur.sm_ttm)})")
    c[1].markdown("<div class='op'>÷</div>", unsafe_allow_html=True)
    c[2].metric("Gross new merchants (TTM)", f"{cur.gross_adds / 1e6:.2f}M", delta(cur.gross_adds, prev.gross_adds),
                help=f"Net adds {cur.net_adds / 1e6:.2f}M + churned {cur.churned / 1e6:.2f}M")
    c[3].markdown("<div class='op'>=</div>", unsafe_allow_html=True)
    c[4].metric("CAC", usd(cur.cac, 0), delta(cur.cac, prev.cac), delta_color="inverse")
    c[5].markdown("<div class='op'>→</div>", unsafe_allow_html=True)
    c[6].metric("CAC payback", f"{cur.payback_months:.1f} months",
                help=f"CAC ÷ monthly gross profit per merchant. Monthly gross profit per merchant: {usd(cur.gp_per_merchant / 12, 0)}")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=hist.index, y=hist["cac_adv_per_add"], name="Advertising (paid acquisition)", marker_color=S1,
                    hovertemplate="%{y:$,.0f}")
        fig.add_bar(x=hist.index, y=hist["cac_other_per_add"], name="Other S&M (people, partners, brand)",
                    marker_color=S2, hovertemplate="%{y:$,.0f}")
        fig.update_layout(barmode="stack", title=dict(text="CAC per gross new merchant, by component", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        show(style(fig, "$,.0f"), table_of(hist, {"cac_adv_per_add": ("Advertising", lambda x: usd(x, 0)),
                                                  "cac_other_per_add": ("Other S&M", lambda x: usd(x, 0)),
                                                  "cac": ("CAC", lambda x: usd(x, 0))}), "cac1")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=hist.index, y=hist["net_adds"], name="Net new merchants", marker_color=S1, hovertemplate="%{y:,.0f}")
        fig.add_bar(x=hist.index, y=hist["churned"], name="Replacing churned merchants", marker_color=S2,
                    hovertemplate="%{y:,.0f}")
        fig.update_layout(barmode="relative", title=dict(text="Gross new merchants (TTM)", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=2))
        fig = style(fig, "~s")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(hist, {"net_adds": ("Net adds", lambda x: f"{x:,.0f}"),
                                  "churned": ("Churned", lambda x: f"{x:,.0f}"),
                                  "gross_adds": ("Gross adds", lambda x: f"{x:,.0f}")}), "cac2")
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, hist.index, hist["sm_pct_rev"], "S&M % of revenue", S1, ".1%", label_end=False)
        fig.update_layout(title=dict(text="Sales & marketing as % of revenue (TTM)", font=dict(color=INK, size=15)),
                          showlegend=False)
        show(style(fig, ".0%"), table_of(hist, {"sm_pct_rev": ("S&M % rev", pct)}), "cac3")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=hist.index, y=hist["sm_ttm"] / 1e9, name="S&M (TTM)", marker_color=S1, hovertemplate="$%{y:,.2f}B")
        fig.update_layout(title=dict(text="Sales & marketing expense (TTM)", font=dict(color=INK, size=15)), showlegend=False)
        fig = style(fig, "$,.1f")
        fig.update_yaxes(ticksuffix="B")
        show(fig, table_of(hist, {"sm_ttm": ("S&M TTM", usd)}), "cac4")
    st.caption("Advertising expense is disclosed annually; quarters are allocated by each quarter's share of the year's S&M "
               "(the year in progress uses the latest fiscal year's advertising-to-S&M ratio).")

# ---------------------------------------------------------------- GMV
with tab_gmv:
    allq = df.loc[:i]
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=allq.index, y=allq["gmv"] / 1e9, name="GMV", marker_color=S1, hovertemplate="$%{y:,.1f}B")
        fig.update_layout(title=dict(text="Gross merchandise volume (quarterly)", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, "$,.0f")
        fig.update_yaxes(ticksuffix="B")
        show(fig, table_of(allq, {"gmv": ("GMV", usd), "gmv_yoy": ("YoY", pct)}), "gmv1")
    with c2:
        fig = go.Figure()
        line(fig, allq.index, allq["gmv_yoy"], "GMV growth", S1, ".0%", label_end=False)
        line(fig, allq.index, allq["revenue_yoy"], "Revenue growth", S2, ".0%", label_end=False)
        fig.update_layout(title=dict(text="Year-over-year growth", font=dict(color=INK, size=15)))
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(allq, {"gmv_yoy": ("GMV YoY", pct), "revenue_yoy": ("Revenue YoY", pct)}), "gmv2")
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        line(fig, hist.index, hist["take_rate"], "Total", S1, ".2%")
        line(fig, hist.index, hist["take_rate_ms"], "Merchant solutions", S2, ".2%", short="Merchant sol.")
        line(fig, hist.index, hist["take_rate_sub"], "Subscription", S3, ".2%")
        fig.update_layout(title=dict(text="Take rate: revenue as % of GMV (TTM)", font=dict(color=INK, size=15)))
        show(style(fig, ".1%"), table_of(hist, {"take_rate": ("Total", lambda x: pct(x, 2)),
                                                "take_rate_ms": ("Merchant solutions", lambda x: pct(x, 2)),
                                                "take_rate_sub": ("Subscription", lambda x: pct(x, 2))}), "gmv3")
    with c2:
        fig = go.Figure()
        line(fig, hist.index, hist["gmv_per_merchant"], "GMV per merchant", S1, "$,.0f", label_end=False)
        fig.update_layout(title=dict(text="GMV per merchant (TTM)", font=dict(color=INK, size=15)), showlegend=False)
        show(style(fig, "$,.0f"), table_of(hist, {"gmv_per_merchant": ("GMV / merchant", lambda x: usd(x, 0))}), "gmv4")

    fig = go.Figure()
    line(fig, allq.index, allq["merchants"], "Paying merchants (estimated)", S1, ",.0f", label_end=False)
    disc_pts = allq[allq["merchants_basis"] == "disclosed"]
    fig.add_trace(go.Scatter(x=disc_pts.index, y=disc_pts["merchants"], mode="markers", name="Disclosed in annual filing",
                             marker=dict(color=S2, size=9, line=dict(color="white", width=2)),
                             hovertemplate="%{y:,.0f}"))
    fig.add_vline(x=disc_pts.index.max(), line=dict(color=AXIS, width=1))
    fig.add_annotation(x=disc_pts.index.max(), y=1, yref="paper", text="  last disclosure (FY2021) → estimated from MRR",
                       showarrow=False, xanchor="left", font=dict(color=INK2))
    fig.update_layout(title=dict(text="Paying merchants", font=dict(color=INK, size=15)))
    show(style(fig, ".2s", height=320),
         table_of(allq, {"merchants": ("Merchants", lambda x: f"{x:,.0f}"), "merchants_basis": ("Basis", str),
                         "mrr": ("MRR", usd), "mrr_per_merchant": ("MRR / merchant", lambda x: f"${x:,.2f}")}), "gmv5")
    st.caption("Merchants are customers here. Shopify disclosed year-end paying merchants for FY2016–FY2021, when MRR per "
               "merchant held at $47–$54 a month. Later counts are MRR ÷ MRR per merchant, with the sidebar uplift applied from Q2 2023.")

    # ------------------------------------------------ Shopify Payments
    st.subheader("Shopify Payments")
    pv_all = load_payments(data_mtime())
    pv = pv_all.loc[:i]
    cur_p_, yago_p = pv.iloc[-1], pv.shift(4).iloc[-1]
    st.caption(
        "Payments GMV is the volume processed through Shopify Payments, stated in every MD&A since Q2 2018 "
        "(\"the Shopify Payments penetration rate was 68%, resulting in GMV of $81.4 billion\"). Penetration here is Payments "
        "GMV ÷ GMV, which is more precise than the rounded rate in the text. A quarter not stated (Q1 2018, Q4 from 2024) is "
        "the full year minus the other three. Merchant solutions revenue also includes non-payments items (Capital, "
        "shipping, partner revenue), so revenue per $ of Payments GMV is an upper bound on the payments rate.".replace("$", "\\$"))
    k = st.columns(4)
    k[0].metric(f"Payments penetration ({cur_p_.quarter})", pct(cur_p_.penetration), delta(cur_p_.penetration, yago_p.penetration, "pp"),
                border=True)
    k[1].metric("Payments GMV (TTM)", usd(cur_p_.payments_gmv_ttm), delta(cur_p_.payments_gmv_ttm, yago_p.payments_gmv_ttm), border=True)
    k[2].metric("Merchant solutions revenue per $ of Payments GMV (TTM)", pct(cur_p_.ms_per_payments_gmv_ttm, 2),
                delta(cur_p_.ms_per_payments_gmv_ttm, yago_p.ms_per_payments_gmv_ttm, "pp2"), border=True)
    k[3].metric("Merchant solutions take rate (TTM)", pct(cur_p_.ms_rate_ttm, 2),
                f"{cur_p_.d_take_rate * 1e4:+.1f} bps YoY: penetration {cur_p_.penetration_effect * 1e4:+.1f}, "
                f"rate {cur_p_.rate_effect * 1e4:+.1f}", delta_color="off", border=True,
                help="Merchant solutions revenue ÷ GMV = penetration × revenue per $ of Payments GMV.")
    dd = pv.dropna(subset=["d_take_rate"])
    d3 = dd.loc[dd.index > dd.index[-1] - pd.DateOffset(years=3)]
    st.markdown((
        f"- **Penetration keeps rising:** {pct(cur_p_.penetration, 0)} of GMV went through Shopify Payments in {cur_p_.quarter}, "
        f"up from {pct(pv.penetration.iloc[0], 0)} in {pv.quarter.iloc[0]}.\n"
        f"- **Penetration is doing the work:** averaged over the last three years, rising penetration added "
        f"{d3.penetration_effect.mean() * 1e4:+.1f} bps a year to the merchant solutions take rate, while revenue per $ "
        f"processed moved {d3.rate_effect.mean() * 1e4:+.1f} bps a year. The take rate is "
        f"{pct(cur_p_.ms_rate_ttm, 2)} of GMV, {cur_p_.d_take_rate * 1e4:+.1f} bps vs a year earlier."
    ).replace("$", "\\$"))

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_bar(x=pv.index, y=pv.payments_gmv / 1e9, name="Shopify Payments", marker_color=S1, hovertemplate="$%{y:,.1f}B")
        fig.add_bar(x=pv.index, y=pv.other_gmv / 1e9, name="Other gateways", marker_color=S2, hovertemplate="$%{y:,.1f}B")
        fig.update_layout(barmode="stack", title=dict(text="GMV by how it was processed (quarterly)", font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=1))
        fig = style(fig, "$,.0f")
        fig.update_yaxes(ticksuffix="B")
        show(fig, table_of(pv, {"payments_gmv": ("Payments GMV", usd), "other_gmv": ("Other GMV", usd),
                                "payments_gmv_yoy": ("Payments GMV YoY", pct),
                                "payments_gmv_derived": ("Derived", lambda x: "yes" if x else "")}), "pay1")
    with c2:
        fig = go.Figure()
        line(fig, pv.index, pv.penetration, "Penetration (quarter)", S1, ".1%", label_end=False)
        fig.update_layout(title=dict(text="Shopify Payments penetration: Payments GMV ÷ GMV", font=dict(color=INK, size=15)),
                          showlegend=False)
        fig = style(fig, ".0%")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(pv, {"penetration": ("Penetration", pct), "pen_ttm": ("TTM", pct)}), "pay2")

    c1, c2 = st.columns(2)
    with c1:
        h_ = pv.dropna(subset=["ms_rate_ttm"])
        fig = go.Figure()
        line(fig, h_.index, h_.ms_per_payments_gmv_ttm, "Revenue per $ of Payments GMV", S1, ".2%", short="Per $ Payments GMV")
        line(fig, h_.index, h_.ms_rate_ttm, "Revenue per $ of total GMV", S2, ".2%", short="Per $ total GMV")
        fig.update_layout(title=dict(text="Merchant solutions revenue per $ of volume (TTM)", font=dict(color=INK, size=15)))
        fig = style(fig, ".1%")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(h_, {"ms_per_payments_gmv_ttm": ("Per $ Payments GMV", lambda x: pct(x, 2)),
                                "ms_rate_ttm": ("Per $ GMV", lambda x: pct(x, 2)), "pen_ttm": ("Penetration (TTM)", pct)}), "pay3")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=dd.index, y=dd.penetration_effect * 1e4, name="Penetration effect", marker_color=S1,
                    hovertemplate="%{y:+.1f} bps")
        fig.add_bar(x=dd.index, y=dd.rate_effect * 1e4, name="Rate effect", marker_color=S2, hovertemplate="%{y:+.1f} bps")
        fig.add_trace(go.Scatter(x=dd.index, y=dd.d_take_rate * 1e4, name="Total change", mode="markers",
                                 marker=dict(color=INK, size=8, line=dict(color="white", width=2)),
                                 hovertemplate="%{y:+.1f} bps"))
        fig.update_layout(barmode="relative", title=dict(text="Why the merchant solutions take rate moved (YoY, bps)",
                                                         font=dict(color=INK, size=15)))
        fig.update_traces(marker_line=dict(color="white", width=1), selector=dict(type="bar"))
        fig = style(fig, "+.0f", ytitle="bps")
        fig.update_yaxes(rangemode="normal")
        show(fig, table_of(dd, {"d_take_rate": ("Change (bps)", lambda x: f"{x * 1e4:+.1f}"),
                                "penetration_effect": ("Penetration effect", lambda x: f"{x * 1e4:+.1f}"),
                                "rate_effect": ("Rate effect", lambda x: f"{x * 1e4:+.1f}")}), "pay4")
        st.caption("Change in TTM merchant solutions revenue ÷ GMV vs a year earlier = Δpenetration × average rate + "
                   "Δrate × average penetration (the two add up exactly).")

# ---------------------------------------------------------------- sensitivity
with tab_sens:
    st.subheader(f"Sensitivity to the two undisclosed inputs ({df['quarter'].iloc[-1]})")
    churns = [0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50]
    shares = [0.50, 0.60, 0.70, 0.80, 0.90, 1.00]
    c1, c2 = st.columns(2)
    BLUE, RED, MID = "#257de0", "#ec4647", "#efefef"  # diverging pair + neutral midpoint
    for col, field, title, fmt, mid, higher_is_better in [
        (c1, "ltv_cac", "LTV / CAC", "{:.1f}x", 3.0, True),
        (c2, "payback_months", "CAC payback (months)", "{:.1f}", 12.0, False),
    ]:
        grid = sens_grid(q, a, tuple(churns), tuple(shares), field)
        z = grid.values
        lo, hi = float(min(z.min(), mid)), float(max(z.max(), mid))
        m = (mid - lo) / (hi - lo) if hi > lo else 0.5
        low_c, high_c = (RED, BLUE) if higher_is_better else (BLUE, RED)
        scale = [[0, low_c], [m, MID], [1, high_c]]
        fig = go.Figure(go.Heatmap(
            z=z, x=[f"{s:.0%}" for s in shares], y=[f"{c:.0%}" for c in churns], colorscale=scale, zmin=lo, zmax=hi,
            text=[[fmt.format(v) for v in row] for row in z], texttemplate="%{text}", textfont=dict(color=INK),
            xgap=2, ygap=2, showscale=False,
            hovertemplate="Churn %{y} · Acquisition share %{x}<br>" + title + ": %{text}<extra></extra>"))
        fig.update_layout(title=dict(text=title, font=dict(color=INK, size=15)), hovermode="closest")
        fig = style(fig, height=380)
        fig.update_xaxes(title="Share of S&M spent on acquisition", ticks="", type="category")
        fig.update_yaxes(title="Annual merchant churn", gridcolor="white", autorange="reversed", rangemode="normal", type="category")
        with col:
            show(fig, grid.rename(index=lambda c: f"churn {c:.0%}", columns=lambda s: f"acq {s:.0%}").map(fmt.format),
                 f"sens-{field}")
    st.caption("Blue = better than the benchmark (3x LTV/CAC, 12-month payback), red = worse, gray = at it. "
               "Higher churn shortens lifetime (lower LTV) but also means more gross adds per year (lower CAC), so the two "
               "effects partly offset. That is why the conclusion holds across a wide range of inputs.")

# ---------------------------------------------------------------- data & method
with tab_data:
    st.subheader("Quarterly dataset")
    view = df.loc[:, ["quarter", "gmv", "mrr", "sub_rev", "ms_rev", "revenue", "gross_profit", "sm", "advertising",
                      "merchants", "merchants_basis", "gaap_source", "doc_url"]].copy()
    for c_ in ["gmv", "sub_rev", "ms_rev", "revenue", "gross_profit", "sm", "advertising", "mrr"]:
        view[c_] = view[c_] / 1e6
    st.dataframe(
        view.iloc[::-1], width="stretch", hide_index=True,
        column_config={
            "quarter": "Quarter",
            "gmv": st.column_config.NumberColumn("GMV ($M)", format="%,.0f"),
            "mrr": st.column_config.NumberColumn("MRR ($M)", format="%,.1f"),
            "sub_rev": st.column_config.NumberColumn("Subscription rev ($M)", format="%,.0f"),
            "ms_rev": st.column_config.NumberColumn("Merchant sol. rev ($M)", format="%,.0f"),
            "revenue": st.column_config.NumberColumn("Revenue ($M)", format="%,.0f"),
            "gross_profit": st.column_config.NumberColumn("Gross profit ($M)", format="%,.0f"),
            "sm": st.column_config.NumberColumn("S&M ($M)", format="%,.0f"),
            "advertising": st.column_config.NumberColumn("Advertising ($M)", format="%,.0f"),
            "merchants": st.column_config.NumberColumn("Merchants", format="%,.0f"),
            "merchants_basis": "Merchant basis",
            "gaap_source": "GAAP source",
            "doc_url": st.column_config.LinkColumn("Source filing", display_text="open"),
        },
    )
    st.download_button("Download CSV", df.to_csv().encode(), "shopify_unit_economics.csv", "text/csv")

    st.subheader("Data quality: filing text vs XBRL")
    ok = (rec["diff_pct"].abs() < 0.005).sum()
    st.markdown(f"**{ok} of {len(rec)}** checks agree within 0.5%. Revenue, gross profit and S&M read from MD&A text are "
                "compared with the XBRL-tagged financial statements for every period where both exist.")
    with st.expander("Reconciliation detail"):
        st.dataframe(rec.assign(diff_pct=rec["diff_pct"].map(lambda x: f"{x:.3%}")), width="stretch", hide_index=True)

    st.subheader("Data quality: cohort charts")
    ann_, cv_, *_ = load_cohorts((DATA / "cohort_points.csv").stat().st_mtime)
    qa = cv_.groupby("chart_fy").agg(image=("image_url", "first"), bars=("bar_year", "nunique"),
                                     layers=("layer", "count"), worst_bar_fit=("bar_fit", lambda s: s.abs().max()))
    st.markdown(
        "Each *Revenue by Cohort* chart is read from its pixels. A faithful read draws bars proportional to reported "
        "revenue, so **bar fit** is the largest gap between a bar's height and the chart's typical height per $ of revenue: "
        f"{(qa.worst_bar_fit < 0.01).sum()} of {len(qa)} charts are within 1%. The FY2017 chart's top layer is a fading "
        "gradient and the FY2024–25 charts are drawn less tightly to revenue; band shares are used either way.")
    st.dataframe(qa.reset_index().assign(worst_bar_fit=qa.worst_bar_fit.map(lambda x: f"{x:.1%}").values),
                 width="stretch", hide_index=True,
                 column_config={"chart_fy": st.column_config.NumberColumn("Chart (fiscal year)", format="%d"),
                                "image": st.column_config.LinkColumn("Source image", display_text="open"),
                                "bars": "Bars", "layers": "Bands read", "worst_bar_fit": "Bar fit (worst)"})
    with st.expander("Every band read, in $M (cohort × year × chart)"):
        piv = cv_.assign(value=cv_.value / 1e6).pivot_table(index=["bar_year", "layer"], columns="chart_fy",
                                                             values="value", aggfunc="first")
        st.dataframe(piv.round(0), width="stretch")

    st.subheader("Method")
    st.markdown((ROOT / "METHODOLOGY.md").read_text(encoding="utf-8"))
