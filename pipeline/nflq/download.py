"""Download the nflverse datasets the pipeline uses into NFL_CACHE_DIR/raw (skips files already there).

    python -m nflq.download
"""
from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor

from .core import CURRENT_SEASON, FIRST_STATS_SEASON, RAW

REL = "https://github.com/nflverse/nflverse-data/releases/download"
NFLDATA = "https://raw.githubusercontent.com/nflverse/nfldata/master/data"


def urls() -> list[str]:
    out = [
        f"{REL}/players/players.csv",
        f"{REL}/draft_picks/draft_picks.csv",
        f"{REL}/combine/combine.csv",
        f"{NFLDATA}/games.csv",
        f"{NFLDATA}/trades.csv",
    ]
    out += [f"{REL}/rosters/roster_{y}.csv" for y in range(1980, CURRENT_SEASON + 1)]
    for y in range(FIRST_STATS_SEASON, CURRENT_SEASON + 1):
        out += [
            f"{REL}/stats_player/stats_player_week_{y}.csv",
            f"{REL}/stats_player/stats_player_reg_{y}.csv",
            f"{REL}/stats_player/stats_player_post_{y}.csv",
            f"{REL}/pbp/play_by_play_{y}.parquet",
        ]
    out += [f"{REL}/snap_counts/snap_counts_{y}.csv" for y in range(2012, CURRENT_SEASON + 1)]
    return out


def fetch(url: str) -> str | None:
    dest = RAW / url.rsplit("/", 1)[1]
    if dest.exists() and dest.stat().st_size > 0:
        return None
    r = subprocess.run(["curl", "-sfL", "--retry", "3", "--max-time", "300", "-o", str(dest), url])
    if r.returncode != 0:
        dest.unlink(missing_ok=True)
        return f"missing: {url}"
    return None


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(8) as pool:
        for msg in pool.map(fetch, urls()):
            if msg:
                print(msg)  # the in-progress season has no postseason file yet; that one is expected
    print(f"nflverse data in {RAW}")


if __name__ == "__main__":
    main()
