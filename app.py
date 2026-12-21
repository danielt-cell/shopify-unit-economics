"""Shopify unit economics dashboard - Streamlit.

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

st.set_page_config(page_title="Shopify Unit Economics", layout="wide")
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
    st.caption("Shopify does not disclose churn or new-merchant counts. Set them here; every chart recomputes.")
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

st.title("Shopify unit economics")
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

tab_over, tab_coh, tab_ppl, tab_mkt, tab_ltv, tab_cac, tab_gmv, tab_sens, tab_data = st.tabs(
    ["Overview", "Cohorts", "People", "Market share", "LTV build", "CAC build", "GMV & take rate", "Sensitivity",
     "Data & method"])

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
        grid = sensitivity(q, a, churns, shares, field)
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
