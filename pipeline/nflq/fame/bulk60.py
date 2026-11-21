"""Bulk recent pageviews + page length through the MediaWiki action API.

``action=query&prop=pageviews|info&pvipdays=60`` returns the last 60 daily
pageview counts and the article length for up to 50 titles per request, so it
covers every player with an article in a few hundred requests. It is a
shorter window than the monthly series (and in-season), so build.py calibrates
it against players that have both.

    python -m nflq.fame.bulk60 --minutes 75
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

import requests

from .net import FAME_CACHE, RateLimited, ensure_dir, get_json
from .pageviews import read_queue

DB = FAME_CACHE / "bulk60.sqlite"
API = "https://en.wikipedia.org/w/api.php"


def connect() -> sqlite3.Connection:
    ensure_dir(DB.parent)
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS b60 (title TEXT PRIMARY KEY, resolved TEXT, missing INT, length INT,"
        " days TEXT, fetched TEXT)"
    )
    return con


def cached(con: sqlite3.Connection) -> dict[str, dict]:
    out = {}
    for title, resolved, missing, length, days, fetched in con.execute("SELECT * FROM b60"):
        d = json.loads(days or "{}")
        out[title] = {
            "resolved": resolved, "missing": bool(missing), "length": length, "days": d,
            "views60": sum(v or 0 for v in d.values()), "n_days": sum(1 for v in d.values() if v is not None),
            "fetched": fetched,
        }
    return out


def fetch_batch(titles: list[str]) -> dict[str, dict]:
    params = {
        "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
        "prop": "pageviews|info", "pvipdays": "60", "titles": "|".join(titles),
    }
    pages: dict[str, dict] = {}
    alias: dict[str, str] = {}
    cont: dict[str, str] = {}
    for _ in range(10):
        status, data = get_json(API, {**params, **cont})
        if status != 200 or data is None:
            raise requests.RequestException(f"HTTP {status}")
        q = data.get("query", {})
        for n in q.get("normalized", []) + q.get("redirects", []):
            alias[n["from"]] = n["to"]
        for p in q.get("pages", []):
            rec = pages.setdefault(p["title"], {"missing": bool(p.get("missing") or p.get("invalid")), "days": {}})
            if "length" in p:
                rec["length"] = p["length"]
            if p.get("pageviews"):
                rec["days"].update(p["pageviews"])
        if "continue" not in data:
            break
        cont = {k: v for k, v in data["continue"].items()}
    out = {}
    for t in titles:
        r = t
        for _ in range(3):
            r = alias.get(r, r)
        rec = pages.get(r, {"missing": True, "days": {}})
        out[t] = {"resolved": r, **rec}
    return out


def run(queue_path: Path, minutes: float, gap: float = 1.0) -> None:
    con = connect()
    deadline = time.time() + minutes * 60
    log = open(FAME_CACHE / "bulk60.log", "a", buffering=1)

    def say(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        log.write(line + "\n")
        print(line, flush=True)

    done = {t for (t,) in con.execute("SELECT title FROM b60")}
    todo = [t for t in read_queue(queue_path) if t not in done]
    say(f"start: {len(done)} cached, {len(todo)} to fetch")
    ok = n429 = 0
    backoff = 1.0
    t0 = time.time()
    while todo and time.time() < deadline:
        batch = todo[:50]
        try:
            res = fetch_batch(batch)
        except RateLimited as e:
            n429 += 1
            wait = min(max(e.wait, backoff), 120) + random.uniform(0, 3)
            backoff = min(backoff * 1.5, 60)
            if n429 % 10 == 1:
                say(f"429 #{n429}, sleeping {wait:.0f}s (batches ok {ok})")
            time.sleep(min(wait, max(0, deadline - time.time())))
            continue
        except (requests.RequestException, ValueError, KeyError) as e:
            say(f"error {e!r}; sleeping 15s")
            time.sleep(15)
            continue
        backoff = 1.0
        today = date.today().isoformat()
        con.executemany(
            "INSERT OR REPLACE INTO b60 VALUES (?, ?, ?, ?, ?, ?)",
            [(t, r["resolved"], int(r["missing"]), r.get("length"), json.dumps(r["days"]), today) for t, r in res.items()],
        )
        con.commit()
        todo = todo[50:]
        ok += 1
        if ok % 10 == 0:
            say(f"batches {ok} ({ok * 50 / (time.time() - t0) * 3600:.0f} titles/h), 429s {n429}, remaining {len(todo)}")
        if time.time() - t0 > 0 and ok % 20 == 0:
            done = {t for (t,) in con.execute("SELECT title FROM b60")}
            todo = [t for t in read_queue(queue_path) if t not in done]
        time.sleep(gap + random.uniform(0, 0.5))
    say(f"stop: {ok} batches, 429s {n429}, remaining {len(todo)}, elapsed {(time.time() - t0) / 60:.1f} min")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", type=Path, default=FAME_CACHE / "pv_queue.txt")
    ap.add_argument("--minutes", type=float, default=75)
    a = ap.parse_args(argv)
    run(a.queue, a.minutes)


if __name__ == "__main__":
    main(sys.argv[1:])
