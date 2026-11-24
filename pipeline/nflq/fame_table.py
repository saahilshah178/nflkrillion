"""Fame: one obscurity score `z` per entity on the scale of log10(annual English Wikipedia pageviews).

Sources, per entity, in order:
  1. data/fame/{players,teams,coaches,colleges}.csv from the web-signals stage (column `z`).
  2. An on-field prominence estimate from the league database, mapped onto the same scale
     (`onfield_player_z` and friends below). Used for any entity missing from the CSVs.

Players also get a *playing fame* `z_play` for question priors (`play_z`): whole-person web fame
discounted where the player's on-field record (`z_field` in players.csv) cannot explain it, so a
head coach, an actor or an off-field story does not dominate a playing question. Search ordering
(`fame`, 0-99) keeps the whole-person z.

Rough calibration of the scale: Tom Brady / Patrick Mahomes ~7, solid long-time starters ~5,
career backups and offensive linemen 3.5-4.5, camp bodies ~2.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from .core import CURRENT_SEASON, DATA
from .teams import TEAMS

FAME_DIR = DATA / "fame"
Z_MIN, Z_MAX = 1.0, 7.6

# ---------------------------------------------------------------------------
# Web signals (data/fame)
# ---------------------------------------------------------------------------


def read_z_csv(path: Path, key: str) -> dict[str, float]:
    """{id: z} from a fame CSV; rows with an empty or non-numeric z are skipped."""
    out: dict[str, float] = {}
    if not path.exists():
        return out
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            ident = (row.get(key) or "").strip()
            try:
                z = float(row.get("z") or "")
            except ValueError:
                continue
            if ident and math.isfinite(z):
                out[ident] = min(Z_MAX, max(Z_MIN, z))
    return out


# Playing fame: z_play = z - lam * max(0, z - z_field - margin)
PLAY_LAMBDA = 0.7  # share of the unexplained excess removed
PLAY_MARGIN = 0.5  # excess tolerated untouched (the 90th-97th percentile of z - z_field is 0.37-0.70)
PLAY_MARGIN_PRE1999_HOF = 0.4  # extra margin for Hall of Famers, times the share of the career before 1999
COACH_LAMBDA = 1.0  # players who became `games` head coaches: the article is mostly about the coach
COACH_MARGIN = 0.25


def play_z(z: float, z_field: float | None, coach: bool = False, hof_pre1999: float = 0.0) -> float:
    """Playing fame: z minus part of the excess over the on-field prediction.

    Asymmetric: a player whose web fame is at or below what his record predicts (plus a margin) is
    untouched; above it, PLAY_LAMBDA of the excess is removed (COACH_LAMBDA for a player who later
    became a head coach). Hall of Famers from before 1999, whose stats and Super Bowls the league
    tables cannot see, get a wider margin. Never raises z; non-increasing in z_field's shortfall.
    """
    if z_field is None or not math.isfinite(z_field):
        return z
    lam, margin = (COACH_LAMBDA, COACH_MARGIN) if coach else (PLAY_LAMBDA, PLAY_MARGIN)
    margin += PLAY_MARGIN_PRE1999_HOF * min(1.0, max(0.0, hof_pre1999))
    return z - lam * max(0.0, z - z_field - margin)


def read_player_field(path: Path) -> dict[str, tuple[float, bool, float]]:
    """{pid: (z_field, coach, hof_pre1999)} from players.csv; empty when the columns are absent."""
    out: dict[str, tuple[float, bool, float]] = {}
    if not path.exists():
        return out
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            pid = (row.get("pid") or "").strip()
            try:
                zf = float(row.get("z_field") or "")
            except ValueError:
                continue
            if not pid or not math.isfinite(zf):
                continue
            try:
                hp = float(row.get("hof_pre1999") or 0)
            except ValueError:
                hp = 0.0
            out[pid] = (zf, (row.get("coach") or "0").strip() == "1", hp)
    return out


def read_aliases(path: Path | None = None) -> dict[str, list[str]]:
    path = path or FAME_DIR / "aliases.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {str(k): [str(a) for a in v if str(a).strip()] for k, v in raw.items() if isinstance(v, list)}


# ---------------------------------------------------------------------------
# On-field prominence (fallback)
# ---------------------------------------------------------------------------

PLAYER_FEATURES_SQL = """
WITH d AS (
    SELECT pid, max(w_av) AS av, max(probowls) AS pb, max(allpro) AS ap, bool_or(hof) AS hof,
           min(round) AS rnd, min(pick) AS pick, max(games) AS dgames, max(seasons_started) AS started
    FROM draft WHERE pid IS NOT NULL GROUP BY pid
), s AS (
    SELECT pid, sum(games) AS games, sum(greatest(fantasy_points_ppr, 0)) AS fp,
           sum(coalesce(def_sacks, 0) + 2 * coalesce(def_interceptions, 0)) AS defplays,
           count(*) AS seasons
    FROM stats_season WHERE pid IS NOT NULL GROUP BY pid
), po AS (
    SELECT pid, sum(games) AS pgames FROM stats_post WHERE pid IS NOT NULL GROUP BY pid
), qb AS (
    SELECT pid, count(*) AS starts, sum(CASE WHEN game_type <> 'REG' THEN 1 ELSE 0 END) AS pstarts FROM (
        SELECT home_qb_pid AS pid, game_type FROM games UNION ALL SELECT away_qb_pid, game_type FROM games
    ) WHERE pid IS NOT NULL GROUP BY pid
), r AS (
    SELECT pid, count(DISTINCT season) AS rseasons FROM rosters WHERE pid IS NOT NULL GROUP BY pid
)
SELECT p.pid, p.pos, p.pos_group, p.rookie, p.last, p.draft_round, p.draft_pick,
       d.av, d.pb, d.ap, d.hof, d.rnd, d.pick, d.dgames, d.started,
       s.games, s.fp, s.defplays, s.seasons, po.pgames, qb.starts, qb.pstarts, r.rseasons
