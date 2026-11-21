"""Wikipedia monthly pageviews: a polite, resumable, priority-ordered fetcher.

Every response is stored in a SQLite file keyed by title, so a rerun never
refetches. Run standalone in the background:

    python -m nflq.fame.pageviews --queue $NFL_CACHE_DIR/fame/pv_queue.txt --minutes 75

The queue file holds one English Wikipedia title per line, most important
first; it is re-read every few minutes, so it can be rewritten while the
fetcher runs.
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote

import requests

from .net import FAME_CACHE, RateLimited, ensure_dir, get_json

DB = FAME_CACHE / "pageviews.sqlite"
START = "2015070100"
API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{}/monthly/{}/{}"


def last_full_month(today: date | None = None) -> tuple[int, int]:
    today = today or date.today()
    y, m = today.year, today.month - 1
    if m == 0:
        y, m = y - 1, 12
    return y, m


def end_stamp() -> str:
    y, m = last_full_month()
    return f"{y}{m:02d}0100"


def connect() -> sqlite3.Connection:
    ensure_dir(DB.parent)
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS pv (title TEXT PRIMARY KEY, status INT, months TEXT, end TEXT, fetched TEXT)"
    )
    return con


def cached(con: sqlite3.Connection) -> dict[str, dict]:
    """title -> {"status", "months": {"YYYYMM": views}, "end", "fetched"}"""
    out = {}
    for title, status, months, end, fetched in con.execute("SELECT * FROM pv"):
        out[title] = {"status": status, "months": json.loads(months or "{}"), "end": end, "fetched": fetched}
    return out


def fetch_one(title: str, end: str) -> tuple[int, dict[str, int]]:
    url = API.format(quote(title.replace(" ", "_"), safe=""), START, end)
    status, data = get_json(url)
    months: dict[str, int] = {}
    if status == 200 and data:
        for it in data.get("items", []):
            months[it["timestamp"][:6]] = int(it["views"])
    return status, months


def summarize(months: dict[str, int], end: str | None = None) -> tuple[float, float]:
    """(trailing 12 full months, mean annual views since 2015-07 or article creation) from a month dict."""
    y, m = (int(end[:4]), int(end[4:6])) if end else last_full_month()
    last12 = []
    for _ in range(12):
        last12.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    v12 = float(sum(months.get(k, 0) for k in last12))
    ey, em = (int(end[:4]), int(end[4:6])) if end else last_full_month()
    # average over the months the article existed (the API returns nothing before creation)
    first = min((k for k, v in months.items() if v > 0), default="201507")
    fy, fm = int(first[:4]), int(first[4:6])
    n_months = max((ey - fy) * 12 + (em - fm) + 1, 1)
    total = float(sum(months.values()))
    return v12, total / n_months * 12


def read_queue(path: Path) -> list[str]:
    seen: set[str] = set()
    out = []
    for line in path.read_text().splitlines():
        t = line.strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def run(queue_path: Path, minutes: float, concurrency_gap: float = 0.5, log_path: Path | None = None) -> None:
    con = connect()
    end = end_stamp()
    deadline = time.time() + minutes * 60
    log = open(log_path or FAME_CACHE / "pageviews.log", "a", buffering=1)

    def say(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        log.write(line + "\n")
        print(line, flush=True)

    done = {t for (t,) in con.execute("SELECT title FROM pv")}
    queue_read = 0.0
    todo: list[str] = []
    ok = n429 = 0
    t0 = time.time()
    backoff = 1.0
    say(f"start: {len(done)} cached, end={end}, deadline in {minutes:.0f} min")
    while time.time() < deadline:
        if time.time() - queue_read > 120:
            todo = [t for t in read_queue(queue_path) if t not in done]
            queue_read = time.time()
            say(f"queue: {len(todo)} to fetch")
        if not todo:
            say("queue empty")
            break
        title = todo[0]
        try:
            status, months = fetch_one(title, end)
        except RateLimited as e:
            n429 += 1
            wait = min(max(e.wait, backoff), 120) + random.uniform(0, 3)
            backoff = min(backoff * 1.5, 60)
            if n429 % 10 == 1:
                say(f"429 #{n429}, sleeping {wait:.0f}s (ok so far {ok})")
            time.sleep(min(wait, max(0, deadline - time.time())))
            continue
        except requests.RequestException as e:
            say(f"error {type(e).__name__} on {title!r}; sleeping 10s")
            time.sleep(10)
            continue
        backoff = 1.0
        if status not in (200, 404):
            say(f"HTTP {status} on {title!r}; recording")
        con.execute(
            "INSERT OR REPLACE INTO pv VALUES (?, ?, ?, ?, ?)",
            (title, status, json.dumps(months), end, date.today().isoformat()),
        )
        con.commit()
        done.add(title)
        todo.pop(0)
        ok += 1
        if ok % 25 == 0:
            rate = ok / (time.time() - t0) * 3600
            say(f"fetched {ok} ({rate:.0f}/h), 429s {n429}, remaining {len(todo)}; last {title!r}")
        time.sleep(concurrency_gap + random.uniform(0, 0.3))
    say(f"stop: fetched {ok} this run, 429s {n429}, elapsed {(time.time() - t0) / 60:.1f} min")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", type=Path, default=FAME_CACHE / "pv_queue.txt")
    ap.add_argument("--minutes", type=float, default=75)
    ap.add_argument("--gap", type=float, default=0.5, help="seconds between successful requests")
    a = ap.parse_args(argv)
    run(a.queue, a.minutes, a.gap)


if __name__ == "__main__":
    main(sys.argv[1:])
