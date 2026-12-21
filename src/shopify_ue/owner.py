"""Owner views: per-share economics, Shopify Payments take-rate decomposition, credit risk.

Inputs are the pipeline's CSVs: annual_xbrl.csv (P&L and cash flow), shares.csv (weighted-average shares,
split-adjusted), balance_sheet.csv (quarter-end balances), payments.csv (MD&A text) and quarterly.csv.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FIRST_FY = 2016  # first full year as a public company (IPO May 2015)


def _fy(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.index = pd.to_datetime(out.index).year
    return out


def per_share(annual_xbrl: pd.DataFrame, shares: pd.DataFrame, balance: pd.DataFrame,
              quarterly: pd.DataFrame) -> pd.DataFrame:
    """Fiscal-year economics per diluted share (split-adjusted), plus dilution and SBC burden."""
    a = _fy(annual_xbrl)
    s = _fy(shares)
    q = quarterly.copy()
    q.index = pd.to_datetime(q.index)
    gmv = q["gmv"].groupby(q.index.year).agg(["sum", "count"])
    b = balance.copy()
    b.index = pd.to_datetime(b.index)
    b = _fy(b[b.index.month == 12])

    t = pd.DataFrame(index=sorted(set(a.index) & set(s.index)))
    t.index.name = "fy"
    for c in ["revenue", "gross_profit", "operating_income", "net_income", "sbc", "cfo", "capex"]:
        t[c] = a[c]
    t["gmv"] = gmv["sum"].where(gmv["count"] == 4)
    t["fcf"] = t.cfo - t.capex
    t["fcf_less_sbc"] = t.fcf - t.sbc
    t["diluted_shares"] = s["diluted_shares"]
    t["basic_shares"] = s["basic_shares"]
    t["cash_and_securities"] = b["cash"] + b["marketable_securities"]
    t["convertible_debt"] = b["convertible_debt"].fillna(0)
    t["net_cash"] = t.cash_and_securities - t.convertible_debt
    t = t[t.index >= FIRST_FY]

    for c in ["revenue", "gross_profit", "gmv", "fcf", "fcf_less_sbc", "sbc", "net_income", "net_cash"]:
        t[f"{c}_ps"] = t[c] / t.diluted_shares
    t["share_growth"] = t.diluted_shares.pct_change()
    t["revenue_growth"] = t.revenue.pct_change()
    t["revenue_ps_growth"] = t.revenue_ps.pct_change()
    t["sbc_pct_rev"] = t.sbc / t.revenue
    t["sbc_pct_fcf"] = (t.sbc / t.fcf).where(t.fcf > 0)
    t["fcf_margin"] = t.fcf / t.revenue
    t["fcf_less_sbc_margin"] = t.fcf_less_sbc / t.revenue
    return t


def cagr(first: float, last: float, years: int) -> float:
    if years <= 0 or pd.isna(first) or pd.isna(last) or first <= 0 or last <= 0:
        return np.nan
    return (last / first) ** (1 / years) - 1


def payments(pay_q: pd.DataFrame, quarterly: pd.DataFrame) -> pd.DataFrame:
    """Quarterly Payments GMV and penetration, and the merchant-solutions take rate split into its two drivers.

    take_rate_ms = ms_rev / GMV = penetration x (ms_rev / payments GMV). Both on a TTM basis.
    The YoY change is split into a penetration effect (Δp at the average rate) and a rate effect
    (Δr at the average penetration); the two add up exactly.
    """
    q = quarterly.copy()
    q.index = pd.to_datetime(q.index)
    p = pay_q.copy()
    p.index = pd.to_datetime(p.index)
    t = q[["quarter", "gmv", "ms_rev", "revenue"]].join(p[["payments_gmv", "payments_gmv_derived"]], how="left")
    t = t.dropna(subset=["payments_gmv"])
    t = t[t.index.to_series().diff().dt.days.fillna(91).between(80, 100)]  # contiguous quarters only
    t["penetration"] = t.payments_gmv / t.gmv
    t["other_gmv"] = t.gmv - t.payments_gmv
    t["payments_gmv_yoy"] = t.payments_gmv.pct_change(4)
    roll = t[["gmv", "ms_rev", "payments_gmv"]].rolling(4).sum()
    t["gmv_ttm"], t["ms_rev_ttm"], t["payments_gmv_ttm"] = roll.gmv, roll.ms_rev, roll.payments_gmv
    t["pen_ttm"] = roll.payments_gmv / roll.gmv
    t["ms_rate_ttm"] = roll.ms_rev / roll.gmv
    t["ms_per_payments_gmv_ttm"] = roll.ms_rev / roll.payments_gmv
    p0, r0 = t.pen_ttm.shift(4), t.ms_per_payments_gmv_ttm.shift(4)
    t["d_take_rate"] = t.ms_rate_ttm - t.ms_rate_ttm.shift(4)
    t["penetration_effect"] = (t.pen_ttm - p0) * (t.ms_per_payments_gmv_ttm + r0) / 2
    t["rate_effect"] = (t.ms_per_payments_gmv_ttm - r0) * (t.pen_ttm + p0) / 2
    return t


def credit(pay_q: pd.DataFrame, quarterly: pd.DataFrame, balance: pd.DataFrame,
           annual_xbrl: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(quarterly losses table, Capital book table at each reported quarter-end)."""
    q = quarterly.copy()
    q.index = pd.to_datetime(q.index)
    p = pay_q.copy()
    p.index = pd.to_datetime(p.index)
    t = q[["quarter", "gmv", "revenue", "gross_profit"]].join(p[["tll", "tll_derived", "payments_gmv"]], how="left")
    t = t.loc[t.tll.first_valid_index():]
    roll = t[["tll", "gmv", "revenue", "gross_profit", "payments_gmv"]].rolling(4).sum()
    t["tll_ttm"] = roll.tll
    t["tll_bps_gmv"] = roll.tll / roll.gmv * 1e4
    t["tll_bps_payments_gmv"] = roll.tll / roll.payments_gmv * 1e4
    t["tll_pct_rev"] = roll.tll / roll.revenue
    t["tll_pct_gp"] = roll.tll / roll.gross_profit
    t["tll_yoy"] = t.tll_ttm.pct_change(4)
    t["gmv_ttm"] = roll.gmv
    t["gross_profit_ttm"] = roll.gross_profit

    b = balance.copy()
    b.index = pd.to_datetime(b.index)
    b = b.dropna(subset=["capital_receivables"])
    b = b[b.capital_receivables > 0][["capital_receivables", "capital_allowance", "equity"]]
    rev_ttm = q["revenue"].rolling(4).sum()
    gmv_ttm = q["gmv"].rolling(4).sum()
    b["gross"] = b.capital_receivables + b.capital_allowance
    b["allowance_pct_gross"] = b.capital_allowance / b.gross
    b["pct_equity"] = b.capital_receivables / b.equity
    b["pct_rev_ttm"] = b.capital_receivables / rev_ttm.reindex(b.index)
    b["bps_gmv_ttm"] = b.capital_receivables / gmv_ttm.reindex(b.index) * 1e4
    yago = b.capital_receivables.reindex(b.index - pd.DateOffset(years=1)).to_numpy()
    b["yoy"] = b.capital_receivables / yago - 1
    a = _fy(annual_xbrl)
    b["loss_provision_fy"] = [a["loss_provision"].get(d.year) if d.month == 12 else np.nan for d in b.index]
    return t, b
