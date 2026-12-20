"""Unit economics from the quarterly dataset.

"Customer" = paying merchant. Shopify disclosed year-end merchant counts only
for FY2016-FY2021, and MRR per merchant was steady at ~$47-50/month over that
span, so merchants are estimated as MRR / (MRR per merchant). MRR per merchant
is interpolated between disclosures and, from Q2 2023, lifted by an assumed
uplift for the 2023 plan price increases.

All flows are trailing-twelve-months (TTM) so the metrics are annual and
free of Q4 seasonality.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

PRICE_CHANGE = pd.Timestamp("2023-06-30")  # first quarter with the 2023 price increase fully in MRR


@dataclass
class Assumptions:
    annual_churn: float = 0.30        # share of the average merchant base lost per year
    acquisition_share: float = 1.00   # share of S&M spent on winning new merchants
    arpu_uplift: float = 0.20         # MRR-per-merchant uplift from the 2023 price increase
    discount_rate: float = 0.00       # annual, for LTV
    gp_growth: float = 0.00           # annual growth in gross profit per retained merchant


def estimate_merchants(q: pd.DataFrame, a: Assumptions) -> pd.DataFrame:
    disclosed = q["merchants_disclosed"].dropna()
    arpu_pts = (q.loc[disclosed.index, "mrr"] / disclosed).rename("mrr_per_merchant")
    t = q.index.astype("int64")
    arpu = np.interp(t, arpu_pts.index.astype("int64"), arpu_pts.values)  # flat beyond the ends
    arpu = np.where(q.index >= PRICE_CHANGE, arpu * (1 + a.arpu_uplift), arpu)
    out = pd.DataFrame(index=q.index)
    out["mrr_per_merchant"] = arpu
    out["merchants"] = q["mrr"] / arpu
    out["merchants_basis"] = np.where(
        q["merchants_disclosed"].notna(), "disclosed",
        np.where(q.index <= disclosed.index.max(), "interpolated", "estimated"),
    )
    return out


def compute(q: pd.DataFrame, a: Assumptions) -> pd.DataFrame:
    m = estimate_merchants(q, a)
    df = q.join(m)
    ttm = df[["gmv", "revenue", "sub_rev", "ms_rev", "gross_profit", "cost_of_revenue", "sm", "advertising"]]
    ttm = ttm.rolling(4).sum().add_suffix("_ttm")
    df = df.join(ttm)

    df["avg_merchants"] = df["merchants"].rolling(5).mean()  # 5 quarter-end points span the TTM
    df["net_adds"] = df["merchants"] - df["merchants"].shift(4)
    df["churned"] = a.annual_churn * df["avg_merchants"]
    df["gross_adds"] = df["net_adds"] + df["churned"]

    # --- LTV build ---
    df["arpu"] = df["revenue_ttm"] / df["avg_merchants"]
    df["arpu_sub"] = df["sub_rev_ttm"] / df["avg_merchants"]
    df["arpu_ms"] = df["ms_rev_ttm"] / df["avg_merchants"]
    df["gross_margin"] = df["gross_profit_ttm"] / df["revenue_ttm"]
    df["gp_per_merchant"] = df["gross_profit_ttm"] / df["avg_merchants"]
    denom = a.annual_churn + a.discount_rate - a.gp_growth
    df["lifetime_years"] = 1 / a.annual_churn
    df["ltv"] = df["gp_per_merchant"] / denom if denom > 0 else np.nan

    # --- CAC build ---
    df["cac_spend"] = a.acquisition_share * df["sm_ttm"]
    df["cac_advertising"] = a.acquisition_share * df["advertising_ttm"]
    df["cac_other_sm"] = df["cac_spend"] - df["cac_advertising"]
    valid = df["gross_adds"] > 0
    df["cac"] = (df["cac_spend"] / df["gross_adds"]).where(valid)
    df["cac_adv_per_add"] = (df["cac_advertising"] / df["gross_adds"]).where(valid)
    df["cac_other_per_add"] = (df["cac_other_sm"] / df["gross_adds"]).where(valid)

    df["ltv_cac"] = df["ltv"] / df["cac"]
    df["payback_months"] = df["cac"] / (df["gp_per_merchant"] / 12)

    # --- Aggregate cross-check (no merchant estimate needed) ---
    df["incremental_gp"] = df["gross_profit_ttm"] - df["gross_profit_ttm"].shift(4)
    df["agg_payback_months"] = (df["sm_ttm"] / df["incremental_gp"] * 12).where(df["incremental_gp"] > 0)

    # --- GMV economics ---
    df["gmv_per_merchant"] = df["gmv_ttm"] / df["avg_merchants"]
    df["take_rate"] = df["revenue_ttm"] / df["gmv_ttm"]
    df["take_rate_ms"] = df["ms_rev_ttm"] / df["gmv_ttm"]
    df["take_rate_sub"] = df["sub_rev_ttm"] / df["gmv_ttm"]
    df["take_rate_q"] = df["revenue"] / df["gmv"]
    df["gmv_yoy"] = df["gmv"] / df["gmv"].shift(4) - 1
    df["revenue_yoy"] = df["revenue"] / df["revenue"].shift(4) - 1
    df["sm_pct_rev"] = df["sm_ttm"] / df["revenue_ttm"]
    return df


def sensitivity(q: pd.DataFrame, a: Assumptions, churns, shares, field: str = "ltv_cac") -> pd.DataFrame:
    """Latest-quarter metric across churn x acquisition-share assumptions."""
    grid = {}
    for s in shares:
        grid[s] = [compute(q, Assumptions(**{**a.__dict__, "annual_churn": c, "acquisition_share": s}))[field].iloc[-1]
                   for c in churns]
    return pd.DataFrame(grid, index=churns)
