"""GAAP line items from the SEC XBRL 'companyfacts' API.

Shopify filed 40-F (annual XBRL only) until FY2023 and 10-K/10-Q from FY2024,
so quarterly XBRL starts in 2024 (via 10-Q prior-year comparatives). Q4 is
derived as FY minus the nine-month YTD figure.
"""
from __future__ import annotations

import pandas as pd

from . import CIK10
from .sec import SECClient

# metric -> candidate us-gaap tags, in priority order
TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueServicesNet"],
    "cost_of_revenue": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfServices"],
    "gross_profit": ["GrossProfit"],
    "sm": ["SellingAndMarketingExpense"],
    "rd": ["ResearchAndDevelopmentExpense"],
    "ga": ["GeneralAndAdministrativeExpense"],
    "operating_income": ["OperatingIncomeLoss"],
    "advertising": ["AdvertisingExpense"],
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment"],
    # one-offs inside operating income: office/lease impairments and the 2023 logistics sale write-down
    "impairment": ["AssetImpairmentCharges", "OtherAssetImpairmentCharges"],
    "disposal_writedown": ["DisposalGroupNotDiscontinuedOperationLossGainOnWriteDown"],
    "net_income": ["NetIncomeLoss"],
    # cash-flow add-back for transaction and loan losses (payments fraud/chargebacks plus Capital credit)
    "loss_provision": ["ProvisionForDoubtfulAccounts"],
}

# weighted-average share counts (unit: shares). Loss years report one basic-and-diluted figure.
SHARE_TAGS = {
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],
    "basic_shares": ["WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],
}
SPLIT_DATE, SPLIT_RATIO = pd.Timestamp("2022-06-28"), 10  # 10-for-1 share split

# balance-sheet (instant) facts, USD
INSTANT_TAGS = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "marketable_securities": ["MarketableSecuritiesCurrent"],
    "convertible_debt_current": ["ConvertibleDebtCurrent"],
    "convertible_debt_noncurrent": ["ConvertibleDebtNoncurrent"],
    "equity": ["StockholdersEquity"],
    # Shopify Capital merchant cash advances and loans, net of allowance
    "capital_receivables": ["NotesAndLoansReceivableNetCurrent"],
    "capital_allowance": ["AllowanceForNotesAndLoansReceivableCurrent"],
}


def fetch_companyfacts(client: SECClient) -> dict:
    return client.get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK10}.json")


def duration_facts(facts: dict, tags_map: dict | None = None, unit: str = "USD") -> pd.DataFrame:
    """Tidy table of duration facts: metric, start, end, days, value, form, filed."""
    gaap = facts["facts"]["us-gaap"]
    rows = []
    for metric, tags in (tags_map or TAGS).items():
        for prio, tag in enumerate(tags):
            for f in gaap.get(tag, {}).get("units", {}).get(unit, []):
                if "start" in f:
                    rows.append(
                        dict(metric=metric, tag=tag, start=f["start"], end=f["end"], value=float(f["val"]),
                             form=f["form"], filed=f["filed"], accn=f["accn"], prio=prio)
                    )
    df = pd.DataFrame(rows)
    df["start"] = pd.to_datetime(df["start"])
    df["end"] = pd.to_datetime(df["end"])
    df["days"] = (df["end"] - df["start"]).dt.days
    # per period: preferred tag first, then the latest filing (captures restatements)
    df = df.sort_values(["metric", "start", "end", "prio", "filed"], ascending=[True, True, True, True, False])
    return df.drop_duplicates(["metric", "start", "end"]).reset_index(drop=True)


def annual(df: pd.DataFrame) -> pd.DataFrame:
    fy = df[df["days"].between(350, 380)]
    return fy.pivot_table(index="end", columns="metric", values="value", aggfunc="first").sort_index()


def quarterly(df: pd.DataFrame) -> pd.DataFrame:
    q = df[df["days"].between(80, 100)][["metric", "end", "value"]]
    fy = df[df["days"].between(350, 380)]
    ytd9 = df[df["days"].between(260, 285)]
    derived = []
    for _, r in fy.iterrows():
        nine = ytd9[(ytd9.metric == r.metric) & (ytd9.start == r.start)]
        if len(nine):
            derived.append(dict(metric=r.metric, end=r.end, value=r.value - nine.iloc[0].value))
            continue
        qs = q[(q.metric == r.metric) & (q.end > r.start) & (q.end < r.end)]
        if len(qs) == 3:
            derived.append(dict(metric=r.metric, end=r.end, value=r.value - qs.value.sum()))
    allq = pd.concat([q, pd.DataFrame(derived)], ignore_index=True).drop_duplicates(["metric", "end"])
    return allq.pivot_table(index="end", columns="metric", values="value", aggfunc="first").sort_index()


def shares(facts: dict) -> pd.DataFrame:
    """Annual weighted-average shares, adjusted to post-split units (a filing made before the split is x10)."""
    gaap = facts["facts"]["us-gaap"]
    rows = []
    for metric, tags in SHARE_TAGS.items():
        for prio, tag in enumerate(tags):
            for f in gaap.get(tag, {}).get("units", {}).get("shares", []):
                if "start" not in f:
                    continue
                v = float(f["val"]) * (SPLIT_RATIO if pd.Timestamp(f["filed"]) < SPLIT_DATE else 1)
                rows.append(dict(metric=metric, start=f["start"], end=f["end"], value=v, filed=f["filed"], prio=prio))
    df = pd.DataFrame(rows)
    df["start"], df["end"] = pd.to_datetime(df["start"]), pd.to_datetime(df["end"])
    df = df[(df["end"] - df["start"]).dt.days.between(350, 380)]
    df = df.sort_values(["metric", "end", "prio", "filed"], ascending=[True, True, True, False])
    df = df.drop_duplicates(["metric", "end"])
    return df.pivot_table(index="end", columns="metric", values="value", aggfunc="first").sort_index()


def instants(facts: dict) -> pd.DataFrame:
    """Quarter-end balances (annual through FY2023, quarterly from the 10-Qs); latest filing wins."""
    gaap = facts["facts"]["us-gaap"]
    rows = []
    for metric, tags in INSTANT_TAGS.items():
        for prio, tag in enumerate(tags):
            for f in gaap.get(tag, {}).get("units", {}).get("USD", []):
                if "start" not in f:
                    rows.append(dict(metric=metric, end=f["end"], value=float(f["val"]), filed=f["filed"], prio=prio))
    df = pd.DataFrame(rows)
    df["end"] = pd.to_datetime(df["end"])
    df = df[df["end"].dt.is_quarter_end]
    df = df.sort_values(["metric", "end", "prio", "filed"], ascending=[True, True, True, False]).drop_duplicates(["metric", "end"])
    out = df.pivot_table(index="end", columns="metric", values="value", aggfunc="first").sort_index()
    conv = out.filter(like="convertible_debt")
    out["convertible_debt"] = conv.sum(axis=1).where(conv.notna().any(axis=1))
    return out.drop(columns=conv.columns)
