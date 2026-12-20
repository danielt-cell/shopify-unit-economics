"""Small, polite client for SEC EDGAR.

SEC asks automated clients to identify themselves with a User-Agent that
includes contact details, and to stay under 10 requests/second.
Set SEC_USER_AGENT (env var, GitHub secret or Streamlit secret) to something
like "Jane Doe jane@example.com".
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time

import requests

DEFAULT_USER_AGENT = "shopify-unit-economics-dashboard research admin@example.org"


class SECClient:
    def __init__(
        self,
        user_agent: str | None = None,
        cache_dir: str | os.PathLike | None = None,
        min_interval: float = 0.15,
    ) -> None:
        ua = user_agent or os.environ.get("SEC_USER_AGENT") or DEFAULT_USER_AGENT
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
        self.cache_dir = pathlib.Path(cache_dir) if cache_dir else None
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self._last = 0.0

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get_bytes(self, url: str, cache: bool = False) -> bytes:
        """GET with retries. `cache=True` only for immutable archive documents."""
        path = None
        if cache and self.cache_dir:
            path = self.cache_dir / hashlib.sha1(url.encode()).hexdigest()
            if path.exists():
                return path.read_bytes()
        for attempt in range(5):
            self._throttle()
            r = self.session.get(url, timeout=60)
            if r.status_code == 200:
                if path is not None:
                    path.write_bytes(r.content)
                return r.content
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
        r.raise_for_status()
        raise RuntimeError(f"SEC request failed: {url}")

    def get_json(self, url: str, cache: bool = False) -> dict:
        return json.loads(self.get_bytes(url, cache=cache))

    def get_text(self, url: str, cache: bool = True) -> str:
        raw = self.get_bytes(url, cache=cache)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:  # pre-2020 filings are often cp1252
            return raw.decode("cp1252", errors="ignore")
