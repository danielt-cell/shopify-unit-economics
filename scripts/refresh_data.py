"""Pull the latest Shopify filings from SEC EDGAR and rebuild data/.

Usage:  python scripts/refresh_data.py [--full]
Set SEC_USER_AGENT="Your Name your@email.com" (SEC fair-access policy).
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shopify_ue.build import refresh  # noqa: E402

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--full", action="store_true", help="re-parse every filing, ignoring data/filing_kpis.csv")
    args = p.parse_args()
    refresh(ROOT / "data", full=args.full)
