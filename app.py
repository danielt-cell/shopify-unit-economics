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

from shopify_ue.metrics import Assumptions, compute, sensitivity  # noqa: E402

DATA = ROOT / "data"

# ---------------------------------------------------------------- palette
INK, INK2 = "#191919", "#666666"
GRID, AXIS = "#e7e7e7", "#c2c2c2"
S1, S2, S3 = "#257de0", "#f47230", "#00b894"  # categorical slots 1-3 (validated set)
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

tabs = st.tabs(["Overview", "LTV build", "CAC build", "GMV & take rate", "Sensitivity", "Data & method"])

# ---------------------------------------------------------------- overview
with tabs[0]:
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

# ---------------------------------------------------------------- LTV build
with tabs[1]:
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
with tabs[2]:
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
with tabs[3]:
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
with tabs[4]:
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
with tabs[5]:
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

    st.subheader("Method")
    st.markdown((ROOT / "METHODOLOGY.md").read_text(encoding="utf-8"))
