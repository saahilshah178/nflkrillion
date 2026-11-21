"""Polite HTTP access to Wikimedia hosts, plus the on-disk cache location."""
from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path
from typing import Any

import requests

from ..core import CACHE

FAME_CACHE = CACHE / "fame"
USER_AGENT = "GridironTriviaDataBuilder/1.0 (offline research script)"
SPARQL_URL = "https://query.wikidata.org/sparql"

_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = USER_AGENT
    return _session


class RateLimited(Exception):
    def __init__(self, wait: float) -> None:
        super().__init__(f"rate limited, retry after {wait:.0f}s")
        self.wait = wait


def get_json(url: str, params: dict[str, Any] | None = None, timeout: float = 30) -> tuple[int, Any]:
    """One GET. Returns (status, json or None). Raises RateLimited on 429/503 with a wait hint."""
    r = session().get(url, params=params, timeout=timeout)
    if r.status_code in (429, 503):
        ra = r.headers.get("retry-after")
        try:
            wait = float(ra) if ra else 30.0
        except ValueError:
            wait = 30.0
        raise RateLimited(wait)
    if r.status_code != 200:
        return r.status_code, None
    return 200, r.json()


def sparql(query: str, cache_key: str | None = None, offline: bool = False, tries: int = 6) -> list[dict[str, str]]:
    """Run a SPARQL query; rows come back as {var: plain string}. Cached on disk by query text."""
    key = cache_key or hashlib.sha1(query.encode()).hexdigest()[:16]
    path = FAME_CACHE / "sparql" / f"{key}.json"
    if path.exists():
        cached = json.loads(path.read_text())
        if cached.get("query") == query:
            return cached["rows"]
    if offline:
        raise FileNotFoundError(f"SPARQL result {key} not cached and --offline given")
    delay = 5.0
    for attempt in range(tries):
        try:
            r = session().post(
                SPARQL_URL,
                data={"query": query},
                headers={"Accept": "application/sparql-results+json"},
                timeout=90,
            )
            if r.status_code == 200:
                data = r.json()
                rows = [
                    {k: v["value"] for k, v in b.items()} for b in data["results"]["bindings"]
                ]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"query": query, "fetched": time.strftime("%Y-%m-%d"), "rows": rows}))
                return rows
            wait = float(r.headers.get("retry-after", delay)) if r.status_code in (429, 503) else delay
            print(f"  sparql {key}: HTTP {r.status_code}, retry in {wait:.0f}s")
        except (requests.RequestException, ValueError) as e:
            wait = delay
            print(f"  sparql {key}: {type(e).__name__}, retry in {wait:.0f}s")
        time.sleep(wait + random.uniform(0, 2))
        delay = min(delay * 2, 120)
    raise RuntimeError(f"SPARQL query {key} failed after {tries} tries")


def qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p