FROM players p
LEFT JOIN d USING (pid) LEFT JOIN s USING (pid) LEFT JOIN po USING (pid)
LEFT JOIN qb USING (pid) LEFT JOIN r USING (pid)
"""

# How much better known a position is than an equally accomplished lineman, in z units.
POS_BONUS = {"QB": 0.6, "RB": 0.45, "WR": 0.45, "TE": 0.3, "DB": 0.1, "LB": 0.15, "DL": 0.1,
             "OL": -0.15, "SPEC": -0.1}


def _n(v: Any) -> float:
    return float(v) if v is not None else 0.0


def onfield_player_z(f: dict[str, Any]) -> float:
    """Map on-field accomplishment to the web-fame z scale.

    Every term is non-decreasing in its input, so more accomplishment never lowers z:
      career value  approximate value (draft table) or, for undrafted players, an estimate
                    from games, fantasy points and defensive plays (1999+)
      honours       Pro Bowls, All-Pro selections, Hall of Fame
      quarterbacks  regular-season and playoff starts (1999+)
      exposure      playoff games, draft slot (top-10 / first-round picks are known on draft night;
                    a first-round pick never falls below a floor of 4.2-5.5 by slot)
      position      QB > skill positions > defence > line
      recency       Wikipedia readership skews to players active in the last decade
    """
    grp = f.get("pos_group") or ""
    games = max(_n(f.get("dgames")), _n(f.get("games")))
    seasons = max(_n(f.get("seasons")), _n(f.get("rseasons")),
                  (_n(f.get("last")) - _n(f.get("rookie")) + 1) if f.get("last") else 0)
    av = f.get("av")
    if av is None:
        # undrafted: estimate approximate value (AV ~ 3-4 per starter season) from 1999+ stats,
        # or from career length alone for undrafted players who retired before 1999
        av = 0.12 * games + _n(f.get("fp")) / 45 + _n(f.get("defplays")) * 0.4 + 0.25 * _n(f.get("starts"))
        pre = min(_n(f.get("last")), 1998) - _n(f.get("rookie")) + 1  # seasons before stats coverage
        if pre > 1:
            av = max(av, 1.5 * (seasons - 1))
    av = max(0.0, _n(av))
    pb, ap = min(_n(f.get("pb")), 14), min(_n(f.get("ap")), 10)
    starts, pstarts = _n(f.get("starts")), _n(f.get("pstarts"))
    pick = f.get("pick") or f.get("draft_pick")
    rnd = f.get("rnd") or f.get("draft_round")

    z = 2.0
    z += 1.25 * math.log10(1 + av)                     # 0 .. ~2.9 (AV 180)
    z += 0.30 * math.log10(1 + games)                  # 0 .. ~0.75
    z += 0.08 * pb + 0.07 * ap + (0.5 if f.get("hof") else 0.0)
    z += 0.2 * math.log10(1 + starts) + 0.4 * math.log10(1 + pstarts)
    z += 0.2 * math.log10(1 + _n(f.get("pgames")))
    if pick:
        z += 0.45 if pick == 1 else 0.3 if pick <= 5 else 0.2 if pick <= 15 else 0.1 if rnd == 1 else 0.0
    z += POS_BONUS.get(grp, 0.0) * min(1.0, 0.3 + av / 40)
    last = _n(f.get("last")) or _n(f.get("rookie"))
    age = CURRENT_SEASON - last
    z += 0.35 if age <= 1 else 0.25 if age <= 5 else 0.1 if age <= 12 else 0.0 if age <= 25 else -0.15
    if seasons <= 1 and games <= 2:
        z -= 0.3                                        # camp bodies
    if pick:
        # top picks get draft-night coverage whatever their career did (busts, rookies)
        floor = 5.5 if pick == 1 else 5.0 if pick <= 5 else 4.6 if pick <= 15 else 4.2 if rnd == 1 else 0.0
        z = max(z, floor)
    return round(soft_cap(z), 3)


def soft_cap(raw: float) -> float:
    """Identity up to 5.8, then compress smoothly towards 7.4 (strictly increasing)."""
    if raw <= 5.8:
        return max(Z_MIN, raw)
    return 5.8 + 1.6 * (1 - math.exp(-(raw - 5.8) / 1.6))


def player_features(con: duckdb.DuckDBPyConnection) -> dict[str, dict[str, Any]]:
    cur = con.execute(PLAYER_FEATURES_SQL)
    cols = [c[0] for c in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def legend_z(entry: dict[str, Any]) -> float:
    """Curated pre-1974 legends without a z: they are on the list because they are notable."""
    if isinstance(entry.get("z"), (int, float)):
        return min(Z_MAX, max(Z_MIN, float(entry["z"])))
    return 5.0 + (0.3 if (entry.get("pos") or "").upper() == "QB" else 0.0)


# Teams: everyone knows all 32; the spread is small and reflects national following.
_TEAM_Z = {"DAL": 6.9, "NE": 6.8, "GB": 6.7, "PIT": 6.7, "SF": 6.7, "KC": 6.7, "PHI": 6.6, "CHI": 6.5,
           "NYG": 6.5, "LV": 6.5, "DEN": 6.4, "SEA": 6.4, "BUF": 6.4, "MIA": 6.4, "BAL": 6.4, "DET": 6.4,
           "NYJ": 6.3, "MIN": 6.3, "NO": 6.3, "TB": 6.3, "WAS": 6.3, "LA": 6.3, "CLE": 6.2, "IND": 6.2,
           "CIN": 6.2, "ATL": 6.2, "HOU": 6.1, "LAC": 6.1, "ARI": 6.1, "CAR": 6.1, "TEN": 6.1, "JAX": 6.0}


def onfield_team_z(abbr: str) -> float:
    return _TEAM_Z.get(abbr, 6.2)


def onfield_coach_z(games_coached: int, wins: int = 0) -> float:
    """Head coaches: 0 games -> 3.5, 100 games -> ~5.2, 400+ games with many wins -> ~6.3."""
    return round(min(Z_MAX, 3.5 + 0.85 * math.log10(1 + games_coached) + 0.25 * math.log10(1 + wins)), 3)


def super_bowl_coach_z(games_coached: int, wins: int) -> float:
    """Super Bowl head coaches from before 1999 without a z in curated/legend_coaches.json:
    one loss -> 4.7, four wins in four trips -> 5.8."""
    return round(min(6.0, 4.5 + 0.2 * games_coached + 0.15 * wins), 3)


# Seasons and Super Bowls: how easily a fan recalls one, which falls with age. The slope is what
# Wikipedia readership shows on a sample of articles pulled 2026-11-24 with the players' formula
# (0.35 log10 trailing-12-month views + 0.65 log10 mean annual views since 2015-07):
#   "<year> NFL season"  2007: 5.13   1999: 5.01   1988: 4.73                  about 0.02 z a year
#   "Super Bowl <n>"     LV: 5.98  XXXIX: 5.81  XXV: 5.65  XIX: 5.34  XV: 5.21  XIII: 5.12
#                                                                              about 0.02 z a game
# Priors only see differences within a question, so the level is free; it is set where the
# difficulty rating (quality.recall: z 6.5 = everyone has it, 5.0 = nobody does) reads sensibly:
# every fan can place last season, few can place 1972.
def season_z(season: int) -> float:
    """The last full season 6.3, fading 0.02 a year to a floor of 5.0 (reached in the 1960s)."""
    return round(max(5.0, 6.3 - 0.02 * max(0, CURRENT_SEASON - 1 - season)), 3)


def super_bowl_z(games_ago: int) -> float:
    """The latest Super Bowl 6.3, fading 0.02 a game to a floor of 5.1."""
    return round(max(5.1, 6.3 - 0.02 * max(0, games_ago)), 3)


def onfield_college_z(picks: int) -> float:
    """Colleges: 0 draft picks -> 3.8, 30 -> ~5.1, 250+ -> ~6.0."""
    return round(min(Z_MAX, 3.8 + 0.9 * math.log10(1 + picks)), 3)


@dataclass
class FameTable:
    """z per entity id for one entity type plus where it came from.

    `z` is whole-person fame (search ordering, anchors); `play` holds the playing fame of players
    whose web fame is discounted for question priors (missing ids: same as z)."""

    z: dict[str, float]
    measured: set[str]  # ids whose z came from data/fame
    play: dict[str, float] = field(default_factory=dict)

    def get(self, ident: str, default: float = 3.0) -> float:
        return self.z.get(ident, default)

    def prior_z(self, ident: str, default: float = 3.0) -> float:
        """Fame used for answer priors, difficulty and quality."""
        p = self.play.get(ident)
        return p if p is not None else self.get(ident, default)


def merge(web: dict[str, float], fallback: dict[str, float]) -> FameTable:
    z = dict(fallback)
    z.update(web)
    return FameTable(z=z, measured=set(web))


def player_fame(con: duckdb.DuckDBPyConnection, legends: list[dict[str, Any]] | None = None) -> FameTable:
    feats = player_features(con)
    fallback = {pid: onfield_player_z(f) for pid, f in feats.items()}
    for leg in legends or []:
        fallback[leg["id"]] = legend_z(leg)
    web = read_z_csv(FAME_DIR / "players.csv", "pid")
    table = merge(web, fallback)
    for pid, (zf, coach, hp) in read_player_field(FAME_DIR / "players.csv").items():
        if pid in web:
            zp = play_z(web[pid], zf, coach, hp)
            if zp != web[pid]:
                table.play[pid] = zp
    return table


def team_fame() -> FameTable:
    return merge(read_z_csv(FAME_DIR / "teams.csv", "id"), {t: onfield_team_z(t) for t in TEAMS})


def fame_to_score(z: float) -> int:
    """0-99 search-suggestion rank from z: monotonic, z 2 -> 17, z 5 -> 66, z 7+ -> 99."""
    return int(max(0, min(99, round((z - 1.0) * 16.5))))
