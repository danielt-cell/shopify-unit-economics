"""Peer benchmarking from SEC XBRL company facts (annual 10-K / 20-F / 40-F figures, calendar fiscal years).

Peers are companies filing with the SEC in US GAAP: commerce software (BigCommerce, now Commerce.com; Wix),
a marketplace (Etsy), cross-border checkout (Global-E, a Shopify partner) and Amazon as a scale reference.
Amazon tags no S&M or R&D line, so its cost mix is not shown.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from .sec import SECClient

PEERS = {  # name -> CIK
    "Shopify": 1594805,
    "BigCommerce": 1626450,
    "Wix": 1576789,
    "Etsy": 1370637,
    "Global-E": 1835963,
    "Amazon": 1018724,
}

TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "sm": ["SellingAndMarketingExpense"],
    "rd": ["ResearchAndDevelopmentExpense"],
    "ga": ["GeneralAndAdministrativeExpense"],
    "operating_income": ["OperatingIncomeLoss"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex_ppe": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                  "PaymentsToAcquireMachineryAndEquipment"],
    "capex_software": ["PaymentsToDevelopSoftware"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
COLS = ["company", "fy", "metric", "value", "tag", "filed"]


def annual_facts(facts: dict, company: str) -> pd.DataFrame:
    """One value per (fiscal year, metric): preferred tag first, then the latest filing (restatements win)."""
    gaap = facts["facts"].get("us-gaap", {})
    rows = []
    for metric, tags in TAGS.items():
        unit = "shares" if metric == "diluted_shares" else "USD"
        for prio, tag in enumerate(tags):
            for f in gaap.get(tag, {}).get("units", {}).get(unit, []):
                if "start" not in f or f.get("form") not in ANNUAL_FORMS:
                    continue
                days = (dt.date.fromisoformat(f["end"]) - dt.date.fromisoformat(f["start"])).days
                if 350 <= days <= 380 and f["end"][5:] == "12-31":
                    rows.append(dict(company=company, fy=int(f["end"][:4]), metric=metric, value=float(f["val"]),
                                     tag=tag, filed=f["filed"], prio=prio))
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=COLS)
    df = df.sort_values(["metric", "fy", "prio", "filed"], ascending=[True, True, True, False])
    return df.drop_duplicates(["metric", "fy"])[COLS]


def refresh_peers(client: SECClient, log=print) -> pd.DataFrame:
    out = []
    for name, cik in PEERS.items():
        try:
            facts = client.get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
            out.append(annual_facts(facts, name))
        except Exception as e:  # one peer failing should not stop the refresh
            log(f"  peers: {name} failed ({e})")
    df = pd.concat(out, ignore_index=True)
    log(f"  peers: {df.company.nunique()} companies, FY{df.fy.min()}-FY{df.fy.max()}")
    return df.sort_values(["company", "metric", "fy"]).reset_index(drop=True)


def metrics(long: pd.DataFrame, first_fy: int = 2016) -> pd.DataFrame:
    """Wide table, one row per (company, fy), with margins and growth."""
    w = long.pivot_table(index=["company", "fy"], columns="metric", values="value", aggfunc="first")
    for c in TAGS:
        if c not in w:
            w[c] = float("nan")
    w["gross_profit"] = w["gross_profit"].fillna(w["revenue"] - w["cost_of_revenue"])
    w = w.sort_index()
    w["revenue_growth"] = w.groupby(level="company")["revenue"].pct_change()
    # gaps between fiscal years (a peer that stopped tagging) must not produce a multi-year "growth"
    gap = w.reset_index().groupby("company")["fy"].diff().to_numpy() != 1
    w.loc[gap, "revenue_growth"] = float("nan")
    r = w["revenue"]
    w["gross_margin"] = w.gross_profit / r
    w["sm_pct"] = w.sm / r
    w["rd_pct"] = w.rd / r
    w["ga_pct"] = w.ga / r
    w["operating_margin"] = w.operating_income / r
    w["sbc_pct"] = w.sbc / r
    w["capex"] = w.capex_ppe.fillna(0) + w.capex_software.fillna(0)
    w["capex_basis"] = ["PP&E + software" if pd.notna(p) and pd.notna(s) else "PP&E" if pd.notna(p) else
                        "software only (PP&E not tagged)" if pd.notna(s) else "none tagged"
                        for p, s in zip(w.capex_ppe, w.capex_software)]
    w["fcf"] = w.cfo - w.capex
    w.loc[w.capex_basis == "none tagged", "fcf"] = float("nan")
    w["fcf_margin"] = w.fcf / r
    w["fcf_less_sbc_margin"] = (w.fcf - w.sbc) / r
    w["rule_of_40"] = w.revenue_growth + w.fcf_margin
    w["share_growth"] = w.groupby(level="company")["diluted_shares"].pct_change()
    # IPO years (preferred conversion) and share splits are not dilution: drop moves beyond +/-50%
    w.loc[gap | (w["share_growth"].abs() > 0.5).to_numpy(), "share_growth"] = float("nan")
    w = w.reset_index()
    return w[w.fy >= first_fy].reset_index(drop=True)
